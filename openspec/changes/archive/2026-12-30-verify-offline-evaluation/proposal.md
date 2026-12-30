## Why

单轮交付不能证明失败后恢复、边界遵守和停止行为。需要可复核的七维证据、可重复的多轮演练，以及可验证的并发和交付流程，避免从单题分数推断产品能力。

## What Changes

- 对历史提交执行只读复核，增加本地多轮对照任务和七维报告。
- 为模拟批次增加有界并发和压力测试，为本地部署生成带校验的演示包。

## Capabilities

### New Capabilities

- `offline-evaluation` 管理证据诊断、离线多轮任务、并发模拟和复现包。

### Modified Capabilities

无外部接口变更。

## Impact

涉及 Python、Worker、PostgreSQL 测试、GitHub Actions 和运行手册。不会增加模型费用或发布私有数据。
