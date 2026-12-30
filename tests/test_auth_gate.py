import builtins
import io
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.runtime.scriptrunner import RerunException, StopException
from streamlit.runtime.scriptrunner_utils.script_requests import RerunData
from streamlit.testing.v1 import AppTest

from utils import auth_gate


ROOT = Path(__file__).resolve().parents[1]


def test_auth_gate_renders_centered_card_and_escapes_text():
    app = AppTest.from_string(
        """
import streamlit as st
from utils.auth_gate import auth_gate_card

with auth_gate_card(code="M08", title="预算 <台账>", note="试用 & 核验"):
    st.text_input("口令", type="password")
"""
    ).run()
    assert not app.exception
    styles, header, footer = [item.value for item in app.markdown]
    assert ".st-key-auth-gate-card" in styles and "max-width: 420px" in styles
    assert "margin: clamp(1.5rem, 8vh, 4.5rem) auto 0" in styles
    assert "M08 · PRIVATE" in header and "预算 &lt;台账&gt;" in header
    assert "试用 &amp; 核验" in header and "<svg" in header
    assert 'width="32" height="32"' in header
    assert app.text_input[0].label == "口令"
    assert "仅本次会话有效 · 回车快捷提交" in footer


def test_auth_gate_card_is_cleared_before_the_page_reruns():
    app = AppTest.from_string(
        """
import streamlit as st
from streamlit.runtime.scriptrunner import RerunException
from utils.auth_gate import auth_gate_card

try:
    with auth_gate_card(code="M40", title="工作台"):
        st.rerun()
except RerunException:
    st.text("rerun")
"""
    ).run()
    assert not app.exception
    assert [item.value for item in app.text] == ["rerun"]
    assert "auth-gate-title" not in "".join(item.value for item in app.markdown[1:])


@pytest.mark.parametrize(
    "code, filename, title, button_label, auth_key",
    [
        ("M08", "05_8_budget.py", "预算速记台账", "进入台账", "budget_authenticated"),
        ("M13", "00_13_llm_budget.py", "LLM 余额管理", "进入余额管理", "llm_budget_authenticated"),
        ("M14", "14_todos.py", "待办清单", "进入待办清单", "todo_authenticated"),
        ("M34", "33_34_work_guides.py", "工作导航", "进入工作导航", "m34_authenticated"),
        ("M38", "37_38_dingtalk_radar.py", "钉钉事项雷达", "解锁", "m38_auth"),
        ("M40", "39_40_workbench.py", "工作台", "进入工作台", "m40_auth"),
    ],
    ids=["M08", "M13", "M14", "M34", "M38", "M40"],
)
def test_locked_page_rejects_wrong_password_without_side_effects(
    code, filename, title, button_label, auth_key, monkeypatch,
):
    blocked = Mock(side_effect=AssertionError("locked page attempted network or data access"))
    connect = socket.socket.connect

    def guarded_connect(sock, address):
        # On Windows, AppTest's event loop uses a local socket pair for wakeups.
        if sys._getframe(1).f_code is getattr(socket.socketpair, "__code__", None):
            return connect(sock, address)
        return blocked(address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(subprocess, "Popen", blocked)
    monkeypatch.setattr(sqlite3, "connect", blocked)

    def guard_data_writes(open_file):
        def guarded(file, mode="r", *args, **kwargs):
            if any(flag in mode for flag in "wax+") and isinstance(file, (str, Path)):
                if Path(file).resolve().is_relative_to(ROOT / "data"):
                    blocked(file)
            return open_file(file, mode, *args, **kwargs)

        return guarded

    monkeypatch.setattr(builtins, "open", guard_data_writes(builtins.open))
    monkeypatch.setattr(io, "open", guard_data_writes(io.open))

    app = AppTest.from_file(str((ROOT / "pages" / filename).resolve()))
    app.secrets["budget_password"] = "fake-gate-password"
    app.secrets["dingtalk_radar_password"] = "fake-gate-password"
    app.run()
    assert not app.exception and not app.error

    app.text_input[0].input("incorrect-password")
    next(button for button in app.button if button.label == button_label).click().run()

    assert not app.exception
    rendered = "\n".join(item.value for item in app.markdown)
    assert ".st-key-auth-gate-card" in rendered
    assert "margin: clamp(1.5rem, 8vh, 4.5rem) auto 0" in rendered
    assert f"{code} · PRIVATE" in rendered
    assert f'<h1 class="auth-gate-title">{title}</h1>' in rendered
    expected_error = "密码不正确。" if code == "M38" else "密码不正确，请重新输入。"
    assert [item.value for item in app.error] == [expected_error]
    assert auth_key not in app.session_state
    blocked.assert_not_called()


@pytest.mark.parametrize("error", [StopException(), RerunException(RerunData())])
def test_auth_gate_propagates_streamlit_control_flow_without_footer(monkeypatch, error):
    rendered = []
    monkeypatch.setattr(auth_gate.st, "markdown", lambda body, **kwargs: rendered.append(body))

    with pytest.raises(type(error)):
        with auth_gate.auth_gate_card(code="M08", title="预算台账"):
            raise error

    assert len(rendered) == 2
    assert all("仅本次会话有效" not in item for item in rendered)
