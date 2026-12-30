import { writeFileSync } from 'node:fs';
import { z } from 'zod';
import { accepted, experiment, planSchema, requestKey } from './contract';
import { comparisonInput, comparisonSchema, comparisonTimeline, optionsSchema } from './comparisons';
import { liveSchema } from './live';
import { timelineSchema } from './timeline';

function schema(value: z.ZodType) {
  const { $schema, ...json } = z.toJSONSchema(value);
  return json;
}

function content(name: string) {
  return { 'application/json': { schema: { $ref: '#/components/schemas/' + name } } };
}

export const openapi = {
  openapi: '3.1.0',
  info: { title: 'Local simulation API', version: '1.1.0' },
  paths: {
    '/api/v1/live': { get: {
      operationId: 'getLiveResults',
      responses: {
        200: { description: 'Verified local DeepSeek results', content: content('LiveResults') },
        404: { description: 'No verified report', content: content('Error') },
      },
    } },
    '/api/v1/comparisons/options': { get: {
      operationId: 'comparisonOptions',
      responses: { 200: { description: 'Local agent registry', content: content('ComparisonOptions') } },
    } },
    '/api/v1/comparisons': { post: {
      operationId: 'submitComparison',
      parameters: [{ in: 'header', name: 'Idempotency-Key', required: true, schema: schema(requestKey) }],
      requestBody: { required: true, content: content('ComparisonInput') },
      responses: {
        202: { description: 'Accepted or replayed', content: content('Accepted') },
        400: { description: 'Invalid plan or missing image', content: content('Error') },
        409: { description: 'Key conflict', content: content('Error') },
      },
    } },
    '/api/v1/comparisons/{id}': { get: {
      operationId: 'getComparison',
      parameters: [{ in: 'path', name: 'id', required: true, schema: schema(z.uuid()) }],
      responses: {
        200: { description: 'Comparison and evidence', content: content('Comparison') },
        404: { description: 'Unknown comparison', content: content('Error') },
      },
    } },
    '/api/v1/comparisons/{id}/slots/{ordinal}/timeline': { get: {
      operationId: 'comparisonTimeline',
      parameters: [{ in: 'path', name: 'id', required: true, schema: schema(z.uuid()) },
        { in: 'path', name: 'ordinal', required: true, schema: schema(z.int().positive()) }],
      responses: {
        200: { description: 'Sanitized events', content: content('ComparisonTimeline') },
        404: { description: 'Unknown slot', content: content('Error') },
      },
    } },
    '/api/v1/experiments': {
      post: {
        operationId: 'submitExperiment',
        parameters: [{
          in: 'header', name: 'Idempotency-Key', required: true, schema: schema(requestKey),
        }],
        requestBody: { required: true, content: content('Plan') },
        responses: {
          202: { description: 'Accepted or replayed', content: content('Accepted') },
          400: { description: 'Invalid key or plan', content: content('Error') },
          409: { description: 'Key already used for another plan', content: content('Error') },
        },
      },
    },
    '/api/v1/experiments/{id}': {
      get: {
        operationId: 'getExperiment',
        parameters: [{ in: 'path', name: 'id', required: true, schema: schema(z.uuid()) }],
        responses: {
          200: { description: 'Ordered slots and batch totals in micro-CNY', content: content('Experiment') },
          404: { description: 'Unknown experiment', content: content('Error') },
        },
      },
    },
    '/api/v1/experiments/{id}/slots/{ordinal}/timeline': {
      get: {
        operationId: 'getTimeline',
        parameters: [
          { in: 'path', name: 'id', required: true, schema: schema(z.uuid()) },
          { in: 'path', name: 'ordinal', required: true, schema: schema(z.int().positive()) },
        ],
        responses: {
          200: { description: 'Projected events or availability reason', content: content('Timeline') },
          404: { description: 'Unknown slot', content: content('Error') },
        },
      },
    },
  },
  components: {
    schemas: {
      LiveResults: schema(liveSchema),
      Comparison: schema(comparisonSchema),
      ComparisonOptions: schema(optionsSchema),
      ComparisonInput: schema(comparisonInput),
      ComparisonTimeline: schema(comparisonTimeline),
      Plan: schema(planSchema),
      Accepted: schema(accepted),
      Experiment: schema(experiment),
      Timeline: schema(timelineSchema),
      Error: schema(z.object({ statusCode: z.int(), message: z.string(), error: z.string().optional() })),
    },
  },
};

if (require.main === module) {
  writeFileSync('openapi.json', JSON.stringify(openapi, null, 2) + '\n');
}
