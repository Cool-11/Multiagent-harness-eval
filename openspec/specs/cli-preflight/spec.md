# cli-preflight Specification

## Purpose
在本机验证三个 CLI 的启动、模型路由、消息协议和终止事件，记录可能影响横评的配置差异，避免将合成回答计入产品得分。

## Requirements

### Requirement: CLI 接入预检
系统 SHALL 在独立工作区验证 Pi、OpenCode 和 Claude Code 的版本、固定模型请求和合成回答，不接受任意外部端点和命令。

#### Scenario: 本机协议验证
- **WHEN** 三款 CLI 分别向回环服务发送指定请求并收到合成应答
- **THEN** 报告分别给出版本、请求模型匹配情况、调用次数和终止证据，不泄漏命令输出或凭据

#### Scenario: 预检失败
- **WHEN** 命令缺失、超时、返回失败、模型不一致或响应证据缺失
- **THEN** 标记相应 CLI 未通过并返回非零退出码，保留其他 CLI 的检查结果

### Requirement: 同模型比较条件
系统 SHALL 区分模型标识、请求配置和真实产品能力。

#### Scenario: 使用本地模拟响应
- **WHEN** 三款 CLI 使用同一个合成模型名
- **THEN** 报告展示请求配置差异，禁止把模拟结果计入真实横评，分数为空
