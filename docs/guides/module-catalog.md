# Module catalog / 模块目录

[Project home](../../README.md) · [Online project overview / 在线项目总览](https://whatsup.streamlit.app/project_overview) · [Repository map](../repository-structure.md) · [Getting started](getting-started.md)

The registry in [hello.py](../../hello.py) is authoritative. There are 32 entries: 22 in current sections and 10 archived. Some current entries are documentation or read-only showcases; each row states its actual boundary.

The online overview reads the same registry for descriptions, categories, statuses and entry links. Brief public updates are maintained in [public_project_updates.json](../../config/public_project_updates.json); neither the overview nor its update list reads private project inventories or business records. The overview is a navigation page, not an additional numbered module.

在线总览与首页共用项目登记信息，支持关键词、分类和状态筛选。后续增减项目时更新 `hello.py`，重要使用变化在上述 JSON 文件补一条简要记录即可；总览入口不占用新的 M 编号。

| Section | Entries |
| --- | --- |
| Administration | 8 |
| Teaching | 1 |
| Personal | 13 |
| Archived | 10 |

| ID | Section | Status | Entry point | Behavior and requirements |
| --- | --- | --- | --- | --- |
| M33 | Personal | Current | [中国通史图读](../../pages/32_33_chinese_history.py) | Read or download two interactive HTML volumes, from the fall of Shang through Qin unification and the Chu–Han struggle to the founding of Han, with annotated maps, a story index, and expandable source notes. |
| M32 | Personal | Current | [倪海厦知识库](../../pages/31_32_nihaixia_knowledge.py) | Reads the repository knowledge library with rules, conditions, exceptions and source references; updates are requested manually. |
| M31 | Administration | Current | [QQ 归档机器人](../../pages/30_31_qq_archive.py) | Read-only overview of authorized QQ group archiving on L and on-demand DeepSeek Flash summaries. Explains commands, storage, processing and recorded acceptance limits; does not read private group data, hold credentials or control the receiver. |
| M30 | Administration | Current | [职称评审](../../pages/29_30_title_review.py) | Reads confirmed review requirements, records electronic and paper receipts separately, and saves source-linked preliminary reviews, outstanding questions, and college summaries to the configured private data repository. |
| M29 | Personal | Current | [人生指南](../../pages/28_29_life_decision_guide.py) | Reads the High-Value Life Guide PDF, searches entries by keyword, chapter and conditions, and locates relevant entries from a specific question with original text and source references. |
| M28 | Personal | Paused | [Newspaper](../../pages/27_28_newspaper.py) | Paused at the user's request on 2026-11-02. The page, daily collector and Windows task installer share the pause state; collection, publishing and reader synchronization stop while historical data remains. Resume only on explicit request. |
| M27 | Personal | Current | [问山集](../../pages/26_27_ai_discussion_room.py) | Opens the [Wenshanji](../../wenshanji/README.md) local parallel chat workbench for GPT, Grok and Gemini. A shared input at the top sends one prompt to selected models concurrently, each with independent conversation history. Claude has a reserved column and is not connected. Requires the local launcher and signed-in CLI tools. The hosted page does not run CLI tools or hold chat sessions. |
| M26 | Personal | Current | [PUBG 密室地图](../../pages/25_26_pubg_secret_maps.py) | Views bundled map images with zoom, pan, and original-image download. Paramo and Karakin are excluded. |
| M25 | Administration | Current | [随手传](../../pages/24_25_phone_transfer.py) | Paired phone-to-desktop transfer; the receiving desktop page must remain open. Requires configured transfer services. |
| M24 | Archived | Archived | [邮件工作台](../../pages/23_24_mail_workbench.py) | Retired from navigation; retained for historical reference. Current mail todos follow the Edge-based workflow. |
| M23 | Personal | Current | [docker-monitor](../../pages/22_23_docker_monitor.py) | Read-only showcase of three independent tasks: TrendRadar, AIHOT, and Amazon.de GPU quotes. Does not run containers or fetch live prices. |
| M22 | Personal | Current | [Planner-Executor](../../pages/21_22_gpt_planner_luna_executor.py) | Explains development-assistant routes and recorded evaluations; does not create agents or call models. |
| M21 | Personal | Current | [Awesome Design MD](../../pages/20_21_awesome_design_md.py) | Browses 74 pinned design references with retained source attribution and third-party licensing. |
| M20 | Administration | Current | [文件分发](../../pages/19_20_ding2026.py) | Shares monthly-report, department meeting/attendance and invoice rules with the desktop program in Ding2026. Invoice filenames trigger local content checks before using an existing annual finance folder. Preview, selection and manual moves happen in that program; the hosted page does not access local files. The folder and entry can be synced to L through Drive. |
| M19 | Personal | Current | [概念寓言馆](../../pages/18_19_concept_fables.py) | Searches and reads stored fables and concept mappings; the page does not write entries. |
| M18 | Teaching | Current | [评分工作台使用说明](../../pages/17_18_grade_workbench_guide.py) | Historical guide for the retired M16/M17 workflows and retained data locations. |
| M17 | Archived | Archived | [教学评分工作台](../../pages/16_17_grade_workbench.py) | Retired. The page only shows retirement information; task creation, data editing, scoring, and export are disabled. Source code, tasks, inputs, and outputs are retained. |
| M16 | Archived | Archived | [旧版报告评分与成绩联动](../../pages/15_16_report_grader.py) | Retired. The page only shows retirement information; report import, scoring, and gradebook generation are disabled. Historical source code and materials are retained. |
| M15 | Administration | Current | [邮件通知编辑器](../../pages/15_0_email_notice.py) | Parses, previews, and exports notices. The [single-file editor](../../assets/email_notice_editor.html) works offline. Institution defaults still require review. |
| M14 | Administration | Current | [待办清单](../../pages/14_todos.py) | Chinese deadline recognition, search, soft archiving, backups, and configured GitHub synchronization. Shared access required; chat operations use conflict/retry checks. A local background worker syncs todos and events both ways with iPhone Reminders and Calendar through iCloud CalDAV ([setup](../../integrations/m14/README.md)); the month calendar shows synced events. |
| M13 | Archived | Archived | [LLM 余额管理](../../pages/00_13_llm_budget.py) | Retained historical balance/account implementation. |
| M11 | Archived | Archived | [Recorder_笔记](../../pages/02_11_recorder.py) | Retired. The page only shows retirement information; scan, export, and synchronization entry points are disabled. Existing records and backups are retained. |
| M10 | Personal | Current | [灵感便签盒](../../pages/03_10_memos.py) | Notes, tags, colors, ordering, Markdown/PDF export, and configured GitHub backup merging. |
| M09 | Personal | Current | [配色方案预览](../../pages/04_9_palette.py) | Reads reusable palettes and examples. |
| M08 | Administration | Current | [预算速记台账](../../pages/05_8_budget.py) | Tracks expenses, reimbursements, category balances, export, and recovery backups. Shared access required. |
| M07 | Personal | Current | [微信归档](../../pages/06_7_wechat.py) | Explains the local archiving workflow; actual retrieval/copying uses the dedicated window. IMA upload is separate. |
| M06 | Administration | Current | [课表查询-2026-2027-1](../../pages/07_6_schedule.py) | Searches configured timetable workbooks/JSON by teacher, department, weekday, and related fields. |
| M05 | Archived | Archived | [万能合并机](../../pages/08_5_merger❌.py) | Retired implementation. |
| M04 | Archived | Archived | [Word 收割机](../../pages/09_4_word❌.py) | Retired implementation. |
| M03 | Archived | Archived | [名单核对](../../pages/10_3_checker❌.py) | Retired implementation. |
| M02 | Archived | Archived | [文件比对](../../pages/11_2_compare❌.py) | Retired implementation. |
| M01 | Archived | Archived | [报告评分](../../pages/12_1_scoring❌.py) | The former prompt-based scoring workflow is deprecated. |

M12 was removed. Module numbers preserve introduction order and are intentionally discontinuous. Independent subprojects are described separately in the [project overview](../../README.md).

中文：行政 8、教学 1、个人 12、归档 10；M31 介绍 L 上的 QQ 群归档、按需 AI 理解、指令、保存位置与验收进度，页面不读取群资料或控制接收服务；M30 支持查阅已确认评审要求、分别登记电子版与纸质版收件、保存带材料出处的初审、待补问题及学院汇总，动态数据同步到配置的私有仓库；M20 页面与 Ding2026 内的双击程序共用月报、系部例会纪要、考勤和发票规则，发票先核对票面再归入现有年度发票目录，文件预览与分发由程序完成，入口可随 Drive 同步到 L；M11、M16、M17、M24 已停用，M29 支持《高性价比人生指南》PDF 翻阅、关键词与条件检索及按问题定位条目；M28 自 2026-11-02 起暂停，采集、发布及阅读同步均停止，历史资料保留；M27 问山集为本机三模型并行对话入口，Claude 仅预留、暂未接入；M25 需要本地组件，M26 查看仓库内地图图片，M23 当前只介绍三项任务。展示页不代表主库已经运行对应的外部系统。
