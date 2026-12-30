import assert from 'node:assert/strict';
import { planDigest } from '../src/comparisons';
import { importComparison } from '../src/comparison-worker';
import { createHash, randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { mkdir, mkdtemp, readdir, rm, symlink, writeFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, afterEach, before, beforeEach, test } from 'node:test';
import { INestApplication } from '@nestjs/common';
import { Pool } from 'pg';
import type { operations } from '../client';
import { createApp } from '../src/app';
import { accepted, experiment } from '../src/contract';
import { database, migrate } from '../src/migrate';
import { openapi } from '../src/openapi';
import { claim, importReport } from '../src/queue';

type Submit = operations['submitExperiment'];
type Accepted = Submit['responses'][202]['content']['application/json'];
type Experiment = operations['getExperiment']['responses'][200]['content']['application/json'];
const example: Submit['requestBody']['content']['application/json'] =
  JSON.parse(readFileSync('../examples/mock.json', 'utf8'));
const admin = database(process.env.TEST_DATABASE_URL);
const schema = 'test_' + randomUUID().replaceAll('-', '');
const pool = new Pool({
  connectionString: process.env.TEST_DATABASE_URL,
  options: '-c search_path=' + schema,
});
let app: INestApplication;
let endpoint: string;
let root: string;

async function start(worker = false) {
  app = await createApp(pool, worker ? root : undefined);
  await app.listen(0, '127.0.0.1');
  endpoint = (await app.getUrl()) + '/api/v1/experiments';
}

before(async () => {
  root = await mkdtemp(join(tmpdir(), 'experiments-'));
  await admin.query('CREATE SCHEMA ' + schema);
  await migrate(pool);
});

beforeEach(async () => {
  await admin.query('TRUNCATE ' + schema + '.experiment_slots, ' + schema + '.experiments');
  await admin.query('TRUNCATE ' + schema + '.comparisons');
  await start();
});

afterEach(async () => { await app.close(); });

after(async () => {
  await pool.end();
  await admin.query('DROP SCHEMA ' + schema + ' CASCADE');
  await admin.end();
  await rm(root, { recursive: true, force: true });
});

function post(key: string, plan: unknown = example) {
  return fetch(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key },
    body: JSON.stringify(plan),
  });
}

test('published API contract matches the service schemas', () => {
  assert.deepEqual(JSON.parse(readFileSync('openapi.json', 'utf8')), openapi);
});

test('concurrent submissions with reordered fields return one experiment', async () => {
  const reordered = Object.fromEntries(Object.entries(example).reverse());
  const responses = await Promise.all([post('same'), post('same', reordered)]);
  for (const response of responses) assert.equal(response.status, 202);
  const [first, second]: Accepted[] = await Promise.all(
    responses.map(async r => accepted.parse(await r.json())),
  );
  assert.match(first.id, /^[a-f0-9-]{36}$/);
  assert.deepEqual(second, first);
});

test('reusing a key for a different ordered plan returns 409', async () => {
  const original = await post('conflict');
  assert.equal(original.status, 202);
  assert.equal((await post('conflict', { ...example, cases: ['wrong', 'retry'] })).status, 409);
  assert.deepEqual(await (await post('conflict')).json(), await original.json());
});

test('invalid inputs do not consume the key', async () => {
  assert.equal((await post('')).status, 400);
  for (const patch of [
    { model: 'real' }, { command: 'echo' }, { cwd: '/' }, { docker: true }, { api_key: 'x' },
    { max_calls: false }, { budget_micro_cny: -1 }, { timeout_ms: 0.1 }, { cases: [] },
    { cases: ['unknown'] }, { input_price: 0 }, { output_limit: 2 ** 53 },
  ]) {
    assert.equal((await post('invalid', { ...example, ...patch })).status, 400);
  }
  assert.equal((await post('invalid')).status, 202);
});

async function get(id: string): Promise<Experiment> {
  const response = await fetch(endpoint + '/' + id);
  assert.equal(response.status, 200);
  return experiment.parse(await response.json());
}

