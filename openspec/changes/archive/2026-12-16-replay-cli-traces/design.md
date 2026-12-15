## Context

旧仓库已实现 Codex JSONL 批跑和 DSH Session 提取。DSH 的实时流可能截断，第一版明确以解压后的 Session 为 DSH 输入。仅处理显式选择的、已脱敏的小样本。

## Goals / Non-Goals

交付一次离线命令，输出机器可读的 timeline.json 和便于检查的 timeline.md。暂不做在线执行、压缩文件加载、子任务树、Web UI、数据库、工具效率排名或模型内部思维展示。

## Decisions

1. 通过显式 format 选择 codex-exec 或 dsh-session。每种适配器先用本机版本对应的脱敏样本验证字段映射。版本不识别时记录未支持，禁止猜测。
2. 每份回放记录 replay_id、source_format、source_sha256、parser_version。已有产品 run_id 可作为外部引用，禁止为回放补造正式运行身份。
3. 每条事件保留 seq、source_line、kind、call_id、tool、status、timestamp 和 duration_ms。时间或耗时缺失写 null。按源行序展示，原始字段不直接进入展示层，工具名限已登记枚举。
4. 以回放、会话和调用 ID 配对，保留并发交错与重试。只有完成事件且未提供起点时，仍展示已有结果，耗时缺失则留空。出现歧义不按相邻行强行配对。
5. 报告单列异常行、未知事件、未配对事件和已知不可见字段。只有损坏行或未知格式时返回明确错误和诊断，不输出正常完成标记。

## Risks / Trade-offs

不同 CLI 输出粒度不同。保留证据行号与字段缺失信息，避免把未观察到解释为未执行。用字段白名单生成展示文件，命令、原始文本、绝对路径、凭据与隐藏推理不进入结果。样本与报告均保留在本机。

## Migration Plan

作为独立入口增加。验证离线回放前后输入哈希一致、无网络和产品调用。回退时停用入口即可，旧记录和现有判分流程无需迁移。
