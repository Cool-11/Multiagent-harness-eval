import {
  BadRequestException, Body, ConflictException, Controller, Get, Headers, HttpCode,
  NotFoundException, Param, ParseUUIDPipe, Post,
} from '@nestjs/common';
import { execFile } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { promisify } from 'node:util';
import { Pool } from 'pg';
import { z } from 'zod';
import { count, requestKey, score } from './contract';

const agentId = z.enum(['codex', 'dsh', 'pi', 'opencode', 'claude']);
const agent = z.strictObject({
  id: agentId, version: z.string(), protocol: z.enum(['messages', 'responses']),
});
const registry = z.strictObject({
  agents: z.array(agent), task: z.literal('regex-log'), prompt: z.string(),
  verifier: z.literal('local-two-lines-v1'), model: z.literal('eval-fixture-v1'),
  mode: z.literal('loopback'), rounds: z.literal(1), timeout_ms: z.literal(60000),
  max_calls_per_slot: z.literal(2), reserve_micro_cny: z.literal(4000),
});
const catalog = registry.parse(JSON.parse(readFileSync(join(__dirname, '../../../benchmarks/agents.json'), 'utf8')));
const hash = z.string().regex(/^[0-9a-f]{64}$/);
const imageId = z.string().regex(/^sha256:[0-9a-f]{64}$/);
export const optionsSchema = registry.extend({ available: z.boolean() });
export const comparisonInput = z.strictObject({
  agents: z.array(agentId).min(2).max(5), budget_micro_cny: count.max(1000000),
});
const frozen = registry.extend({ budget_micro_cny: count, image: imageId.nullable() });
export type Frozen = z.infer<typeof frozen>;
export const keys = ['system', 'tools', 'thinking', 'max_tokens', 'temperature', 'top_p', 'tool_choice'] as const;
const settings = z.strictObject({ system: hash, tools: hash, thinking: hash, max_tokens: hash,
  temperature: hash, top_p: hash, tool_choice: hash });
const events = z.array(z.enum(['request', 'response', 'tool_result', 'terminal', 'artifact',
  'scored', 'verification_error'])).max(8);
const slot = agent.extend({
  ordinal: z.int().positive(), events, score, settings: z.array(settings).max(2),
  state: z.enum(['scored','blocked','timeout','paused','needs_review','incomplete','unavailable','verification_error']),
  artifact_sha256: hash.nullable(), calls: count.max(2), elapsed_ms: count,
  spent_micro_cny: count, held_micro_cny: count,
});
export const reportSchema = z.strictObject({
  version: z.literal(1), plan_digest: hash, product_run: z.literal(false),
  comparable: z.literal(false), paid_micro_cny: z.literal(0),
  differences: z.array(z.enum(['synthetic','unknown','protocol', ...keys])),
  slots: z.array(slot).min(2).max(5), pass_rate: z.number().min(0).max(1).nullable(),
});
export const comparisonSchema = z.strictObject({
  id: z.uuid(), status: z.enum(['queued','running','completed','partial','needs_review']),
  plan: frozen, report: reportSchema.nullable(),
});
export const comparisonTimeline = z.strictObject({
  id: z.uuid(), ordinal: z.int().positive(), available: z.boolean(), events,
});

export function planDigest(plan: Frozen) {
  const fields = [...Object.keys(plan), ...Object.keys(plan.agents[0])].sort();
  return createHash('sha256').update(JSON.stringify(plan, fields)).digest('hex');
}

async function image() {
  try {
    const { stdout } = await promisify(execFile)('docker',
      ['image', 'inspect', 'harness-eval:6a', '--format', '{{.Id}}'],
      { timeout: 5000, windowsHide: true });
    return imageId.parse(stdout.trim());
  } catch { return null; }
}

@Controller('api/v1/comparisons')
export class Comparisons {
  constructor(private readonly pool: Pool) {}

  @Get('options')
  async options() {
    return { ...catalog, available: !!(await image()) };
  }

  @Post()
  @HttpCode(202)
  async submit(@Headers('idempotency-key') key: string, @Body() body: unknown) {
    const parsed = comparisonInput.safeParse(body);
    if (!requestKey.safeParse(key).success || !parsed.success ||
        new Set(parsed.data.agents).size !== parsed.data.agents.length) {
      throw new BadRequestException('Invalid comparison');
    }
    const { agents, budget_micro_cny } = parsed.data;
    const existing = async () => {
      const { rows } = await this.pool.query('SELECT id, plan FROM comparisons WHERE request_key=$1', [key]);
      if (!rows.length) return;
      const plan: Frozen = rows[0].plan;
      if (plan.budget_micro_cny !== budget_micro_cny ||
          plan.agents.map(a => a.id).join() !== agents.join()) throw new ConflictException();
      return { id: rows[0].id };
    };
    const prior = await existing();
    if (prior) return prior;
    // Below the first reservation no CLI is launched, including in offline CI.
    const runtime = budget_micro_cny < catalog.reserve_micro_cny ? null : await image();
    if (!runtime && budget_micro_cny >= catalog.reserve_micro_cny) {
      throw new BadRequestException('Local CLI image unavailable');
    }
    const plan = frozen.parse({ ...catalog, budget_micro_cny, image: runtime,
      agents: agents.map(id => catalog.agents.find(a => a.id === id)) });
    const id = randomUUID();
    const inserted = await this.pool.query(
      'INSERT INTO comparisons(id,request_key,plan,plan_digest) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING',
      [id, key, plan, planDigest(plan)]);
    return inserted.rowCount ? { id } : existing();
  }

  @Get(':id')
  async find(@Param('id', new ParseUUIDPipe({ errorHttpStatusCode: 404 })) id: string) {
    const { rows } = await this.pool.query('SELECT id,status,plan,report FROM comparisons WHERE id=$1', [id]);
    if (!rows.length) throw new NotFoundException();
    return comparisonSchema.parse(rows[0]);
  }

  @Get(':id/slots/:ordinal/timeline')
  async timeline(@Param('id', new ParseUUIDPipe({ errorHttpStatusCode: 404 })) id: string,
                 @Param('ordinal') number: string) {
    const row = await this.find(id);
    const ordinal = Number(number);
    if (!/^[1-5]$/.test(number) || ordinal > row.plan.agents.length) throw new NotFoundException();
    const events = row.report?.slots[ordinal - 1].events ?? [];
    return { id, ordinal, available: events.length > 0, events };
  }
}