test('lookup preserves the original ordered slots, including repeated cases', async () => {
  const plan = { ...example, cases: ['wrong', 'pass', 'wrong'] };
  const { id } = await (await post('lookup', plan)).json();
  await Promise.all([post('lookup', plan), post('lookup', plan)]);
  assert.equal((await post('lookup', example)).status, 409);
  assert.deepEqual(await get(id), {
    id, status: 'queued', product_run: false, paid_micro_cny: 0,
    budget_micro_cny: 6000, held_micro_cny: 0, spent_micro_cny: 0, calls: 0,
    slots: plan.cases.map((name, index) => ({
      ordinal: index + 1, case: name, state: 'queued',
      score: null, reason: null, spent_micro_cny: null,
    })),
  });
  assert.equal((await fetch(endpoint + '/' + randomUUID())).status, 404);
  assert.equal((await fetch(endpoint + '/invalid')).status, 404);
});

test('a concurrent replay produces only one claim, even across workers', async () => {
  const [a, b] = await Promise.all([post('claim'), post('claim')]);
  const { id } = await a.json();
  assert.equal((await b.json()).id, id);
  const claimed = await Promise.all([claim(pool), claim(pool)]);
  assert.deepEqual(claimed.filter(Boolean), [{ id, plan: example }]);
  assert.equal((await get(id)).status, 'running');
  assert.equal(await claim(pool), undefined);
});

function finishedReport() {
  return {
    version: 1, plan: example, verifier: 'local', agent: 'mock', task: 'regex-log',
    product_run: false, paid_micro_cny: 0, finished_at: '2026-12-26T07:32:10.502374+00:00',
    status: 'partial', calls: 2, held_micro_cny: 0, spent_micro_cny: 4000,
    slots: [
      { id: '001', case: 'retry', state: 'verification_error', score: null,
        spent_micro_cny: 2000, reason: 'ValueError' },
      { id: '002', case: 'wrong', state: 'scored', score: 0, spent_micro_cny: 2000 },
    ],
  };
}

async function saveReport(id: string, data: unknown) {
  const path = join(root, id, 'batch');
  await mkdir(path, { recursive: true });
  await writeFile(join(path, 'report.json'), JSON.stringify(data));
}

test('import distinguishes an ungraded, settled call from a real zero', async () => {
  await post('partial');
  const job = (await claim(pool))!;
  await saveReport(job.id, finishedReport());
  await importReport(pool, root, job);
  const result = await get(job.id);
  assert.equal(result.status, 'partial');
  assert.equal(result.spent_micro_cny, 4000);
  assert.equal(result.slots[0].score, null);
  assert.equal(result.slots[0].spent_micro_cny, 2000);
  assert.equal(result.slots[1].score, 0);
});

test('missing, interrupted or inconsistent reports require review without redispatch', async () => {
  const valid = finishedReport();
  const [first, second] = valid.slots;
  const samples = [
    undefined, { ...valid, finished_at: undefined }, { ...valid, product_run: true },
    { ...valid, paid_micro_cny: 1 }, { ...valid, agent: 'other' },
    { ...valid, plan: { ...example, max_calls: 0 } },
    { ...valid, slots: [second, first] },
    { ...valid, slots: [first, { ...second, score: null }] },
    { ...valid, slots: [first, { ...second, score: undefined }] },
    { ...valid, slots: [first, { ...second, reason: '/host/path' }] },
    { ...valid, status: 'completed' }, { ...valid, held_micro_cny: 4000 },
    { ...valid, calls: 0 }, { ...valid, spent_micro_cny: 100 },
  ];
  for (const [i, sample] of samples.entries()) {
    await post('interrupted-' + i);
    const job = (await claim(pool))!;
    if (sample) await saveReport(job.id, sample);
    await importReport(pool, root, job);
    const view = await get(job.id);
    assert.equal(view.status, 'needs_review', 'sample ' + i);
    assert.equal(view.held_micro_cny, null);
    assert.equal(view.slots[1].score, null);
    assert.equal(await claim(pool), undefined);
  }
});

