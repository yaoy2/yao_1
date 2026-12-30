# Module catalog / 模块目录

[Project home](../../README.md) · [Online project overview / 在线项目总览](https://whatsup.streamlit.app/project_overview) · [Repository map](../repository-structure.md) · [Getting started](getting-started.md)

The registry in [hello.py](../../hello.py) is authoritative. This table describes 39 entries, including 11 archived entries. The online overview reflects the full registry.

The online overview reads the same registry for descriptions, categories, statuses and entry links. Brief public updates are maintained in [public_project_updates.json](../../config/public_project_updates.json); neither the overview nor its update list reads private project inventories or business records. The overview is a navigation page, not an additional numbered module.

在线总览与首页共用项目登记信息，支持关键词、分类和状态筛选。后续增减项目时更新 `hello.py`，重要使用变化在上述 JSON 文件补一条简要记录即可；总览入口不占用新的 M 编号。

| Section | Entries |
| --- | --- |
| Administration | 11 |
| Teaching | 0 |
| Personal | 17 |
| Archived | 11 |

| ID | Section | Status | Entry point | Behavior and requirements |
| --- | --- | --- | --- | --- |
| M40 | Administration | Current | [工作台](../../pages/39_40_workbench.py) | A password-gated page that combines collection progress (each collection can be marked finished or reopened), reminder drafts merged by person, and open M14 todos. Progress comes from a private ledger updated by a local scheduled check. See the [guide](m40_workbench.md). |
| M39 | Personal | Current | [PUBG 仓库](../../pages/38_39_pubg_vault.py) | Tracks notes with screenshots, expiring G-Coin, crate openings, dismantling, and progressive weapon inventory in the private data repository. |
| M38 | Administration | Current | [钉钉事项雷达](../../pages/37_38_dingtalk_radar.py) | A separately authenticated board for tracked DingTalk matters. An explicit transfer creates an M14 todo and closes the original radar item. Collection and storage require local and private-repository configuration. |
| M37 | Personal | Current | [MAC跟踪](../../pages/36_37_mac_buyer.py) | Records and ranks Mac quotes, compares memory, storage, and chip upgrade value, and identifies configurations that meet office or graphics needs. |
| M36 | Personal | Current | [本地文档查找](../../pages/35_36_drive_finder.py) | Demonstrates local Drive search by content and purpose, with source locations available through the Windows search tool. |
| M35 | Archived | Archived | [市场复盘日志](../../pages/archived_modules.py) | Retired on 2026-12-20. Scheduled monitoring and publishing have stopped. Historical data remains private. |
| M34 | Administration | Current | [工作导航](../../pages/33_34_work_guides.py) | Password-protected work guides with ordered steps, decision branches, annual records, and preserved guide snapshots. |
| M33 | Personal | Current | [中国通史图读](../../pages/32_33_chinese_history.py) | Read or download two interactive HTML volumes, from the fall of Shang through Qin unification and the Chu–Han struggle to the founding of Han, with annotated maps, a story index, and expandable source notes. |
| M32 | Personal | Current | [倪海厦知识库](../../pages/31_32_nihaixia_knowledge.py) | Reads the repository knowledge library with rules, conditions, exceptions and source references; updates are requested manually. |
| M31 | Administration | Current | [QQ 归档机器人](../../pages/30_31_qq_archive.py) | Read-only overview of authorized QQ group archiving on L and on-demand DeepSeek Flash summaries. Explains commands, storage, processing and recorded acceptance limits; does not read private group data, hold credentials or control the receiver. |
| M30 | Administration | Current | [职称评审](../../pages/29_30_title_review.py) | Reads confirmed review requirements, records electronic and paper receipts separately, and saves source-linked preliminary reviews, outstanding questions, and college summaries to the configured private data repository. |
| M29 | Personal | Current | [人生指南](../../pages/28_29_life_decision_guide.py) | Reads the High-Value Life Guide PDF, searches entries by keyword, chapter and conditions, and locates relevant entries from a specific question with original text and source references. |
| M28 | Personal | Paused | [Newspaper](../../pages/27_28_newspaper.py) | Paused at the user's request on 2026-11-02. The page, daily collector and Windows task installer share the pause state; collection, publishing and reader synchronization stop while historical data remains. Resume only on explicit request. |
| M27 | Personal | Current | [问山集](../../pages/26_27_ai_discussion_room.py) | Opens the [Wenshanji](../../wenshanji/README.md) local parallel chat workbench for GPT, Grok and Gemini. A shared input at the top sends one prompt to selected models concurrently, each with independent conversation history. Claude has a reserved column and is not connected. Requires the local launcher and signed-in CLI tools. The hosted page does not run CLI tools or hold chat sessions. |
| M26 | Personal | Current | [PUBG 密室地图](../../pages/25_26_pubg_secret_maps.py) | Views bundled map images with zoom, pan, and original-image download. Paramo and Karakin are excluded. |
| M25 | Administration | Current | [随手传](../../pages/24_25_phone_transfer.py) | Paired phone-to-desktop transfer; the receiving desktop page must remain open. Requires configured transfer services. |
| M24 | Archived | Archived | [邮件工作台](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M24) | Former mail organizer and follow-up workbench. Current mail todos follow the Edge-based workflow. |
| M23 | Personal | Current | [docker-monitor](../../pages/22_23_docker_monitor.py) | Read-only showcase of three independent tasks: TrendRadar, AIHOT, and Amazon.de GPU quotes. Does not run containers or fetch live prices. |
| M22 | Personal | Current | [Planner-Executor](../../pages/21_22_gpt_planner_luna_executor.py) | Explains development-assistant routes and recorded evaluations; does not create agents or call models. |
| M21 | Personal | Current | [Awesome Design MD](../../pages/20_21_awesome_design_md.py) | Browses 74 pinned design references with retained source attribution and third-party licensing. |
| M20 | Administration | Current | [文件分发](../../pages/19_20_ding2026.py) | Shares monthly-report, department meeting/attendance and invoice rules with the desktop program in Ding2026. Invoice filenames trigger local content checks before using an existing annual finance folder. Preview, selection and manual moves happen in that program; the hosted page does not access local files. The folder and entry can be synced to L through Drive. |
| M19 | Personal | Current | [概念寓言馆](../../pages/18_19_concept_fables.py) | Searches and reads stored fables and concept mappings; the page does not write entries. |
| M18 | Archived | Archived | [评分工作台使用说明](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M18) | Historical guide to the scoring workflow and retained data locations. |
| M17 | Archived | Archived | [教学评分工作台](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M17) | Former task-based grading, review, and workbook export. |
| M16 | Archived | Archived | [旧版报告评分与成绩联动](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M16) | Former report import, group scoring, and gradebook matching. |
| M15 | Administration | Current | [邮件通知编辑器](../../pages/15_0_email_notice.py) | Parses, previews, and exports notices. The [single-file editor](../../assets/email_notice_editor.html) works offline. Institution defaults still require review. |
| M14 | Administration | Current | [待办清单](../../pages/14_todos.py) | Chinese deadline recognition, search, soft archiving, backups, and configured GitHub synchronization. Shared access required; chat operations use conflict/retry checks. A local background worker syncs todos and events both ways with iPhone Reminders and Calendar through iCloud CalDAV ([setup](../../integrations/m14/README.md)); the month calendar shows synced events. |
| M13 | Personal | Current | [LLM 余额管理](../../pages/00_13_llm_budget.py) · [Online](https://whatsup.streamlit.app/13_llm_budget) | One session-only OpenAI Admin API key retrieves project monthly limits, reported costs, estimated remaining budgets, and key expiration dates. |
| M11 | Archived | Archived | [Recorder_笔记](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M11) | Former transcript, AI rewrite, and notes viewer. Existing records and backups are retained. |
| M10 | Personal | Current | [灵感便签盒](../../pages/03_10_memos.py) | Notes, tags, colors, ordering, Markdown/PDF export, and configured GitHub backup merging. |
| M09 | Personal | Current | [配色方案预览](../../pages/04_9_palette.py) | Reads reusable palettes and examples. |
| M08 | Administration | Current | [预算速记台账](../../pages/05_8_budget.py) | Tracks expenses, reimbursements, category balances, export, and recovery backups. Shared access required. |
| M07 | Personal | Current | [微信归档](../../pages/06_7_wechat.py) | Explains the local archiving workflow; actual retrieval/copying uses the dedicated window. IMA upload is separate. |
| M06 | Administration | Current | [课表查询-2026-2027-1](../../pages/07_6_schedule.py) | Searches configured timetable workbooks/JSON by teacher, department, weekday, and related fields. |
| M05 | Archived | Archived | [万能合并机](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M05) | Former document and worksheet merger. |
| M04 | Archived | Archived | [Word 收割机](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M04) | Former Word form extraction and spreadsheet summary. |
| M03 | Archived | Archived | [名单核对](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M03) | Former Excel roster comparison. |
| M02 | Archived | Archived | [文件比对](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M02) | Former submission check against a roster. |
| M01 | Archived | Archived | [报告评分](../../pages/archived_modules.py) · [Online](https://whatsup.streamlit.app/archived_modules?m=M01) | Former prompt-based scoring workflow. |

M12 was removed. Module numbers preserve introduction order and are intentionally discontinuous. Independent subprojects are described separately in the [project overview](../../README.md).

中文目录共 39 个入口，含行政 11、教学 0、个人 17、已归档 11。其中 28 个位于当前分区。M34 提供工作指南和历年办理记录，M35 封存市场复盘与政策原文，M36 按内容查找本地文档，M37 记录和比较 Mac 报价，M38 跟踪钉钉事项并按需转入 M14，M39 管理 PUBG 笔记、G 币和武器记录，M40 汇总收件进度、催办文字和待办。

M31 介绍 L 上的 QQ 群归档、按需 AI 理解、指令、保存位置与验收进度，页面不读取群资料或控制接收服务；M30 支持查阅已确认评审要求、分别登记电子版与纸质版收件、保存带材料出处的初审、待补问题及学院汇总，动态数据同步到配置的私有仓库；M20 页面与 Ding2026 内的双击程序共用月报、系部例会纪要、考勤和发票规则，发票先核对票面再归入现有年度发票目录，文件预览与分发由程序完成，入口可随 Drive 同步到 L；M11、M16、M17、M24 已停用，M29 支持《高性价比人生指南》PDF 翻阅、关键词与条件检索及按问题定位条目；M28 自 2026-11-02 起暂停，采集、发布及阅读同步均停止，历史资料保留；M27 问山集为本机三模型并行对话入口，Claude 仅预留、暂未接入；M25 需要本地组件，M26 查看仓库内地图图片，M23 当前只介绍三项任务。展示页不代表主库已经运行对应的外部系统。
