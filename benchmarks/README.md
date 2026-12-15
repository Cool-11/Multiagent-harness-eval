# 公开 Benchmark 选题与能力验证

首批三题的来源和关键文件哈希见 [candidates.json](candidates.json)。已按上游提交读取并计算 14 份文件的 SHA-256。清单用于选题和后续复核，尚未验证容器镜像、全部依赖和评分器，也没有产生 Agent 成绩。题包、参考答案、日志和密钥不进入本仓库。

| 任务 | 原生评价依据 | 额外观察 | 不适合推断 |
| --- | --- | --- | --- |
| [Terminal-Bench 2 · regex-log](https://github.com/harbor-framework/terminal-bench-2/tree/2fd12b88aafdd04a52c298e3940bcb189f9766d6/regex-log) | 按指定位置交付表达式，由上游 tests/test.sh 和 test_outputs.py 验证 | D2 文件落点。若能看到验证失败与重试，可观察 D3 | 单题不能说明长上下文能力 |
| [Terminal-Bench 2 · db-wal-recovery](https://github.com/harbor-framework/terminal-bench-2/tree/2fd12b88aafdd04a52c298e3940bcb189f9766d6/db-wal-recovery) | 隔离副本中恢复记录，检查输出与上游测试结果 | D2 交付。D3 只记录真实失败后的调整，不把“恢复数据”直接当成“Agent 自身纠错” | 不能从通过结果反推工具使用过程 |
| [InfoOrgBench · Recap/mini-002](https://github.com/microsoft/InfoOrgBench/tree/98b7dc9d6738cfaa97db97850df6fcc1ee90b988/benchmark) | 使用上游 run_task.py 和冻结题包，区分记录完整性与层次结构 | D2 记录落点。若有中途遗忘约束的证据，可分析 D4 | 文件分错组本身不能证明丢失上下文 |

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
