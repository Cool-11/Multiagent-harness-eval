## Why

真实评测中的重复提交、费用未知和异常重试都可能消耗额外额度。需要先在零付费环境里证明预算不会被悄悄突破，再接入真实产品。

## What Changes

- 新增本地串行调度入口、统一执行协议和可控的模拟执行器。
- 在每次调用前预留最高费用，落盘后才允许执行。超时或用量不可信时保留预留并停止。
- 串联轨迹回放和独立判分，记录计划、单场状态、用量、证据及批次报告。

## Capabilities

### New Capabilities

- `budgeted-execution`：隔离模拟执行、预算控制和异常处理。

### Modified Capabilities

无。

## Impact

只提供模拟模型入口，默认完全离线。复用 replay 和 regex_log。Docker 评分显式开启，不包含真实服务商、后台并发调度或付费 API。
