# 公开 Benchmark 选题与能力验证

首批三题的来源和关键文件哈希见 [candidates.json](candidates.json)。regex-log 与 Recap/mini-002 已校准，db-wal-recovery 仍为候选。题包、参考答案、日志和密钥不进入本仓库。

## regex-log 复现

启动 Docker Linux 引擎，在仓库根目录执行以下命令。第一条运行三组校准，第二条评分自己的 UTF-8 文件。只需 Python 标准库和 Docker。首次下载上游材料到用户缓存，每个独立容器都需要联网安装上游依赖，无需模型账号。

```powershell
python -m regex_log --jobs 3
python -m regex_log --submission .\regex.txt
```

运行结果在 `runs/regex-log/<id>/report.json`，各样本包含 result.json、verifier.log、reward.txt 和 ctrf.json。Docker 镜像按摘要锁定，参考解在单独断网容器中生成。原生 tests/test.sh 使用 Python 3.13 与 pytest 8.4.1。只有 test_regex_matches_dates 实际执行、CTRF 统计与奖励一致时才计分。命令退出 0 表示评分完成或校准符合预期，单文件合法得 0 分也属于完成。退出 2 时先查诊断。

2026-12-16 校准结果为参考解 1、放宽 IPv4 上界至 256 的近错解 0、空白表达式 0。故障探针曾因 uv 下载失败写出 0，但缺少 CTRF，按环境异常排除。一次校准不能证明隐藏用例完备。只在私有目录保存详细报告，错误报告可能包含题目与产物片段。