async function restart() {
  await app.close();
  await start(true);
}

async function finished(id: string) {
  const end = Date.now() + 10000;
  do {
    const result = await get(id);
    if (!['queued', 'running'].includes(result.status)) return result;
    await delay(50);
  } while (Date.now() < end);
  assert.fail('No terminal result for ' + id);
}

test('restart imports a finished report and never dispatches an interrupted claim', async () => {
  await post('recover');
  const done = (await claim(pool))!;
  await saveReport(done.id, finishedReport());
  await post('lost');
  const lost = (await claim(pool))!;
  await restart();
  assert.equal((await finished(done.id)).slots[1].score, 0);
  assert.equal((await finished(lost.id)).status, 'needs_review');
  await restart();
  assert.equal((await get(lost.id)).status, 'needs_review');
  assert.ok(!(await readdir(root)).includes(lost.id));
  assert.deepEqual(await readdir(join(root, done.id)), ['batch']);
});

function timeline(id: string, ordinal: string | number) {
  return fetch(endpoint + '/' + id + '/slots/' + ordinal + '/timeline');
}

test('timeline lookup limits paths and only projects verified event fields', async () => {
  await post('trace');
  const job = (await claim(pool))!;
  const { id } = job;
  const other = (await (await post('other')).json()).id;
  for (const n of ['0', '-1', '1.5', '3', '01', '..%2F001', '999999999999999']) {
    assert.equal((await timeline(id, n)).status, 404);
  }
  assert.equal((await timeline(randomUUID(), 1)).status, 404);
  await saveReport(id, finishedReport());
  await importReport(pool, root, job);
  await restart();
  const before = await get(id);
  const dir = join(root, id, 'batch', '001');
  await mkdir(dir);
  const file = join(dir, 'timeline.json');
  const read = async () => {
    const response = await timeline(id, 1);
    assert.equal(response.status, 200);
    return response.json();
  };
  assert.equal((await read()).reason, 'missing');
  await writeFile(file, '{');
  assert.equal((await read()).reason, 'invalid');
  const event = { seq: 1, kind: 'turn.started', source_line: 2, start_line: null,
    duration_ms: null, status: null, tool: null, call_id: null };
  const diagnostic = { code: 'invalid_json', source_line: 1 };
  for (const bad of [{ kind: '/host' }, { call_id: 'secret' }, { seq: 5 }, { tool: 'credential' }]) {
    await writeFile(file, JSON.stringify({ events: [{ ...event, ...bad }], diagnostics: [] }));
    assert.equal((await read()).reason, 'invalid');
  }
  await writeFile(file, JSON.stringify({
    events: [{ ...event, command: 'secret' }], diagnostics: [{ ...diagnostic, raw: '/host' }],
  }));
  assert.deepEqual(await read(), {
    id, ordinal: 1, availability: 'available', events: [event], diagnostics: [diagnostic],
  });
  await symlink(dir, join(root, id, 'batch', '002'), 'junction');
  assert.equal((await (await timeline(id, 2)).json()).reason, 'invalid');
  assert.deepEqual(await get(id), before);
  await finished(other);
  assert.equal((await (await timeline(other, 1)).json()).id, other);
});

