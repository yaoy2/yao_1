# 收件催办台

对照应交名单，列出每项收件谁交了、谁没交，并起草催办文字。只读取，不发送消息，也不下载、改名或移动文件。目前是试用脚本，没有 M 编号。

双击本机资料目录里的「刷新收件进度.command」，会重新核对并打开进度页。

## 怎么判断

| 状态 | 依据 |
| --- | --- |
| 已交 | 文件名写明了姓名或系部，来源是钉钉文件消息或已归档文件夹 |
| 待核 | 只能从发送人推断，或一份文件对应多个对象 |
| 未交 | 没有找到对应文件 |
| 免交 | 人工标记 |

人工标记优先。不在应交名单里的提交会单独列出。钉钉没有查全时，页面会注明未交名单可能不准。

## 资料

默认存放在 `~/Library/Application Support/YaoYao/收件催办台/`，可用环境变量 `SUBMISSION_TRACKER_DIR` 改位置。名单和收件内容不进代码仓库。

- `名单.json`：姓名、单位、职务，用 `import-roster` 从 Excel 通讯录导入。
- `收件.json`：每项收件的标题、截止日期、关键词、收件文件夹和人工标记。`by` 为 `person` 时按人收，为 `unit` 时按系部收。`closed` 设为 `true` 后不再核对。
- `进度.html`：生成的进度页。

```bash
python integrations/submission_tracker/tracker.py refresh --open
python integrations/submission_tracker/tracker.py mark 登记表 某某 已交 --note "邮件"
python integrations/submission_tracker/tracker.py import-roster 通讯录.xlsx --unit B --name C --post F --first-row 3
```

## 限制

- 暂未接入邮件。邮件里交的材料，要归档到收件文件夹或人工标记后才会显示。
- 只按文件名判断，没有核对正文是否填写完整。
- 查询钉钉需要已登录的 `dws`。
