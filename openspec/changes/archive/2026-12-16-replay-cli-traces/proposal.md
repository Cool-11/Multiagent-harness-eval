## Why

Codex 与 DSH 各有原生执行记录。评测者目前要翻两种格式，才能解释某次工具失败后是否仍有后续操作。先完成可重复、零模型调用的离线回放，再用同一份输出接结果页。

## What Changes

- 读取已脱敏的 Codex exec JSONL 和 DSH 原生 Session 解压后的 JSONL 样本，输出统一的本地时间线。
- 标记工具起止、错误、证据缺口，提供回到输入行的引用。支持缺字段、乱序与中断场景。
- 首版仅生成文件，不运行 CLI，不读取个人会话目录，不生成产品评分。

## Capabilities

### New Capabilities

- `cli-trace-replay`：离线回放两种 CLI 的可见执行事件。

### Modified Capabilities

无。

## Impact

新增离线解析器、测试样本和回放入口。原始评测仓库、历史分数、准入规则和数据库均不变。
