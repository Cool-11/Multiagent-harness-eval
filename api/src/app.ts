import 'reflect-metadata';
import { Module } from '@nestjs/common';
import { NestFactory } from '@nestjs/core';
import { Pool } from 'pg';
import { Experiments } from './experiments';
import { Worker } from './worker';

@Module({ controllers: [Experiments] })
class ApiModule {}

export function createApp(pool: Pool, root?: string) {
  return NestFactory.create({
    module: ApiModule,
    providers: [
      { provide: Pool, useValue: pool },
      ...(root ? [{ provide: Worker, useValue: new Worker(pool, root) }] : []),
    ],
  }, { logger: ['error', 'warn'] });
}
