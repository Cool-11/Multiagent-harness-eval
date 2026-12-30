# infoorg-recap-evaluation Specification

## Purpose
固定 InfoOrgBench RECAP 评分环境和提交格式，验证参考、近错及无效输入，区分结构分与任务正确性。

## Requirements

### Requirement: 校验与隔离题包
系统 SHALL 在评分前验证固定版本登记文件，仅允许显式下载缺失文件，禁止覆盖不匹配的缓存。

#### Scenario: 缓存被修改
- **WHEN** 必需文件的 SHA-256 不一致
- **THEN** 终止并指出文件，不运行评分脚本

### Requirement: 区分完整性与结构分
系统 SHALL 在断网容器运行参考树、跨父目录错分和缺失记录三例，区分原始上游分和平台有效分。

#### Scenario: 校准成功
- **WHEN** 参考树精确匹配且满分，错放一条仍有效但低于满分，缺失一条被判无效
- **THEN** 标记校准成功，缺失一条的有效分为空，原始上游数值单列

#### Scenario: 复核提交目录
- **WHEN** 用户指定本地普通文本工作区
- **THEN** 仅评分冻结副本，记录树摘要、有效标记和评分，不改变原始工作区，不计为产品实测

#### Scenario: 非普通提交
- **WHEN** 目录包含链接或越界条目
- **THEN** 拒绝提交且不执行其内容
