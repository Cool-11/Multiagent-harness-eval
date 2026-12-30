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
- 历史样本交叉核对覆盖一份 Codex 记录的 14 个事件、2 条命令，以及一份 DSH 记录的 83 个事件、10 次工具调用。后者的工具名、成败和耗时与既有导出器一致。该检查验证旧格式。五款 CLI 的当前离线交付验收见[第六阶段](#6a-多-agent-横评)。

## CLI 与环境

下表记录 6A 之前的开发机版本与接入基础。版本升级后重新核验事件格式和模型身份，记录实验实际版本。

| CLI | 版本 | 阶段 |
| --- | --- | --- |
| Codex | 0.177.4 | 支持历史 exec 记录 |
| DSH | 0.3.0-rc.2 | 支持历史 Session v4 |
| Pi | 1.10.0 | 已通过本机模拟端点预检 |
| OpenCode | 2.5.1 | 已通过本机模拟端点预检 |
| Claude Code | 2.1.347 | 已通过本机模拟端点预检 |

Windows 上 npm 版 DSH 0.3.0-rc.2 声明 Node 版本为 `^24.22.3 || >=26.13.1`。在存在多套 Node 的终端里，可用 `.\tools\dsh.ps1 --version` 和 `.\tools\dsh.ps1 --profile headless --help`。脚本从当前 PATH 选择满足范围的 Node，只在子进程启动期间调整查找顺序。普通终端若找不到兼容版本会明确报错。

## TypeScript 全栈路线

平台 API 使用 Node.js + NestJS + TypeScript，实验与运行记录存入 PostgreSQL。现有 Python 执行器继续负责模拟调用、批次预算、轨迹解析和判分。

可以在 [React 工作台](#第五阶段--react-模拟实验工作台)创建实验，关闭页面后按编号恢复每场的状态、费用、评分和轨迹。见[模拟实验 API 规约](openspec/specs/simulation-api/spec.md)、[前端规约](openspec/specs/simulation-web/spec.md)和[第五阶段设计归档](openspec/changes/archive/2026-12-27-build-simulation-workbench/design.md)。

## 按阶段交付

1. [x] Codex 与 DSH 轨迹解析、工具关联、异常诊断及离线报告。
2. [ ] [公开题库和七维度取证](benchmarks/README.md)。regex-log 和 InfoOrgBench Recap/mini-002 已完成原生评分器校准。已复核五份 regex-log 实测，七维对照样例可重放。跨题产品实测仍待开展。
3. [x] 统一执行协议和模拟执行器，限定批次预算、保留每场证据。暂不接入真实模型。
4. [x] 用 NestJS 与 PostgreSQL 实现模拟实验创建、幂等提交、执行与查询。
5. [x] 用 React + TypeScript 实现创建表单和结果页，联动展示轨迹与评分。
6. [x] [五款 CLI 离线接入](#6a-多-agent-横评)与[DeepSeek 单题真实试跑](#6b-真实模型评测)已完成。后续真实调用需单独授权。
7. [x] [模拟批次压测](#第七阶段--模拟队列压测)。双 Worker、幂等、成本与中断恢复已验证。
8. [x] [离线复现包](#第八阶段--离线交付)。发布合成对照与可交互报告，保留本地私有证据。

## 第三阶段 · 模拟队列与成本控制

在仓库根目录运行。仅提供本地模拟执行器，默认使用两个合成日志样本做独立检查。输入计划不接受 API、凭据、命令或真实模型字段。

```powershell
python -m execute --plan examples/mock.json --output runs/demo
python -m execute --output runs/budget-demo
```

第一条演示预检重试、提交、轨迹回放、独立判分，预期两场得 1 和 0。第二条故意触发预算不足，第三场被拦截，退出码 2。省略 --output 会新建批次。相同目录与相同计划再次执行只读返回完成报告。计划不同会拒绝；异常中断时先核查 report.json，禁止自动重派。

[计划样例](examples/mock.json) 使用假设计价。金额为微元，1 元等于 100 万微元。输入、输出单价为整数元/百万 token。每次预留上限为 1000 × 2 + 250 × 8 = 4000 微元，默认实际模拟消耗为 600 × 2 + 100 × 8 = 2000 微元。默认批次预算 6000 微元。两次结算后余 2000，第三次预留不足。实际模型费用恒为 0。

| cases 取值 | 可观察结果 |
| --- | --- |
| pass、wrong | 仅表示本地小样本的预期表现。故意错误也是有效评分 |
| retry | 首次发射前预检失败，最多再预检一次，最多调用一次 |
| timeout、missing、overrun | 分别模拟超时、用量缺失和越界。保留预留，后续任务暂停 |

每个批次的 report.json 记录指纹、计价、次数、预留、结算和各场状态。每场的 work 目录保存产物，events.jsonl 和 timeline.md 用于检查合成事件。completed 表示全部完成评分，退出码 0；partial、needs_review 或输入错误退出码 2。评分失败保留已发生的消耗，分数留空。

可选 `python -m execute --plan examples/mock.json --output runs/docker-demo --docker` 使用[第二阶段官方验证器](benchmarks/README.md)，需要 Docker 和联网安装评分依赖。模拟答案只为本地样本设计，官方评分可以是 0。两种报告均标记 product_run=false，禁止纳入真实产品横评。

限额范围为单个输出目录内的串行批次。每场模拟一次模型请求。timeout_ms 对照模拟耗时，未实现真实进程强制终止。不同目录互不共享额度。接入真实 CLI 前仍需实现请求级拦截、服务端用量核对和跨批次限额。

## 第四阶段 · 本机模拟实验 API

需要 Node.js 22 以上、可从 PATH 运行的 Python 3.10 以上和 PostgreSQL。以下 PowerShell 命令从仓库根目录开始。示例用 Docker 启动仅监听本机的 PostgreSQL 16，数据保存在命名卷中。已有数据库时可直接设置 `DATABASE_URL`。

```powershell
$env:POSTGRES_PASSWORD = [guid]::NewGuid().ToString('N')
docker run -d --name eval-postgres -e POSTGRES_PASSWORD -e POSTGRES_DB=eval -p 127.0.0.1:55432:5432 -v eval-pgdata:/var/lib/postgresql/data postgres:16-alpine
$env:DATABASE_URL = "postgresql://postgres:$($env:POSTGRES_PASSWORD)@127.0.0.1:55432/eval"
Set-Location api
npm ci
npm run migrate
npm start
```

首次启动后在本地保管连接串，重启时沿用同一数据库和密码。在 `api/` 中运行 `npm start` 启动服务，默认监听 `127.0.0.1:3000`。修改代码后先运行 `npm run build`。另开一个终端，从仓库根目录提交[标准计划](examples/mock.json)并查询结果。

```powershell
$url = 'http://127.0.0.1:3000/api/v1/experiments'
$headers = @{ 'Idempotency-Key' = 'demo-001' }
$plan = Get-Content -Raw -Encoding utf8 examples/mock.json
$job = Invoke-RestMethod -Method Post -Uri $url -Headers $headers -ContentType 'application/json' -Body $plan
$job.id
Invoke-RestMethod -Uri "$url/$($job.id)" | ConvertTo-Json -Depth 5
```

- POST 返回 202 和实验 ID。相同请求键与计划重发会得到原 ID。字段顺序无关，场次顺序保留。同键不同计划返回 409。缺少请求键、非法计划或额外字段返回 400。要新跑一批，请更换请求键。
- GET 按编号查询，未找到返回 404。若仍是 `queued` 或 `running`，稍后重复查询。标准计划最终为 `completed`，按序得 1 和 0 分，模拟结算 4000 微元，实付 0，`product_run=false`。预算拦截可得到 `partial`，未评分为 `null`。
- 将 `cases` 改成 `["timeout", "pass"]` 时，第一场待核对，第二场暂停，预留 4000 微元。Python 退出码 2 仍会导入完整报告。若缺少可信完成报告，实验标记为 `needs_review`，未知的调用次数与费用保留为 `null`。重启只复核已领取实验的报告，不重新发射。

本机服务使用一个活动后台执行器。原始计划和批次报告保存在 `runs/experiments/<id>/`，接口不返回宿主机路径。仅运行固定的 Python 本地模拟入口，无真实模型调用。服务未提供用户认证，请仅在本机使用。

在 `api/` 下设置 `$env:TEST_DATABASE_URL` 指向可创建 schema 的 PostgreSQL 测试库，执行 `npm test`。测试在独立随机 schema 和临时运行目录中执行，结束后清理。接口变更时运行 `npm run openapi` 重新生成 [OpenAPI 3.1 契约](api/openapi.json)和[前端 TypeScript 类型](api/client.d.ts)。测试会检查两份文件与实际响应是否一致。

## 第五阶段 · React 模拟实验工作台

先按第四阶段的步骤启动 PostgreSQL 和 NestJS。如果已有旧版 API，先在 `api/` 运行 `npm run build` 并重启。使用 Node.js 22.12 以上版本，另开一个 PowerShell 终端，从仓库根目录运行。

```powershell
Set-Location web
npm ci
npm run dev
```

打开 [本机工作台](http://127.0.0.1:5173/)。Vite 将 `/api` 代理到本机 3000 端口。若 API 更换端口，启动前设置 `$env:API_PORT`。无需模型密钥。

如果沿用第四阶段示例创建的 `eval-postgres` 容器，可在重启电脑后从仓库根目录恢复 API。先启动 Docker Desktop，运行以下命令，再在另一个终端运行 `npm --prefix web run dev`。

```powershell
docker start eval-postgres
$env:DATABASE_URL = "postgresql://postgres:$(docker exec eval-postgres printenv POSTGRES_PASSWORD)@127.0.0.1:55432/eval"
npm --prefix api start
```

1. 选择标准样例，按需编辑预算和场次，点击「创建实验」。等待报告时页面自动轮询。提交结果未确认时在原标签页重试，会沿用原请求键和计划。
2. 点击第二场或用键盘选择，观察工具修改成功、独立评分 0 分。批次共结算 4000 微元，实付 0。复制链接包含所选场次，也可以在首页粘贴实验 ID。链接只适用于运行相同本机服务的环境。
3. 新建实验时可切换到超时暂停或预算拦截。超时样例保留 4000 微元，第二场暂停。预算 3999 微元时两场都被拦截。未评分和待核对金额不会显示成 0。

`GET /api/v1/experiments/{id}/slots/{ordinal}/timeline` 按场次读取已生成的结构化事件和诊断，序号从 1 开始。未生成、缺失或校验失败时分别返回 `not_generated`、`missing`、`invalid`。轨迹文件仅从本机实验目录读取，文件上限 1 MiB。接口不提供原始日志或工作目录，轨迹不可用时保留已有分数和费用。

### 验收

在根目录配置 `$env:TEST_DATABASE_URL` 指向可创建 schema 的独立 PostgreSQL 测试库。安装前后端依赖后执行以下命令。首次使用 Playwright 时在 `web/` 运行 `npx playwright install chromium`，已有 Chromium 时也可以将 `$env:CHROMIUM_PATH` 设置为可执行文件的完整路径。

```powershell
python -m unittest discover -s tests
npm --prefix api test
npm --prefix web test
npm --prefix web run build
npm --prefix web run e2e
openspec validate --all --strict --no-interactive
```

浏览器测试自动启动本机 3015 端口的测试 API 和 4175 端口的前端，使用随机 schema 和临时报告目录，结束后清理。可选的 `E2E_SCREENSHOTS` 环境变量可指向 `runs/` 下的绝对目录保存界面截图。

## 第六阶段 · 三款 CLI 接入预检

在可信的本机安装上运行 `python -m preflight`。该命令依次启动 Pi、OpenCode 和 Claude Code，使用三个独立临时目录和仅监听 `127.0.0.1` 的合成 Messages 服务。未安装的 CLI 标为 missing，超时、请求不符合计划或终止证据不足均返回非零退出码。CI 只运行合成协议测试。Web 仍使用原模拟执行器。

预检使用固定的合成标识 `eval-fixture-v1`、假凭据和无工具配置。通过临时 [OpenCode provider](https://opencode.ai/docs/providers/) 和[权限规则](https://opencode.ai/docs/permissions/)、Pi 的 models.json 和 [Claude Code 网关](https://code.claude.com/docs/en/llm-gateway-connect)接入本地服务。每个客户端必须只发一次匹配的请求、返回固定文本、输出对应成功终止事件且正常退出。只在运行时保留原始消息，报告仅记录版本、摘要和结构化检查结果。环境变量隔离无法替代系统级网络沙箱。

2026-12-28 在 Windows 上预检，三款 CLI 的用户消息与模型标识一致，均未携带工具。系统提示、`max_tokens` 和 `thinking` 存在差异。`runs/preflight/<id>/report.json` 中的 `same_model_id` 仅说明合成请求满足标识检查。保持 `comparable=false`、`product_run=false` 和 `score=null`。真实横评还需核对模型服务端版本、权限、参数与预算，并用同一任务的独立评分器验收。

## 6A 多 Agent 横评

从仓库根目录构建本机 Linux 容器镜像。首次构建需要下载基础镜像和 npm 包。基础镜像和五款 CLI 版本固定，间接依赖可能随构建变化，每场按计划中的镜像摘要执行。

```powershell
docker build -f tools/agents.Dockerfile -t harness-eval:6a tools
python -m comparison runs/phase6/demo-five
python -m comparison runs/phase6/demo-limited --agents codex dsh --budget 4000
```

每次命令需要新输出目录，保留计划、请求账本、逐场产物与 report.json。第二条演示命令会在第一场的第二次请求前拦截，已结算 2,000 微元，后续场次无分。账本中断时只核对记录，不自动重派。

**工作台操作**

1. 按第四阶段配置本机 PostgreSQL 和 DATABASE_URL。升级已有数据库也需要执行 `npm --prefix api run migrate` 并重启 API。按第五阶段启动前端，进入 [多 Agent 横评](http://127.0.0.1:5173/comparisons)。
2. 默认勾选 Codex 和 DSH。点击「全选」后，保持 30,000 微元模拟预算，点击「创建横评」。按列表顺序独立运行，每场最多两次受控请求。每次先预留 4,000，响应成功后按固定模拟价格结算 2,000。五场全部执行所需最低预算为 22,000 微元。
3. 点击一行查看交付证据与时间线。复制当前链接可恢复所选场次，也可在横评创建页粘贴编号重开。原有模拟实验编号使用原首页入口。
4. `POST /api/v1/comparisons` 只接收已登记的 agents 数组和 budget_micro_cny 整数，必须携带 Idempotency-Key。工作台没有付费入口。完整接口见 [OpenAPI](api/openapi.json)。

**2026-12-29 本机验收**

| CLI | 版本 | 模型协议 | 受控交付动作 | 终止证据 | 本地样本分 |
| --- | --- | --- | --- | --- | --- |
| Codex | 0.177.4 | Responses | 固定写文件命令 | turn.completed | 1 |
| DeepSeek Harness | 0.3.0-rc.2 | Messages | write | final | 1 |
| Pi | 1.10.0 | Messages | write | agent_settled | 1 |
| OpenCode | 2.5.1 | Messages | write | step_finish | 1 |
| Claude Code | 2.1.347 | Messages | Write | result | 1 |

每场在非 root、只读根文件系统、独立临时目录和无外网的 Docker 容器中启动。只读挂载两个夹具脚本，宿主机工作区、模型登录态和评分器不挂载。Codex 依赖外层 Docker 隔离，容器内不再嵌套 bwrap。DSH 使用兼容的 Node 24，关闭额外的会话标题请求。服务端只发送固定工具动作，客户端默认声明的可用工具仍有差异。

每款实际使用本机固定响应两次，先触发工具，再确认结果。文件必须在工具回执和进程结束时保持一致。宿主检查器独立验证双行日期样本。五场共结算 20,000 模拟微元，实付为零。该样本是 regex-log 的本地适配，不能替代原生测试。协议、系统提示、工具声明及推理设置存在差异，保持 `product_run=false` 与 `comparable=false`。严禁据此推断产品能力排名。

详见[第六阶段规约](openspec/specs/multi-agent-evaluation/spec.md)与[实施清单](openspec/changes/archive/2026-12-29-add-multi-agent-evaluation/tasks.md)。

## 6B 真实模型评测

在工作台点击[实测报告](http://127.0.0.1:5173/live)可查看本机已核验的五款结果。GET /api/v1/live 只读，未导入完整实测时返回 404。部署新代码后需重建并重启 API。工作台无真实模型提交入口。

受控试验使用 DeepSeek 官方 `deepseek-flash` 模型和同一份 regex-log 原题，每款一次文件交付，最多两次请求。各 CLI 保留自己的系统提示，工具经统一适配器映射到写入 regex.txt 的动作。第二次请求仅确认提交。结果反映单次尝试，不包含自主运行测试或修复。不能外推为产品排名。

```powershell
# 新目录。本机离线演练，不请求模型。
python -m live_eval runs/phase6/bridge-check
# 仅对已存在的真实批次复核，校验账本、文件、CTRF 和奖励，再生成本机只读报告。
python -m live_eval runs/phase6/deepseek-v41 --export
```

如原生判分独立失败，可对原目录使用 `--score`，只处理未评分及判分异常的产物，不调用 Agent。该步骤需要联网安装上游测试依赖。`--export` 的额外样例仅作诊断，依赖[固定 Python 镜像](benchmarks/README.md#infoorgbench-复现)。

真实入口与离线入口隔离。新批次须事先重新确认付费范围，核对[官方模型与时段价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)、余额和校准。仅本机显式 `--live pair` 与 `--live rest` 读取 DEEPSEEK_API_KEY，均需 `--controls` 指向已通过的原生校准目录。先审查双端结果再扩围。预留按高峰估算，结算展示按用量计算的费用估值。所有原始结果、请求摘要和报告保留在被 Git 忽略的 runs/。

## 6C 多轮演练和七维证据

新增本地任务 `dates-v1`。每场在独立无外网容器内，固定策略调用真实 CLI 的写工具。首次提交排序有误，宿主在核对工具回执和文件后检查日期。策略收到排序反馈才修复，并在第二次检查后结束。每次工具调用 ID 独立，最终文件需与最后一次回执一致。文件末尾的单个 LF 由独立判分检查。

```powershell
# 使用 6A 的同一个本地镜像。输出文件不可已存在。
$dir = New-Item -ItemType Directory -Path ("runs/review-" + (Get-Date -Format yyyyMMddHHmmss))
python -m practice --cli --output "$dir/cli.json"
python -m offline_bundle "$dir/cli.html" --view "$dir/cli.json"

# 可选。在保存了原题缓存和完整实测目录的机器上复核，不调用模型。
python -m practice --history runs/phase6/deepseek-v41 --output "$dir/history.json"
python -m offline_bundle "$dir/local.html" --view "$dir/history.json" "$dir/cli.json"
```

`--cli` 固定策略和 `--stdio` 自定义策略的结果均为适配分。终止消息由平台代发时 D1 与 D7 保持未知。历史 `regex-log` 只保留原生分。两类记录分开展示，不计算综合排名。详见[证据规则和交互协议](benchmarks/README.md#七维离线对照)。

## 第七阶段 · 模拟队列压测

同一 PostgreSQL schema 由一个持锁 Worker 领取，每组最多两个模拟批次并行，组内逐一核对报告。每组结束检查一次 CLI 横评队列，横评仍串行。模拟子进程上限 120 秒。重启后未完成对账的批次保留待复核状态，不自动重跑。各批预算独立，本测试不测真实供应商并发。

```powershell
# 先按第四阶段设置 TEST_DATABASE_URL，测试新建并清理专属 schema。
$env:STRESS_BATCHES = '32'
npm --prefix api run build
Push-Location api
try { node --test --test-name-pattern "two workers" dist/test/api.test.js }
finally { Pop-Location }
Remove-Item Env:STRESS_BATCHES
```

每个计划并发提交两次，另模拟一笔已领取且无报告的任务。测试按约 10 ms 轮询，统计从两个 Worker 启动至各批完成的延迟和总吞吐量。默认 8 批，允许 4 至 100 批。延迟包含队列等待，独立于 HTTP 提交耗时。

## 第八阶段 · 离线交付

下载 Actions 产物中的 `offline-demo.zip`，先核对外部 SHA256SUMS，解压后双击 index.html。可切换修复成功、漏换行、空交付和越界写入。演示无需模型、数据库、Docker 或网络。重放需 Python 3.11 或更新版本。

```powershell
# 在仓库根目录生成新的演示包并从解压目录重放
$dir = New-Item -ItemType Directory -Path ("runs/demo-" + (Get-Date -Format yyyyMMddHHmmss))
python -m offline_bundle "$dir/offline-demo.zip"
python -m zipfile -e "$dir/offline-demo.zip" "$dir/demo"
python -I -B "$dir/demo/verify.py"
```

演示包仅包含白名单文件。内部清单用于检测文件变化，不能代替外部来源验证。带 `--view` 的本地报告可能包含历史摘要和运行标识，留在 runs/。完整工作台仍按第四、五阶段配置数据库及依赖。

## 开发流程

[GitHub Actions](https://github.com/Cool-11/Multiagent-harness-eval/actions/workflows/ci-cd.yml) 在 PR、推送 main、推送 v 开头的版本标签或手动触发时运行。检查覆盖 Python、OpenSpec、PostgreSQL、OpenAPI、React 构建和 Chromium 端到端测试。使用合成计划，无需模型凭据。

main 或手动运行成功后可在该次运行的 Artifacts 下载构建包和 SHA-256 校验文件，保留 14 天。版本标签通过同样检查后自动发布 GitHub Release。包内含源码、API 编译产物和前端静态资源，解压后按本机启动说明安装依赖并连接 PostgreSQL。工作流不对公网开放本机 API。

使用 OpenSpec 管理行为变更。先写验收场景与失败测试，完成实现后运行单元测试、示例和 `openspec validate --all --strict --no-interactive`，检查无敏感材料后归档。运行离线回放无需安装 OpenSpec。
