# M38 钉钉事项雷达

## 数据怎样流动

Windows 采集器使用锁定到单个账号的 DWS 读取跨会话消息和 @我消息。它核对分页完整性，执行群聊白名单、黑名单、活跃参与和寒暄过滤，再让隔离运行的 Codex 从保留的消息中提炼事项。Python 校验来源、会话和逐字摘录。成功批次把事项、消息去重记录及水位线写入同一笔 GitHub CAS 提交。并发时重读云端后重放同一份提炼结果。

页面先验证密码，再读取私有账本和心跳。收工对账从当天 00:00 回扫，若水位线更早，会先补扫前序窗口。事项了结超过 45 天且没有待处理追问提醒时按月归档。原样快照先独立写入并读回，主账本才记录可复核的快照指纹。归档页可以恢复已了结项。

## 隐私与凭据

- 云端数据只存 **yaoy2/yao_1-data** 的 **main**，通过专用 `utils/dingtalk_radar_sync.py` 校验和读写。雷达文件不加入 `data_repo_sync.py --all` 的管理清单，本机 `data/` 不存账本副本。
- `.local/dingtalk_radar/` 只保留本机身份配置、锁和去标识心跳。原始 JSON 默认在内存处理。只有显式加 `--save-raw` 才写到忽略目录下的 `raw/`，下次采集会清理超过七天的调试文件。
- Codex 会收到经过滤的消息正文、姓名、时间及同会话的近期事项。临时工作目录为空，输出目录随调用回收。禁用 shell、hooks、apps 和浏览器功能。运行日志、云端心跳与 Git 提交说明不含消息正文和姓名。机器标识请使用与个人姓名无关的短标签，例如 `desk-01`。
- 页面密码优先读取 Streamlit secrets 中的 `dingtalk_radar_password` 或 `DINGTALK_RADAR_PASSWORD`，也支持同名环境变量，最后使用现有预算密码。云端沿用项目的 `github_backup` 凭据配置。本机可复用已登录的 `gh`。

## 初始化与试跑

在仓库根目录运行以下命令。打开配置前先用 DWS 的本机 profile 列表核对当前身份，并以其返回的 `corpId:userId` 初始化。

```powershell
dws profile list --format json
python scripts/dingtalk_radar_sync.py init-local
python scripts/dingtalk_radar_sync.py doctor
python scripts/dingtalk_radar_sync.py run --dry-run --force --lookback-minutes 30
```

`doctor` 核对当前 profile、消息读取权益、Codex 禁用项、合成文本的结构化输出及 GitHub 仓库私有属性。体检会向 DWS 请求一个 1 秒窗口，立即丢弃返回的消息。2026 年节假日以 [国办发明电〔2025〕7号](https://big5.www.gov.cn/gate/big5/www.gov.cn/zhengce/zhengceku/202511/content_7047091.htm) 为准。2027 配置暂按周一至周五，体检会提示补录。

试跑会实际读取指定时间段的钉钉消息并交给 Codex，但不写云端及本机心跳。完成试跑后，可按实际需要运行 `python scripts/dingtalk_radar_sync.py run --force`。首次回溯长度可通过 `--lookback-minutes` 调整。

## Windows 计划任务

以下命令在同一已登录 Windows 用户下运行。任务的工作目录为仓库根目录，使用该用户的 `pythonw.exe` 与已登录的 DWS 和 Codex。机器的本地时区应与上海同为 UTC+08:00。

```powershell
.\scripts\install_m38_dingtalk_radar_task.ps1 -PrintSpec
.\scripts\install_m38_dingtalk_radar_task.ps1 -Action install -WhatIf
.\scripts\install_m38_dingtalk_radar_task.ps1 -Action install
.\scripts\install_m38_dingtalk_radar_task.ps1 -Action verify
.\scripts\install_m38_dingtalk_radar_task.ps1 -Action uninstall -WhatIf
.\scripts\install_m38_dingtalk_radar_task.ps1 -Action uninstall
```

白天任务每天 08:30 起每半小时触发，至 18:30。21:30 单独运行当天对账。Python 按节假日及调休表跳过非工作日。任务使用当前交互用户、错过后尽快运行、忽略重复实例和 20 分钟执行上限。

## 排查

| 现象 | 检查 |
| --- | --- |
| 退出码 3 | 另一实例占用同一路径的运行锁。进程退出即释放。 |
| 权限或分页失败 | 核对初始化配置与当前 DWS profile，确认账户消息搜索权益。分页切分到底仍无完整性证据时，本段不会提交。 |
| 提炼失败或校验失败累计上升 | 用合成数据体检 Codex 功能、模型和结构化输出。异常批次保留在下一次扫描范围内。 |
| GitHub 显示保存结果待核实 | 刷新后查看云端版本。确认冲突会读取最新数据重放，结果不明的写入会停止重试。 |
| 页面提示采集器可能已停止 | 核对最近成功心跳、Windows 登录状态和计划任务最近运行结果。 |
| 文件或单批超过上限 | 查阅归档与账本容量。若同一秒的消息无法整体装入单批，采集器会保留该批待处理并报告失败。 |
