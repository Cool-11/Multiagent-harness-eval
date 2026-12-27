## Why

进入第六阶段前需要验证 Pi、OpenCode、Claude Code 的启动、模型路由和返回格式。未批准真实模型预算，先用固定的本机响应核对接入条件。

## What Changes

增加三个本地 CLI 适配器、回环模拟服务、结构化结果和同模型比较检查。仅操作临时工作区，维持现有 Web 模拟接口和预算行为。

## Capabilities

### New Capabilities

- `cli-preflight`：用固定的合成消息验证三款 CLI 的协议和可比性。

### Modified Capabilities

无。

## Impact

Python 标准库入口。CI 使用合成事件，本机预检额外依赖已安装的 CLI。
