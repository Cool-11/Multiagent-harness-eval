## Why

第二阶段需要在复核历史记录之外，独立验证一份新提交的记录树。文件完整性和分组质量应分别可查。

## What Changes

补齐 InfoOrgBench 引擎与许可文件摘要。校验三题登记清单，新增 Recap/mini-002 断网校准与本地目录评分。regex-log 原生依赖下载可重试。

## Capabilities

### New Capabilities

- `infoorg-recap-evaluation` 验证题包、对照样本与用户提交。

### Modified Capabilities

无。

## Impact

Python 标准库、Docker 与本机缓存。无模型调用，保持现有历史横评及模拟入口。
