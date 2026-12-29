"""One verified minute archive and material-based monthly routing."""

from pathlib import Path

import pytest

from integrations.file_distribution import engine
from integrations.file_distribution.school_calendar import filing_month
from tests.test_file_distribution_engine import write_minutes, digest, inventory, read_events


@pytest.mark.parametrize('evidence,period,month', [
    (['会议时间：2026年10月27日', '第7周'], '2026-2027-1', '10月'),
    (['会议时间：2026年11月1日', '第7周'], '2026-2027-1', '11月'),
    (['会议日期：10月27日'], '2026-2027-1', '10月'),
    (['第4周'], '2026-2027-1', '10月'),
    (['考试周'], '2026-2027-1', '01月'),
    (['会议日期：2025年10月20日'], '2025-2026-1', '10月'),
])
def test_filing_month_uses_dates_before_week_ranges(evidence, period, month):
    assert filing_month(evidence, period) == (month, '')


@pytest.mark.parametrize('evidence,period', [
    (['第7周'], '2026-2027-1'), (['第16周'], '2026-2027-1'),
    (['2026年10月31日—11月1日'], '2026-2027-1'),
    (['第4周'], '2025-2026-1'), (['10月20日'], '2025-2026-1'),
])
def test_ambiguous_months_need_review(evidence, period):
    month, error = filing_month(evidence, period)
    assert not month and error


def test_selected_minutes_have_only_one_target_and_duplicates_stay(tmp_path):
    (tmp_path / "会议与考勤").mkdir()
    source = write_minutes(tmp_path)
    data = source.read_bytes()
    plan = engine.scan(tmp_path, "weekly")
    result = engine.execute(plan, [source.name])
    target = tmp_path / "会议与考勤/2026-2027-1/10月/系部例会/医学信息工程系/医学信息工程系-会议纪要-第7周.docx"
    assert result.moved == 1 and list(tmp_path.rglob("*.docx")) == [target]
    assert target.read_bytes() == data
    logged = next(event["file"] for event in read_events(result) if event["event"] == "planned")
    assert logged["destination"] == str(target) and logged["sha256"] == digest(target)
    source.write_bytes(data)
    before = inventory(tmp_path)
    assert engine.scan(tmp_path, "weekly").items[0].status == "duplicate"
    assert inventory(tmp_path) == before


@pytest.mark.parametrize("stamp,month", [("20261004", "09月"), ("20261101", "10月"),
                                          ("20261206", "11月"), ("20270103", "12月")])
def test_attendance_uses_monday_even_if_date_is_next_month(tmp_path, stamp, month):
    (tmp_path / "会议与考勤").mkdir()
    (tmp_path / f"医学影像系考勤{stamp}.png").write_bytes(b"test")
    item, = engine.scan(tmp_path, "weekly").items
    assert Path(item.destination).parent == tmp_path / "会议与考勤/2026-2027-1" / month / "考勤/医学影像系"
