"""Personal collection rule on synthetic folders; no real Ding2026 material is read or moved."""

import hashlib
import json
from pathlib import Path

import pytest

from integrations.file_distribution import collection, engine


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch):
    folder = tmp_path / "cache"
    monkeypatch.setenv("M20_CACHE_DIR", str(folder))
    return folder


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "Ding2026"
    folder.mkdir()
    return folder


def write(path: Path, data: bytes | str = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    return path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


ARCHIVED = "---\ntitle: 一篇文章\nauthor: 某作者\nsource_url: https://example.com/a\narchived_at: 2026-11-28\n---\n\n# 一篇文章\n"


def build(root: Path) -> None:
    write(root / "冯骥_后AI时代最重要的问题_2026_11_30.pdf", b"%PDF-1.4 article")
    write(root / "0-FY2027部门预算模板-健康学院.xlsx", b"budget")
    article = root / "workbuddy (1)" / "workbuddy-后AI时代最重要的问题"
    write(article / "workbuddy-后AI时代最重要的问题.html", '<p>正文</p><img src="media/img01.jpg"><img src="media/img02.png">')
    write(article / "后AI时代最重要的问题.md", "![图1](media/img01.jpg)\n![图2](media/img02.png)\n")
    write(article / "media" / "img01.jpg", b"jpg-1")
    write(article / "media" / "img02.png", b"png-2")
    write(root / "workbuddy (1)" / "raw" / "workbuddy-谷歌账号登录二维码卡死-20261127.md", ARCHIVED)
    mixed = root / "90_中转" / "混放"
    write(mixed / "情绪地图调研.html", '<img src="img/p.png">')
    write(mixed / "情绪地图调研.pdf", b"%PDF-1.4 report")
    write(mixed / "img" / "p.png", b"png-p")
    write(mixed / "另一份.pdf", b"%PDF-1.4 other")
    write(root / "90_中转" / "AI工具应用专题培训通知.docx", b"docx")
    write(root / "90_中转" / "NuPhy Air75 V3 用户手册.pdf", b"%PDF-1.4 manual")
    write(root / "90_中转" / "佛本是道.txt", "道" * 400_000)
    write(root / "转Epub" / "metadata.db", b"calibre")
    write(root / "转Epub" / "Ma Bo Yong" / "Book (2)" / "book.mobi", b"mobi")
    write(root / "workbuddy" / "大肥鱼-部署手册.html", "<p>not scanned</p>")
    write(root / "01_学院知识库" / "制度.pdf", b"%PDF-1.4 policy")


def items_by_name(plan):
    return {item.name: item for item in plan.items}


def test_preview_groups_formats_classifies_and_writes_nothing(root, cache_dir):
    build(root)
    before = inventory(root)
    plan = engine.scan(root, ("collection",))
    assert inventory(root) == before
    assert (cache_dir / collection.CACHE_FILE).is_file()
    items = items_by_name(plan)

    single = items["冯骥_后AI时代最重要的问题_2026_11_30.pdf"]
    assert (single.status, single.kind, single.collection_form) == ("ready", "文章与参考", "file")
    assert single.manual_selection
    assert Path(single.destination) == root / "个人收藏" / "文章与参考" / single.name

    folder = items["workbuddy (1)/workbuddy-后AI时代最重要的问题"]
    assert folder.collection_form == "folder" and len(folder.members) == 4
    assert Path(folder.destination) == root / "个人收藏" / "文章与参考" / "workbuddy-后AI时代最重要的问题"

    group = items["90_中转/混放/情绪地图调研.html"]
    assert group.collection_form == "group"
    assert sorted(group.members) == ["90_中转/混放/img/p.png", "90_中转/混放/情绪地图调研.html", "90_中转/混放/情绪地图调研.pdf"]
    assert "90_中转/混放/另一份.pdf" in items

    assert items["workbuddy (1)/raw/workbuddy-谷歌账号登录二维码卡死-20261127.md"].reason.startswith("带作者")
    assert items["90_中转/NuPhy Air75 V3 用户手册.pdf"].kind == "设备资料"
    assert items["90_中转/佛本是道.txt"].kind == "藏书"
    library = items["转Epub"]
    assert (library.collection_form, library.kind, library.collection_key) == ("library", "藏书", "library:转Epub")
    assert items["90_中转/AI工具应用专题培训通知.docx"].status == "work"
    assert items["0-FY2027部门预算模板-健康学院.xlsx"].status == "work"
    assert not any(name.startswith(("workbuddy/", "01_学院知识库/")) for name in items)
    assert "90_中转/混放/img/p.png" not in items


def test_selected_units_move_with_images_and_unselected_stay(root):
    build(root)
    plan = engine.scan(root, ("collection",))
    names = ["冯骥_后AI时代最重要的问题_2026_11_30.pdf", "workbuddy (1)/workbuddy-后AI时代最重要的问题",
             "90_中转/混放/情绪地图调研.html", "转Epub"]
    hashes = {name: digest(root / name) for name in ["冯骥_后AI时代最重要的问题_2026_11_30.pdf", "90_中转/混放/img/p.png"]}
    result = engine.execute(plan, names)
    statuses = {item.name: item.status for item in result.items if item.name in names}
    assert set(statuses.values()) == {"moved"}, [(i.name, i.reason) for i in result.items if i.name in names]

    base = root / "个人收藏"
    assert digest(base / "文章与参考" / "冯骥_后AI时代最重要的问题_2026_11_30.pdf") == hashes["冯骥_后AI时代最重要的问题_2026_11_30.pdf"]
    moved_page = base / "文章与参考" / "workbuddy-后AI时代最重要的问题"
    assert (moved_page / "media" / "img02.png").read_bytes() == b"png-2"
    assert not (root / "workbuddy (1)" / "workbuddy-后AI时代最重要的问题").exists()
    grouped = base / "文章与参考" / "情绪地图调研"
    assert sorted(p.relative_to(grouped).as_posix() for p in grouped.rglob("*") if p.is_file()) == [
        "img/p.png", "情绪地图调研.html", "情绪地图调研.pdf"]
    assert digest(grouped / "img" / "p.png") == hashes["90_中转/混放/img/p.png"]
    assert (root / "90_中转" / "混放" / "另一份.pdf").is_file()
    assert (base / "藏书" / "转Epub" / "Ma Bo Yong" / "Book (2)" / "book.mobi").is_file()
    assert (root / "90_中转" / "佛本是道.txt").is_file()

    events = [json.loads(line) for line in Path(result.log_path).read_text(encoding="utf-8").splitlines()]
    planned = [e["file"] for e in events if e["event"] == "planned"]
    assert {entry["name"] for entry in planned} == set(names)
    assert all(entry["member_hashes"] and entry["kind"] in collection.CATEGORIES for entry in planned)

    again = items_by_name(engine.scan(root, ("collection",)))
    assert not set(names) & set(again)


def test_not_collection_mark_hides_until_content_changes(root):
    build(root)
    notice = items_by_name(engine.scan(root, ("collection",)))["90_中转/AI工具应用专题培训通知.docx"]
    collection.record_judgements(root, [{"key": notice.collection_key, "decision": "not_collection", "name": notice.name}])
    assert items_by_name(engine.scan(root, ("collection",)))[notice.name].status == "excluded"
    write(root / notice.name, b"docx changed")
    assert items_by_name(engine.scan(root, ("collection",)))[notice.name].status == "work"


def test_seeded_file_hash_overrides_suggestion_and_category(root):
    build(root)
    image = write(root / "IMG_3545.png", b"strategy-table")
    collection.record_judgements(root, [{"key": digest(image), "decision": "collection", "category": "文章与参考",
                                         "name": "IMG_3545.png", "source": "seed"}])
    item = items_by_name(engine.scan(root, ("collection",)))["IMG_3545.png"]
    assert (item.status, item.kind, item.reason) == ("ready", "文章与参考", "第一批已确认的个人收藏")


def test_apply_category_turns_work_item_into_candidate(root):
    build(root)
    item = items_by_name(engine.scan(root, ("collection",)))["90_中转/AI工具应用专题培训通知.docx"]
    updated = collection.apply_category(root, item, "设备资料")
    assert (updated.status, updated.kind) == ("ready", "设备资料")
    assert Path(updated.destination) == root / "个人收藏" / "设备资料" / "AI工具应用专题培训通知.docx"


def test_existing_content_and_batch_copies_are_duplicates(root):
    build(root)
    write(root / "个人收藏" / "文章与参考" / "旧名字.pdf", b"%PDF-1.4 article")
    write(root / "workbuddy (1)" / "raw" / "复制件.md", ARCHIVED)
    items = items_by_name(engine.scan(root, ("collection",)))
    assert items["冯骥_后AI时代最重要的问题_2026_11_30.pdf"].status == "duplicate"
    assert "个人收藏" in items["冯骥_后AI时代最重要的问题_2026_11_30.pdf"].reason
    pair = [items["workbuddy (1)/raw/workbuddy-谷歌账号登录二维码卡死-20261127.md"], items["workbuddy (1)/raw/复制件.md"]]
    assert sorted(item.status for item in pair) == ["duplicate", "ready"]
    assert not any(name.startswith("个人收藏/") for name in items)


def test_name_collision_and_shared_images_are_kept(root):
    build(root)
    write(root / "个人收藏" / "设备资料" / "NuPhy Air75 V3 用户手册.pdf", b"different manual")
    shared = root / "90_中转" / "共用"
    write(shared / "甲.html", '<img src="pic.png">')
    write(shared / "乙.html", '<img src="pic.png">')
    write(shared / "pic.png", b"pic")
    outside = root / "90_中转" / "越界"
    write(outside / "丙.md", "![x](../pic.png)")
    items = items_by_name(engine.scan(root, ("collection",)))
    assert items["90_中转/NuPhy Air75 V3 用户手册.pdf"].status == "collision"
    assert items["90_中转/共用/甲.html"].status == "review"
    assert "也被其他文章使用" in items["90_中转/共用/甲.html"].reason
    assert items["90_中转/越界/丙.md"].status == "review"


def test_change_after_preview_blocks_move(root):
    build(root)
    plan = engine.scan(root, ("collection",))
    write(root / "90_中转" / "混放" / "img" / "p.png", b"png-changed")
    result = engine.execute(plan, ["90_中转/混放/情绪地图调研.html"])
    item = next(item for item in result.items if item.name == "90_中转/混放/情绪地图调研.html")
    assert item.status == "changed"
    assert (root / "90_中转" / "混放" / "情绪地图调研.html").is_file()
    assert not (root / "个人收藏").exists()


def test_date_filter_uses_newest_member(root):
    build(root)
    plan = engine.scan(root, ("collection",), start_date="2000-01-01")
    assert plan.date_excluded_count == 0 and plan.items


def test_collection_combines_with_other_rules_without_double_listing(root):
    build(root)
    write(root / "医学影像系-会议纪要-第7周.docx", b"not a real docx")
    plan = engine.scan(root, ("minutes", "collection"))
    names = [item.name for item in plan.items]
    assert names.count("医学影像系-会议纪要-第7周.docx") == 1


def test_group_with_new_pdf_or_images_is_not_blocked_by_existing_html(root):
    html_body = '<p>正文</p><img src="img/p.png">'
    # Existing collection only has the bare HTML (and an unrelated article happens to hold the same image)
    write(root / "个人收藏" / "文章与参考" / "旧名.html", html_body)
    write(root / "个人收藏" / "文章与参考" / "另一篇文章" / "img" / "p.png", b"png-p")

    # Incoming group brings the same HTML plus a new companion PDF and its image
    incoming = root / "90_中转" / "补全组"
    write(incoming / "情绪地图调研.html", html_body)
    write(incoming / "情绪地图调研.pdf", b"%PDF-1.4 report")
    write(incoming / "img" / "p.png", b"png-p")
    write(incoming / "另一份.pdf", b"%PDF-1.4 other")

    items = items_by_name(engine.scan(root, ("collection",)))
    group = items["90_中转/补全组/情绪地图调研.html"]
    assert group.collection_form == "group"
    assert group.status == "ready"

    # Once a single archived folder already holds all members of the group, a copy IS flagged as duplicate
    archived_dir = root / "个人收藏" / "文章与参考" / "已归档完整版"
    write(archived_dir / "情绪地图调研.html", html_body)
    write(archived_dir / "情绪地图调研.pdf", b"%PDF-1.4 report")
    write(archived_dir / "img" / "p.png", b"png-p")

    items_after = items_by_name(engine.scan(root, ("collection",)))
    group_after = items_after["90_中转/补全组/情绪地图调研.html"]
    assert group_after.status == "duplicate"
    assert "个人收藏/文章与参考/已归档完整版" in group_after.reason

