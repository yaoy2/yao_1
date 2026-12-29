import hashlib
import json
from pathlib import Path

import pytest

from integrations.file_distribution import dingtalk_dispatch as ding, engine
from tests.test_file_distribution_invoices import write_invoice


def _write(root, name, number=17, suffix=""):
    return write_invoice(root, name, f"成都东软学院健康医疗科技学院文件\n"
                         f"成东软健康院发〔2026〕{number}号 签发人：测试\n"
                         f"关于召开业务会议的通知\n各系、部：\n合成测试内容{suffix}\n"
                         "健康医疗科技学院 2026 年 11 月 20 日印发")


def test_real_pdf_archives_only_after_confirmation_and_retries_sync(tmp_path, monkeypatch):
    (tmp_path / "通知发文").mkdir()
    source = _write(tmp_path, "健康院发【2026】17号-示例.pdf")
    untouched = write_invoice(tmp_path, "校发[2026]1号-学校通知.pdf", "校发〔2026〕1号")

    def offline(root):
        assert root == tmp_path
        raise ding.DingTalkError("未登录")

    monkeypatch.setattr(engine.DingTalkRegister, "connect", offline)
    plan = engine.scan(tmp_path, "dispatch")
    item, = plan.items
    assert Path(item.destination).parent == tmp_path / "通知发文/学院发文/2026"
    assert source.exists() and not Path(item.destination).exists()
    assert (item.document_number, item.document_title, item.document_date) == (
        "成东软健康院发〔2026〕17号", "关于召开业务会议的通知", "2026-11-20")
    result = engine.execute(plan, [source.name])
    result_item, = result.items
    assert result_item.status == "moved" and result_item.ding_status == "pending"
    assert untouched.exists() and not source.exists()
    assert hashlib.sha256(Path(item.destination).read_bytes()).hexdigest() == item.sha256

    class Register:
        def __init__(self, root):
            assert root == tmp_path

        def register(self, selected, archived):
            assert archived == Path(item.destination)
            assert selected.document_number == item.document_number
            return "已确认"

    monkeypatch.setattr(engine.DingTalkRegister, "connect", Register)
    retry, = engine.retry_dispatch_sync(tmp_path).items
    assert retry.ding_status == "synced"
    assert not engine.retry_dispatch_sync(tmp_path).items


def test_dispatch_duplicate_and_conflicting_version_use_canonical_number(tmp_path):
    (tmp_path / "通知发文").mkdir()
    first = _write(tmp_path, "成东软健康院发〔2026〕17号-测试.pdf")
    second = _write(tmp_path, "健康院发[2026]17号-另一版.pdf", suffix="不同")
    bad = _write(tmp_path, "健康院发[2026]19号-文号不一致.pdf", number=18)
    rows = {item.name: item for item in engine.scan(tmp_path, "dispatch").items}
    assert rows[first.name].status == rows[second.name].status == "collision"
    assert rows[bad.name].status == "review"


def test_ding_register_creates_one_row_and_verifies_it_on_retry(tmp_path, monkeypatch):
    pdf = tmp_path / "测试.pdf"
    pdf.write_bytes(b"test PDF")
    item = engine.PlanItem(pdf.name, str(pdf), period="2026", size=8,
                           sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
                           document_number="成东软健康院发〔2026〕17号", document_title="关于测试的通知",
                           document_date="2026-11-20")
    fields = {ding.NUMBER_FIELD: "num", ding.TITLE_FIELD: "title", ding.DATE_FIELD: "date", ding.ATTACHMENT_FIELD: "pdf"}
    rows, creates = [], []

    def call(exe, app, group, action, *args):
        if (group, action) == ("record", "query"):
            return {"records": rows}
        if (group, action) == ("attachment", "upload"):
            return {"uploadUrl": "https://test.aliyuncs.com/test", "fileToken": "test-token"}
        assert (group, action) == ("record", "create")
        record, = json.loads(Path(args[-1]).read_text(encoding="utf-8"))
        creates.append(record)
        rows.append({"recordId": "record1", **record})
        return {}

    monkeypatch.setattr(ding, "_call", call)
    monkeypatch.setattr(ding, "_put", lambda url, content, headers: None)
    register = ding.DingTalkRegister(Path("test-dws"), "base", "table", fields)
    assert "回读确认" in register.register(item, pdf)
    assert "已有" in register.register(item, pdf)
    assert len(creates) == 1
    assert creates[0]["cells"] == {"num": "成东软健康院发[2026]17号", "title": "关于测试的通知",
                                      "date": "2026-11-20", "pdf": [{"fileToken": "test-token"}]}


def _link(base):
    return f"https://alidocs.dingtalk.com/i/nodes/{base}?iframeQuery=sheetId%3Dexample_table"


