"""Offline boundary checks for Codex subprocess isolation, Windows tasks and Streamlit."""

from datetime import datetime
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from utils import dingtalk_radar as radar, dingtalk_radar_capture as capture, dingtalk_radar_sync as cloud

PAGE = radar.ROOT / "pages" / "37_38_dingtalk_radar.py"


def sample():
    return {"demo": {"id": "demo", "conversation_id": "demo-chat", "conversation_name": "演示",
                     "source_type": "direct", "at": "2026-12-08T12:00:00+08:00", "is_self": False,
                     "sender_name": "演示乙", "text": "模拟内容"}}


def test_codex_subprocess_uses_empty_cwd_bytes_and_cleans_output(monkeypatch):
    seen = {}
    class Process:
        returncode = 0
        def __init__(self, command, **options):
            seen["cwd"] = options["cwd"]
            seen["output"] = Path(command[command.index("-o") + 1])
            assert not list(seen["cwd"].iterdir())
            assert "DWS_FIXTURE_TOKEN" not in options["env"]
            assert "GITHUB_BACKUP_TOKEN" not in options["env"]
            assert options["stderr"] == subprocess.DEVNULL and options["stdout"] == subprocess.DEVNULL

        def communicate(self, *, input, timeout):
            assert isinstance(input, bytes) and "模拟内容" in input.decode("utf-8")
            assert timeout == 300
            seen["output"].write_text(json.dumps(capture.EMPTY_EXTRACTION), encoding="utf-8")
    monkeypatch.setenv("DWS_FIXTURE_TOKEN", "fake")
    monkeypatch.setenv("GITHUB_BACKUP_TOKEN", "fake")
    monkeypatch.setattr(capture.subprocess, "Popen", Process)
    assert capture.extract(sample(), [], {"self_names": ["演示甲"]}, radar.load_config()) == capture.EMPTY_EXTRACTION
    assert not seen["cwd"].exists() and not seen["output"].exists()


@pytest.mark.skipif(sys.platform != "win32", reason="taskkill tree handling is Windows-only")
def test_codex_timeout_kills_tree_and_cleans_output(monkeypatch):
    calls = []
    class Process:
        pid = 1234
        def __init__(self, command, **options):
            self.cwd = options["cwd"]
            calls.append(self.cwd)
        def communicate(self, *, timeout, input=None):
            if input:
                raise subprocess.TimeoutExpired("synthetic", timeout)
        def kill(self):
            calls.append("kill")
    monkeypatch.setattr(capture.subprocess, "Popen", Process)
    monkeypatch.setattr(capture.subprocess, "run", lambda command, **options: calls.append(command))
    with pytest.raises(capture.CodexExtractionError):
        capture.extract(sample(), [], {"self_names": ["演示甲"]}, radar.load_config())
    assert calls[1:] == [["taskkill", "/T", "/F", "/PID", "1234"], "kill"]
    assert not calls[0].exists()


def test_features_checks_exact_names(monkeypatch):
    monkeypatch.setattr(capture.subprocess, "run", lambda args, **kwargs: SimpleNamespace(
        returncode=0, stdout=b"shell_tool stable true\nhooks stable true\napps stable true\nbrowser_use_external true"
    ))
    with pytest.raises(capture.CodexExtractionError):
        capture.verify_codex_features()
    monkeypatch.setattr(capture.subprocess, "run", lambda args, **kwargs: SimpleNamespace(
        returncode=0, stdout=b"shell_tool stable true\nhooks stable true\napps stable true\nbrowser_use true"
    ))
    capture.verify_codex_features()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows task specification")
def test_powershell_task_parameter_construction_without_registration():
    ps = shutil.which("powershell.exe")
    output = subprocess.run(
        [ps, "-NoProfile", "-File", str(radar.ROOT / "scripts" / "install_m38_dingtalk_radar_task.ps1"),
         "-Action", "install", "-WhatIf", "-PrintSpec", "-PythonExe", "C:\\Fixture Path\\pythonw.exe"],
        capture_output=True, text=True, check=True, timeout=15,
    )
    spec = json.loads(output.stdout)
    assert spec["Executable"] == "C:\\Fixture Path\\pythonw.exe"
    assert spec["LogonType"] == "Interactive" and spec["User"]
    assert spec["MultipleInstances"] == "IgnoreNew" and spec["StartWhenAvailable"]
    assert spec["ExecutionTimeLimit"] == "PT20M"
    day, evening = spec["Tasks"]
    assert (day["At"], day["Interval"], day["Duration"]) == ("08:30", "PT30M", "PT10H")
    assert day["Arguments"].endswith('dingtalk_radar_sync.py" run')
    assert evening["At"] == "21:30" and evening["Interval"] is None
    assert evening["Arguments"].endswith('dingtalk_radar_sync.py" run --reconcile-today')


