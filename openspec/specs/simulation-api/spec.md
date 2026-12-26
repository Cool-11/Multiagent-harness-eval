# simulation-api Specification

## Purpose
允许本机客户端幂等提交模拟实验，按编号查询有序场次、评分和预算。服务重启后从可信报告恢复结果，保留待核对状态并防止重复执行。

## Requirements

### Requirement: 幂等提交模拟实验
平台 SHALL 校验模拟计划，并以请求键和规范化计划识别重复提交。

#### Scenario: 并发重发
- **WHEN** 相同键和计划同时提交两次
- **THEN** 返回同一实验 ID，数据库只有一组场次，执行器最多领取一次

#### Scenario: 请求键冲突
- **WHEN** 相同键用于不同计划
- **THEN** 返回 409，原计划和场次不变

#### Scenario: 非模拟请求
- **WHEN** 提交包含真实模型、外部命令或工作目录的计划
- **THEN** 返回 400，不创建实验或调用执行器

### Requirement: 按实验编号恢复结果
平台 SHALL 持久化每场模拟结果和批次预算，保留有效零分和未评分之间的区别。

#### Scenario: 标准样例
- **WHEN** 提交 examples/mock.json 并在完成后重启服务，再按编号查询
- **THEN** 两场依次得到 1 分和 0 分，模拟结算 4000 微元，实付 0，产品实测标识为假

#### Scenario: 超时后暂停
- **WHEN** 第一场超时，第二场因待核对而暂停，执行器退出码为 2
- **THEN** 仍可查询两场状态、空分数和未释放预留，服务重启后不重复执行

### Requirement: 只读查询模拟场次轨迹
平台 SHALL 以实验 ID 和序号定位场次，只返回经过验证的结构化事件、诊断或不可用原因，不泄露原始文件、命令、宿主机路径和凭据。

#### Scenario: 读取已完成场次
- **WHEN** GET /api/v1/experiments/{id}/slots/{ordinal}/timeline 查询已有合规时间线的场次
- **THEN** 返回 200、对应实验 ID 和序号、available 标记、按序事件与诊断，不改变分数、费用或队列

#### Scenario: 没有可信轨迹
- **WHEN** 场次存在但未生成时间线、文件缺失或内容损坏
- **THEN** 返回 200 和 unavailable 标记，原因分别为 not_generated、missing 或 invalid，不读取原始日志补全，不重跑执行器

#### Scenario: 非法定位
- **WHEN** 实验或场次不存在，或路径参数不是有效的实验 UUID 和正整数序号
- **THEN** 返回 404，拒绝访问其他实验或任意宿主机文件
