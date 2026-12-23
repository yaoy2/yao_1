# M39 G币到期提醒

到期前 3 天和 1 天各发一条钉钉。同一笔 G币每档只发一次，几笔同时到期合成一条。在 M39 标记「已用完」后不再提醒，改了到期时间会按新时间重新提醒。游戏显示「31+天」的按最早到期时间算。

## 运行方式

macOS 登录任务 `local.yao.pubg-gcoin-remind` 每天 10:00、14:00、20:00 检查，登录时也查一次。Mac 关机时不会发送。

- 账本从私有仓库只读获取，使用本机 `gh` 登录。
- 机器人地址取自 TrendRadar 的 `config.yaml`，不写进代码和登录任务。
- 发送记录在 `~/Library/Application Support/YaoYao/PUBG仓库/提醒记录.json`，运行日志是同目录的 `提醒.log`。
- 连续两次读不到账本时发一条「提醒暂时失效」，恢复前不重复发。

## 检查与停用

```bash
# 只看会发什么，不发送
.venv/bin/python scripts/pubg_gcoin_remind.py --config <TrendRadar 的 config.yaml> --dry-run
# 停用
launchctl bootout gui/$(id -u)/local.yao.pubg-gcoin-remind
```

停用后把 `~/Library/LaunchAgents/local.yao.pubg-gcoin-remind.plist` 移走，下次登录才不会再启动。
