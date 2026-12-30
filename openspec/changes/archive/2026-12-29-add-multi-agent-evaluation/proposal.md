## Why

**6A 与 6B 已完成本机验收。** 本次单独授权仅涵盖五款 CLI 各一场真实试跑。后续付费运行须另行确认。

用户在工作台选择多个 CLI Agent，让它们在相同任务、独立环境下各自提交产物，再按场查看得分、费用、轨迹和影响比较的差异。结果页要能回答哪款 CLI 跑通了、哪份产物通过了测试，以及这些结果能否放在一起比较。

开展 6A 前，Codex、DeepSeek Harness（DSH）支持历史轨迹回放。Pi、OpenCode、Claude Code 已通过无工具的本机协议预检。当时五款均缺少本阶段统一交付和判分证据。详见[预检规约](../../../specs/cli-preflight/spec.md)与[题库准入顺序](../../../../benchmarks/README.md#准入顺序)。

## What Changes

| 里程碑 | 范围 | 交付和停止点 |
| --- | --- | --- |
| 6A1 双端打通 | Codex、DSH，各一场，固定 regex-log | 两款本机 CLI 分别通过回环服务完成工具调用、文件提交和独立判分。任一不支持则报告阻碍 |
| 6A2 扩至五款 | 依次加入 Pi、OpenCode、Claude Code | 同一套验收逐款出证据，工作台支持创建、恢复和并排复核。停在零实付 |
| 6B1 真实试跑 | 另行批准后 Codex、DSH 各一场 | 核实实际模型、原生得分、成本和可比性，先复核再扩围 |
| 6B2 逐款扩围 | 按批准名单和额度逐款加入其余三款 | 五款均留下真实运行和有效独立判分证据，分别标注比较限制。若有阻断，保留部分完成状态 |

## Non-goals

不做多 Agent 互相委派、共享工作区或并发压测。不开放公网任务提交、自定义命令、任意模型地址或网页付费开关。不自动扩展到 3 题 × 2 配置 × 3 轮，不发布排行榜。

## Capabilities

### New Capabilities

- `multi-agent-evaluation` 覆盖[行为规约](specs/multi-agent-evaluation/spec.md)、[技术设计](design.md)和[实施清单](tasks.md)。

### Modified Capabilities

无。既有模拟实验、历史回放、预检和判分接口保持原契约。

## Impact

新增 Python 多 CLI 运行与报告路径、NestJS 比较接口、PostgreSQL 比较记录和 React 横评视图。自动化仅使用离线样本，真实 CLI 的本机验收和真实模型试跑分别留证。运行文件留在本机。
