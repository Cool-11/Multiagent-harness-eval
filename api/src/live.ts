import { Controller, Get, Inject, NotFoundException } from '@nestjs/common';
import { lstat, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { z } from 'zod';
import { count } from './contract';
import { RUN_ROOT } from './timeline';

const ids = ['codex','dsh','pi','opencode','claude'] as const;
export const liveSchema = z.strictObject({
  model: z.literal('deepseek-flash'), version: z.literal('DeepSeek-V4.1-Flash'),
  product_run: z.literal(true), comparable: z.literal(false), task: z.literal('regex-log'),
  started: count,
  rows: z.array(z.strictObject({
    id: z.enum(ids), version: z.string().regex(/^[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.\d+)?$/),
    score: z.union([z.literal(0),z.literal(1)]), calls: z.literal(2), elapsed_ms: count,
    inputs: count.max(160000), cached: count.max(160000), outputs: count.max(8192),
    cost_fen_millionths: count.max(50000000), artifact_sha256: z.string().regex(/^[a-f0-9]{64}$/),
    diagnostics: z.array(z.boolean()).length(10).nullable(),
  })).length(5),
});

@Controller('api/v1/live')
export class LiveResults {
  constructor(@Inject(RUN_ROOT) private readonly root: string | null) {}

  @Get()
  async read() {
    if (!this.root) throw new NotFoundException();
    const path = join(this.root, 'live.json');
    try {
      const info = await lstat(path);
      if (!info.isFile() || info.nlink !== 1 || info.size > 16384) throw Error();
      const data = liveSchema.parse(JSON.parse(await readFile(path,'utf8')));
      data.rows.forEach((row, i) => {
        const min = 100 * (row.inputs - row.cached) + 2 * row.cached + 400 * row.outputs;
        if (row.id !== ids[i] || row.cached > row.inputs || row.cost_fen_millionths < min ||
            row.cost_fen_millionths > 2 * min) throw Error();
      });
      return data;
    } catch {
      throw new NotFoundException();
    }
  }
}
