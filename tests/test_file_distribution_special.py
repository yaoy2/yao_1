"""All configuration, documents and people in these tests are synthetic."""

import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from integrations.file_distribution import app, collection, engine, file_dates, gui, invoices, special
from integrations.file_distribution.rules import ENTRY_FILENAME, MAC_FILENAME
from scripts import verify_file_distribution as verify
from tests.test_file_distribution_engine import write_monthly
from tests.test_file_distribution_invoices import write_invoice
from tests.test_file_distribution_monthly import _academy_workbook


def configure(root, rows):
    path = root / special.CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"专项": rows}), encoding="utf-8")
    return path


def rule(**kwargs):
    return {"名称": "样例", "目标": "归档/本批", "匹配": "材料", **kwargs}


def test_shared_platform_cases():
    verify.run_cases([sys.executable, verify.ROOT / "scripts/file_distribution.py"],
                     MAC_FILENAME if sys.platform == "darwin" else ENTRY_FILENAME, apply=True)


def test_order_exclusions_fallback_and_recheck(tmp_path):
    configure(tmp_path, [rule(排除="例外", 子目录=[
        {"名称": "第一", "匹配": "甲", "排除": "通知"}, {"名称": "第二", "匹配": "乙"}]),
        rule(目标="归档/后选")])
    (tmp_path / "归档").mkdir()
    for name in ("材料甲乙", "材料甲乙通知", "材料丙", "材料例外"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    plan = engine.scan(tmp_path, "special")
    assert {i.name: Path(i.destination).parent.name for i in plan.items} == {
        "材料甲乙": "第一", "材料甲乙通知": "第二", "材料丙": "本批", "材料例外": "后选"}
    configure(tmp_path, [rule(目标="归档/变更")])
    assert not engine.execute(plan, ["材料丙"]).moved
    assert (tmp_path / "材料丙").exists()


@pytest.mark.parametrize("bad", [None, "{", "[]", [{}], [rule(匹配="[")], [rule(子目录="无")],
                                 [rule(目标="../越界")], [rule(目标="C:\\escape")], [rule(目标="/外部")],
                                 [rule(目标="甲/乙/丙/丁")], [rule(目标="甲/乙/丙", 子目录=[{"名称": "丁", "匹配": "."}])],
                                 [rule(子目录=[{"名称": "../丁", "匹配": "."}])]])
def test_bad_config_isolated_and_apply_fails(tmp_path, bad, capsys):
    if bad is not None:
        path = configure(tmp_path, bad)
        if isinstance(bad, str):
            path.write_text(bad)
    (tmp_path / "会议与考勤").mkdir()
    (tmp_path / "健康体育部第8周考勤.jpg").touch()
    plan = engine.scan(tmp_path, ("special", "attendance"))
    assert "专项规则.json" in plan.warnings[0] and plan.items[0].status == "ready"
    assert app.main(["--mode", "special", "--root", str(tmp_path), "--apply"]) == 1
    assert "专项材料" in capsys.readouterr().err


def test_missing_top_level_and_collection_are_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("M20_CACHE_DIR", str(tmp_path.parent / "cache"))
    configure(tmp_path, [rule()])
    (tmp_path / "材料.pdf").touch()
    for mode in ("special", "collection"):
        item, = engine.scan(tmp_path, mode).items
        assert item.status == "review" and "一级目录" in item.reason
    assert not (tmp_path / "个人收藏").exists()


@pytest.mark.skipif(os.name == "nt", reason="Creating links can require elevated rights on Windows")
def test_linked_target_and_busy_source(tmp_path):
    import fcntl
    configure(tmp_path, [rule()])
    (tmp_path / "归档").mkdir()
    source = tmp_path / "材料.txt"
    source.touch()
    with source.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        assert engine.scan(tmp_path, "special").items[0].status == "locked"
    (tmp_path / "归档/本批").symlink_to(tmp_path.parent)
    assert engine.scan(tmp_path, "special").warnings


def test_protected_locked_and_program_entries(tmp_path):
    configure(tmp_path, [rule(匹配=".")])
    (tmp_path / "归档").mkdir()
    for name in ["材料甲.xlsx", ".~甲.xlsx", "~$材料乙.doc", "材料乙.doc", "材料.TMP", ".材料",
                 "健康学院6-12月名单.xlsx", ENTRY_FILENAME, "文件分发-纪要_考勤_新闻.bat"]:
        (tmp_path / name).touch()
    for name in ["员工信息登记表-2026-健康学院", MAC_FILENAME]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "新闻稿.doc").touch()
    with (tmp_path / "材料甲.xlsx").open("rb"), (tmp_path / "材料乙.doc").open("rb"):
        plan = engine.scan(tmp_path, ("special", "news"))
        assert {item.name for item in plan.items} == {"材料甲.xlsx", "材料乙.doc"}
        assert all(item.status == "locked" for item in plan.items)