@pytest.mark.parametrize("current", [False, True])
@pytest.mark.parametrize("env", [False, True])
def test_runtime_target_aliases_and_paged_query(tmp_path, monkeypatch, current, env):
    target = tmp_path / ding.TARGET_FILE
    target.parent.mkdir(parents=True)
    target.write_text(_link("file_base") + "\n", encoding="utf-8-sig")
    monkeypatch.delenv("M20_DINGTALK_TABLE_URL", raising=False)
    if env:
        monkeypatch.setenv("M20_DINGTALK_TABLE_URL", _link("env_base"))
    monkeypatch.setattr(ding, "_executable", lambda: Path("fake-dws"))
    schema = [(ding.NUMBER_FIELD, "text"), (ding.TITLE_FIELD, "text"),
              (ding.ATTACHMENT_FIELD, "attachment"), (ding.DATE_FIELD, "date")]

    def read(exe, app, group, action, *args):
        assert args[1] == ("env_base" if env else "file_base")
        if group == "base":
            return {"baseName": ding.BASE_NAME} if current else {"base": {"name": ding.BASE_NAME}}
        if group == "table":
            return {"tables": [{"tableId": "example_table", "tableName" if current else "name": ding.TABLE_NAME}]}
        if group == "field":
            return {"fields": [{"fieldId": str(i), "fieldName" if current else "name": name, "type": kind}
                               for i, (name, kind) in enumerate(schema)]}
        assert (group, action) == ("record", "query")
        if "--cursor" not in args:
            return {"records": [], "hasMore": True, "nextCursor": "page2"}
        assert args[-1] == "page2"
        return {"records": [{"recordId": "example", "cells": {
            "0": "健康院发[2026]017号", "2": [{"resourceId": "file1", "filename": "样例.pdf", "size": 32}]}}]}

    monkeypatch.setattr(ding, "_call", read)
    register = ding.DingTalkRegister.connect(tmp_path)
    assert len(register.fields) == 4
    item = engine.PlanItem("样例.pdf", "", period="2026", document_number="成东软健康院发〔2026〕17号")
    assert len(register.matching_records(item.document_number)) == 1
    assert not register.matching_records("成东软健康院发〔2026〕18号")
    assert "保留原记录" in register.register(item, tmp_path / item.name)


def test_missing_local_binding_allows_archive_without_remote_calls(tmp_path, monkeypatch):
    monkeypatch.delenv("M20_DINGTALK_TABLE_URL", raising=False)
    monkeypatch.setattr(ding, "_call", lambda *args: pytest.fail("unexpected remote call"))
    (tmp_path / "通知发文").mkdir()
    source = _write(tmp_path, "健康院发【2026】17号-示例.pdf")
    plan = engine.scan(tmp_path, "dispatch")
    assert "钉钉发文表.txt" in plan.warnings[0]
    item, = engine.execute(plan, [source.name]).items
    assert item.status == "moved" and item.ding_status == "pending" and "钉钉发文表.txt" in item.ding_reason
    assert Path(item.destination).exists()


def test_update_forwards_signed_headers_and_keeps_existing_title(tmp_path, monkeypatch):
    pdf = tmp_path / "样例.pdf"
    pdf.write_bytes(b"fixture")
    item = engine.PlanItem(pdf.name, "", period="2026", size=7, sha256=hashlib.sha256(b"fixture").hexdigest(),
                           document_number="成东软健康院发〔2026〕17号", document_title="新标题", document_date="2026-12-01")
    fields = {ding.NUMBER_FIELD: "num", ding.TITLE_FIELD: "title", ding.DATE_FIELD: "date", ding.ATTACHMENT_FIELD: "pdf"}
    row = {"recordId": "example", "cells": {"num": item.document_number, "title": "原标题"}}
    headers = {"Content-Type": "application/pdf", "X-Upload-Signed": "synthetic"}
    puts = []

    def call(exe, app, group, action, *args):
        if (group, action) == ("record", "query"):
            return {"records": [row]}
        if (group, action) == ("attachment", "upload"):
            return {"uploadUrl": "https://test.aliyuncs.com/example", "fileToken": "fixture", "uploadHeaders": headers}
        assert (group, action) == ("record", "update")
        record, = json.loads(Path(args[-1]).read_text(encoding="utf-8"))
        assert record == {"recordId": "example", "cells": {"pdf": [{"fileToken": "fixture"}], "date": "2026-12-01"}}
        row["cells"]["pdf"] = [{"filename": pdf.name, "size": 7, "resourceId": "file1"}]
        return {}

    monkeypatch.setattr(ding, "_call", call)
    monkeypatch.setattr(ding, "_put", lambda url, content, headers: puts.append((content, headers)))
    register = ding.DingTalkRegister(Path("fake-dws"), "fixture", "table", fields)
    assert "回读确认" in register.register(item, pdf)
    assert puts == [(b"fixture", headers)]
    assert not ding._matches_attachment({"fileToken": "other", "filename": pdf.name, "size": 7},
                                        {"fileToken": "fixture"}, pdf.name, 7)
