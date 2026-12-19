# M35 历史工作流程（已停用）

> 2026 年 12 月 20 日终止此项目。以下为历史说明，原同步、定时看盘、复盘和发布指令均已废止。

## 1. 交易日自动看盘与盘后复盘节奏（跨机统一标准）

全部 12 档工作日定时任务的权威清单统一维护在 [`config/m35_watch_schedule.json`](../../config/m35_watch_schedule.json)，配合标准化直拉脚本 [`scripts/market_watch_snapshot.py`](../../scripts/market_watch_snapshot.py) 实现跨机一致行为：

| 时段 | 触发时间点（周一至周五，北京时间） | 执行模式 | 核心动作 |
| --- | --- | --- | --- |
| **上午盘中** | `09:30` / `10:00` / `10:30` / `11:00` / `11:30` | **直拉看盘（不调 Codex）** | 运行 `scripts/market_watch_snapshot.py --slot <HH:MM>`，自动跳过非交易日并衔接私有库最新 `tactical_playbook`，输出同分钟缩放量、广度、期指基差/持仓与核心股风控状态。 |
| **下午盘中** | `13:00` / `13:30` / `14:00` / `14:30` | **直拉看盘（不调 Codex）** | 同上，重点盯 14:00 跳水/换手窗与 14:30 尾盘前防线。 |
| **尾盘加频** | **`14:45`** | **直拉看盘（不调 Codex）** | 临收盘最后 15 分钟决断窗，盯抢筹/跳水突变与收盘硬防线。 |
| **收盘快报** | **`15:00`** | **收盘定格（不调 Codex / 不写库）** | 汇总收盘指数、精确成交额、涨跌停/炸板率、期指 15:00 基差与前日预案初验。 |
| **盘后复盘** | **`16:30`** | **M35 三段式完整复盘与封存** | 等中金所正式 CSV、港股 16:08 收市、龙虎榜、大宗及官方通稿齐备后，按第 2 节标准流程执行并 Write-Once 封存至私有库。 |

### 新电脑 `git pull` 一键复现步骤

T3 Code 的定时任务保存在各机器本地应用状态中，不随 Git 自动激活。在新电脑拉取本仓库后，按以下 3 步即可得到完全相同的看盘与复盘效果：

1. **拉取最新代码**：`git pull`（自动获得 `AGENTS.md`、`config/m35_watch_schedule.json` 与 `scripts/market_watch_snapshot.py`）。
2. **确认私有库访问**：运行 `gh auth status` 确认已登录可访问 `yaoy2/yao_1-data`（可用 `python scripts/publish_market_review.py audit` 自检）。
3. **一键同步 12 项定时任务**：在 T3 Code 打开本仓库对话，直接发送：
   > **`同步 M35 定时看盘任务`**
   Agent 会自动读取 `config/m35_watch_schedule.json`，先调用 `list_scheduled_tasks` 按 `title` 去重，再调用 `schedule_task` 补齐或更新全部 12 项任务（`bindToCurrentThread: true`、`freshSession: true`，不重复叠加）。

---

## 2. 盘后默认多模型协作复盘流程（SOP · 16:30 触发）

每次在 `16:30` 或由 Sir 显式发起市场深度复盘时，默认严格按以下三段式分工协作执行，不再重复临时约定：

| 阶段 | 默认负责模型 | 核心职责与交付物 |
| --- | --- | --- |
| **01 · 数据采集与事实复核** | **Codex · `gpt 6.2-sol max`** | 通过 `delegate_task` 派发（派发前先用 `orchestrator_capabilities` 核对实时模型与 `max` 档位参数）。负责拉取交易所一手 CSV/行情、公告/财报原文、国常会/证监会/央行等官方原文与精确发布时间戳，给出带 URL 与口径说明的结构化数据及事实 Review。 |
| **02 · 深度逻辑分析与预案封存** | **Antigravity · `neon Extra`** | 接手 Codex 核验后的干净数据，主导微观结构分析（基差/持仓/量能/现金流/周期位置）、原发言逻辑校验、**次日/短期盯盘重点与 A/B/C 应对预案（`tactical_playbook`）**、后市分窗口推演与可证伪观测指标，最终整理为结构化 JSON 与政策 `.md` 并写一次封存至私有仓库。 |
| **03 · 独立交叉复核（按需）** | **Claude · `cross check`** | 在关键拐点、高分歧判断或 Sir 显式发起时，由 Claude 独立审查核心逻辑链、反方风险与盲区，将关键异议及采纳/驳回理由留痕写入当日复盘的 `workflow_review` / `special_sections` 中。 |

> **协作纪律**：
> - 每篇封存复盘在 `payload.workflow_review` 中记录当日各环节实际参与模型、状态与摘要，随原档一起做 SHA-256 锁定。
> - 若指定模型（如 `gpt 6.2-sol max` 或 Claude）在当前环境不可用，直接向 Sir 如实说明，不静默偷换模型。
> - 盘中研判与 `tactical_playbook` 制定统一遵循 [`docs/guides/m35_trading_framework.md`](m35_trading_framework.md)（按标的流动性/ATR14% 分层风控、辨析威科夫弹簧等易误判形态，且止损必配假破位纠错接回条件）。

## 3. 数据边界与不可篡改设计

- **公开代码仓库 (`yaoy2/yao_1`)**：只存放页面、校验逻辑、看盘快照脚本（`scripts/market_watch_snapshot.py`）、定时任务清单模板（`config/m35_watch_schedule.json`）、HTML/MD 渲染器与发布脚本，不存放任何真实复盘数据或私密持仓（`.gitignore` 已忽略 `data/market_review/`）。
- **私有数据仓库 (`yaoy2/yao_1-data`)**：存放全部封存复盘与政策原文：
  - `data/market_review/index.json`：轻量复盘日历总索引（日期、标题、定调、标签、SHA-256、前序哈希、回验汇总）。
  - `data/market_review/entries/YYYY-MM-DD.json`：**只写一次（Write-Once）的封存复盘原档**，含次日盯盘重点与应对预案（`tactical_playbook`）、多模型协作留痕（`workflow_review`）、规范化正文的 `content_sha256`、`prev_entry_sha256` 哈希链和北京时间 `sealed_at`。
  - `data/market_review/verifications/YYYY-MM-DD_checks.json`：**独立追加（Append-Only）的事后回验文件**，绑定原档 `entry_sha256`，用于未来给历史预测打分，**绝不修改原档一字节**。
  - `data/market_review/policies/index.json`：**官方政策与表态原文倒排索引**，按发布日期/精确时间、发布机构、政策主题、提法关键词与全文支持跨日溯源，每条原话带 `quote_sha256` 防篡改校验。
  - `data/market_review/policies/by_day/YYYY-MM-DD.md`：**按日保存的结构化原文 Markdown**，页面与 CLI 可随时将任意单日或跨日检索结果一键渲染为独立离线时间线 HTML。

## 4. 常用命令（本机自动复用 `gh` 登录）

```powershell
# 0) 盘中/收盘直拉实时快照（自动衔接私有库最新预案、自动识别非交易日与主力期指合约）
python scripts/market_watch_snapshot.py --slot 10:30
python scripts/market_watch_snapshot.py --slot 09:30 --include-global
python scripts/market_watch_snapshot.py --check-trading-day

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