def test_after_preview_lock_preserves_sources(tmp_path):
    configure(tmp_path, [rule()])
    (tmp_path / "归档").mkdir()
    source = tmp_path / "材料新版.txt"
    source.touch()
    plan = engine.scan(tmp_path, "special")
    (tmp_path / ".~新版.txt").touch()
    with source.open("rb"):
        result = engine.execute(plan, [source.name])
    assert result.moved == 0 and result.items[0].status == "locked"
    assert source.exists()


def test_priority_with_or_without_other_modes(tmp_path, monkeypatch):
    monkeypatch.setenv("M20_CACHE_DIR", str(tmp_path.parent / "cache"))
    root = tmp_path / "Ding2026"
    configure(root, [rule(匹配="材料|月报|考勤|纪要|发票")])
    for folder in ("归档", "新闻", "会议与考勤", "个人收藏", "月报", "财务"):
        (root / folder).mkdir()
    for name in ("医学影像系第8周考勤.png", "健康体育部第6周会议纪要.doc", "材料新闻稿.doc", "材料.txt"):
        (root / name).write_bytes(name.encode())
    write_invoice(root)
    write_monthly(root)
    assert {i.name for i in engine.scan(root, "special").items} == {"材料新闻稿.doc", "材料.txt"}
    plan = engine.scan(root, ("special", "monthly", "invoice", "attendance", "minutes", "news", "collection"))
    assert sorted(i.kind for i in plan.items) == sorted(["专项材料"] * 2 + ["会议纪要", "考勤记录", "发票", "学院月报"])


@pytest.mark.parametrize("mode", ["weekly", "monthly", "invoice", "dispatch", "news", "collection", "special"])
def test_apply_requires_special_and_disallows_preview(tmp_path, mode):
    args = ["--root", str(tmp_path), "--mode", mode, "--apply"]
    if mode == "special":
        args += ["--preview-report", str(tmp_path / "out.json")]
    with pytest.raises(SystemExit):
        app.main(args)
    assert not list(tmp_path.iterdir())


def test_single_january_and_combined_months(tmp_path):
    root = tmp_path / "Ding2026"
    (root / "月报").mkdir(parents=True)
    for summary, plan, expected in [("1", "2", "2025-2026-1/01月"), ("1-2", "3", "2025-2026-2/01-02月"),
                                    ("7-8", "9", "2025-2026-3/07-08月"), ("9", "10", "2026-2027-1/09月")]:
        name = f"学院月报-{summary}月总结及{plan}月计划.xlsx"
        _academy_workbook(summary=summary, plan=plan).save(root / name)
        item = next(i for i in engine.scan(root, "monthly").items if i.name == name)
        assert Path(item.destination).parent == root / "月报" / expected / "学院月报"


def test_news_duplicate_in_another_article(tmp_path):
    folder = tmp_path / "新闻/2026-2027-1/已存/附件"
    folder.mkdir(parents=True)
    source = tmp_path / "新新闻稿.doc"
    source.write_bytes(b"article")
    (folder / "旧名.docx").write_bytes(source.read_bytes())
    assert engine.scan(tmp_path, "news").items[0].status == "duplicate"
    assert source.exists()


