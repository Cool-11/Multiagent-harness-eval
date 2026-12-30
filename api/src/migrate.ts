import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { Pool } from 'pg';

export function database(url: string | undefined) {
  if (!url) throw new Error('Database URL required');
  return new Pool({ connectionString: url });
}

export async function migrate(pool: Pool) {
  const sql = await readFile(join(__dirname, '../../migrations/001_experiments.sql'), 'utf8');
  await pool.query(sql);
  await pool.query(await readFile(join(__dirname, '../../migrations/002_comparisons.sql'), 'utf8'));
}

if (require.main === module) {
  const pool = database(process.env.DATABASE_URL);
  migrate(pool).finally(() => pool.end());
}
