import 'reflect-metadata';
import { Module } from '@nestjs/common';
import { NestFactory } from '@nestjs/core';
import { Pool } from 'pg';
import { LiveResults } from './live';
import { Comparisons } from './comparisons';
import { Experiments } from './experiments';
import { Worker } from './worker';
import { RUN_ROOT, Timelines } from './timeline';

@Module({ controllers: [Experiments, Timelines, Comparisons, LiveResults] })
class ApiModule {}

export function createApp(pool: Pool, root?: string) {
  return NestFactory.create({
    module: ApiModule,
    providers: [
      { provide: Pool, useValue: pool },
      { provide: RUN_ROOT, useValue: root ?? null },
      ...(root ? [{ provide: Worker, useValue: new Worker(pool, root) }] : []),
    ],
  }, { logger: ['error', 'warn'] });
}
