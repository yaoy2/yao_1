"""Deterministic rerun limits, exercised with disposable snapshots and no server."""

import socket
import subprocess
from unittest.mock import Mock

from tests.test_page_cloud_refresh import page_session, submit_record


# Leave approximately 20% headroom over the measured one-record renders.
MARKDOWN_LIMIT = {"memo": 38_000, "budget": 35_000, "todo": 36_000}


def test_read_only_reruns_stay_local_and_leave_data_untouched(page_session, monkeypatch):
    app, api, _, prefix, field, label, data_dir = page_session
    submit_record(app, prefix, field, label, "10" if prefix == "budget" else "重绘校验记录")
    assert not app.error
    api.reads.clear()
    api.writes.clear()

    connect = Mock(side_effect=AssertionError("read-only rerender opened a socket"))
    popen = Mock(side_effect=AssertionError("read-only rerender started a process"))
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(subprocess, "Popen", popen)

    def files():
        return {
            path.relative_to(data_dir): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in data_dir.rglob("*")
            if path.is_file()
        }

    original = files()
    assert original
    sizes = []
    for _ in range(3):
        app.run()
        assert not app.exception and not app.error
        assert files() == original
        sizes.append(sum(len(item.value.encode("utf-8")) for item in app.markdown))

    connect.assert_not_called()
    popen.assert_not_called()
    assert api.reads == api.writes == []
    assert 0 < max(sizes) <= MARKDOWN_LIMIT[prefix]
    print(f"{prefix}: {sizes} Markdown bytes")
