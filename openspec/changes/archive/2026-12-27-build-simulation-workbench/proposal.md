## Why

第四阶段已能按编号保存、执行和恢复模拟实验。现在用户仍要在终端提交 JSON，再打开本地文件查看轨迹。第五阶段要让用户在浏览器里完成一次实验，刷新后还能核对每场的工具事件、评分和费用。

## What Changes

- 增加本机 React + TypeScript 页面，支持创建模拟计划、按 ID 打开结果、复制链接和刷新恢复。
- 在结果页按场次展开时间线，分别呈现工具执行结果和独立评分。
- 增加只读场次轨迹接口。原始日志、宿主机路径和凭据不进入浏览器。

## Capabilities

### New Capabilities

- `simulation-web`：通过浏览器创建、追踪和复核本机模拟实验。

### Modified Capabilities

- `simulation-api`：按实验 ID 和场次序号读取经过校验的结构化时间线。

## Impact

新增 `web/`，扩展 `api/` 和 OpenAPI 类型。沿用现有 PostgreSQL 表和 Python 执行器。第一版不增加实验列表、账号系统、真实模型调用、跨批次计费或公网部署。
