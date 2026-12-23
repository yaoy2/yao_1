from datetime import datetime, timedelta

import pytest

from scripts import pubg_gcoin_remind as remind
from utils import pubg_vault as vault

NOW = datetime(2026, 12, 23, 14, 0, tzinfo=vault.BEIJING)


def ledger(*coins):
    document = vault.empty_document()
    for amount, expires_at, open_ended in coins:
        document = vault.add_gcoin(document, amount, expires_at, open_ended, at="2026-12-09T22:00:00+08:00")
    return document


def runner(tmp_path, document, ok=True):
    sent = []

    def go(moment, **kwargs):
        return remind.run(lambda: {"ok": ok, "document": document}, lambda title, text: sent.append(text),
                          tmp_path / "state.json", moment, **kwargs)
    return go, sent


def test_each_stage_is_sent_once(tmp_path):
    go, sent = runner(tmp_path, ledger((400, "2026-12-27 08:00", False)))
    for hours, expected in ((0, 0), (17, 0), (18, 1), (43, 1), (65, 1), (66, 2), (80, 2), (120, 2)):
        go(NOW + timedelta(hours=hours))
        assert len(sent) == expected, hours
    assert "400 G币" in sent[0] and "12月27日 08:00" in sent[0]


def test_used_expired_far_and_never_expiring_coins_are_skipped():
    document = ledger((1, "2026-12-24 08:00", False), (2, "2026-12-22 08:00", False),
                      (3, "2027-01-20 08:00", False), (4, None, False))
    used = next(entry["id"] for entry in document["gcoins"] if entry["amount"] == 1)
    assert [entry["amount"] for _key, entry in remind.due_reminders(document, NOW, {})] == [1]
    document = vault.update_gcoin(document, used, status="已用完")
    assert remind.due_reminders(document, NOW, {}) == []


def test_several_coins_share_one_message_and_dry_run_records_nothing(tmp_path):
    go, sent = runner(tmp_path, ledger((400, "2026-12-24 08:00", False), (9880, "2026-12-26 08:00", True)))
    assert "最早 12月26日" in go(NOW, dry_run=True) and not sent and not (tmp_path / "state.json").exists()
    go(NOW)
    assert len(sent) == 1 and "10,280 G币快到期" in sent[0]


def test_failed_send_is_retried(tmp_path):
    document = ledger((400, "2026-12-24 08:00", False))

    def broken(_title, _text):
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        remind.run(lambda: {"ok": True, "document": document}, broken, tmp_path / "state.json", NOW)
    go, sent = runner(tmp_path, document)
    go(NOW)
    assert len(sent) == 1


def test_repeated_read_failures_alert_once(tmp_path):
    go, sent = runner(tmp_path, None, ok=False)
    for _ in range(4):
        go(NOW)
    assert len(sent) == 1 and "暂时失效" in sent[0]


def test_webhook_is_read_from_the_dingtalk_block_only(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text('notification:\n  channels:\n    feishu:\n      webhook_url: "https://other/a"\n    dingtalk:\n'
                    '      webhook_url: "https://ding/b?x=1"\n      secret: ""\n    wework:\n      webhook_url: "https://other/c"\n')
    assert remind.read_webhook(path) == "https://ding/b?x=1"
    path.write_text('channels:\n    dingtalk:\n      webhook_url: ""\n    wework:\n      webhook_url: "https://other/c"\n')
    with pytest.raises(RuntimeError):
        remind.read_webhook(path)
