# Multiagent Harness Eval

用公开 Benchmark 观察 CLI Agent 如何完成任务、处理失败并交付结果。第一阶段提供离线回放，支持 **Codex exec JSONL** 和 **DeepSeek Harness Session v4 JSONL**。在本地用同一种格式复核工具调用，不需要 API Key、联网或安装 Agent。

## 两分钟看一次回放

在仓库根目录使用 Python 3.10 或更高版本。仅依赖标准库，在 Windows 与 Python 3.13.5 下验证。

```powershell
python -m unittest discover -s tests -v
python -m replay codex-exec tests/fixtures/codex.jsonl runs/codex-demo
python -m replay dsh-session tests/fixtures/dsh.jsonl runs/dsh-demo
```

打开 `runs/dsh-demo/timeline.md` 或 `timeline.json`。每次指定一个新目录，避免覆盖已有报告。两份示例均为手写合成样本。

| DSH 示例源行 | 行为 | 证据 |
| --- | --- | --- |
| 3、4 | read、pwsh 依次启动 | 记录两个独立调用 |
| 5 | pwsh 先结束，失败 | 通过调用身份对应第 4 行，耗时 10 ms |
| 6 | read 随后成功 | 对应第 3 行，耗时 22 ms |

Codex 示例中，首个命令进程已结束但退出码为 1，第二个退出码为 0。工具结果和任务最终评分分开。要看中断如何显示，可把一份合成样本复制到 runs 目录，截去后半部分，再对副本回放。

## 输入与限制

- 每次显式选择一个 UTF-8 JSONL 文件。DSH 输入需先解压并保留 v4 Session 头。即时 stdout 事件流尚未支持。原始内容只在本机读取，报告只展示允许字段、顺序编号、源行号和文件摘要。
- 工具按会话和调用 ID 关联。仅使用可核实的毫秒时间差，缺失时留空。无结果、未知事件、坏行或关联歧义会产生诊断。无可用记录或不支持的格式时命令失败。未发现诊断不代表底层日志完整。
- 实际日志请放在仓库之外。只将人工审查过的合成样本放入 tests/fixtures。不要提交模型凭据、原始会话、参考答案或私有产物。
- 历史样本交叉核对覆盖一份 Codex 记录的 14 个事件、2 条命令，以及一份 DSH 记录的 83 个事件、10 次工具调用。后者的工具名、成败和耗时与既有导出器一致。该检查验证旧格式，五款新版实测仍需分别预检。

## CLI 与环境

2026-12-16 开发机版本快照。版本升级后重新核验事件格式和模型身份，记录实验实际版本。

| CLI | 版本 | 阶段 |
| --- | --- | --- |
| Codex | 0.177.4 | 支持历史 exec 记录 |
| DSH | 0.3.0-rc.2 | 支持历史 Session v4 |
| Pi | 1.10.0 | 待接入 |
| OpenCode | 2.5.1 | 待接入 |
| Claude Code | 2.1.347 | 待接入 |

Windows 上 npm 版 DSH 0.3.0-rc.2 声明 Node 版本为 `^24.22.3 || >=26.13.1`。在存在多套 Node 的终端里，可用 `.\tools\dsh.ps1 --version` 和 `.\tools\dsh.ps1 --profile headless --help`。脚本从当前 PATH 选择满足范围的 Node，只在子进程启动期间调整查找顺序。普通终端若找不到兼容版本会明确报错。

## 按阶段交付

1. [x] Codex 与 DSH 轨迹解析、工具关联、异常诊断及离线报告。
2. [ ] [公开题库和七维度取证](benchmarks/README.md)。regex-log 已完成原生评分器校准，可用 `python -m regex_log` 复现。其他题与产品实测待开展。
3. [ ] 接入独立工作区和执行器，限定调用预算，保存每场证据。
4. [ ] 增加后端与数据库，处理幂等、版本和复核。
5. [ ] 用 Web 界面联动展示轨迹与评分。
6. [ ] 接入 Pi、OpenCode、Claude Code，核对同模型比较条件。
7. [ ] 验证并发、成本、异常恢复，独立压测平台。
8. [ ] 打包离线复现环境，生成经过检查的公开演示。

## 开发流程

使用 OpenSpec 管理行为变更。先写验收场景与失败测试，完成实现后运行单元测试、示例和 `openspec validate --all --strict --no-interactive`，检查无敏感材料后归档。运行离线回放无需安装 OpenSpec。
