# 工作相簿每周更新

每周日 20:30 在 Mac 上找出新拍的工作照片和视频，放进「照片」里的「工作」相簿。

## 规则

- 只添加，不删除、不移动。移出过的照片不会再放回，相似的新照片也不再自动放入；手动加入的会用来学习。
- 不分析已隐藏的照片、手机截图、住处附近和 22 点至次日 7 点拍的。没有定位、又紧挨住处照片前后一小时的也不分析。
- 把握不够或没有定位的算「拿不准」，不放入，只在通知和日志里报数量。
- 一次要放入超过 400 张时停止，不改动相簿。找不到相簿或有同名相簿时也停止。
- 程序在 macOS 沙盒里运行，没有申请网络权限，识别全部在本机完成。

## 本机文件

`~/Library/Application Support/WorkAlbum/` 里的文件都含个人数据，不提交到仓库：

| 文件 | 内容 |
|---|---|
| `settings.json` | 相簿名、判断线、工作地点和住处范围 |
| `model.json` | 由人工核对结果训练的模型 |
| `state.json` | 已看过的照片编号、相簿快照和学习样本 |
| `history.log` | 每次运行的数量记录 |

## 安装与检查

```sh
python make_model.py <核对目录> <settings.json> <输出目录>   # 需要 numpy、scikit-learn，会重置 state.json
sh build.sh <model.json>                                    # 先跑规则测试，再装到 ~/Applications
open -W ~/Applications/工作相簿.app --args preview            # 预演，不改动相簿
launchctl kickstart gui/$(id -u)/local.yao.work-album         # 立即运行一次
launchctl bootout gui/$(id -u)/local.yao.work-album           # 停用
```

定时任务是 `~/Library/LaunchAgents/local.yao.work-album.plist`。睡眠时错过的会在唤醒后补跑，关机时错过的等下周。重新编译后，系统可能会再问一次照片权限。

## 已知限制

- 用 2026 年 9 月以前的照片训练，判断之后的照片：放入 137 张，对 133 张，漏 8 张。
- 视频只看封面。只存在 iCloud、本机没有缩略图的，下次再试。
