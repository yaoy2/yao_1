# M35 · 市场复盘日志维护与发布说明

## 1. 数据边界与不可篡改设计

- **公开代码仓库 (`yaoy2/yao_1`)**：只存放页面、校验逻辑与发布脚本，不存放任何真实复盘数据（`.gitignore` 已忽略 `data/market_review/`）。
- **私有数据仓库 (`yaoy2/yao_1-data`)**：存放全部按日封存的复盘档案：
  - `data/market_review/index.json`：轻量日历总索引（日期、标题、定调、标签、SHA-256、前序哈希、回验汇总）。
  - `data/market_review/entries/YYYY-MM-DD.json`：**只写一次（Write-Once）的封存原档**，含规范化正文的 `content_sha256`、`prev_entry_sha256` 哈希链和北京时间 `sealed_at`。
  - `data/market_review/verifications/YYYY-MM-DD_checks.json`：**独立追加（Append-Only）的事后回验文件**，绑定原档 `entry_sha256`，用于未来给历史预测打分（`已命中 / 部分命中 / 已证伪 / 观察中`），**绝不修改原档一字节**。
- **访问控制**：Streamlit 线上页面沿用工具箱统一密码（`budget_auth`），且页面本身对历史记录完全只读、不提供编辑或删除按钮。每次读取都会实时重算 `SHA-256` 并与 `index.json` 双重校验。

## 2. 日常复盘发布流程（本地对话完成后执行）

1. 将当日深度复盘整理为符合 `utils/market_review.py` 结构的 JSON 文件（含 `date` 与 `payload`，确保所有核心数据已完成一手信源核实并写入 `sources` 与可证伪 `predictions`）。
2. 执行封存上传（自动使用本机 `gh` 登录，无需手配 Token）：

```powershell
python scripts/publish_market_review.py publish path/to/2026-11-30.json
```

> 若该日期在 `yaoy2/yao_1-data` 中已封存，脚本会**直接拒绝覆盖并报错退出**，确保历史判断不可篡改。

## 3. 事后回验追加流程（检验历史预测命中率）

未来任一天需要给历史某日（如 `2026-11-29`）的预测指标打分时，准备 `checks.json` 并执行：

```powershell
python scripts/publish_market_review.py verify-append 2026-11-29 path/to/checks.json
```

脚本会先核验原档 `2026-11-29.json` 未被篡改、确认关联的 `prediction_id` 存在且 `check_id` 未重复，随后仅追加到 `verifications/2026-11-29_checks.json` 并刷新索引统计。

## 4. 全库完整性审计

随时可执行全库哈希与哈希链巡检：

```powershell
python scripts/publish_market_review.py audit
```
