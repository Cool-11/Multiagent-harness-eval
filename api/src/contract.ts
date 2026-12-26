import { z } from 'zod';

export const requestKey = z.string().min(1).max(200).regex(/^[!-~]+$/);
export const count = z.int().nonnegative();
export const simulationCase = z.enum(['pass', 'wrong', 'retry', 'timeout', 'missing', 'overrun']);
export const planSchema = z.strictObject({
  budget_micro_cny: count,
  max_calls: count,
  timeout_ms: z.int().positive(),
  input_limit: z.int().positive(),
  output_limit: z.int().positive(),
  input_price: z.int().positive(),
  output_price: z.int().positive(),
  cases: z.array(simulationCase).min(1),
});
export type Plan = z.infer<typeof planSchema>;

export const accepted = z.strictObject({ id: z.uuid() });
export const terminalState = z.enum([
  'scored', 'verification_error', 'preflight_error', 'blocked', 'needs_review', 'paused',
]);
export const score = z.union([z.literal(0), z.literal(1), z.null()]);
export const experiment = accepted.extend({
  status: z.enum(['queued', 'running', 'completed', 'partial', 'needs_review']),
  product_run: z.literal(false),
  paid_micro_cny: z.literal(0),
  budget_micro_cny: count,
  calls: count.nullable(),
  spent_micro_cny: count.nullable(),
  held_micro_cny: count.nullable(),
  slots: z.array(z.strictObject({
    ordinal: z.int().positive(),
    case: simulationCase,
    state: z.enum(['queued', 'unknown', ...terminalState.options]),
    score,
    reason: z.string().nullable(),
    spent_micro_cny: count.nullable(),
  })).min(1),
});
