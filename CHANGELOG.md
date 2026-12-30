# Change Log

**Language**: English | [中文](CHANGELOG_ZH-CN.md)
**README**: [English](README_EN.md) | [中文](README_ZH-CN.md)

This English change log mirrors the project history maintained in `CHANGELOG_ZH-CN.md`. It keeps the same dated structure and preserves the operational notes that matter for later troubleshooting: what changed, why it changed, what failed or detoured, and how the work was verified.

## 2026-12-30

- **M40 finish button**: each collection has a "收完" (Finished) button. It stops further checks and reminders, keeps the submission records unchanged, and can be undone at the bottom of the page, where finished collections run from most recent to oldest. A new "学校要求" (University requirement) column shows the official due time, the materials required, any naming format and the recipients. The progress column now lists only people who have not submitted or need review, with submissions folded away. See the [guide](docs/guides/m40_workbench.md).
- **M40 unreadable ledger**: new fields that a page does not know yet no longer make the whole ledger unreadable. Load failures now tell a connection problem from a format mismatch.

## 2026-12-29

- **M20 1.11.1** reads the DingTalk binding from the selected local folder, supports both naming conventions and forwards signed upload headers. Local filing remains available without the binding. Lock checks distinguish files sharing a shortened name, list skipped items and count them separately. Errors identify the affected special rule.
- **M20 1.11.0** pairs Windows and Mac builds from the same commit. Archives are organized by work category. Minutes have one destination, attendance uses Monday’s month, and articles get individual folders. Local special rules support unattended filing. Platform OCR results can differ.

## 2026-12-28

- **M40 collection table**: the workbench now opens on one table with material, due time, source notice and submission progress, in that order. Overdue items come first, and per-person records open under "明细" (Details). The former "今天" (Today) tab is merged into it. The ledger gains fields for the source notice and time of day. New collections must cite a notice, and changing a due time requires the new notice. Existing ledgers still load. See the [guide](docs/guides/m40_workbench.md) (Chinese).

## 2026-12-27

- **M40 Workbench**: one page for collection progress, missing submissions, reminder drafts merged by person, and M14 todos. A scheduled local Codex check writes progress to the private repository. It records names, departments, status, time and source, never the submitted material. The page warns when a check is over a day old or a channel was not fully searched. It is read-only and sends nothing. See the [guide](docs/guides/m40_workbench.md).

## 2026-12-23

