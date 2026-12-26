import { Controller, Get, Inject, NotFoundException, Param, ParseUUIDPipe } from '@nestjs/common';
import { lstat, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { Pool } from 'pg';
import { z } from 'zod';
import { count } from './contract';

export const RUN_ROOT = Symbol('run root');
const line = z.int().positive();
const evidence = z.object({
  events: z.array(z.object({
    seq: line, source_line: line, start_line: line.nullable(),
    kind: z.enum(['thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'error',
      'tool.start', 'tool.update', 'tool.end', 'agent_message', 'reasoning', 'todo_list']),
    call_id: z.string().regex(/^call-[1-9][0-9]{0,8}$/).nullable(),
    tool: z.enum(['command_execution', 'file_change', 'mcp_tool_call', 'web_search', 'collab_tool_call']).nullable(),
    status: z.enum(['success', 'failed', 'unknown']).nullable(),
    duration_ms: count.nullable(),
  })).min(1),
  diagnostics: z.array(z.object({
    source_line: line,
    code: z.enum(['invalid_json', 'invalid_record', 'unknown_event', 'missing_call_id',
      'ambiguous_start', 'unmatched_update', 'unmatched_result', 'missing_outcome',
      'reversed_time', 'missing_result']),
  })),
});
const identity = z.object({ id: z.uuid(), ordinal: line });
export const timelineSchema = z.discriminatedUnion('availability', [
  identity.extend({ availability: z.literal('available'), ...evidence.shape }),
  identity.extend({
    availability: z.literal('unavailable'),
    reason: z.enum(['not_generated', 'missing', 'invalid']),
  }),
]);

async function readTimeline(root: string, id: string, ordinal: number) {
  // Check every component below the trusted root, including directory junctions.
  let path = root;
  for (const part of [id, 'batch', String(ordinal).padStart(3, '0'), 'timeline.json']) {
    path = join(path, part);
    const entry = await lstat(path);
    if (entry.isSymbolicLink() || (part === 'timeline.json'
      ? !entry.isFile() || entry.nlink !== 1 || entry.size > 1024 * 1024
      : !entry.isDirectory())) throw new Error('Invalid trace location');
  }
  const data = evidence.parse(JSON.parse(await readFile(path, 'utf8')));
  const starts = new Map<number, typeof data.events[number]>();
  for (const [i, event] of data.events.entries()) {
    if (event.seq !== i + 1 || (i && event.source_line <= data.events[i - 1].source_line)) {
      throw new Error('Invalid event order');
    }
    if (event.start_line !== null) {
      const start = starts.get(event.start_line);
      if (event.kind !== 'tool.end' || !start || !start.call_id || start.call_id !== event.call_id
          || start.tool !== event.tool) throw new Error('Inconsistent tool pair');
      starts.delete(event.start_line);
    }
    if (event.kind === 'tool.start') starts.set(event.source_line, event);
  }
  return data;
}

@Controller('api/v1/experiments')
export class Timelines {
  constructor(private readonly pool: Pool, @Inject(RUN_ROOT) private readonly root: string | null) {}

  @Get(':id/slots/:ordinal/timeline')
  async find(
    @Param('id', new ParseUUIDPipe({ errorHttpStatusCode: 404 })) uuid: string,
    @Param('ordinal') raw: string,
  ): Promise<z.infer<typeof timelineSchema>> {
    if (!/^[1-9][0-9]{0,9}$/.test(raw) || Number(raw) > 2147483647) throw new NotFoundException();
    const ordinal = Number(raw);
    const { rows } = await this.pool.query(`
      SELECT id, state, summary IS NOT NULL AS imported
      FROM experiment_slots JOIN experiments ON experiment_id = id
      WHERE id = $1 AND ordinal = $2
    `, [uuid, ordinal]);
    if (!rows.length) throw new NotFoundException();
    const { id, state, imported } = rows[0];
    const unavailable = { id, ordinal, availability: 'unavailable' } as const;
    if (!imported || !['scored', 'verification_error'].includes(state)) {
      return { ...unavailable, reason: 'not_generated' };
    }
    if (!this.root) return { ...unavailable, reason: 'missing' };
    try {
      const data = await readTimeline(this.root, id, ordinal);
      return { id, ordinal, availability: 'available', ...data };
    } catch (error) {
      const missing = (error as NodeJS.ErrnoException).code === 'ENOENT';
      return { ...unavailable, reason: missing ? 'missing' : 'invalid' };
    }
  }
}