test('Python batch: example, budget block and timeout survive restart and replay', async () => {
  await restart();
  const items = [
    ['example', example],
    ['block', { ...example, budget_micro_cny: 3999 }],
    ['timeout', { ...example, cases: ['timeout', 'pass'] }],
  ] as const;
  const ids = await Promise.all(items.map(async ([key, plan]) => {
    const response = await post(key, plan);
    assert.equal(response.status, 202);
    return accepted.parse(await response.json()).id;
  }));
  const results = await Promise.all(ids.map(finished));
  const [standard, blocked, timeout] = results;
  assert.deepEqual(standard, {
    id: ids[0], status: 'completed', product_run: false, paid_micro_cny: 0,
    calls: 2, budget_micro_cny: 6000, spent_micro_cny: 4000, held_micro_cny: 0,
    slots: [
      { ordinal: 1, case: 'retry', state: 'scored', score: 1, reason: null, spent_micro_cny: 2000 },
      { ordinal: 2, case: 'wrong', state: 'scored', score: 0, reason: null, spent_micro_cny: 2000 },
    ],
  });
  assert.equal(blocked.status, 'partial');
  assert.equal(blocked.calls, 0);
  assert.equal(blocked.spent_micro_cny, 0);
  assert.equal(blocked.slots[0].reason, 'budget');
  assert.equal(blocked.slots[0].score, null);
  assert.equal(timeout.status, 'needs_review');
  assert.equal(timeout.held_micro_cny, 4000);
  assert.equal(timeout.spent_micro_cny, 0);
  assert.equal(timeout.calls, 1);
  assert.equal(timeout.slots[0].state, 'needs_review');
  assert.equal(timeout.slots[0].score, null);
  assert.equal(timeout.slots[1].state, 'paused');
  assert.equal(timeout.slots[1].score, null);
  const trace = await (await timeline(ids[0], 2)).json();
  assert.equal(trace.availability, 'available');
  assert.equal(trace.events[3].status, 'success');
  assert.equal(trace.events[3].start_line, 3);
  assert.equal((await (await timeline(ids[1], 1)).json()).reason, 'not_generated');
  assert.equal((await (await timeline(ids[2], 1)).json()).reason, 'not_generated');
  await restart();
  for (const [i, [key, plan]] of items.entries()) {
    assert.deepEqual(await (await post(key, plan)).json(), { id: ids[i] });
    assert.deepEqual(await get(ids[i]), results[i]);
  }
});

test('comparisons freeze agents, reject overrides, replay and recover blocked slots', async () => {
  await app.close();
  await start(true);
  endpoint = endpoint.replace('/experiments', '/comparisons');
  const plan = { agents: ['codex', 'dsh'], budget_micro_cny: 0 };
  const opts = await (await fetch(endpoint + '/options')).json();
  assert.equal(opts.agents.length, 5);
  for (const override of [{ agents: ['pi', 'pi'] }, { agents: ['pi', 'shell'] },
    { model: 'real' }, { command: 'invalid' }, { budget_micro_cny: -1 }]) {
    assert.equal((await post('unsafe', { ...plan, ...override })).status, 400);
  }
  const [a, b] = await Promise.all([post('comparison', plan), post('comparison', plan)]);
  assert.equal(a.status, 202);
  const { id } = await a.json();
  assert.equal((await b.json()).id, id);
  assert.equal((await post('comparison', { ...plan, budget_micro_cny: 1 })).status, 409);
  for (let n = 0; n < 100; n++) {
    const row = await (await fetch(endpoint + '/' + id)).json();
    if (row.status === 'partial') break;
    await delay(100);
  }
  await app.close();
  await start(true);
  endpoint = endpoint.replace('/experiments', '/comparisons');
  const row = await (await fetch(endpoint + '/' + id)).json();
  assert.equal(row.status, 'partial');
  assert.equal(row.report.pass_rate, null);
  assert.deepEqual(row.report.slots.map((s: any) => s.state), ['blocked', 'blocked']);
  const url = endpoint + '/' + id + '/slots/';
  assert.equal((await (await fetch(url + '1/timeline')).json()).available, false);
  assert.equal((await fetch(url + '3/timeline')).status, 404);
});

