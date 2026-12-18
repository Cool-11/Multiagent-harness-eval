## Why

现有 CLI 回放只能说明发生了哪些事件。需要独立验证 regex-log 产物，并在接入真实产品前证明正确、近错和空白样本能得到预期结果。

## What Changes

- 固定上游版本、脚本哈希和任务镜像，增加 Docker 校准入口和单份 regex.txt 评分入口。
- 保留每次运行的独立证据，区分评分成功、合法零分和基础设施错误。

## Capabilities

### New Capabilities

- `regex-log-evaluation`：验证正反样本并输出可核对的评分报告。

### Modified Capabilities

无。

## Impact

增加本地命令、锁定信息、测试与复现说明。原有 CLI 解析不变。真实模型调用、其他题目和服务端调度暂不接入。
