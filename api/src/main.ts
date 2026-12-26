import { resolve } from 'node:path';
import { createApp } from './app';
import { database } from './migrate';

async function main() {
  const pool = database(process.env.DATABASE_URL);
  const app = await createApp(pool, resolve(__dirname, '../../../runs/experiments'));
  app.enableShutdownHooks();
  await app.listen(Number(process.env.PORT ?? 3000), '127.0.0.1');
}

void main();