test('comparison recovery rejects wrong plans, unsafe events and conflicting costs', async () => {
  endpoint = endpoint.replace('/experiments', '/comparisons');
  const ids = [];
  for (const issue of ['digest', 'trace', 'cost', 'real', 'duplicate', 'ledger']) {
    const { id } = await (await post('bad-' + issue, { agents: ['pi', 'claude'], budget_micro_cny: 0 })).json();
    ids.push(id);
    const { rows } = await pool.query(
      "UPDATE comparisons SET status='running' WHERE id=$1 RETURNING plan,plan_digest", [id]);
    const slots = rows[0].plan.agents.map((agent: object, i: number) => ({
      ...agent, ordinal: i+1, state: 'blocked', score: null, calls: 0, elapsed_ms: 0,
      spent_micro_cny: 0, held_micro_cny: 0, settings: [], artifact_sha256: null, events: [],
    }));
    if (issue === 'trace') slots[0].events = ['private raw output'];
    if (issue === 'cost') slots[0].spent_micro_cny = 2000;
    if (issue === 'duplicate') slots[1].ordinal = 1;
    const folder = join(root, id, 'comparison');
    await mkdir(folder, { recursive: true });
    await writeFile(join(folder, 'ledger.jsonl'), JSON.stringify({
      calls: 0, spent: 0, held: issue === 'ledger' ? 4000 : 0,
    }) + '\n');
    await writeFile(join(folder, 'report.json'), JSON.stringify({
      version: 1, plan_digest: issue === 'digest' ? 'a'.repeat(64) : rows[0].plan_digest,
      product_run: issue === 'real', comparable: false, paid_micro_cny: 0,
      differences: ['synthetic','unknown'], slots, pass_rate: null,
    }));
  }
  await app.close();
  await start(true);
  endpoint = endpoint.replace('/experiments', '/comparisons');
  for (const id of ids) {
    for (let i = 0; i < 60; i++) {
      const result = await (await fetch(endpoint + '/' + id)).json();
      if (result.status === 'running') { await delay(50); continue; }
      assert.equal(result.status, 'needs_review');
      assert.equal(result.report, null);
      break;
    }
    assert.equal((await (await fetch(endpoint + '/' + id)).json()).status, 'needs_review');
  }
});

test('live report is read only, permits only verified projections and hides malformed evidence', async () => {
  await app.close();
  await start(true);
  const url = endpoint.replace('/experiments', '/live');
  const path = join(root, 'live.json');
  const report = { model: 'deepseek-flash', version: 'DeepSeek-V4.1-Flash', task: 'regex-log',
    product_run: true, comparable: false, started: 1798546980,
    rows: ['codex','dsh','pi','opencode','claude'].map(id => ({
      id, version: '1.0.0', inputs: 500, cached: 50, outputs: 300, elapsed_ms: 3000,
      score: 0, calls: 2, diagnostics: Array(10).fill(true), cost_fen_millionths: 165100, artifact_sha256: '0'.repeat(64),
    })) };
  await writeFile(path, JSON.stringify(report));
  assert.deepEqual(await (await fetch(url)).json(), report);
  assert.equal((await fetch(url,{ method:'POST' })).status,404);
  await writeFile(path, JSON.stringify({ ...report, raw: 'sensitive' }));
  assert.equal((await fetch(url)).status,404);
  await writeFile(path, JSON.stringify({ ...report, rows: Array(5).fill(report.rows[0]) }));
  assert.equal((await fetch(url)).status,404);
});