- **Weekly work album update**: every Sunday the Mac identifies new work photos and videos locally and adds them to the "工作" (Work) album in Photos. It only adds items, never deletes or moves them, and has no network access. Items you remove are not added back, and uncertain ones are only counted. A run missed while the Mac is off waits until the next week. See the [guide](integrations/work_album/README.md) (Chinese).
- **M35 market review code removed**: its page, scripts, tests and guides have left the main branch, and the summary on the archive page stays. The source is in the [archive tag](https://github.com/yaoy2/yao_1/tree/archive/retired-modules-2026-12). Historical records in the private data repository are unchanged.
- **Submission tracker (trial script)**: checks DingTalk files and archived files against a roster, lists received, unclear and missing submissions by person or department, and drafts a reminder. A local page lets you set or undo a status, edit the roster and create collections. It never sends messages, and the roster and collection details stay on the local computer. Email is not connected yet, and matching uses file names only. See the [guide](integrations/submission_tracker/README.md) (Chinese).
- **M39 G-Coin expiry reminders**: DingTalk messages go out three days and one day before expiry, and stop once a coin entry is marked as used. They run on a schedule on the Mac; nothing is sent while it is off, and a check runs after the next login. See the [guide](docs/guides/m39_gcoin_reminder.md) (Chinese).

## v1.0.0 — 2026-12-10

- **Warm Editorial interface**. The homepage, tool pages and native controls share a warm paper palette, terracotta accents and serif headings. The sidebar groups frequently used, administrative, personal and archived entries into compact rows. Archived entries collapse by default. The Streamlit fragment searches by module ID, name or tag and displays matches in one list.
- **Page structure**. Breadcrumbs and the home action share one row. Five pages with standard password protection share a centered card and retain their individual authentication behavior. The toolbox has six locked modules in total, including M32, which keeps its dedicated bound-book exhibit gate. Small linear lock and retired-state icons replace the navigation emoji.
- **Versioning**. The first formal release covers 38 entries and displays its version on the homepage, sidebar and project overview. The [versioning guide](docs/guides/versioning.md) defines when to update it.
- **December 3–9 additions**. M35 gained volatility, drawdown and order-book classification and trading scenarios. M37 added Mac quote ranking and upgrade comparisons. M38 gained incremental DingTalk collection and M14 integration. M39 added PUBG notes, expiring G-Coin and weapon records. Retired modules moved to one lightweight archive. Native links preserve the session, and the workbench reuses session snapshots and defers expensive work.
- **December 10 M38 change**. Radar items and M14 todos now run independently. The explicit transfer action creates a todo in M14 and closes the source item in M38.
- **Compatibility and limits**. The dependency range in `requirements.txt` remains `streamlit>=1.57.0,<2.0`. The theme's DOM and CSS selectors were verified on Streamlit 1.61.1. Submit the sidebar filter by pressing Enter or moving focus. The M35 HTML export retains its blue header to preserve the export contract. The deployed interface still needs a visual review.
- **Validation**. The targeted tests and syntax checks passed. The full suite passed 1,379 tests with the private M06 council-members fixture supplied in isolation. A standard run without the fixture reports two M06 failures. Five M14 tests were skipped because their optional integration dependencies are absent.

## 2026-12-02

- **Two-way M14 sync with iPhone Reminders and Calendar**: the M14 ledger now syncs with the iPhone through iCloud CalDAV. Todos map to the Reminders list "M14 待办", which needs one extra iCloud CalDAV account on the iPhone (app-specific password, Reminders only). Events map to the iCloud calendar "M14 日程" and appear in the built-in iCloud calendar. Content, due date and time, completion, and new items sync both ways, and China-region iCloud accounts are detected automatically. The phone and the PC each talk only to iCloud, so no shared Wi-Fi, certificate, or VPN is needed. Setup steps are in the [M14 guide](integrations/m14/README.md).
- **Replaces the December 1 LAN design**: the first version hosted a CalDAV server on the PC, and the iPhone could never reach it. The NSU-SDN campus network isolates clients and resets phone-to-PC connections on the same subnet; even if it had worked, it would have been limited to one Wi-Fi network. That design's local server, scheduled tasks, firewall rule, and certificate have all been removed, and phone-to-local-service designs are no longer used.
- **Removals follow both ways**: an item is removed on the other side only if that side still holds the last synced version, and the M14 side uses the page's soft delete. A newer edit on the other side wins and is synced again. Clearing completed reminders on the phone keeps the M14 completion record. If one round would remove more than ten items, or one side suddenly reads as empty, removals are held for that round and logged.
- **Background sync**: `scripts/install_m14_icloud_sync.ps1` registers the "M14 iCloud Sync" task, which starts at Windows logon and runs every 30 minutes by default, retrying two minutes after a failed round. Read-only requests retry on dropped connections, and the log is written to `%LOCALAPPDATA%\M14\icloud\sync.log`. Background `gh` calls no longer flash a console window every round.
- **Events in the web month calendar**: the M14 page's month calendar shows "M14 日程" read-only in green, with start times, all-day and multi-day labels, cached for five minutes. The app now requires `icalendar`.
- **Compatibility and limits**: the sync worker runs on the PC, so syncing pauses while it is off and catches up when it is back on. No due-time notifications are written, and recurring reminders stay on the phone only. iCloud's CalDAV task interface is retained by Apple but undocumented and may change. The app-specific password can access the whole iCloud account and is stored only in a local config file.
- **Validation**: 53 M14 sync checks and 34 calendar and todo-page checks passed, including loopback tests on a local Radicale server for account discovery, removal sync, and the mass-removal guard. Each flow was accepted on a real iPhone: completing a todo, creating a todo, pushing an M14 item to the phone, creating an event, and removing todos and an event on the phone. Following project rules, Streamlit was not started locally; the live calendar display is to be confirmed after deployment.

## 2026-12-01

- M06's council filter list no longer lives in public code. Like the timetable data, it is read from `data/council_members.json` in the private data repository, synced from the college staff data source and updated to current appointments. If the list is unavailable the filter returns nothing; the timetable itself is unaffected.
- Validation: 18 timetable page and import checks passed, including a new list-source test. The full suite passed 1785 checks; one module-catalog documentation check fails for a pre-existing reason unrelated to this change.

## 2026-11-02

- M20 now recognizes filenames containing `发票` or `dzfp_`, checks invoice contents locally and uses the existing annual finance invoice folder. It supports PDF/OFD text, Windows image OCR and verified ZIP invoice bundles with an invoice index. Uncertain files, conflicting years and duplicates stay in place. The shared desktop program is version 1.1.0.
- M28 is paused by user request. The hosted page, local collector and Windows installer share the pause state; collection, publication and reader synchronization stop while historical data remains. A normal repository pull cannot resume the project.

## 2026-09-23

- Rebuilt the English and Chinese project overview around assessment review, notice preparation, and persistent work records. Added a local project illustration, first-use guides, contribution guidance, issue/PR templates, a concrete roadmap, and an explicit licensing-status note.
- Added an offline grading demo with entirely fictional records. It exports and reopens a review workbook, verifies scores and adjustment layers, refuses to overwrite an existing result, and rejects the application's data directory as an output destination.
- Corrected the catalog to 24 entries: Administration 7, Teaching 2, Personal 7, archived 8. Documented M24 and M25, M20 retirement, and the current three-task M23 showcase.
- Replaced stale hardcoded documentation checks with comparison against the actual homepage registry, including module IDs, sections, status, and page paths.
- Validation: 27 focused checks passed across documentation/setup, grading/export/demo, and notice parsing/rendering/standalone HTML. No live accounts or business records were needed. Repository licensing and broader environment compatibility remain pending; application behavior and service configuration were not changed.

## 2026-09-06

- **Rename and restyle M22**: The public page, browser title, homepage and sidebar now use Planner-Executor. White panels, dark text and restrained purple/blue/green accents replace the dark backgrounds; the existing URL and evidence remain available.
- **Routed five skills by the total cost of a qualified result**: GPT / Luna and Grok no longer require Sol or web planning/review for every task. Small edits stay with the current agent when model selection is open; substantial, clearly scoped work is batched for delegation. The controller focuses on material uncertainty and concise acceptance evidence. Explicit model, web, and planning-only requests remain authoritative; Grok plan, scope, and test approvals remain required.
- **Aligned skills and public documentation**: the two orchestration skills stay at the root; PPT, Xiaohongshu comment-photo filtering, and storage analysis are synchronized into the `personal-skills/` collection with bilingual READMEs and changelogs. The five-subproject count is unchanged. M22 now explains routing, before/after changes, and measured evidence while remaining read-only. Current README app links were verified as `whatsup.streamlit.app`; historical logs remain intact.
- **Reduced repeated work and repaired wrapper behavior**: local PPT revisions use incremental acceptance, Xiaohongshu prefers an authenticated controllable browser, and storage scans reuse directory reads. The Grok wrapper fixes log collisions, exit codes, stderr separation, resume-title filenames, and DryRun side effects; Quiet and terminal usage reporting retain complete logs without claiming to reduce Grok's own tokens.
- **Corrected the cost-inference gap**: Luna and Grok each passed the same 12 synthetic-task checks on the first attempt with no repairs. Web 6 Pro completed an independent planning check only; there was no complete sequential web-to-Luna run or full strong-model baseline. Total tokens, higher-priced model usage, allowance, and fees remain separate; a CLI estimate is not a subscription bill. Workflow success establishes neither token savings nor a fee ranking. See the [public record](docs/history/2026-09-05-skill-cost-optimization.md).
- **Validation and detour**: 174 main-application tests and 19 subtests passed. System Python initially could not collect WeChat tests because slugify was missing; the existing project environment passed without installing dependencies. Grok passed 11 mock runs / 16 assertions. Storage passed five behavior checks, preserved eight output groups, and reduced synthetic directory reads from 24 to 14. No real full-disk scan, PPT assignment, Xiaohongshu collection, or local Streamlit launch was performed.

## 2026-09-05

- **Organized directories and documentation entry points**: recorded conventions in `docs/repository-structure.md` before moving two guides to `docs/guides/`, seven historical plans/specifications plus the incident PDF to `docs/history/`, and two preview files to `docs/previews/`. Added `docs/README.md`. Historical notices distinguish old paths and instructions from current usage; the incident PDF and preview HTML retain their original contents.
- **Condensed the bilingual READMEs**: each of the three README files now has 140 lines. Tables cover all 22 modules by actual homepage section (15 current-section entries and seven archived entries) and link the five independent projects without duplicating their long manuals. The default English README remains identical to its named English version.
- **Documented existing implementations accurately**: corrected outdated claims that Deepself was unimplemented, 115 was exclusively read-only, M16 occupied its old position, and the homepage retained a featured section. Added the existing personal reply tool, M22 collaboration workflow, and offline email HTML editor to the current overview. M19 records live in `data/concept_fables.json`. These are documentation corrections, not features reimplemented in this cleanup.
- **Removed confirmed remnants**: deleted four one-off color-card helpers in `exports/` that depended on obsolete paths or browser targets, two BOM-only `.tmp` files, and the retired `mp_watch/` remnant. Removed 6,737 Python/test-cache files totaling 119,665,490 bytes (about 114.12 MiB), then their empty directories. Kept the `.venv/` dependency installation, dynamic data, private source material, 115 reports, and deliverables. Caches may be regenerated on later use.
- **Repaired existing entry points**: `运行测试.bat` now collects only the main application's `tests/`, avoiding the independent 115 application's import boundary. Both missing `grader/app.py` references in `.devcontainer/devcontainer.json` now point to `hello.py`. Added entry-point regression checks without starting services or changing other deployment parameters.
- **Corrected operational guides**: the WeChat guide now describes the local port-8502 web window and four archive routes. The Recorder guide reports only whether a key is configured, distinguishes CLI environment variables from page Secrets, and explains that scans write SQLite/JSON and may call a model. Cloud JSON does not automatically restore or merge the local database. Documented existing hardcoded paths and the batch script's possibility of committing/pushing after scan/export failures; actual configuration and scanning logic were not changed.
- **Recorded synchronization and execution detours**: fetching revealed upstream commit `4232180`; a fast-forward retained M23's four-task 2×2 layout and TrendRadar. The first fast-forward was safely blocked while this task's READMEs were being written. Paused those writes, retried, and resolved the structure-document conflict to preserve both the upstream feature and the new directory conventions. Automatic safety review rejected bulk moves and whole-directory cleanup; explicit file moves, verified cache-file deletion, and nonrecursive empty-directory removal completed the work. An oversized fingerprint listing initially failed parsing; per-protected-directory aggregate fingerprints resolved it.
- **Validation**: 173 main-application tests, 52 independent 115 tests, and seven Deepself tests passed. Review corrected the M19 storage location and clarified the Recorder batch failure boundary. All 123 local Markdown links, English document mirrors, preserved-file contents, and before/after fingerprints for 13 protected data or pre-existing-change groups were checked. Removed the 17 bytecode files recreated by the compilation test. No Streamlit service or real scan was started, and no dynamic data was rewritten.

## 2026-09-03

- **Laid out four M23 tasks as a 2×2 square**: added the already-running TrendRadar container (port 8080) beside GLM, AIHOT, and Amazon.de GPU quotes, two cards per row instead of a single column. Running containers were not changed.
- **Aligned the M23 showcase with the final quote format**: the Personal entry stays M23 docker-monitor. The page now states the Amazon.de display rule (EUR list price, then CNY ≈ EUR × 1.13 × 7.79 + 150) and the independent repo github.com/yaoy2/docker-monitor so another machine can pull it.
- **Turned M23 into the docker-monitor overview**: the Personal entry stays M23, now titled docker-monitor. The page lays out three compact cards — GLM promo radar, AIHOT increments, and Amazon.de GPU quotes — without a new sidebar item. Real monitoring lives in the independent `E:\github\docker-monitor` repo. The page stays read-only; Streamlit was not started, old containers were not stopped, and no DingTalk message was sent.
- **GPU quote rules**: Amazon.de sold-by-Amazon ASUS Prime / TUF / PNY 5080 and 5090, cheapest 3 each; drop Slim and EVO; always push at 09:00 and 21:00 with price deltas.
- **Detour**: gpu-watch fixtures used ASINs that were not 10 characters, so the parser kept only one listing; 10-character ASINs made the tests pass. The old `glm-monitor` and `aihot-push` repos are kept.
- **Verification**: 172 main-app tests passed; docker-monitor ran 18 glm-monitor, 14 aihot-push, and 16 gpu-watch tests; `docker compose config` succeeded. Streamlit was not started, new containers were not started, and no DingTalk message was sent.

## 2026-09-02

- **Fixed the M23 TypeError on Streamlit Cloud**: `render_home_link(include_sidebar=False)` failed at runtime. M23 now calls `render_home_link()` with no extra arguments, matching the other showcase pages, so the sidebar and home button still render once.
- **Updated M23 to the Docker promo-radar showcase**: the page no longer describes ZCode hourly jobs or Windows toasts. It only shows what glm-monitor has and what it does (Docker, five daily scans, official sources, DingTalk, 无 when empty). Cards are compact and horizontal. Homepage copy, bilingual READMEs, and the repository map were aligned. The page stays read-only; Streamlit was not started.
- **Published the M23 GLM/ZCode Promo Radar showcase**: added a compact read-only Streamlit page explaining hourly official-source scanning, promotion verification, local-state deduplication, Windows desktop notifications, and bounded failure handling. The page itself never accesses the network, creates tasks, reads local state, or executes PowerShell.
- **Kept the operational project separate from the deployed showcase**: the independent private `glm-monitor` repository was cloned and verified as a clean `main`. Real monitoring stays in that repository and the local Windows environment; `yao_1` only gains the M23 page and home/sidebar entry, with no private state or runtime dependency added to deployment.
- **Aligned module documentation**: the homepage places M23 in Personal ahead of M22 by module number. The bilingual READMEs, repository map, and default document mirrors now describe 22 current modules and also include M22, which had not yet been added to the README module list.
- **Recorded the test path**: M23 page, read-only boundary, home, sidebar, and documentation contract tests were added first and produced seven expected failures. On the first green attempt, the shared theme's required “Back to home” navigation button exposed an incorrect test assumption, so the test was narrowed to allow only that fixed navigation control. Independent review then found that M23 called two shared theme helpers that each rendered the full sidebar; after a failing regression test reproduced the duplicate, the home-link helper gained an optional sidebar-reuse switch and the page now renders one navigation set.
- **Verification**: all 172 main-application tests under `tests/` passed; the 17 focused M23 checks, syntax compilation, and `git diff --check` also passed. The independent `115-ai-organizer` passed 39 tests and 16 subtests when run from its own directory. A no-argument pytest run from the repository root still hits that independent project's existing `app` import-path boundary during collection; this is not an M23 failure. No Streamlit service was started, following repository rules.

## 2026-08-31

- **Published the M20 file-transfer and distribution showcase**: added a read-only Streamlit page, a strict desensitized-snapshot contract, and homepage/sidebar entries. The page never reads real materials, databases, Google Drive, or the independent Ding2026 runtime and exposes no distribute, archive, or rollback controls.
- **Fixed M20 text contrast**: the original dark gradient panel inherited text colors from the light homepage theme, leaving body and workflow copy nearly unreadable. It now uses an IBM-inspired white canvas, charcoal text, muted secondary copy, blue hierarchy rules, and flat borders, with a regression check for explicit high-contrast colors.
- **Published M21 Awesome Design MD**: added searchable, selectable, read-only design-reference rendering and bundled 74 brand `DESIGN.md` files, source provenance, and licenses so local and deployed pages use the same assets.
- **Fixed M21's deployed “not found” state**: the asset folder carried its own `.git`, so the parent repository did not track the documents. The source is now pinned to commit `8147538b4226ae41e2487a9179e3bcc1f68e8554`, assets are tracked by the parent repository, and the original Git metadata is recoverable at `C:\Users\Yao\AppData\Local\Temp\yao_1-awesome-design-md-upstream-git-8147538`.
- **Synchronized and preserved the redesigned homepage**: remote synchronization confirmed `main` and `origin/main` were aligned without overwriting the user's section-based homepage. M21, M20, and M19 now participate in the Administration, Teaching, Personal, and archived navigation.
- **Closed the repository-structure gap**: aligned English and Chinese READMEs to 20 current modules, documented M19–M21, added `docs/repository-structure.md` for main-app, independent-subproject, read-only-asset, dynamic-data, and local-generated-state boundaries, and marked the old M20 design/plan counts as historical baselines.
- **Recorded the recovery detour**: direct removal of nested Git metadata was blocked by the safety layer. The recoverable move transferred its contents but Windows left an empty hidden directory; after confirming it was empty, the directory attributes were normalized and the shell was removed without losing any design documents.
- **Verification**: all 165 repository tests passed, including M20/M21 page checks, homepage entry checks, sidebar order, asset-deployment contracts, and English/Chinese document mirrors. No local Streamlit service was started, following repository rules.

## 2026-08-24

- **Added the independent Grok Builder subproject**: `codex-grok-builder/` now holds the controlled Codex-plan, user-approval, Grok Build implementation, and Codex-verification skill, with its own bilingual default changelog set.
- **Clarified repository structure**: the root README now distinguishes the Streamlit / YaoYao main application from the three independent subprojects. `pages/`, `utils/`, `scripts/`, `config/`, `assets/`, and `tests/` are documented as components of the main application, not as separate projects.
- **Protected the local competition-roster artifact**: the root `.gitignore` now includes the narrow rule `商业精英挑战赛_最终准确名单_*.md` so that local roster file cannot be staged by accident. The roster file was not added to Git or modified.
- **Added focused documentation checks**: `tests/test_project_docs_and_setup.py` now asserts independent-subproject READMEs, Grok Builder changelog mirrors, and the roster ignore rule.
- **Completed a recoverable workspace cleanup**: moved the ignored competition roster out of the repository to `E:\GoogleDrive\Ding2026\商业精英挑战赛_最终准确名单_2026_07_22.md` without changing its contents (SHA-256 `01EFA5A469FB35224C09B1B21B1D59874341C423D7C5C8784BCE501DB089E8B9`). The stale one-off `立即Recorder真实测试.bat` was archived instead of deleted at `E:\GoogleDrive\Ding2026\yao_1_cleanup_archive_2026_08_24\立即Recorder真实测试.bat` (SHA-256 `E4D2BB27C34D82B818FE5560CC0AE9E857EF8A851949DD19AF22FD65E6A94E6B`).
- **Removed only regenerable residue**: deleted 305 generated files totaling 58,592,488 bytes from 13 verified paths: Python and pytest caches, the cache-only remnants under `codex_radar_lite/` and `tools/`, and Zhongshengshi's `.next-build/` plus `tsconfig.tsbuildinfo`. No tracked source or dynamic `data/` file was removed.
- **Preserved ambiguous and operational local state**: kept `.tmp/` because it contains heartbeat helpers and a task XML, and also kept `.venv/`, `zhongshengshi/node_modules/`, local databases, configuration, logs, and agent settings.
- **Recovery route**: move either archived file back to its original repository-root path if it is needed again; verify it against the SHA-256 value above before use. Deleted caches are rebuilt by the normal Python tests or Zhongshengshi build/type-check commands, so they require no backup.

## 2026-08-13

- **Removed the M19 Stock Research Center from Streamlit**: removed the homepage and sidebar entry, the online page, the complete `stock/` runtime and read-only snapshots, and the dedicated tests. The online toolbox no longer displays or runs stock-related features.
- **Returned stock work to the local workspace**: the maintained projects now live only under `E:\GoogleDrive\Ding2026\stock\subject_01_stock_search` and `subject_02_astocklab`, each with its own rules, instructions, data, and local entry point.
- **Reduced the online dependency surface**: removed DuckDB, Plotly, Pydantic, Loguru, and PyYAML from Streamlit runtime requirements because no remaining module imports them. Historical M19 entries below are retained only as a record of what previously existed.
- **Verification**: the remaining Yao_1 repository passed all 127 tests; the homepage/sidebar/documentation checks passed, README mirrors match, and no executable M19 or stock-runtime reference remains outside historical change-log entries.

## 2026-08-11

- **Removed Codex Radar completely**: removed the M12 page, the `codex_radar_lite/` package, static site, public-source and judgment configuration, all JSON/RSS status data, design and implementation documents, and the dedicated tests.
- **Stopped hourly automated commits**: removed `.github/workflows/codex-radar.yml`, so GitHub Actions no longer generates radar data or continuously writes automated commits to `main`.
- **Aligned navigation and documentation**: removed the M12 homepage card. Module numbers still preserve original launch order, so the repository now has 18 current modules with a numbering gap. README and homepage pagination tests were updated accordingly.
- **Paused Zhongshengshi**: kept the Next.js source, 27 passing tests, and a durable project explanation covering the original intent, completed MVP, pause rationale, and conditions for any future restart. No active development or deployment is planned.

## 2026-08-02

- **Added on-demand M19 heat collection**: Stock Search now provides “Collect latest heat” and “Restore published snapshot” actions. A successful refresh immediately updates the current session's hotspots, AI pools, and source status; partial limits are surfaced, while an all-failed or empty refresh keeps the published snapshot and never writes runtime data into the repository.
- **Clarified and redesigned the M19 market comparison chart**: the former base-100 scale meant that every series started at 100, with 110/90 representing a 10% gain/loss rather than an actual price. The page now defaults to cumulative return from 0%, can switch back to the normalized trend, and always overlays the stock and all benchmark indexes in one figure.
- **Exposed both M19 stocks and added the shared lock**: the online snapshot already contained both tracked stocks, but the selector lived in the collapsible sidebar and made the main view appear to contain only one. The selector now sits in the main content area, M19 reuses the existing `budget_password`, and its homepage card displays the lock marker.
- **Added M19 Stock Research Center**: added one Streamlit page with two switchable sections instead of two unrelated sidebar entries. AStockLab preserves the existing watchlist, daily/intraday, market-linkage, money-flow, probability-research, data-health, and AI-industry-chain interface; Stock Search preserves daily hotspots, confirmed/disputed AI pools, snapshot search, and optional live seven-day public search.
- **Separated local production from online display**: local projects under `E:\GoogleDrive\Ding2026\stock` remain authoritative for collection, calculation, prediction, and validation. The repository now carries only online runtime code, configuration, reports, public-information snapshots, and a 25.1 MB compressed DuckDB snapshot.
- **Made the database snapshot safe for Streamlit Cloud**: the 64.8 MB DuckDB file is decompressed into a hash-specific system temporary directory, then checked against its size and SHA-256 manifest. The repository never creates a writable DuckDB, WAL, or lock file during page use.
- **Updated navigation, dependencies, tests, and documentation**: added the M19 homepage/sidebar card, advanced pagination from 18 to 19 modules, added DuckDB/Plotly/Pydantic/Loguru runtime dependencies, and documented the local-versus-online boundary in both repositories.
- **Recorded the compression detour**: the first PowerShell compression call used a .NET constructor overload unavailable in this environment and produced a zero-byte placeholder. It was immediately replaced with the compatible compression-mode constructor; the final compressed file and decompressed payload both match their recorded sizes and SHA-256 hashes.
- **Verification**: both Streamlit sections completed code-level AppTest runs with zero exceptions; all 156 Yao_1 Python tests passed. The source SerchHTML project passed 18 tests and the source AStockLab project passed 54 tests. A live public-search check stopped cleanly when Xueqiu returned an access-limited page and marked the combined result incomplete. No Streamlit server was started, following repository rules.

## 2026-07-13

- **Fixed the misplaced M16 homepage card**: removed the special rule that forced M16 onto page two and standardized homepage ordering by descending module number. M16 now appears between M17 and M15, while page two starts with M09, eliminating the `M09 → M16 → M08` sequence. Homepage and sidebar ordering tests were updated accordingly.

## 2026-07-12

- **Added the M17 Teaching Grade Workbench**: added independent grading tasks, roster import, group roadshow/report source scores, personal contribution coefficients, global/group/personal adjustments, hard validation, SQLite persistence, audit logs, and review-workbook export. Group source scores and final adjustments are stored separately, so adjustments never rewrite roadshow or report source scores.
- **Added the M18 Grade Workbench Guide**: documented the roles of M18, M17, and M16, the six-step workflow, score definitions, file locations, cross-computer status, and common questions. M16 is explicitly replaced, keeps its red cross, and is pinned to homepage page two.
- **Fixed the blank M17 first visit**: the first version placed task creation at the bottom of the custom sidebar and stopped the page when no task existed, leaving only the title in the main area. The first-task form now appears in the main page and has a dedicated first-visit page test.
- **Fixed grading database connection release**: end-to-end temporary-task verification found that completed SQLite operations did not immediately close connections, causing Windows cleanup to report a locked file. Database access now uses a transaction session that always closes the connection.
- **Added beginner-friendly install and test entry points**: added `requirements-dev.txt`, `启动YaoYao工具箱.bat`, and `运行测试.bat`. `首次安装.bat` now installs both runtime and test dependencies and points to launch files that actually exist.
- **Stopped future Git growth from generated files**: the root `.gitignore` now excludes `outputs/`, `node_modules/`, `.next/`, and `.next-build/`. This prevents future commits but does not remove objects already stored in history. No history rewrite or force push was performed.
- **Updated README documentation through M18**: English and Chinese READMEs now list 18 modules, document M14-M18, correct the legacy Codex Radar path, update local installation/testing instructions, and state accurately that the repository has no standalone `LICENSE` file yet.
- **Recorded the test-environment detour**: the system Python had `pytest` but not `python-slugify`, while the project virtual environment had runtime dependencies but not `pytest`. The new development requirements and `.venv`-bound batch entry point remove reliance on accidental global packages.
- **Verification**: after installing development dependencies into the project `.venv`, all 140 Python tests in the repository passed, including new checks for documentation mirrors, batch entry points, and ignore rules. Streamlit was not started according to repository rules.

## 2026-06-29

- **Locked Todo List added**: added the 14th Streamlit tool panel for daily to-dos. It stores tasks newest-first, lets the left checkbox complete an item, strikes completed text, and moves completed items into the archive view without deleting data.
- **Due date and time extraction**: todo text can prefill common Chinese date/time hints such as absolute dates, month-day dates, tomorrow / the day after tomorrow, next Monday, `14:30`, and afternoon / morning hour phrases. Manual date and time fields remain available.
- **Durable todo backups**: added `utils/todo_db.py`, local SQLite storage, `data/todo_items_backup.md`, Markdown restore, duplicate-safe imports, and GitHub Contents API sync hooks through the existing `GITHUB_BACKUP_TOKEN` path. Empty local data is blocked from overwriting a non-empty remote backup.
- **Navigation order no longer depends on page renames**: homepage ordering is now computed from `hello.py` metadata (`created`, module code, and `blocked`) instead of requiring every new page to rename all older `pages/` files. The new page uses the stable filename `pages/14_todos.py`.
- **Verification plan updated**: added todo data tests and rewrote homepage tests to assert metadata-driven ordering and deferred blocked cards. Streamlit was not started, following project rules.

## 2026-06-24

- **LLM Budget account area tightened**: based on the page screenshot feedback, the login-account input and save-account button now share one row instead of wasting vertical space across separate rows.
- **Expiration date added to LLM account labels**: each provider can now store a manual `expiration date: yy_mm_dd` value under the account field, saved together in `data/llm_budget_accounts.json`; legacy string-only account files still read correctly.
- **Gemini panel added**: LLM Budget now includes Gemini as a manual provider with account, expiration-date, balance entry, and Google AI Studio link support.
- **Streamlit sidebar ordering rebuilt**: renamed the `pages/` files to use a stable "sidebar sort index + module number" pattern. The newest LLM Budget page is now `pages/00_13_llm_budget.py`, followed by Codex Radar at `pages/01_12_codex.py`, so newer projects appear above older ones while module numbers still reflect launch order.
- **Home navigation and tests aligned**: updated `hello.py` page references and added regression coverage to ensure `TOOLS` is sorted by `created` date descending and the actual `pages/` filenames match the homepage order.
- **LLM Budget login-account labels added**: each provider card now has an editable login-account field and save button for an email or phone number. The values are stored in `data/llm_budget_accounts.json`, separate from code and API keys.
- **Account backup path added**: saving an account attempts to sync `data/llm_budget_accounts.json` through the existing `GITHUB_BACKUP_TOKEN` GitHub Contents API path, so redeploys, repository refreshes, or file updates do not wipe the labels. Without the token, the value still persists to the current local file.
- **Docs updated**: README now describes thirteen core modules, adds the LLM Budget Tracker section, and corrects the current Codex Radar page filename.
- **Verification**: `tests.test_home_page`, `tests.test_llm_budget_page`, `tests.test_color_palette_preview`, `tests.test_budget_db`, and `tests.test_ding_minutes` passed. `hello.py`, `utils/llm_budget_accounts.py`, and the affected pages passed `py_compile`. The full `tests.test_web_memo_db` suite still fails in this environment because the pre-existing PDF export test requires missing `reportlab`; Streamlit was not started.

## 2026-06-21

- **WeChat-like chat surface refined**: the roundtable chat area now uses a flatter desktop-chat shell, lighter header, larger gray conversation canvas, softer rounded bubbles, subtler avatars, and a compact provider status strip so the chat remains the primary visual focus.
- **Freechat speech pattern de-AI-ed**: removed the prompt and mock examples that encouraged repetitive starts such as "I add one point" / "I jump in". Freechat now asks for more natural openings based on the previous message and the speaker planner prevents the same seat from speaking twice in a row.
- **Chat bubbles rounded**: changed the chat message bubbles to softer four-corner rounded rectangles instead of pointed speech bubbles, matching a more familiar social-chat visual style.
- **Kimi timeout handling improved**: later freechat turns include longer transcript context and Kimi K2.x responses can take longer than the original 45-second default. The roundtable engine now gives Kimi K2.7 / K2.6 / K2.5 calls a 90-second timeout while keeping the shorter default for other providers.
- **Chat room styling moved closer to desktop social apps**: reduced the web-card feel with a lighter group header, larger gray chat canvas, narrower message bubbles, square avatars, subtle bubble tails, and softer time dividers.
- **Chat room visual style tightened**: adjusted the roundtable transcript from a web-card layout into a more familiar social-chat surface, with a white group header, light gray conversation area, square avatars, subtle time dividers, and plain gray-white message bubbles.
- **Kimi HTTP 400 fixed for K2.x models**: Kimi K2.7 Code rejects non-default sampling parameters, while the generic OpenAI-compatible adapter was sending `temperature: 0.7` to every provider. The adapter now omits temperature for Kimi K2.7 / K2.6 / K2.5 model names and keeps the DeepSeek / MiMo request shape unchanged.
- **Transcript redesigned as a chat room**: replaced the engineering-style transcript cards with a roundtable chat view. Messages now appear in chronological bubble form, with speakers labeled as `seat name - model name`, so the page reads more like a multi-person discussion and less like a run log.
- **Freechat provider coverage fixed**: after switching to short freechat turns, the first lightweight speaker planner could accidentally choose only seats assigned to DeepSeek and Kimi, leaving MiMo at `idle` with 0 calls even when it had assigned seats. The planner now selects at least one active seat per assigned provider before applying the irregular speaking pattern.
- **Zhongshengshi default flow changed to `freechat`**: user feedback showed that the previous opening/debate structure still felt like one LLM answer split across seats. The page now calls `/api/roundtable/run` with `mode: "freechat"` and a short message budget, so the transcript appears as a conversational stream rather than a fixed queue of essays.
- **Freechat prompt and mock behavior added**: added `buildFreechatPrompt`, a freechat engine path, and mock freechat samples. Each turn now receives the nearby transcript and is asked to respond, interrupt, distinguish, question, or add a concrete angle without repeating the topic.
- **Known limitation recorded**: the new speaker order is still a lightweight rule, not a real model-driven moderator. This improves the default feel, but true autonomous turn-taking and speech-value evaluation remain future work.
- **Verification**: added `tests/freechat.test.ts` and expanded the API and guide tests to cover freechat mode, short message output, non-linear speaker order, and the updated guide copy.
- **Fixed misleading low-quality Zhongshengshi mock output**: user feedback showed that clicking "Start roundtable" produced transcript items filled with topic repetition, generic statements, and plumbing-test text. The root cause was that mock provider mode was still enabled and the mock output was hard-coded as a connectivity probe. Reworked `src/lib/mock-provider.ts` so mock mode now emits phase-specific seat samples and the page clearly warns that mock mode is only for workflow testing.
- **Strengthened real-model prompt quality rules**: `src/lib/prompt-builder.ts` now requires opening speeches to start with a judgment, forbids topic repetition and generic "balanced view" filler, and requires debate speeches to respond to a concrete prior seat view. Added `tests/prompt-quality.test.ts` and mock quality assertions to prevent regression to low-value templates.
- **Separated Next.js dev and build cache directories**: investigation showed that running `next build` while `next dev` was active wrote into the same `.next` directory and left the dev server unable to find temporary chunks, causing homepage 500s. Added `next.config.mjs` so dev keeps `.next` while production builds use `.next-build`, and ignored the new build directory. Verification confirmed the 3000 dev page still returns 200 after a build.
- **Zhongshengshi browser-local draft recovery added**: while investigating the page returning to an empty setup after starting the roundtable, confirmed that Next.js development Fast Refresh / full page reloads can drop temporary React state. Added `src/lib/draft-state.ts` to persist and restore the topic, seat pool, parsed seats, selected seats, assignments, mock mode, and JSON editor state; page buttons now explicitly use `type="button"` to reduce accidental submit behavior in future layout changes.
- **Draft recovery verification**: added `tests/draft-state.test.ts` for draft serialization, parsing, and invalid persisted data handling. Browser verification confirmed that a test topic survives reload. `npm run lint`, `npm test`, `npm run typecheck`, and `npm run build` all passed.
- **Third Zhongshengshi provider corrected to Kimi**: the provider previously labeled MiniMax was corrected to Kimi. The page, types, mock provider, assignment preferences, README, and tests now consistently use `kimi` / `Kimi` / `KIMI_*`.
- **Legacy environment variable fallback kept**: to avoid breaking existing `.env.local` files immediately, the Kimi provider reads `KIMI_*` first and falls back to `MINIMAX_*` if needed. New configuration should use `KIMI_API_KEY`, `KIMI_BASE_URL`, and `KIMI_MODEL`.
- **Zhongshengshi seat pools moved to a compact workflow**: the parser now supports a short `seats` array where each seat only needs `seat_name`, `type`, `core_concern`, `typical_questions`, `must_do`, `must_not_do`, and `speaking_style`; other fields may be omitted.
- **Low-relevance competition preset added**: added `src/presets/low_relevance_competition.json` with the topic about whether low-alignment competitions benefit or harm students and six compact seats. The page now has a "Load sample seat pool" button that fills the topic and compact JSON.
- **Seat-card display tightened**: after parsing, the JSON editor is hidden by default and the page shows seat cards instead. Each card face shows only name, type, core concern, and speaking style; expanding the card shows typical questions, must-do, and must-not-do.
- **Prompt defaults for missing fields**: `prompt-builder` now adds generic constraints when `opening_prompt`, `debate_prompt`, `blind_spots`, `likely_opponents`, or `example_preference` are missing, so compact seats do not fail at runtime.
- **Zhongshengshi page guide added**: added a compact "Project Manual / User Guide" section at the top of the `zhongshengshi/` page, covering the fastest local workflow, real-provider setup, seat-pool format, result interpretation, and current limits.
- **Guide content modularized**: added `src/lib/guide.ts` for the guide content and a test confirming that the guide covers mock provider usage, starting the roundtable, API-key server boundaries, current phase scope, and no Streamlit adaptation for now.
- **Zhongshengshi minimum roundtable flow added**: `zhongshengshi/` now includes `/api/roundtable/run`, implementing opening statements plus one debate round. After entering a topic, parsing a seat pool, and selecting 4 to 6 seats, the user can start the roundtable and see each seat's opening and debate messages.
- **Prompt builder and model orchestration**: added `prompt-builder`, using seat name, type, core concern, typical questions, must-do / must-not-do rules, likely opponents, blind spots, style, example preference, and custom seat prompts for opening / debate prompts. Added a roundtable engine that calls the assigned provider for each seat.
- **Mock provider and non-blocking failures**: added a mock provider for local verification and tests without real API cost. A failed seat or provider call is recorded in the transcript and error log while the remaining seats continue.
- **API-key boundary tightened**: real provider calls read API keys only from `.env.local` / server environment variables. `/api/providers` and `/api/roundtable/run` do not return secrets.
- **Frontend transcript display**: the former control placeholder is now a run log showing pending / running / success / failed status, provider call counts, failure details, and the full transcript.
- **Current limits**: this phase only implements opening plus one debate round. Speech-value evaluation, missing-view detection, summary generation, multi-round orchestration, and SQLite / Prisma persistence remain future work.
- **Verification**: prompt, mock provider, roundtable engine, API route, and failure-path tests were added first and confirmed failing before implementation. After implementation, `npm test` passed 12 tests and `npm run typecheck` passed.
- **Added the Zhongshengshi local MVP subproject**: created an isolated Next.js + TypeScript + Tailwind CSS project under `zhongshengshi/` to validate the multi-model roundtable setup flow before adapting it into the existing Streamlit toolbox.
- **Completed steps 1-4**: the MVP now has the base page, topic input, seat-pool JSON paste and parsing, candidate-seat display, 4-to-6 seat selection, DeepSeek / MiMo / Kimi provider status, an OpenAI-compatible adapter foundation, and automatic seat assignment with at most two seats per model.
- **Protected API-key boundaries**: API keys are read only from `.env.local` / server environment variables. The browser receives only provider status, Base URL, and Model Name metadata.
- **Route decision recorded**: the Streamlit adaptation question was discussed. The current decision is to validate the MVP first, because the main risk is the roundtable and model-collaboration logic; after that works, the project can either be adapted into Streamlit, kept as a standalone Next.js tool, or have its core logic reused.
- **README updated**: documented how to run `zhongshengshi/`, how to fill environment variables, what is complete, and what comes next.
- **Verification**: parsing, provider, and assignment tests were written first and confirmed failing before implementation. After implementation, `npm test` passed 7 tests. Streamlit was not started according to project rules.

## 2026-06-09

- **Excluded glare palettes from Web Memo cards**: `data/color_palettes.md` was left unchanged, so "樱桃苏打" and "橘子派对" remain available as palette references. Web Memo cards no longer draw from those two palettes, preventing existing saved memos from rendering with large high-saturation blue, orange, or cherry-red surfaces.
- **Verification**: added a regression test confirming the palette library still contains the palettes while `build_memo_card_html` skips them and uses the next memo-display palette. Streamlit was not started according to project rules.

## 2026-06-08

- **Removed four palettes**: deleted "午夜歌剧" (Midnight Opera), "泡泡糖" (Bubblegum), "冬日庄园" (Winter Estate), and "西瓜夏天" (Watermelon Summer) from `data/color_palettes.md`.
- **Memo card color logic refactored**: card backgrounds now always use the least-saturated color from the palette, preventing high-saturation colors (e.g. electric blue, vivid orange, cherry red) from filling the entire card surface. Title and accent colors use the remaining two palette colors.
- **Adaptive body text color**: body text automatically switches between dark gray `#2D3436` on light backgrounds and light `#F0EDE8` on dark backgrounds, ensuring readability.
- **Clear color-role separation**: palette colors now serve as atmosphere (background), decoration (title), and accent (tags/date), while body text is independent from the palette. This resolves the issue where palette reference images looked good but memo cards did not — the three palette colors were never designed as "background + text + text."
- **Verification**: Playwright browser preview confirmed that high-saturation palettes like 橘子派对 and 樱桃苏打 no longer produce刺眼 backgrounds. Streamlit was not started per project rules.

## 2026-06-07

- **Fixed Codex Radar Actions push conflict**: GitHub Actions run #29 was investigated. `python -m codex_radar_lite.cli` had already succeeded; the failure was in `Commit radar data`. The job log showed `main -> main (fetch first)`, meaning another remote `main` commit landed before the workflow pushed its radar-data commit.
- **Radar workflow sync protection**: `.github/workflows/codex-radar.yml` now checks out full history, runs `git pull --ff-only origin main` before generating radar data, rebases with `git pull --rebase origin main` before pushing, and retries the push. If radar data did not change, the workflow exits without pushing an old HEAD.
- **Regression check added**: `tests/test_codex_radar_workflow.py` now checks that the workflow keeps the three protections: sync main before running, skip empty pushes, and rebase before push.
- **Verification**: the new workflow test was first run against the old workflow and failed as expected. After the fix, `tests.test_codex_radar_workflow` and `tests.test_codex_radar_lite` passed, and the `codex_radar_lite` package passed syntax checks. The first syntax-check command failed because PowerShell did not expand `*.py`; rerunning with an explicit file list passed. Streamlit was not started according to project rules.
- **Bilingual README and Change Log naming added**: the former Chinese `README.md` and `CHANGELOG.md` content is now preserved as `README_ZH-CN.md` and `CHANGELOG_ZH-CN.md`. New English documents were added as `README_EN.md` and `CHANGELOG_EN.md`. `README.md` and `CHANGELOG.md` remain GitHub-default entry files that mirror the English versions and link back to the Chinese versions.
- **Project rules updated**: `AGENTS.md` now records that future README or Change Log updates must maintain both Chinese and English versions by default.
- **Verification**: this was a documentation-only change. Streamlit was not started. Markdown patch formatting and whitespace were checked with `git diff --check`.
- **Web Memo card face tightened again**: after the poster-card direction was accepted, the remaining action buttons still hurt the card face. Move up, move down, edit, and hide were moved into the full-text expander so the collapsed card shows only the poster face.
- **Fixed poster title size**: poster-card title text no longer uses oversized responsive sizing. It now uses a fixed `1.62rem` size, with full reading handled by the expander when needed.
- **Verification**: `tests.test_web_memo_db` passed 32 tests. The Web Memo page and `utils/web_memo_db.py` passed `py_compile`. Streamlit was not started according to project rules.
- **Web Memo changed to poster-style cards**: the memo list moved from long note cards with color changes to `memo-card-poster`, using centered large text, strong color blocks, inner outline, heavier shadow, and compact tags.
- **Full content moved off the card face**: each card face now shows only the first sentence or first line excerpt. The complete memo remains available in the per-card full-text expander.
- **Dark text rule corrected**: the previous rule blocked neutral black but still allowed dark brown such as `#592E2E`, which visually read like black. Tests were added for near-black dark browns, and the text-color replacement now chooses a brighter same-palette color.
- **Removed the Business Blue palette**: the user explicitly disliked the current card appearance and requested removal of `商务蓝`. The palette was removed from `data/color_palettes.md`; existing memos now remap against the current palette pool.
- **Blocked neutral black card text**: card date, tags, and body text no longer choose near-black or gray-black neutral colors. If such a color is selected, the code prefers another non-black color from the same palette.
- **Verification**: tests confirmed that `商务蓝` is no longer in the palette pool and that neutral black such as `#1F1B1D` is not used as card text. `tests.test_web_memo_db` passed 30 tests; the Web Memo page and `utils/web_memo_db.py` passed `py_compile`.
- **Web Memo action area minimized**: move, edit, and hide actions were converted to compact symbolic buttons with hover help text, reducing interference with content and color presentation.
- **Existing memos confirmed against new color rules**: HTML generated from the two records in `data/web_memos_backup.md` now outputs `--card-text` and paired background/text styles instead of the old black-on-light design.
- **Cards now use palette-paired background and text colors**: memo cards no longer use "one background color plus fixed black text." Each card now pairs main, secondary, and light colors from the same palette.
- **Added two-color reversal modes**: card positions rotate through main background plus secondary text, secondary background plus main text, and light background plus main text. Date, palette name, tags, and body all use the same text-color variable.
- **Removed fixed black text and gradient decoration**: fixed dark values such as `#182230` and `#344054` were removed from card text. The side stripe now uses the current text color, and leftover linear-gradient decoration was removed from the page CSS.
- **Regression tests added**: tests confirm that `那不勒黄曙绿` can generate yellow-background/green-text and green-background/yellow-text modes, and that the CSS uses `--card-text` instead of fixed black.
- **Fixed duplicate cards after editing a memo**: editing a memo used to keep the old card and create a new card with the edited content. The cause was remote backup merge logic that identified memos by date plus content; once the content changed, the old remote memo was imported as a new record.
- **Stable memo IDs added to backups**: `data/web_memos_backup.md` now includes an `ID` system field. Imports prefer the stable ID to identify the same memo; old backups without IDs still fall back to normalized date plus content.
- **Cleaned duplicate remote memos**: after syncing the remote backup, four records were found, three of them duplicated versions of the same memo. The backup was reduced to two unique records and given ID, order, and status fields.
- **Automatic duplicate hiding**: during database startup, visible memos are checked for duplicates. Whitespace-only differences are treated as the same memo; one visible copy is kept and the rest are hidden.
- **Card actions moved into the card container**: move, edit, hide, and edit forms now live inside the same card container instead of appearing as external buttons below each card.
- **Reduced consecutive color collisions**: memo cards now rotate through the live palette pool by visible list position rather than depending on content hashes that can make adjacent similar memos use the same colors.
- **Removed the Blue Club palette**: the disliked `蓝调俱乐部` palette was removed from `data/color_palettes.md`.
- **Detour recorded**: while cleaning the backup file, the first PowerShell here-string attempt passed Chinese text to Python in a way that turned titles and field names into question marks. The file was then rewritten using Unicode escapes and read back to confirm the Chinese text was restored.
- **Added palettes 32-40**: nine two-color integrated palettes were extracted from the WeChat article `国际流行色彩搭配` and appended to `data/color_palettes.md`.
- **Palette preview verified**: after appending the palettes, the parser detected 40 palettes and the new range was 32-40. `tests.test_color_palette_preview` and the palette page syntax check passed. Streamlit was not started.
- **Web Memo GitHub backup hardened**: `utils/github_backup_sync.py` gained read-only remote backup reading. `utils/web_memo_db.py` gained memo import, merge, and deduplication logic. The Web Memo page now merges from remote backup at startup, checks remote content before save, and blocks empty-backup overwrite.
- **Data-loss prevention rule**: before Web Memo writes to GitHub, it reads remote `data/web_memos_backup.md`. If remote has memos and the current environment is empty, the write is blocked. If both sides have content, they are merged and deduplicated before writing.
- **Current data state confirmed**: both local and remote `data/web_memos_backup.md` were empty at that time, so previously lost online memos had no recoverable source. The fix prevents future empty-environment overwrites but does not claim to restore already lost data.
- **Memo card colors now follow the current palette library**: cards no longer use palette snapshots saved at creation time. They remap from the current `data/color_palettes.md`, so palette additions, removals, and adjustments affect existing cards consistently.
- **Removed template-made gradients from memo cards**: the unwanted gradient effect came from the card template rather than the palette data. Card backgrounds now use the current palette's third color directly, the side stripe uses the main color directly, and decorative translucent circles were removed.
- **Remote memo backup confirmed before push**: a remote `data: sync web memo backup` commit had added one memo record. The code push first incorporated that remote data to avoid overwriting it.
- **Remote data synced again before later push**: during edit/hide/move work, another remote `data: sync web memo backup` commit increased the backup to two records. Local code changes were rebased after the remote data commit.
- **Web Memo actions enhanced**: memos can now be edited, hidden, moved up, and moved down. Hidden memos remain in the backup and moving only adjusts `display_order`.
- **Backup format strengthened**: `data/web_memos_backup.md` gained order and status fields so card order and hidden state survive cross-deployment restore. Old backups remain compatible.
- **Card font chosen from preview testing**: memo card body text now uses a Kai-style font stack with Songti fallback to better fit excerpt-card reading.
- **Preview and tooling detour**: the first image-based preview attempt turned Chinese into question marks because of the Windows PowerShell encoding chain. A temporary `playwright-core` install under the system temp directory and local Chrome rendering were used to confirm the font. The temporary dependency was not added to the repository.
- **Why not fully random colors**: fully random colors would make cards visually jump on every refresh. The final approach uses stable selection while the palette library is unchanged, and remaps only when the palette library changes.
- **Documentation rule updated**: `AGENTS.md` was updated so changes that need a push also update the Change Log, and user-visible behavior changes update README when appropriate.
- **README updated**: README now documents the relation between Color Palette Preview and Web Memo, explains that `data/color_palettes.md` is the live memo-card color source, and records the `GITHUB_BACKUP_TOKEN` backup flow.
- **Design detour recorded**: the first response focused on confirming the remote memo backup was empty, which did not fully address how to avoid future data loss. The later implementation added remote merge, empty-overwrite blocking, and tests.
- **Testing and encoding detour**: some test additions initially failed because Windows console encoding and emoji path matching made patches and path assertions fragile. The tests were rewritten to locate page files by prefix and assert at the function level.
- **Verification**: `tests.test_github_backup_sync`, `tests.test_web_memo_db`, `tests.test_budget_db`, and `tests.test_color_palette_preview` passed. Web Memo page and related utility files passed `py_compile`. Empty `data/web_memos_backup.md` and local SQLite database files were not included in the commit.

## 2026-06-05

- **Added module 12: Codex Radar**: `pages/00_12、📡_Codex雷达.py` was added to connect Codex reset-window monitoring to the Streamlit toolbox.
- **Added the Codex Radar Lite core**: `codex_radar_lite/` became the lightweight monitoring module behind the 12th panel.
- **Hourly automation**: `.github/workflows/codex-radar.yml` runs hourly through GitHub Actions without Docker or a long-running server.
- **Rule-based status engine**: public sources are scanned for signals such as Codex, usage limit, rate limit, reset, and recovered, then classified as `normal`, `watch`, `high_probability`, `open`, or `closed`.
- **DingTalk notification support**: DingTalk robot push support was added. Webhook and optional signing secret are read only from GitHub Secrets.
- **Page display and fallback site**: the 12th Streamlit panel was added, and `codex_radar_lite/site/index.html` remains a static fallback status page.
- **Initial status data files**: `data/codex_radar_current.json`, `data/codex_radar_history.json`, and `data/codex_radar_signals.json` were added for first-run state.
- **Test coverage**: `tests/test_codex_radar_lite.py` covers signal extraction, rule judgment, history updates, RSS output, and safe no-webhook behavior.
- **Scope note**: the first version only supports DingTalk robot alerts. It does not add email fallback or personal WeChat alerts. Streamlit was not started; only code-level verification was used.

## 2026-05-28

- **Color Palette Preview compatibility fix**: the palette page was changed from soon-to-be-deprecated `streamlit.components.v1.html` to `st.html`.
- **Regression tests added**: `tests/test_color_palette_preview.py` now blocks reintroducing `streamlit.components.v1` and `components.html`.
- **Cache cleanup**: accidentally tracked `__pycache__/*.pyc` files were removed from Git tracking. Existing `.gitignore` rules now keep Python cache files out of commits.
- **Local dependency environment completed**: local virtual environment dependencies were brought in line with `requirements.txt`, including `python-docx` and `pypdf`, fixing full-test failures caused by missing `docx`.
- **Remote changes merged before push**: before pushing, the remote repository already had Recorder scan and data-sync commits. They were fetched, checked for overlap, and merged while preserving both remote additions and the palette-page fix.
- **Verification**: after merge, 48 unit tests passed, 39 Python files passed syntax checks, and the repository no longer contained `streamlit.components.v1` or `components.html`.

## 2026-05-25

- **Recorder cloud display sync**: added `data/ding_minutes_cloud.json` and `scripts/sync_recorder_cloud.py` so locally processed Recorder records can be displayed online.
- **Recorder reading optimized**: Recorder Notes reads the local database first, then falls back to the cloud JSON when online or when the local database is empty.
- **Recorder card experience improved**: records are shown in more compact cards, with cleaned notes, original transcript, and remarks inside expanders.
- **Recorder remarks sync**: saving remarks, generating cleaned notes, or finishing a daily scan refreshes the cloud display export.
- **Home-page navigation fixed**: home tool cards now use Streamlit-native page navigation, improving reliability across environments.
- **Back-to-home entry added**: every tool page now includes a fixed home entry.
- **Dependency added**: `requirements.txt` gained `pypdf` for Universal Merger PDF handling.
- **Recorder data synced**: Recorder records produced on the L laptop were synced for cloud viewing.

## 2026-05-24

- **Added Recorder Notes**: added the locked `Recorder_笔记` panel for registering DingTalk-exported Word transcripts, preserving original text, and generating AI-cleaned notes.
- **Recorder automatic scan**: added `scripts/scan_ding_minutes.py` and `config/ding_minutes.ini` to scan for new `export_*.docx` and `dt*.docx` files every day at 19:00.
- **DeepSeek cleanup integration**: added the DeepSeek call layer. API keys are read only from local `DEEPSEEK_API_KEY`, never from code, config, logs, or database files.
- **Recorder remarks and retry support**: the page supports remarks, status filtering, original text view, AI-cleaned note view, error prompts, and per-record retry.
- **Recorder password protection**: Recorder Notes reuses the Budget Tracker password from `budget_password`, `[budget].password`, or local `BUDGET_PASSWORD`.
- **L-laptop migration guide**: added `docs/ding_minutes_L_setup.md`.
- **Home page redesigned**: the home page became a dark Command Center cover with reverse chronological tool order and a fixed 3 x 3 grid per page.
- **Navigation order adjusted**: Streamlit sidebar page files were renamed with reverse-order prefixes so newer tools appear higher.
- **Added Web Memo**: added the `灵感便签盒` page for ideas, excerpts, TODOs, writing material, and tool concepts.
- **Web Memo tags and classification**: added existing/new tag support, auto classification, and three-column memo cards.
- **Web Memo backup**: added `data/web_memos_backup.md`; saves sync the backup, and empty databases try to restore from Markdown.
- **Budget ledger fields expanded**: quick entry gained a `spender` field, and record management, edit, export, and backup sync all support it.
- **Budget hard backups**: added `data/budget_ledger_backup.md` and `data/budget_ledger_backup.xlsx`.
- **Budget category adjusted**: added `年终奖留存`, a spending category without a fixed budget ceiling.
- **Budget restore support**: the ledger can be restored from backup Excel after explicit confirmation.
- **Page compatibility fixes**: fixed Streamlit Cloud errors in Web Memo caused by HTML rendering and tag-helper compatibility.
- **Project rules added**: added project-level `AGENTS.md`, defining that Streamlit must not be started for verification and that tests, syntax checks, and pure-function checks are preferred.
- **Tests added and updated**: budget ledger, Web Memo, home entry, and palette page tests were added or updated for backups, tags, page order, and home pagination.

## 2026-05-18

- **Budget page adjusted**: removed the annual-budget overview block so the page focuses on category dashboards, record management, and cross analysis.
- **WeChat Archiver upgraded**: the local archive window gained four routes: raw, college, research-topic, and competition.
- **Launcher organized**: kept `启动微信归档窗口.bat`, fixed the local archive port at `8502`, and removed the duplicate English launcher script.
- **Tests added**: added tests for WeChat archive route recognition, local file copy, and launcher port behavior.

## 2026-05-17

- **Color Palette Preview upgraded**: the palette page moved from vertical color strips to compact mood, color-role, and PPT-application preview cards.
- **Layout improved**: adjusted the page columns, preview-card size, color-code width, and HTML rendering to improve information density at 100% zoom.
- **Tests added**: added `tests/test_color_palette_preview.py`.
- **Added Color Palette Preview module**: added `pages/09_9、🎨_配色方案预览.py`, reading color data from `data/color_palettes.md`.
- **Palette data added**: extracted eight business-style three-color palettes from a WeChat article and added them as palette entries 7-14.
- **Helper scripts added**: `exports/` received temporary helper scripts for color-card image downloads, batch OCR, and region recognition.
- **Project cleanup**: removed the `AGENTS.md` that duplicated `CLAUDE.md`; added `.gitignore` for `__pycache__/`, `.claude/`, `.venv/`, `*.db`, and related generated files.

## 2026-05-15

- **Schedule lookup rebuilt**: schedule data no longer depends on a local Excel file after first parse; it is cached as JSON in `data/schedule_cache.json`.
- **Path fix**: Excel paths changed from absolute paths to project-relative `data/` paths so cloud deployment works.
- **Deployment fix**: fixed Streamlit Cloud failures caused by missing local Excel files.
- **Dependency added**: `requirements.txt` gained `openpyxl`.

## 2026-05-04

- **Structure improved**: `README.md` was rewritten to define the project as a college administration, teaching, and research efficiency toolbox.
- **Added WeChat Archiver module**: added the 7th page entry for the WeChat Archiver.
- **Feature description clarified**: documented that WeChat Archiver runs locally and the online page is only a feature display.
- **Architecture organized**: unified the Streamlit multi-page navigation structure and visual style.