def test_mac_defaults_and_translocation(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("M20_CACHE_DIR", raising=False)
    binary = tmp_path / MAC_FILENAME / "Contents/MacOS/start"
    monkeypatch.setattr(sys, "executable", str(binary))
    assert app.default_root() == tmp_path.resolve()
    assert collection.Fingerprints().path.is_relative_to(Path.home() / "Library/Caches")
    assert file_dates.creation_time_ns(SimpleNamespace(st_birthtime=1.25)) == 1_250_000_000
    monkeypatch.setattr(sys, "executable", str(tmp_path / "AppTranslocation/start"))
    with pytest.raises(SystemExit):
        app.main(["--mode", "special", "--apply"])
    monkeypatch.setattr(gui.messagebox, "showwarning", Mock())
    monkeypatch.setattr(gui.filedialog, "askdirectory", Mock(return_value=str(tmp_path)))
    run = Mock()
    monkeypatch.setattr(app, "run_gui", run)
    app.main([])
    assert run.call_args.args[0] == str(tmp_path)


def test_mac_vision_failure_is_explicit(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(invoices.subprocess, "run", Mock(side_effect=OSError()))
    image = tmp_path / "发票.jpg"
    image.touch()
    result = invoices.classify_invoice(image, tmp_path)
    assert result.status == "review" and "Vision" in result.reason


@pytest.mark.parametrize("key", ["version", "release_date", "source_commit", "source_files"])
def test_mismatched_builds_block_delivery(tmp_path, monkeypatch, key):
    meta = {"source_commit": "a" * 40, "source_files": {"test.py": "b" * 64}}
    monkeypatch.setattr(verify, "source_info", lambda: meta)
    mac, win = tmp_path / "mac", tmp_path / "win"
    for folder, platform, entry in ((mac, "Mac", MAC_FILENAME), (win, "Win", ENTRY_FILENAME)):
        binary = folder / entry
        if platform == "Mac":
            binary = binary / "Contents/MacOS" / Path(entry).stem
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"mock")
        data = dict(version=verify.VERSION, release_date=verify.RELEASE_DATE, entry=entry, platform=platform,
                    binary=binary.relative_to(folder).as_posix(), sha256=verify.hashlib.sha256(b"mock").hexdigest(), **meta)
        (folder / "build-manifest.json").write_text(json.dumps(data))
        (folder / "smoke.json").write_text(json.dumps(verify.EXPECTED))
    verify.verify_pair(mac, win)
    data[key] = "different"
    (win / "build-manifest.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match=key):
        verify.verify_pair(mac, win)


def test_mac_reveal_in_finder(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(gui, "os", SimpleNamespace(name="posix"))
    start = Mock()
    monkeypatch.setattr(gui.subprocess, "Popen", start)
    path = tmp_path / "样例.doc"
    path.touch()
    row = engine.PlanItem(path.name, str(path))
    window = SimpleNamespace(_rows={"row": row}, _context_row="row", _busy="", _closed=False)
    gui.DistributionWindow.open_file_location(window)
    start.assert_called_once_with(["/usr/bin/open", "-R", str(path)])


def test_invalid_rule_identifies_index_and_name(tmp_path):
    configure(tmp_path, [rule(), rule(名称="错误分组", 子目录=[{"名称": "分支", "匹配": "("}])])
    plan = engine.scan(tmp_path, "special")
    assert "第2条「错误分组」" in plan.warnings[0] and "正则" in plan.warnings[0]


def test_short_lock_disambiguation_and_stale_lock(tmp_path, capsys):
    configure(tmp_path, [rule()])
    (tmp_path / "归档").mkdir()
    first = tmp_path / "甲组-材料.docx"
    second = tmp_path / "乙组-材料.docx"
    marker = tmp_path / ".~-材料.docx"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    marker.touch()
    with first.open("rb"):
        rows = {item.name: item for item in engine.scan(tmp_path, "special").items}
        assert rows[first.name].status == "locked" and marker.name in rows[first.name].reason
        assert rows[second.name].status == "ready"
        assert app.main(["--root", str(tmp_path), "--mode", "special", "--apply"]) == 0
        summary = capsys.readouterr().out
        assert "可能正开着，已跳过 1" in summary and marker.name in summary and first.name in summary
        assert first.exists() and Path(rows[second.name].destination).exists()
    assert engine.scan(tmp_path, "special").items[0].status == "ready"
    assert marker.exists()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le"])
def test_owner_content_when_only_lock_is_open(tmp_path, encoding):
    configure(tmp_path, [rule()])
    (tmp_path / "归档").mkdir()
    for name in ("甲组-材料.docx", "乙组-材料.docx"):
        (tmp_path / name).write_bytes(name.encode())
    marker = tmp_path / ".~-材料.docx"
    marker.write_bytes("文件=甲组-材料.docx".encode(encoding))
    with marker.open("rb"):
        assert {item.name: item.status for item in engine.scan(tmp_path, "special").items} == {
            "甲组-材料.docx": "locked", "乙组-材料.docx": "ready"}
    assert all(item.status == "ready" for item in engine.scan(tmp_path, "special").items)


def test_unknown_process_state_fails_closed(tmp_path, monkeypatch):
    from integrations.file_distribution import office_locks
    configure(tmp_path, [rule()])
    (tmp_path / "归档").mkdir()
    for name in ("甲组-材料.docx", "乙组-材料.docx", ".~-材料.docx"):
        (tmp_path / name).touch()
    monkeypatch.setattr(office_locks, "_busy", lambda p: None)
    plan = engine.scan(tmp_path, "special")
    assert plan.to_dict()["locked_count"] == 2
    assert all("无法确认" in item.reason and ".~-材料.docx" in item.reason for item in plan.items)


@pytest.mark.parametrize("mode,name", [
    ("weekly", "医学影像系第8周会议纪要.docx"), ("weekly", "医学影像系第8周考勤.xlsx"),
    ("monthly", "学院月报.xlsx"), ("invoice", "电子发票.pdf"), ("news", "学院活动新闻稿.doc"),
    ("collection", "示例手册.pdf"), ("dispatch", "健康院发【2026】17号-示例.pdf"),
])
def test_locked_files_visible_in_each_mode(tmp_path, monkeypatch, mode, name):
    monkeypatch.setenv("M20_CACHE_DIR", str(tmp_path.parent / "cache"))
    source = tmp_path / name
    marker = source.with_name("~$" + name)
    marker.touch()
    source.touch()
    with source.open("rb"):
        plan = engine.scan(tmp_path, mode)
        item, = plan.items
        assert item.status == "locked" and marker.name in item.reason and item.name == name
        assert plan.to_dict()["locked_count"] == 1


def test_broken_json_identifies_named_row(tmp_path):
    config = configure(tmp_path, [])
    config.write_text('{"专项":[{"名称":"测试甲"},{"名称":"测试乙","匹配": }]}', encoding="utf-8")
    warning = engine.scan(tmp_path, "special").warnings[0]
    assert "第2条「测试乙」" in warning and "JSON" in warning