test('import independently regrades the artifact even when score and pass rate agree', async () => {
  endpoint = endpoint.replace('/experiments', '/comparisons');
  const db = await pool.connect();
  try {
    for (const score of [0, 1]) {
      const { id } = await (await post('grade-' + score, { agents: ['pi', 'claude'], budget_micro_cny: 0 })).json();
      const { rows } = await db.query("UPDATE comparisons SET status='running' WHERE id=$1 RETURNING plan", [id]);
      const plan = { ...rows[0].plan, budget_micro_cny: 6000, image: 'sha256:' + 'a'.repeat(64) };
      const plan_digest = planDigest(plan);
      await db.query('UPDATE comparisons SET plan=$2,plan_digest=$3 WHERE id=$1', [id, plan, plan_digest]);
      const folder = join(root, id, 'comparison');
      await mkdir(folder, { recursive: true });
      const artifact = '(?<=IP )2024-01-01';
      await writeFile(join(folder, '1.txt'), artifact);
      const settings = Object.fromEntries(['system','tools','thinking','max_tokens','temperature','top_p','tool_choice']
        .map(k => [k, 'a'.repeat(64)]));
      const slots = [
        { ...plan.agents[0], ordinal: 1, calls: 2, elapsed_ms: 1, state: 'scored', score,
          spent_micro_cny: 4000, held_micro_cny: 0, settings: [settings, settings],
          artifact_sha256: createHash('sha256').update(artifact).digest('hex'),
          events: ['request','response','tool_result','request','response','terminal','artifact','scored'] },
        { ...plan.agents[1], ordinal: 2, calls: 0, elapsed_ms: 0, state: 'blocked', score: null,
          spent_micro_cny: 0, held_micro_cny: 0, settings: [], artifact_sha256: null, events: [] },
      ];
      const journal = [[0,0,0],[1,0,4000],[1,2000,0],[2,2000,4000],[2,4000,0]];
      await writeFile(join(folder, 'ledger.jsonl'), journal.map(([calls, spent, held]) =>
        JSON.stringify({ calls, spent, held })).join('\n'));
      await writeFile(join(folder, 'report.json'), JSON.stringify({ version: 1, plan_digest, slots,
        product_run: false, comparable: false, differences: ['synthetic','unknown'], paid_micro_cny: 0, pass_rate: score }));
      await importComparison(db, root, { id, plan, plan_digest });
      const result = await db.query('SELECT status FROM comparisons WHERE id=$1', [id]);
      assert.equal(result.rows[0].status, score ? 'partial' : 'needs_review');
    }
  } finally { db.release(); }
});

test('two workers bound concurrent simulations, deduplicate and recover a lost claim', async () => {
  const count = Number(process.env.STRESS_BATCHES ?? 8);
  assert.ok(Number.isInteger(count) && count >= 4 && count <= 100);
  await post('interrupted');
  const interrupted = (await claim(pool))!;
  const submit = async (n: number) => {
    const response = await post('pressure-' + n);
    assert.equal(response.status, 202);
    return accepted.parse(await response.json()).id;
  };
  const ids = await Promise.all(Array.from({ length: count * 2 }, (_, i) => submit(i % count)));
  assert.deepEqual(ids.slice(0, count), ids.slice(count));
  assert.equal(new Set(ids).size, count);
  assert.equal((await post('pressure-0', { ...example, max_calls: 0 })).status, 409);

  const peer = await createApp(pool, root);
  try {
    const start = performance.now();
    await Promise.all([peer.listen(0, '127.0.0.1'), restart()]);
    let peak = 0;
    const completion = new Map<string, number>();
    while (completion.size < count && performance.now() - start < 60000) {
      const { rows } = await pool.query('SELECT id,status FROM experiments WHERE id <> $1', [interrupted.id]);
      assert.equal(rows.length, count);
      peak = Math.max(peak, rows.filter(r => r.status === 'running').length);
      for (const r of rows) {
        if (r.status === 'completed' && !completion.has(r.id)) completion.set(r.id, performance.now() - start);
        else assert.ok(['queued', 'running', 'completed'].includes(r.status));
      }
      await delay(10);
    }
    const times = [...completion.values()].sort((a, b) => a - b);
    assert.equal(times.length, count);
    assert.equal(peak, 2);
    console.log(JSON.stringify({ batches: count, workers: 2, peak,
      p95_ms: Math.round(times[Math.ceil(count * 0.95) - 1]),
      batches_per_second: Number((1000 * count / times[count - 1]).toFixed(2)) }));
    for (const id of completion.keys()) {
      const row = await get(id);
      assert.deepEqual([row.calls, row.spent_micro_cny, row.held_micro_cny, row.paid_micro_cny], [2, 4000, 0, 0]);
      assert.deepEqual(row.slots.map(s => s.score), [1, 0]);
    }
    assert.equal((await get(interrupted.id)).status, 'needs_review');
    assert.ok(!(await readdir(root)).includes(interrupted.id));
  } finally { await peer.close(); }
});
