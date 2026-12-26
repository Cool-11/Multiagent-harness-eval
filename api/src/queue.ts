import { Pool, PoolClient } from 'pg';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { Plan } from './contract';
import { readResult } from './report';

export type Job = { id: string; plan: Plan };

export async function claim(pool: Pool | PoolClient): Promise<Job | undefined> {
  const { rows } = await pool.query<Job>(`
    UPDATE experiments SET status = 'running'
    WHERE id = (
      SELECT id FROM experiments WHERE status = 'queued'
      ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    RETURNING id, plan
  `);
  return rows[0];
}

export async function importReport(pool: Pool | PoolClient, root: string, job: Job) {
  const file = join(root, job.id, 'batch', 'report.json');
  let result;
  try {
    result = readResult(job.plan, JSON.parse(await readFile(file, 'utf8')));
  } catch {
    // No trustworthy final checkpoint. Never infer a refund or retry the call.
    result = {
      status: 'needs_review', summary: null,
      slots: job.plan.cases.map(() => ({ state: 'unknown', reason: 'unverified_report' })),
    };
  }
  await pool.query(`
    WITH imported AS (
      UPDATE experiments SET status = $2, summary = $3
      WHERE id = $1 AND status IN ('running', 'needs_review') AND summary IS NULL
      RETURNING id
    )
    UPDATE experiment_slots SET state = item->>'state', score = (item->>'score')::smallint,
      reason = item->>'reason', spent_micro_cny = (item->>'spent_micro_cny')::bigint
    FROM imported, jsonb_array_elements($4::jsonb) WITH ORDINALITY AS slots(item, n)
    WHERE experiment_id = imported.id AND ordinal = n
  `, [job.id, result.status, result.summary, JSON.stringify(result.slots)]);
}
