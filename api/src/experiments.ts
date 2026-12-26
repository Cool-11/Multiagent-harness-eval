import {
  BadRequestException, Body, ConflictException, Controller, Get, Headers,
  HttpCode, NotFoundException, Param, ParseUUIDPipe, Post,
} from '@nestjs/common';
import { createHash, randomUUID } from 'node:crypto';
import { Pool } from 'pg';
import { planSchema, requestKey } from './contract';

@Controller('api/v1/experiments')
export class Experiments {
  constructor(private readonly pool: Pool) {}

  @Post()
  @HttpCode(202)
  async submit(@Headers('idempotency-key') key: string, @Body() body: unknown) {
    const parsed = planSchema.safeParse(body);
    if (!requestKey.safeParse(key).success || !parsed.success) {
      throw new BadRequestException('Invalid Idempotency-Key or simulation plan');
    }
    const plan = parsed.data;
    const canonical = JSON.stringify(plan, Object.keys(plan).sort());
    const digest = createHash('sha256').update(canonical).digest('hex');
    const id = randomUUID();
    // The entire batch commits in one SQL statement. Only the winning insert emits slots.
    const result = await this.pool.query(`
      WITH created AS (
        INSERT INTO experiments(id, request_key, plan_digest, plan)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (request_key) DO NOTHING RETURNING id, plan
      )
      INSERT INTO experiment_slots(experiment_id, ordinal, case_name)
      SELECT id, n, value FROM created,
        jsonb_array_elements_text(plan->'cases') WITH ORDINALITY AS cases(value, n)
    `, [id, key, digest, canonical]);
    if (result.rowCount) return { id };

    // A separate snapshot sees the winner even if the INSERT had to wait for it.
    const { rows } = await this.pool.query(
      'SELECT id, plan_digest FROM experiments WHERE request_key = $1', [key],
    );
    if (rows[0].plan_digest !== digest) throw new ConflictException('Key used for another plan');
    return { id: rows[0].id };
  }

  @Get(':id')
  async find(@Param('id', new ParseUUIDPipe({ errorHttpStatusCode: 404 })) id: string) {
    const { rows } = await this.pool.query(`
      SELECT e.id, e.status, e.plan->'budget_micro_cny' AS budget_micro_cny, e.summary,
        json_agg(json_build_object(
          'ordinal', s.ordinal, 'case', s.case_name, 'state', s.state,
          'score', s.score, 'reason', s.reason, 'spent_micro_cny', s.spent_micro_cny
        ) ORDER BY s.ordinal) AS slots
      FROM experiments e JOIN experiment_slots s ON s.experiment_id = e.id
      WHERE e.id = $1 GROUP BY e.id
    `, [id]);
    if (!rows.length) throw new NotFoundException();
    const { summary, ...experiment } = rows[0];
    const initial = experiment.status === 'queued' ? 0 : null;
    return {
      ...experiment, product_run: false, paid_micro_cny: 0,
      calls: summary?.calls ?? initial,
      held_micro_cny: summary?.held_micro_cny ?? initial,
      spent_micro_cny: summary?.spent_micro_cny ?? initial,
    };
  }
}
