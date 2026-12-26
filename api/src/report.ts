import { isDeepStrictEqual } from 'node:util';
import { z } from 'zod';
import { count, Plan, planSchema, score, simulationCase, terminalState } from './contract';

const slot = z.object({
  id: z.string(),
  case: simulationCase,
  state: terminalState,
  score,
  spent_micro_cny: count.optional(),
  ceiling_micro_cny: count.optional(),
  reason: z.string().regex(/^[A-Za-z_][A-Za-z0-9_]{0,79}$/).optional(),
});

const report = z.object({
  version: z.literal(1),
  plan: planSchema,
  agent: z.literal('mock'),
  task: z.literal('regex-log'),
  verifier: z.literal('local'),
  product_run: z.literal(false),
  paid_micro_cny: z.literal(0),
  finished_at: z.iso.datetime({ offset: true }),
  status: z.enum(['completed', 'partial', 'needs_review']),
  calls: count,
  held_micro_cny: count,
  spent_micro_cny: count,
  slots: z.array(slot),
});

export function readResult(plan: Plan, data: unknown) {
  const result = report.parse(data);
  if (!isDeepStrictEqual(result.plan, plan) || result.slots.length !== plan.cases.length) {
    throw new Error('Unexpected report plan');
  }
  let settled = 0;
  let total = 0;
  let pending = false;
  for (const [i, item] of result.slots.entries()) {
    const charged = item.state === 'scored' || item.state === 'verification_error';
    if (item.id !== String(i + 1).padStart(3, '0') || item.case !== plan.cases[i]
        || (item.state === 'scored') !== (item.score !== null)
        || charged !== (item.spent_micro_cny !== undefined)
        || pending !== (item.state === 'paused')) {
      throw new Error('Unexpected report slot');
    }
    if (charged) {
      settled++;
      total += item.spent_micro_cny!;
    }
    if (item.state === 'needs_review') {
      pending = true;
      if (!item.ceiling_micro_cny || item.ceiling_micro_cny !== result.held_micro_cny) {
        throw new Error('Missing reservation');
      }
    }
  }
  const { calls, held_micro_cny, spent_micro_cny } = result;
  const completed = result.slots.every(s => s.state === 'scored');
  if (completed !== (result.status === 'completed') || pending !== (result.status === 'needs_review')
      || (!pending && held_micro_cny !== 0) || total !== spent_micro_cny
      || spent_micro_cny + held_micro_cny > plan.budget_micro_cny
      || calls !== settled + Number(pending) || calls > plan.max_calls) {
    throw new Error('Inconsistent report summary');
  }
  return {
    status: result.status, slots: result.slots,
    summary: { calls, held_micro_cny, spent_micro_cny },
  };
}