def test_page_filter_auth_precedence_and_gate_before_every_cloud_read(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("STREAMLIT_CLOUD", "fixture")
    page = runpy.run_path(str(PAGE))
    get_password = page["get_radar_password"]
    assert get_password({"dingtalk_radar_password": "dedicated", "budget_password": "budget"}, {
        "DINGTALK_RADAR_PASSWORD": "env"}) == "dedicated"
    assert get_password({"budget_password": "budget"}, {"DINGTALK_RADAR_PASSWORD": "env"}) == "env"
    assert get_password({"budget_password": "budget"}, {}) == "budget"
    at = datetime(2026, 12, 8, 12, 0, tzinfo=radar.SHANGHAI_TZ)
    doc = radar.apply_user_create_manual(radar.new_document(at), at, title="合成事项", person="演示乙")
    item_id = doc["items"][0]["id"]
    assert page["select_items"](doc["items"], "待我办", "演示乙", "合成")[0]["id"] == item_id
    assert page["select_items"](doc["items"], "等对方反馈") == []

    seen = []
    monkeypatch.setattr(cloud, "load_status", lambda **_: seen.append("status") or cloud.result(
        "not_found", document=None, sha=None))
    monkeypatch.setattr(cloud, "load_document", lambda **_: seen.append("main") or cloud.result(
        "ok", document=doc, sha="1" * 40))
    monkeypatch.setattr(cloud, "load_archive_month", lambda *args, **kwargs: pytest.fail("Unexpected archive load"))
    app = AppTest.from_file(str(PAGE), default_timeout=10)
    app.secrets["dingtalk_radar_password"] = "offline-fixture"
    app.run()
    assert not app.exception and seen == []
    app.text_input[0].set_value("wrong")
    next(button for button in app.button if button.label == "解锁").click().run()
    assert not app.exception and seen == []
    app.text_input[0].set_value("offline-fixture")
    next(button for button in app.button if button.label == "解锁").click().run()
    assert not app.exception and seen == ["status", "main"]
    assert app.radio[0].value == "待跟踪"
    assert any(button.help == "标记了结" for button in app.button)
    app.secrets["dingtalk_radar_password"] = "changed"
    app.run()
    assert not app.exception and seen == ["status", "main"]
    assert len(app.radio) == 0


def test_sync_reloads_stale_github_helper_module_and_page_hides_false_stale_banner(monkeypatch):
    from types import SimpleNamespace
    from streamlit.testing.v1 import AppTest

    reloaded = []
    real_github = cloud.github
    stale = SimpleNamespace(get_backup_sync_config=real_github.get_backup_sync_config)
    monkeypatch.setattr(cloud, "github", stale)
    monkeypatch.setattr(cloud.importlib, "reload", lambda mod: reloaded.append(mod) or real_github)
    assert cloud._github_module() is real_github
    assert reloaded == [stale]

    monkeypatch.setenv("STREAMLIT_CLOUD", "fixture")
    monkeypatch.setattr(cloud, "load_status", lambda **_: cloud.result("network_error"))
    monkeypatch.setattr(cloud, "load_document", lambda **_: cloud.result("network_error"))
    app = AppTest.from_file(str(PAGE), default_timeout=10)
    app.secrets["dingtalk_radar_password"] = "offline-fixture"
    app.run()
    app.text_input[0].set_value("offline-fixture")
    next(button for button in app.button if button.label == "解锁").click().run()
    assert not app.exception
    assert any("暂时无法连接雷达私有仓库" in w.value for w in app.warning)
    assert not any("采集器可能已停止" in e.value for e in app.error)
    assert any(button.label == "🔄 刷新" for button in app.button)