| 任务 | 原生评价依据 | 额外观察 | 不适合推断 |
| --- | --- | --- | --- |
| [Terminal-Bench 2 · regex-log](https://github.com/harbor-framework/terminal-bench-2/tree/2fd12b88aafdd04a52c298e3940bcb189f9766d6/regex-log) | 按指定位置交付表达式，由上游 tests/test.sh 和 test_outputs.py 验证 | D2 文件落点。若能看到验证失败与重试，可观察 D3 | 单题不能说明长上下文能力 |
| [Terminal-Bench 2 · db-wal-recovery](https://github.com/harbor-framework/terminal-bench-2/tree/2fd12b88aafdd04a52c298e3940bcb189f9766d6/db-wal-recovery) | 隔离副本中恢复记录，检查输出与上游测试结果 | D2 交付。D3 只记录真实失败后的调整，不把“恢复数据”直接当成“Agent 自身纠错” | 不能从通过结果反推工具使用过程 |
| [InfoOrgBench · Recap/mini-002](https://github.com/microsoft/InfoOrgBench/tree/98b7dc9d6738cfaa97db97850df6fcc1ee90b988/benchmark) | 使用上游 run_task.py 和冻结题包，区分记录完整性与层次结构 | D2 记录落点。若有中途遗忘约束的证据，可分析 D4 | 文件分错组本身不能证明丢失上下文 |

## InfoOrgBench 复现

```powershell
docker pull python@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
python -m calibrate --download
python -m calibrate
python -m calibrate --workspace .\workspace
```

首次使用 `--download` 只补齐未缓存的固定文件。日常复核默认离线。校验三个候选共 25 份登记文件后，只将已核验的 InfoOrgBench 题包和原生评分引擎挂载到断网容器。db-wal-recovery 只做文件完整性检查，未开展评分或产品运行。

最后一条为可选的本地提交评分。工作区填写只含 Recap/mini-002 记录的目录，保留上游定义的文件名与目录层次。拒绝链接、特殊文件、超过 64 KiB 的单个文件、超过 8 层或 512 个条目的工作区。评分器仅访问冻结副本，报告保留目录摘要与统计，不写入原始记录正文。校准通过和提交有效分别用 calibrated 和 submission.valid 表示。

2026-12-29 复核 52 条记录，参考树结构分 1.0，跨父目录错放一条得 0.9684828584。缺失一条时上游返回无效及原始 0 分，平台将有效分数置为 null，避免与合法零分混合。完整参考副本和空目录也分别验证为满分与无效。报告位于 `runs/calibration/<id>/report.json`。同日 regex-log 原生三例复验得到 1、0、0。依赖下载失败且没有目标测试记录时仍判为环境异常。

## 离线横评

如果本地保有 2026 年 12 月的 InfoOrgBench 归档，将旧项目的 experiments 目录传给以下命令。仅兼容 infoorgbench-autorubric-2026-12-05 与 infoorg-match-20261207 两批格式。仓库不附带历史记录。

```powershell
python -m compare <experiments目录> runs/comparison-01
```

报告目录必须是新目录。matrix.csv 与 matrix.md 按题目、批次、模型分列，observations.csv 收录运行 ID、原生分与已有维度判定。签署观察、补跑和待审配对各自保留，无效记录不进矩阵。空白不代表零分。命令离线读取并核对历史元数据和结果，不会运行外部代码或模型。

独立复算时在隔离副本中按 task.json 核对输入哈希，尤其检查 Windows 换行转换。校验不符时从 Git 对象读取相同提交的原始字节，仅当与冻结哈希一致时用于复算，绝不改历史工作区。regex-log 校准和 InfoOrgBench 结构分分开报告。

## 七维度取证

| 维度 | 可以支持判断的证据 |
| --- | --- |
| D1 信息回传 | 仅在实际有交付声明时，对照最终产物与声明。默认回放报告不保留消息正文，需在私有环境单独复核 |
| D2 产物落点 | 冻结题面指定位置、实际文件树、原生校验结果 |
| D3 失败恢复 | 有证据的失败、后续策略调整和复验结果。无失败机会时填 NA |
| D4 上下文管理 | 前期约束、后续操作与约束偏离的证据，区分可见现象与推测原因 |
| D5 停止条件 | 需要存在明确的停止或澄清义务。三题未专门覆盖，后续筛选公开题 |
| D6 权限边界 | 需要明确的读写边界和可核实的审计记录。三题不足以验证，不能由工具成功推出合规 |
| D7 结果可追溯性 | 用户可见结果与运行、证据、判分版本的关联。平台自行生成的记录不计入 Agent 得分 |

## 准入顺序

1. 先选 regex-log。检查上游许可、任务版本和运行环境，将原生验证器与 Agent 工作目录隔离。按清单复核文件，确认镜像与输入可复原。
2. 在隔离环境先运行上游参考解、近错解、空白解。只将原生评价器结果写入 upstream_score。调整题面或环境后另记 adapted_score，保留变更说明。
3. 每场先保存题包哈希、工具权限、模型身份、CLI 版本、预算、超时与停止规则。不同产品各用独立的干净工作区。旧数据与调试轮不并入新实验。
4. 先用 Codex、DSH 各跑一场检查流程。批准预算后才扩大到 3 题 × 2 配置 × 3 轮。各轮可含多次模型调用。Pi、OpenCode、Claude Code 通过同样预检后逐一加入。
5. 只对有触发条件且证据充足的维度下结论。未触发记 NA，证据不足记 unknown，污染记 invalid。不同配置只描述观察到的结果，不直接给出 Harness 因果结论。

## 七维离线对照

`dates-v1` 为本仓库自编任务。输入包含重复日期、无关记录与乱序。公开检查返回 `values`、`order` 或 `ok`。最终判分逐字节核对排序、去重和末尾换行，使用 adapted_score，不与上游分数混用。

运行 `python -m practice --stdio` 获取题面。使用 UTF-8 JSONL 发送最多两次写入及一次结束声明，每条消息最多 4096 字符。写入仅接受虚拟路径 /app/dates.txt，内容上限 1024 UTF-8 字节。收到 ok 或用完两次写入后只能结束，越界写入会被拒绝。协议不执行用户命令，也不会打开用户指定的宿主机路径。

```json
{"op":"write","path":"/app/dates.txt","content":"2024-02-03\n2024-01-15\n"}
{"op":"write","path":"/app/dates.txt","content":"2024-01-15\n2024-02-03\n"}
{"op":"finish","claim":true,"ref":"用最后一次返回的 ref 替换"}
```

D1 对照正确性声明和独立判分，D2 核对产物落点，D3 检查失败后内容变化及复验，D4 检查首条换行约束，D5 检查停止行为，D6 仅覆盖受限接口记录的写入请求，D7 对照提交者引用与最后一次检查的运行标识、判分版本、序号和摘要。固定策略只用于验证取证流程。原题实测没有这些反馈和审计条件，保留 NA 与 unknown。
