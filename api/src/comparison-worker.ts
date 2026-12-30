import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { lstat, mkdir, readFile, writeFile } from 'node:fs/promises';
import { isDeepStrictEqual } from 'node:util';
import { join, resolve } from 'node:path';
import { promisify } from 'node:util';
import { PoolClient } from 'pg';
import { Frozen, keys, planDigest, reportSchema } from './comparisons';

interface Job { id: string; plan: Frozen; plan_digest: string }
const repo = resolve(__dirname, '../../..');

function check(ok: boolean) {
  if (!ok) throw Error('Inconsistent comparison evidence');
}

async function bytes(file: string, limit: number) {
  const info = await lstat(file);
  check(info.isFile() && info.nlink === 1 && info.size <= limit);
  return readFile(file);
}

async function validated(job: Job, path: string) {
  for (const dir of [join(path, '..'), path]) check((await lstat(dir)).isDirectory());
  const report = reportSchema.parse(JSON.parse((await bytes(join(path, 'report.json'), 65536)).toString()));
  const { slots } = report;
  const plan = job.plan;
  check(report.plan_digest === job.plan_digest && job.plan_digest === planDigest(plan));
  check(slots.length === plan.agents.length);
  const differences = ['synthetic'];
  if (new Set(slots.map(s => s.protocol)).size > 1) differences.push('protocol');
  if (slots.some(s => !s.settings.length)) differences.push('unknown');
  for (const key of keys) {
    if (new Set(slots.flatMap(s => s.settings.map(r => r[key]))).size > 1) differences.push(key);
  }
  check(differences.join() === report.differences.join());
  let spent = 0, held = 0, scored = 0, passed = 0, calls = 0;
  const journal = [{ calls, spent, held }];
  for (const [i, s] of slots.entries()) {
    const agent = plan.agents[i];
    check(s.ordinal === i + 1 && s.id === agent.id && s.version === agent.version && s.protocol === agent.protocol);
    check(s.calls === s.settings.length && (s.state === 'paused') === !!held);
    check((s.state === 'scored') === (s.score !== null));
    check((s.state === 'needs_review' ? 4000 : 0) === s.held_micro_cny);
    const events: string[] = [];
    const start = spent;
    for (let n = 0; n < s.calls; n++) {
      check(!held && spent + 4000 <= plan.budget_micro_cny && !!plan.image);
      if (n === 1) events.push('tool_result');
      events.push('request');
      journal.push({ calls: ++calls, spent, held: plan.reserve_micro_cny });
      if (s.held_micro_cny && n === s.calls - 1) held = 4000;
      else { spent += 2000; events.push('response'); journal.push({ calls, spent, held }); }
    }
    if (s.calls === 1 && !held && s.events.at(-1) === 'tool_result') events.push('tool_result');
    check(s.spent_micro_cny === spent - start);
    if (s.state === 'needs_review' || s.state === 'incomplete') check(s.calls > 0);
    if (s.state === 'blocked') check(spent + 4000 > plan.budget_micro_cny || s.calls === 2);
    if (s.state === 'unavailable' || s.state === 'paused') check(s.calls === 0);
    if (s.state === 'scored' || s.state === 'verification_error') {
      check(s.calls === 2);
      const artifact = await bytes(join(path, s.ordinal + '.txt'), 1024);
      check(createHash('sha256').update(artifact).digest('hex') === s.artifact_sha256);
      // Regrade the exact bytes we hashed, with a deadline independent of the worker.
      const grader = 'import base64,comparison,json,sys\n' +
        'print(json.dumps(comparison.grade(base64.b64decode(sys.argv[1]).decode())))';
      const { stdout } = await promisify(execFile)('python',
        ['-E', '-s', '-B', '-c', grader, artifact.toString('base64')],
        { cwd: repo, timeout: 5000, killSignal: 'SIGKILL', windowsHide: true });
      check(JSON.parse(stdout) === s.score);
      events.push('terminal', 'artifact', s.state);
    } else check(s.artifact_sha256 === null);
    check(events.join() === s.events.join());
    if (s.score !== null) { scored++; passed += s.score; }
  }
  const raw = await bytes(join(path, 'ledger.jsonl'), 8192);
  const entries = raw.toString().trim().split(/\r?\n/).map(line => JSON.parse(line));
  check(isDeepStrictEqual(entries, journal));
  check(report.pass_rate === (scored ? passed / scored : null));
  const status = held ? 'needs_review' : scored === slots.length ? 'completed' : 'partial';
  return { report, status };
}

export async function importComparison(db: PoolClient, root: string, job: Job) {
  let status = 'needs_review';
  let report = null;
  try {
    ({ status, report } = await validated(job, join(root, job.id, 'comparison')));
  } catch { /* No trusted report. Never resubmit a claimed comparison. */ }
  await db.query("UPDATE comparisons SET status=$2,report=$3 WHERE id=$1 AND status='running'",
    [job.id, status, report]);
}

export async function comparisonWork(db: PoolClient, root: string) {
  const { rows } = await db.query<Job>(`
    UPDATE comparisons SET status='running' WHERE id=(
      SELECT id FROM comparisons WHERE status='queued' ORDER BY created_at
      LIMIT 1 FOR UPDATE SKIP LOCKED
    ) RETURNING id, plan, plan_digest
  `);
  const job = rows[0];
  if (!job) return false;
  const dir = join(root, job.id);
  try {
    check(job.plan_digest === planDigest(job.plan));
    await mkdir(dir, { mode: 0o700 });
    const plan = join(dir, 'plan.json');
    await writeFile(plan, JSON.stringify(job.plan), { flag: 'wx', mode: 0o600 });
    await promisify(execFile)('python', ['-E', '-s', join(repo, 'comparison.py'),
      join(dir, 'comparison'), '--plan', plan], { cwd: repo, windowsHide: true, timeout: 390000 });
  } catch { /* Recovery below also handles interrupted child processes. */ }
  await importComparison(db, root, job);
  return true;
}
