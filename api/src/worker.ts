import { Logger, OnApplicationBootstrap, OnModuleDestroy } from '@nestjs/common';
import { execFile } from 'node:child_process';
import { mkdir, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { promisify } from 'node:util';
import { Pool, PoolClient } from 'pg';
import { comparisonWork, importComparison } from './comparison-worker';
import { claim, importReport, Job } from './queue';

const repo = resolve(__dirname, '../../..');
const execute = promisify(execFile);

async function runBatch(root: string, job: Job) {
  const folder = join(root, job.id);
  const plan = join(folder, 'plan.json');
  await mkdir(folder, { mode: 0o700 });
  await writeFile(plan, JSON.stringify(job.plan), { flag: 'wx', mode: 0o600 });
  try {
    await execute('python', [
      '-E', '-s', join(repo, 'execute.py'), '--plan', plan, '--output', join(folder, 'batch'),
    ], { cwd: repo, windowsHide: true });
  } catch (err) {
    // Python also exits with 2 for complete partial/needs_review reports.
    if ((err as { code?: number }).code !== 2) throw err;
  }
}

export class Worker implements OnApplicationBootstrap, OnModuleDestroy {
  private stopping = false;
  private task?: Promise<void>;

  constructor(private readonly pool: Pool, private readonly root: string) {}

  onApplicationBootstrap() {
    this.task = this.run();
  }

  async onModuleDestroy() {
    this.stopping = true;
    await this.task;
  }

  private async run() {
    while (!this.stopping) {
      try {
        const client = await this.pool.connect();
        try {
          await this.session(client);
        } finally {
          client.release(true); // Closing the session also releases the advisory lock.
        }
      } catch {
        Logger.error('Worker session failed. Retrying recovery.', 'Worker');
      }
      if (!this.stopping) await delay(500);
    }
  }

  private async session(client: PoolClient) {
    let disconnected = false;
    client.on('error', () => { disconnected = true; });
    // Only the active worker can recover claims. No transaction spans execution.
    const lock = await client.query(`
      SELECT pg_try_advisory_lock(hashtext(current_schema()), hashtext('simulation-api')) AS active
    `);
    if (!lock.rows[0].active) return;
    await mkdir(this.root, { recursive: true, mode: 0o700 });
    const { rows } = await client.query<Job>(`
      SELECT id, plan FROM experiments
      WHERE status IN ('running', 'needs_review') AND summary IS NULL
    `);
    for (const job of rows) await importReport(client, this.root, job);
    const pending = await client.query("SELECT id, plan, plan_digest FROM comparisons WHERE status='running'");
    for (const row of pending.rows) await importComparison(client, this.root, row);
    while (!this.stopping && !disconnected) {
      const job = await claim(client);
      if (!job) {
        if (!await comparisonWork(client, this.root)) await delay(200);
        continue;
      }
      try {
        await runBatch(this.root, job);
      } catch {
        Logger.warn('Batch interrupted: ' + job.id, 'Worker');
      }
      await importReport(client, this.root, job);
    }
  }
}
