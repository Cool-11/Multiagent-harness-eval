## Why
在无新增 API 消耗的前提下，用历史运行证据生成可复核的多产品、多模型观察表，保留每批次的原始样本身份和签署状态，避免无效记录污染汇总。

## What Changes
只读导入既有 InfoOrgBench 两批记录，交叉检查分数与身份，分开配置观察和待审配对，导出 CSV 和 Markdown。

## Capabilities
### New Capabilities
- `historical-matrix`：按题目、批次、模型展示独立观察和缺失格子。
### Modified Capabilities
无。
## Impact
离线命令和合成测试。真实数据留在用户本地，禁止启动模型。
