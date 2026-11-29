# M35 · 市场复盘日志与政策原文库维护说明

## 1. 默认多模型协作复盘流程（SOP）

后续每次发起市场复盘，默认严格按以下三段式分工协作执行，不再重复临时约定：

| 阶段 | 默认负责模型 | 核心职责与交付物 |
| --- | --- | --- |
| **01 · 数据采集与事实复核** | **Codex · `gpt 6.2-sol max`** | 通过 `delegate_task` 派发（派发前先用 `orchestrator_capabilities` 核对实时模型与 `max` 档位参数）。负责拉取交易所一手 CSV/行情、公告/财报原文、国常会/证监会/央行等官方原文与精确发布时间戳，给出带 URL 与口径说明的结构化数据及事实 Review。 |
| **02 · 深度逻辑分析与预案封存** | **Antigravity · `neon Extra`** | 接手 Codex 核验后的干净数据，主导微观结构分析（基差/持仓/量能/现金流/周期位置）、原发言逻辑校验、**次日/短期盯盘重点与 A/B/C 应对预案（`tactical_playbook`）**、后市分窗口推演与可证伪观测指标，最终整理为结构化 JSON 与政策 `.md` 并写一次封存至私有仓库。 |
| **03 · 独立交叉复核（按需）** | **Claude · `cross check`** | 在关键拐点、高分歧判断或 Sir 显式发起时，由 Claude 独立审查核心逻辑链、反方风险与盲区，将关键异议及采纳/驳回理由留痕写入当日复盘的 `workflow_review` / `special_sections` 中。 |

> **协作纪律**：
> - 每篇封存复盘在 `payload.workflow_review` 中记录当日各环节实际参与模型、状态与摘要，随原档一起做 SHA-256 锁定。
> - 若指定模型（如 `gpt 6.2-sol max` 或 Claude）在当前环境不可用，直接向 Sir 如实说明，不静默偷换模型。

## 2. 数据边界与不可篡改设计

- **公开代码仓库 (`yaoy2/yao_1`)**：只存放页面、校验逻辑、HTML/MD 渲染器与发布脚本，不存放任何真实复盘数据（`.gitignore` 已忽略 `data/market_review/`）。
- **私有数据仓库 (`yaoy2/yao_1-data`)**：存放全部封存复盘与政策原文：
  - `data/market_review/index.json`：轻量复盘日历总索引（日期、标题、定调、标签、SHA-256、前序哈希、回验汇总）。
  - `data/market_review/entries/YYYY-MM-DD.json`：**只写一次（Write-Once）的封存复盘原档**，含次日盯盘重点与应对预案（`tactical_playbook`）、多模型协作留痕（`workflow_review`）、规范化正文的 `content_sha256`、`prev_entry_sha256` 哈希链和北京时间 `sealed_at`。
  - `data/market_review/verifications/YYYY-MM-DD_checks.json`：**独立追加（Append-Only）的事后回验文件**，绑定原档 `entry_sha256`，用于未来给历史预测打分，**绝不修改原档一字节**。
  - `data/market_review/policies/index.json`：**官方政策与表态原文倒排索引**，按发布日期/精确时间、发布机构、政策主题、提法关键词与全文支持跨日溯源，每条原话带 `quote_sha256` 防篡改校验。
  - `data/market_review/policies/by_day/YYYY-MM-DD.md`：**按日保存的结构化原文 Markdown**，页面与 CLI 可随时将任意单日或跨日检索结果一键渲染为独立离线时间线 HTML。

## 3. 常用命令（本机自动复用 `gh` 登录）

```powershell
# 1) 封存并上传单日复盘（同一天已存在会直接拒绝覆盖）
python scripts/publish_market_review.py publish path/to/2026-11-30.json

# 2) 入库官方政策与表态原文（自动生成 by_day/YYYY-MM-DD.md 并更新索引；禁止篡改已有原话）
python scripts/publish_market_review.py publish-policies path/to/policies_2026-11-30.json

# 3) 随时导出指定日期或关键词检索的独立时间线 HTML
python scripts/publish_market_review.py export-policy-html --date 2026-11-27 -o timeline.html
python scripts/publish_market_review.py export-policy-html --query "输入性风险" -o risk_quotes.html

# 4) 追加历史预测的事后回验记录（不触碰原封存复盘文件）
python scripts/publish_market_review.py verify-append 2026-11-29 path/to/checks.json

# 5) 全库 SHA-256、哈希链与政策原文完整性审计
python scripts/publish_market_review.py audit
```
