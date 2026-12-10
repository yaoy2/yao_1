# 主工具箱版本规范

根目录 [`VERSION`](../../VERSION) 采用语义化版本 `MAJOR.MINOR.PATCH`。首个正式基准为 **1.0.0（2026-12-10）**，对应全站纸墨书斋视觉重构与 38 个入口收口。

| 版本位 | 升级条件 |
| --- | --- |
| `MAJOR` | 全站设计体系或架构换代、私有数据格式不兼容、secrets 名称或部署契约变更。 |
| `MINOR` | 新增 `Mxx` 模块或重要跨模块能力。 |
| `PATCH` | 修复、微调、样式、测试或文档对齐。 |

与 [AGENTS.md 的更新日志规则](../../AGENTS.md#更新日志规则) 一起执行。用户明确要求对齐文档，或累计约五次提交集中对齐时，按该阶段最高变更级别统一升一次版本。零散小改沿用当前版本。发布对齐时更新根目录版本、`utils/version.py` 中的发布日期及中英文 README 和 CHANGELOG。

版本覆盖主 Streamlit 工具箱（`hello.py`、`pages/`、`utils/` 和根文档）。`UI_THEME_VERSION` 等模块热重载整数守卫独立递增。M20 桌面版、Deepself、115-ai-organizer 和 wenshanji 等子项目各自维护版本。

本轮主题的 Streamlit DOM 锚点按 1.61.1 的 `data-testid` 与 `st-key-*` 验证。页面结构和样式输出通过 AppTest 与静态检查覆盖，线上部署后的实际视觉效果待人工复核。
