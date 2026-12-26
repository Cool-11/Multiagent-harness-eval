## ADDED Requirements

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
