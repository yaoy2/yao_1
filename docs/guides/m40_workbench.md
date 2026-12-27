# M40 工作台

一页看收件进度、缺交名单、催办文字和 M14 待办。目前只读，不发送消息。

## 数据怎样流动

本机 Codex 定时查收钉钉和邮箱，用 `scripts/collection_ledger.py` 把结果写进私有仓库 `yaoy2/yao_1-data` 的 `data/collection_ledger.json`。页面从私有仓库读取，待办直接读 M14 账本，不另存一份。

台账只记姓名、单位、交没交、时间、来源和简短说明。材料原件和表内信息不进台账，长数字（证件号、电话、银行卡号）会被拒绝写入。

## 状态

| 状态 | 含义 |
| --- | --- |
| 已交 | 有提交记录。之后没查到也不会自动退回，更正时要写明原因 |
| 暂未查到 | 查过了，没找到记录。不等于没交 |
| 待核 | 有线索但不能确定，要由本人判断 |
| 免交 | 不用交 |

全部已交或免交后，这项自动收齐，不再查收。超过 26 小时没有更新时，页面会提示名单可能不准。

## 命令

```bash
python scripts/collection_ledger.py show
python scripts/collection_ledger.py apply 结果.json
```

`show` 会先按模板日历开出已到日期的新一期，再输出还没收齐的收件项。`apply` 的内容可以是一项或一组：

```json
[{"item": "收件项编号", "checked_at": "2026-01-01T08:10:00+08:00", "check_note": "",
  "updates": [{"name": "姓名", "part": "", "status": "已交", "at": "2026-01-01T08:00:00+08:00", "source": "钉钉", "note": ""}]}]
```

没有变化也要写入 `checked_at`。某个渠道没查全时，在 `check_note` 写明，页面会显示。

## 访问密码

优先用 Streamlit secrets 里的 `workbench_password`，没有时沿用工具箱统一密码。
