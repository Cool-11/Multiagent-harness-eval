## Why

当前需要从终端启动模拟实验并查找本地报告。平台用户需要通过统一接口提交实验，在页面关闭、请求重发或服务重启后仍能查到原来的记录。

## What Changes

- 规划 NestJS + TypeScript 接口，PostgreSQL 保存冻结计划与运行结果。
- 先用既有 Python 模拟执行器打通一次实验，再由 React 复用接口。
- 将真实模型、额外 Benchmark 和跨批次计费留给后续变更。

## Capabilities

### New Capabilities

- `simulation-api`：创建、执行和查询可追溯的模拟实验。

### Modified Capabilities

无。沿用现有预算规则。

## Impact

新增平台服务与数据库迁移。保留 Python 命令行入口，原有运行目录不迁移。
