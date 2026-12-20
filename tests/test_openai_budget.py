"""Offline checks for the OpenAI Admin API wire format and the M13 session."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path

import pytest
import requests
from streamlit.testing.v1 import AppTest

from utils import openai_budget as budget
from utils.openai_budget_view import render_projects


NOW = datetime(2026, 12, 20, 16, 1, tzinfo=timezone.utc)
TOKEN = "test-only-admin"
PAGE = Path(__file__).resolve().parents[1] / "pages" / "00_13_llm_budget.py"


def listing(*rows, **extra):
    return {"data": list(rows), "has_more": False, **extra}


def cost(pid, amount):
    return {"project_id": pid, "amount": {"currency": "usd", "value": amount},
            "list_amount": {"currency": "usd", "value": 90}}


@pytest.fixture
def api(monkeypatch):
    calls = []
    routes = {
        ("/projects", None): listing({"id": "p1", "name": "Team <A>"},
                                    has_more=True, last_id="p1"),
        ("/projects", "p1"): listing({"id": "p2", "name": "旧组", "status": "archived"}),
        ("/costs", None): listing({"results": [cost("p1", 1.105), cost(None, 5)]},
                                  has_more=True, next_page="next"),
        ("/costs", "next"): listing({"results": [cost("p1", 0.895), cost("p1", -0.3)]}),
        ("/projects/p1/spend_limit", None): {
            "threshold_amount": 1234, "currency": "USD", "interval": "month",
            "enforcement": {"status": "inactive"},
        },
        ("/projects/p1/api_keys", None): listing(
            {"id": "k1", "name": "机器 <script>", "status": "active",
             "expires_at": int((NOW + timedelta(days=1)).timestamp()),
             "owner": {"email": "private@example.org"}, "value": "must-not-expose"},
            has_more=True, last_id="k1"),
        ("/projects/p1/api_keys", "k1"): listing(
            {"id": "k2", "name": "研发", "status": "active", "expires_at": None},
            {"id": "k3", "name": "已停", "status": "inactive", "expires_at": int(NOW.timestamp())},
            {"id": "k4", "name": "旧密钥", "status": "inactive", "deleted_at": 1}),
        ("/projects/p2/spend_limit", None): 404,
        ("/projects/p2/api_keys", None): listing(),
    }

    def request(session, method, url, *, headers, params, timeout, allow_redirects):
        assert method == "GET" and not allow_redirects and timeout
        assert url.startswith("https://api.openai.com/v1/organization/")
        assert headers["Authorization"] == "Bearer " + TOKEN
        assert TOKEN not in url and TOKEN not in str(params)
        path, params = url.removeprefix(budget.BASE), params or {}
        calls.append((path, params))
        data = routes[(path, params.get("after") or params.get("page"))]
        if isinstance(data, Exception):
            raise data
        response = requests.Response()
        response.status_code = data if isinstance(data, int) else 200
        payload = data if response.status_code == 200 else {"error": {"message": TOKEN}}
        response._content = json.dumps(payload).encode()
        return response

    monkeypatch.setattr(requests.Session, "request", request)
    return routes, calls


def test_all_pages_month_boundaries_costs_and_key_privacy(api):
    _, calls = api
    progress = []
    report = budget.fetch_report(TOKEN, now=NOW, progress=lambda n, total: progress.append((n, total)))
    assert progress == [(1, 2), (2, 2)]
    first, old = report.projects
    assert first.limit == Decimal("12.34") and first.spent == Decimal("1.70")
    assert first.remaining == Decimal("10.64") and report.unassigned == 5
    assert old.archived and old.spent == 0 and old.limit is None and old.remaining is None
    assert old.limit_error and not old.keys and not old.keys_error
    assert [k.id for k in first.keys] == ["k1", "k2", "k3", "k4"]
    assert first.keys[1].expiry_known and not first.keys[-1].expiry_known
    assert not any(s in repr(report) for s in (TOKEN, "must-not-expose", "private@example.org"))
    assert len(calls) == 9
    for path, params in calls:
        if path == "/projects":
            assert params["include_archived"] == "true"
        if path == "/costs":
            assert params["group_by"] == "project_id" and params["limit"] >= 31
            assert params["start_time"] == int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
            assert params["end_time"] == int(NOW.timestamp())
        if path.endswith("/api_keys"):
            assert params["status"] == "all" and params["owner_project_access"] == "any"
    html = render_projects(report)
    for value in ("$12.34", "$1.70", "$10.64", "已归档", "未设到期日", "到期时间未知",
                  "已过期", "已撤销", "2026-12-22 00:01:00", "Team &lt;A&gt;", "&lt;script&gt;"):
        assert value in html
    assert "<script>" not in html and html.count("<details>") == 2
    filtered = render_projects(report, "研发")
    assert "<details open>" in filtered and "旧组" not in filtered
    assert not render_projects(report, "no match")


@pytest.mark.parametrize("bad", [403, 429, requests.Timeout(TOKEN), {"data": []},
                                 listing({"results": [{"project_id": "p1"}]}),
                                 listing({"results": []}, has_more=True, next_page="next")])
def test_incomplete_costs_never_look_like_available_credit(api, bad):
    routes, _ = api
    routes["/costs", "next"] = bad
    routes["/projects/p2/api_keys", None] = 403
    report = budget.fetch_report(TOKEN, now=NOW)
    assert report.cost_error and TOKEN not in repr(report)
    assert all(p.spent is None and p.remaining is None for p in report.projects)
    assert report.projects[0].limit and report.projects[0].keys
    assert report.projects[1].keys_error and "读取失败" in render_projects(report)


def test_overrun_and_failed_limit_are_distinct(api):
    routes, _ = api
    routes["/projects/p1/spend_limit", None]["threshold_amount"] = 100
    routes["/projects/p2/spend_limit", None] = 403
    report = budget.fetch_report(TOKEN, now=NOW)
    assert report.projects[0].remaining == Decimal("-0.70")
    assert report.projects[1].remaining is None and "权限" in report.projects[1].limit_error
    assert "超出 $0.70" in render_projects(report)


def test_invalid_credential_pagination_and_no_redirects(api):
    routes, calls = api
    for value in ("", "sk-proj-test", "line\nbreak"):
        with pytest.raises(budget.QueryError):
            budget.fetch_report(value)
    assert not calls
    for failure in (401, 302, requests.ConnectionError(TOKEN), listing(has_more=True, last_id="p1")):
        routes["/projects", "p1"] = failure
        with pytest.raises(budget.QueryError) as error:
            budget.fetch_report(TOKEN)
        assert TOKEN not in str(error.value)


def click(app, label):
    next(button for button in app.button if button.label == label).click().run()
    assert not app.exception


def test_form_refresh_search_logout_and_new_session(api, monkeypatch):
    routes, calls = api
    monkeypatch.delenv("BUDGET_PASSWORD", raising=False)
    app = AppTest.from_file(str(PAGE)).run()
    assert not app.exception and not calls
    assert app.text_input(key="m13_input").proto.type == 1
    app.text_input(key="m13_input").input(TOKEN)
    click(app, "查询全部项目")
    assert [item.value for item in app.metric[:3]] == ["2", "$1.70", "4"]
    assert "m13_input" not in app.session_state and "m13_pending" not in app.session_state
    assert TOKEN not in str([item.proto for item in app.main])
    count = len(calls)
    app.text_input(key="m13_search").input("研发").run()
    assert len(calls) == count and not app.exception
    assert not AppTest.from_file(str(PAGE)).run().metric
    routes["/projects", None] = requests.Timeout(TOKEN)
    click(app, "刷新全部")
    assert app.warning and app.metric and TOKEN not in app.warning[0].value
    routes["/projects", None] = listing({"id": "p1"})
    click(app, "刷新全部")
    assert app.metric[0].value == "1" and not app.warning
    click(app, "退出并清除")
    assert not app.metric and "m13_report" not in app.session_state
    assert "m13_token" not in app.session_state and "m13_search" not in app.session_state


@pytest.mark.parametrize("path", ["/projects", "/costs", "/projects/p1/spend_limit", "/projects/p1/api_keys"])
def test_password_and_revocation_do_not_leave_private_results(api, path):
    routes, calls = api
    app = AppTest.from_file(str(PAGE))
    app.secrets["budget_password"] = "test-gate"
    app.run()
    assert not calls and not app.metric
    app.text_input[0].input("test-gate")
    click(app, "进入余额管理")
    app.text_input(key="m13_input").input(TOKEN)
    click(app, "查询全部项目")
    assert app.metric
    routes[path, None] = 401
    click(app, "刷新全部")
    assert app.error and TOKEN not in app.error[0].value
    assert "m13_token" not in app.session_state and not app.metric
    assert app.text_input(key="m13_input").value == ""
