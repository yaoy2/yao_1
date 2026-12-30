# YaoYao · Tools for academic work

![YaoYao project overview: prepare, review, and reuse academic work](docs/assets/project-overview.svg)

**English** · [简体中文](README_ZH-CN.md)

**v1.0.0** · [Versioning guide](docs/guides/versioning.md)

[Get started](docs/guides/getting-started.md) · [Module catalog](docs/guides/module-catalog.md) · [Contribute](CONTRIBUTING.md) · [Roadmap](docs/guides/roadmap.md) · [Change log](CHANGELOG_EN.md)

A Python and Streamlit toolbox shaped by everyday work in higher education. It brings notice preparation, teaching assessment, task management, and knowledge capture into one workspace, with reviewable outputs and documented data boundaries.

Maintained by [yaoy2](https://github.com/yaoy2). The repository name remains `yao_1`; existing launchers and module IDs are unchanged.

## Three workflows to explore

| Workflow | What you can inspect | Start here |
| --- | --- | --- |
| **Archived assessment workbench** | The former workflow kept original group scores, individual coefficients, and adjustments separate in an Excel review workbook. | [M17 archive](https://whatsup.streamlit.app/archived_modules?m=M17) |
| **Prepare a structured notice** | Parse a Chinese notice into fields, review its layout, and export HTML from a single browser file. | [First notice walkthrough](docs/guides/first-notice.md) · [Standalone editor](assets/email_notice_editor.html) |
| **Track work across sessions** | Capture deadlines and notes, retain completed tasks through soft archiving, and merge configured GitHub backups; todos and events can sync both ways with iPhone Reminders and Calendar through iCloud. | [M14 / M10 in the catalog](docs/guides/module-catalog.md) · [iPhone sync guide](integrations/m14/README.md) · [Conflict and retry tests](tests/test_todo_chat.py) |

The grading workbench supports human review; it does not replace the person approving results. The notice editor still has institution-specific defaults. Account-backed workflows require their own configuration.

## Start small

**Try a single file.** Download [`email_notice_editor.html`](assets/email_notice_editor.html) and open it in a desktop browser. It needs no Python service, API key, or external JavaScript library. Follow the [walkthrough](docs/guides/first-notice.md) with fictional content and review the institution fields before export.

**Explore the Python project.** Windows launchers are provided. Current code requires Python 3.11 or newer; a broad operating-system and Python-version support matrix has not yet been established.

```powershell
git clone https://github.com/yaoy2/yao_1.git
cd yao_1
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

For the full toolbox, use `首次安装.bat`, then `启动YaoYao工具箱.bat`. The [getting-started guide](docs/guides/getting-started.md) explains dependencies and feature-specific setup. The [hosted toolbox](https://whatsup.streamlit.app/) is a maintainer deployment; account-backed features are not a shared public sandbox.

## What is in the repository?

The catalog has 39 entries (Administration 11, Teaching 0, Personal 17, Archived 11). Twenty-eight entries are in current sections, including read-only guides and showcases.

The Warm Editorial interface unifies the homepage and tool pages with a paper palette, searchable grouped navigation, breadcrumbs, and consistent password cards.

| Area | Examples | Boundary |
| --- | --- | --- |
| Administration | Notices, timetables, M14 todos, budgets, file distribution, M38 DingTalk Matter Radar, M40 Workbench | M38 can transfer a tracked matter to M14 on demand. M40 combines collection progress, reminder drafts and M14 todos, and can mark a collection as finished. [M20](integrations/file_distribution/README.md) ships matching Windows and Mac builds with work-based folders and a local CLI for special projects. |
| Teaching | No current entries | The former assessment workbench and its guide are in Archived. |
| Personal | Notes, concept fables, M37 Mac tracking, M39 PUBG Vault | M37 compares recorded quotes and upgrades. M39 tracks expiring G-Coin, gameplay notes, and weapon inventory. |
| Archived | Recorder, mail workbench, grading workflows, and M35 market review | Retained for history; not recommended entry points. |

See the [complete module catalog](docs/guides/module-catalog.md) for every ID, entry point, and status. [`hello.py`](hello.py) is the registration source; the documentation check compares the catalog against it.

```text
hello.py / pages/    Streamlit entry points
utils/              Calculation, parsing, storage, and export logic
assets/             Browser tools and attributed static resources
tests/              Main-application regression tests
scripts/            Demo and maintenance entry points
docs/               Setup, architecture, roadmap, and history
```

The [repository map](docs/repository-structure.md) documents the full layout, including independent projects and data directories.

<details>
<summary>Independent projects and reusable skills</summary>

These projects have their own setup and data boundaries. Cloning the main repository does not start them.

| Project | Purpose and status | Guide |
| --- | --- | --- |
| Deepself | Personal-expression research and a reply tool; original posts and private reports stay local. | [README](Deepself/README.md) |
| Wenshanji · 问山集 | Local parallel chat workbench: enter one shared prompt at the top for GPT, Grok and Gemini to answer concurrently with independent contexts. Claude has a reserved space and is not connected. The earlier Next.js roundtable experiment is retained and paused. | [README](wenshanji/README.md) |
| Codex → Grok Builder | Task-scoped coding handoffs with explicit execution boundaries. | [English guide](codex-grok-builder/README_EN.md) |
| GPT Planner · Luna Executor | Planning and execution routes selected for the task. | [English guide](gpt-planner-luna-executor/README_EN.md) |
| 115 AI Organizer | Cloud-file inventory and reviewed organization; execution has its own approval requirements. | [README](115-ai-organizer/README.md) |
| Submission tracker | Lists missing submissions against a roster and drafts reminders; trial script, roster stays local. | [Guide](integrations/submission_tracker/README.md) |

The [personal skills collection](personal-skills/README_EN.md) includes presentation creation, comment-photo filtering, and storage analysis. Skills must be installed separately; pulling this repository does not update installed copies.

</details>

## Engineering and data boundaries

- **Inspectable results:** assessment exports retain original values and adjustment layers. Missing adjustment reasons produce warnings; not every warning blocks export.
- **Separate runtimes:** Streamlit Cloud, local workers, and independent projects do not share a local filesystem.
- **Explicit external services:** AI rewriting, mail review, GitHub backup, and file transfer require their own configuration. Their data flows are described in the [storage and services guide](docs/guides/storage-and-services.md).
- **Preserved working records:** application databases and backups are business records. The offline demo uses separate synthetic data and refuses to overwrite its existing result.

## Verification and contribution

Run the main application's documented test scope:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
```

For a quick contribution check:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_archived_modules.py tests/test_email_notice_standalone_html.py
```

Independent projects use their own test entry points. Tests that execute the notice editor's JavaScript need Node.js and report a skip if it is unavailable. Maintainer checks use unit tests, pure-function checks, and existing Streamlit AppTest coverage; repository rules prohibit launching a local Streamlit service merely for preview.

[CONTRIBUTING.md](CONTRIBUTING.md) explains where changes belong, how to submit a reproducible issue, and what to verify. The [roadmap](docs/guides/roadmap.md) focuses on portable examples, configurable institutional defaults, input diagnostics, and reproducible setup.

## Project status and licensing

This is an independently maintained, evolving project. The [status note](docs/guides/project-status.md) distinguishes implemented functionality, current limitations, and licensing work still to be decided. No adoption figures or funding-program eligibility are claimed.

**Source is public, but no repository-wide open-source license has been selected.** Reuse permissions need to be established before treating the whole repository as open source. Third-party assets retain their own [source attribution](assets/awesome-design-md/SOURCE.md) and [MIT license](assets/awesome-design-md/LICENSE). Business records and private material are outside the intended reusable-code scope.

[Documentation index](docs/README.md) · [English change log](CHANGELOG_EN.md) · [中文更新日志](CHANGELOG_ZH-CN.md)
