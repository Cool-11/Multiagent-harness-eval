## Context

首个目标是让未来的 React 表单提交一份与 examples/mock.json 相同的计划，随后按编号展示两场结果。第四阶段先用 API 测试模拟浏览器操作。

## Goals / Non-Goals

完成一次创建、异步执行、刷新查询和异常恢复。首版只支持本机模拟实验，不接入真实 CLI 或付费模型，不扩展七维题库。

## Decisions

1. **TypeScript 管理平台流程。** NestJS 校验请求并在一个事务中创建实验和场次。POST /api/v1/experiments 接收 Idempotency-Key 与模拟计划，返回 202 和实验 ID。GET /api/v1/experiments/{id} 返回状态、按序排列的场次、预留和结算金额。用 OpenAPI 描述接口，供后续 React 客户端生成类型。
2. **PostgreSQL 保存可查询状态。** experiments 保存实验 ID、唯一请求键、规范化请求摘要、冻结计划、状态与报告摘要。experiment_slots 按实验 ID 和序号唯一，允许同一用例重复出现。金额使用整数微元，未评分保存 NULL。先用事务和唯一约束验证并发幂等。
3. **Python 执行一个完整批次。** 后台进程领取排队实验并释放数据库事务，使用固定入口调用 execute.py。服务端按实验 ID 生成独立目录。客户端不能指定命令、路径、凭据或 Docker 参数。Python 是这一阶段唯一的预算结算方，NestJS 只存储和展示结果。
4. **按报告恢复。** 校验报告的计划、模拟标识和场次序号后，在事务中保存结果。退出码 2 也可能有有效的部分结果。服务重启时，已完成报告可重新导入，已领取但缺少可信完成证据的实验进入待核对状态，不自动重发。

## Risks / Trade-offs

TypeScript 类型不覆盖 Python 运行时。以合成报告做跨语言契约测试，包含有效零分、缺失分数和超时预留。原始文件留在私有目录，API 不返回宿主机路径。

## Migration Plan

先验证空库迁移和创建查询流程，再接现有模拟执行器，最后用真实 PostgreSQL 做端到端测试。停用平台服务后仍能使用原来的 Python CLI。
