"""Streamlit entry point for M39 PUBG 仓库."""
from datetime import datetime
import importlib

import streamlit as st

from utils import pubg_vault as vault
from utils import pubg_vault_sync as cloud
from utils.ui_theme import render_home_link

# Cloud can rerun an updated page while its worker still holds the previous modules.
if getattr(vault, "VAULT_VERSION", 0) < 2:
    vault = importlib.reload(vault)
if getattr(cloud, "SYNC_MODULE_VERSION", 0) < 2:
    cloud = importlib.reload(cloud)


TAB_NAMES = ("G币", "开箱与分解", "成长武器", "记事")
TAB_KEY = "m39_tab"
UPLOAD_TYPES = ["png", "jpg", "jpeg", "webp"]
KEEP_EXPIRY = "不改"
WEAPON_HINT = "每行一把，照游戏里的名字写：皮肤 - 枪械，等级可写 Lv.1 或 9/10级，也可不写。"


def _reset_page():
    for key in list(st.session_state):
        if key.startswith("m39_") and key != TAB_KEY:
            del st.session_state[key]


def _nonce(name):
    return st.session_state.get(f"m39_nonce_{name}", 0)


def _bump(name):
    st.session_state[f"m39_nonce_{name}"] = _nonce(name) + 1


def persist(operation, message):
    """Apply an edit to the ledger and save it; after a conflict re-read once and apply the edit again."""
    state = st.session_state
    try:
        document = operation(state["m39_document"])
    except ValueError as error:
        state["m39_error"] = str(error)
        return False
    result = cloud.save_document(document, state["m39_sha"], secrets=st.secrets)
    if result.get("conflict"):
        latest = cloud.load_document(secrets=st.secrets)
        if not latest["ok"]:
            state["m39_error"] = latest["message"]
            return False
        base = latest["document"] or vault.empty_document()
        state.update(m39_document=base, m39_sha=latest["sha"])
        try:
            document = operation(base)
        except ValueError as error:
            state["m39_error"] = f"其他设备刚更新过，已读取最新数据。{error}"
            return False
        result = cloud.save_document(document, latest["sha"], secrets=st.secrets)
    if not result["ok"]:
        state["m39_error"] = result["message"]
        return False
    state.update(m39_document=result["document"], m39_sha=result["sha"], m39_flash=message)
    return True


def _finish(ok, form_name=None):
    if ok:
        if form_name:
            _bump(form_name)
        st.rerun()
    st.error(st.session_state.pop("m39_error", "未保存，请重试。"))


def _upload(files):
    files = files or []
    if len(files) > vault.MAX_SHOTS:
        raise ValueError(f"每条记录最多 {vault.MAX_SHOTS} 张截图。")
    paths = []
    for uploaded in files:
        try:
            data, extension = vault.prepare_shot(uploaded.getvalue())
        except ValueError as error:
            raise ValueError(f"{uploaded.name}：{error}") from None
        result = cloud.upload_shot(data, extension, secrets=st.secrets)
        if not result["ok"]:
            raise ValueError(result["message"])
        if result["path"] not in paths:
            paths.append(result["path"])
    return paths


def _save_with_shots(build, files, message, form_name):
    """Check the edit first, then upload screenshots, then save the ledger that references them."""
    try:
        build(st.session_state["m39_document"], [])
        paths = _upload(files)
    except ValueError as error:
        st.error(str(error))
        return
    _finish(persist(lambda document: build(document, paths), message), form_name)


@st.cache_data(show_spinner=False, max_entries=300)
def _shot_bytes(path, _secrets):
    # Paths are content-addressed, so a cached image can never go stale; failures raise and are not cached.
    result = cloud.load_shot(path, secrets=_secrets)
    if not result["ok"]:
        raise RuntimeError(result["message"])
    return result["data"]


def _show_shots(paths):
    columns = st.columns(3)
    for index, path in enumerate(paths):
        with columns[index % 3]:
            try:
                st.image(_shot_bytes(path, st.secrets), width="stretch")
            except Exception:
                st.caption("这张截图暂时没读到，稍后刷新再看。")


def _lazy_shots(paths, key):
    if not paths:
        return
    panel = st.expander(f"截图（{len(paths)}）", key=key, on_change="rerun")
    if panel.open:
        with panel:
            _show_shots(paths)


def _delete_controls(collection, record_id, label):
    confirm = st.checkbox(f"确认删除这条{label}", key=f"m39_del_ok_{record_id}")
    if st.button("删除", key=f"m39_del_{record_id}", disabled=not confirm):
        _finish(persist(lambda document: vault.delete_record(document, collection, record_id), f"已删除这条{label}。"))


def _clean_level(value):
    return None if value is None else int(value)


# ---------- summary ----------

def _summary(document, moment):
    coins = vault.gcoin_summary(document, moment)
    events = vault.sorted_events(document)
    total, soon, nearest, held = st.columns(4)
    total.metric("有效 G币", f"{coins['total']:,}")
    soon.metric("7 天内到期", f"{coins['soon_total']:,}")
    upcoming = coins["next"]
    nearest.metric("最近一笔到期", f"{upcoming['amount']:,}" if upcoming else "—",
                   help="有效 G币里最早到期的一笔",
                   delta=f"{vault.remaining_label(upcoming, moment)} · {upcoming['expires_at']}" if upcoming else None,
                   delta_color="off", delta_arrow="off")
    last = events[0] if events else None
    held.metric("持有成长武器", len(vault.held_weapons(document)),
                delta=f"{last['date']} {last['kind']} {len(last['items'])} 把" if last else None,
                delta_color="off", delta_arrow="off")


# ---------- G币 ----------

def _gcoin_form():
    with st.expander("登记 G币", expanded=not st.session_state["m39_document"]["gcoins"]):
        choice = st.segmented_control("游戏里显示的剩余时间", vault.EXPIRY_CHOICES, default=vault.EXPIRY_CHOICES[0],
                                      required=True, key="m39_gc_choice")
        name = "gc"
        with st.form(f"m39_gc_form_{_nonce(name)}"):
            left, right = st.columns(2)
            amount = left.number_input("G币数量", min_value=1, max_value=10_000_000, step=100, value=None,
                                       placeholder="例如 500")
            days = None
            note_slot = right
            if choice == "其他天数":
                days = right.number_input("剩余天数", min_value=0, max_value=3650, step=1, value=None,
                                          placeholder="游戏里显示几天就填几")
                note_slot = st
            note = note_slot.text_input("备注（可不填）", max_chars=500)
            st.caption("登记时间自动记为现在。到期按游戏规则推算到当天 08:00；31+天先记最早可能的到期日，"
                       "进入 30 天后再按游戏里的天数改一次。")
            submitted = st.form_submit_button("登记 G币", type="primary")
    if not submitted:
        return
    if amount is None:
        st.error("请填写 G币数量。")
        return
    try:
        expiry = vault.expiry_from_choice(choice, datetime.now(vault.BEIJING), days)
    except ValueError as error:
        st.error(str(error))
        return
    _finish(persist(lambda document: vault.add_gcoin(document, int(amount), expiry["expires_at"],
                                                     expiry["open_ended"], note),
                    f"已登记 {int(amount):,} G币，{choice}。"), name)


def _expiry_text(entry):
    if entry["expires_at"] is None:
        return "长期有效"
    if entry["open_ended"]:
        return f"最早 {entry['expires_at']} 到期（游戏显示 31+天）"
    return f"到期 {entry['expires_at']}"


def _gcoin_row(entry, moment, compact=False):
    color = vault.urgency(entry, moment)
    label = "已用完" if entry["status"] == "已用完" else vault.remaining_label(entry, moment)
    parts = (_expiry_text(entry), f"登记 {vault.registered_label(entry)}", entry["note"])
    text = " · ".join(part for part in parts if part)
    with st.container(border=not compact):
        if compact:
            detail, action = st.columns([5.2, 0.9], vertical_alignment="center")
            detail.markdown(f":{color}-badge[{label}] **{entry['amount']:,}** · {text}")
        else:
            amount, detail, action = st.columns([1.2, 4, 0.9], vertical_alignment="center")
            amount.markdown(f"### {entry['amount']:,}")
            detail.markdown(f":{color}-badge[{label}] {text}")
        with action.popover("操作", width="stretch"):
            with st.form(f"m39_gc_edit_{entry['id']}"):
                new_amount = st.number_input("剩余数量", min_value=1, max_value=10_000_000, value=entry["amount"])
                new_choice = st.selectbox("按游戏现在显示的剩余时间重算到期", (KEEP_EXPIRY,) + vault.EXPIRY_CHOICES)
                new_days = st.number_input("其他天数", min_value=0, max_value=3650, step=1, value=None,
                                           help="上面选「其他天数」时填写")
                new_note = st.text_input("备注", value=entry["note"], max_chars=500)
                if st.form_submit_button("保存修改"):
                    changes = {"amount": int(new_amount), "note": new_note}
                    try:
                        if new_choice != KEEP_EXPIRY:
                            changes.update(vault.expiry_from_choice(new_choice, datetime.now(vault.BEIJING), new_days))
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        _finish(persist(lambda document: vault.update_gcoin(document, entry["id"], **changes),
                                        "G币已更新。"))
            target = "有效" if entry["status"] == "已用完" else "已用完"
            if st.button("恢复为有效" if target == "有效" else "标记已用完", key=f"m39_gc_status_{entry['id']}"):
                _finish(persist(lambda document: vault.update_gcoin(document, entry["id"], status=target),
                                f"已标记为{target}。"))
            _delete_controls("gcoins", entry["id"], "G币记录")


def _gcoin_tab(document, moment):
    _gcoin_form()
    live, closed = vault.sorted_gcoins(document, moment)
    if not live and not closed:
        st.caption("还没有登记 G币。")
    for entry in live:
        _gcoin_row(entry, moment)
    used = [entry for entry in closed if entry["status"] == "已用完"]
    expired = [entry for entry in closed if entry["status"] != "已用完"]
    for title, key, entries in (("已用完", "m39_gc_used", used),
                                ("历史记录 · 过期未用，不计入统计", "m39_gc_history", expired)):
        if not entries:
            continue
        panel = st.expander(f"{title}（{len(entries)}）", key=key, on_change="rerun")
        if panel.open:
            with panel:
                for entry in entries:
                    _gcoin_row(entry, moment, compact=True)


# ---------- 开箱与分解 ----------

def _event_form(document):
    kind = st.segmented_control("登记类型", vault.EVENT_KINDS, default=vault.EVENT_KINDS[0], required=True,
                                key="m39_ev_kind")
    held = vault.held_weapons(document)
    labels = {weapon["id"]: vault.weapon_label(weapon) for weapon in held}
    name = "ev"
    with st.form(f"m39_ev_form_{kind}_{_nonce(name)}"):
        day = st.date_input("日期", value=vault.today(), format="YYYY-MM-DD")
        chosen = []
        if kind == "分解":
            chosen = st.multiselect("从成长武器库存里选", list(labels), format_func=labels.get,
                                    placeholder="选中的武器会标记为已分解")
            text = st.text_area("其他分解的武器（库存清单里没有的）", height=90,
                                placeholder="粉梦长眠 - 德拉贡诺夫 Lv.1\n最后的小夜曲 - M24 Lv.1")
            add = False
        else:
            text = st.text_area("开到的武器", height=90, placeholder="宇宙之力 - KAR98K 1/10级")
            add = st.checkbox("同时加入成长武器库存", value=True)
        st.caption(WEAPON_HINT)
        shots = st.file_uploader("截图（可多张）", type=UPLOAD_TYPES, accept_multiple_files=True)
        note = st.text_input("备注", max_chars=500)
        submitted = st.form_submit_button(f"登记{kind}", type="primary")
    if not submitted:
        return
    try:
        parsed = vault.parse_weapon_lines(text)
    except ValueError as error:
        st.error(str(error))
        return
    day_text = day.isoformat()
    if kind == "分解":
        def build(current, paths):
            return vault.record_decomposed(current, day_text, chosen, parsed, note, paths)
    else:
        def build(current, paths):
            return vault.record_obtained(current, day_text, parsed, note, paths, add)
    count = len(chosen) + len(parsed)
    _save_with_shots(build, shots, f"已登记 {day_text} {kind} {count} 把武器。", name)


def _event_row(event):
    color = "green" if event["kind"] == "开到" else "orange"
    with st.container(border=True):
        text, action = st.columns([5, 0.9], vertical_alignment="center")
        names = "、".join(vault.weapon_label(item) for item in event["items"])
        text.markdown(f":{color}-badge[{event['kind']}] {event['date']}　{names}")
        if event["note"]:
            text.caption(event["note"])
        with action.popover("操作", width="stretch"):
            st.caption("删除记录不会改动库存，库存请在「成长武器」里调整。")
            _delete_controls("events", event["id"], "记录")
        _lazy_shots(event["shots"], f"m39_ev_shots_{event['id']}")


def _event_tab(document):
    _event_form(document)
    st.divider()
    choice = st.segmented_control("查看", ("全部",) + vault.EVENT_KINDS, default="全部", required=True,
                                  key="m39_ev_filter")
    events = vault.sorted_events(document, None if choice == "全部" else choice)
    if not events:
        st.caption("还没有记录。")
    for event in events:
        _event_row(event)


# ---------- 成长武器 ----------

def _weapon_form(document):
    name = "wp"
    with st.expander("添加仓库里已有的武器", expanded=not vault.held_weapons(document)):
        with st.form(f"m39_wp_form_{_nonce(name)}"):
            text = st.text_area("武器", height=110, placeholder="宇宙之力 - KAR98K 9/10级\n时空使者 - M416 2/10级")
            st.caption(WEAPON_HINT + " 开箱开到的武器请在「开箱与分解」里登记，会自动进库存。")
            left, right = st.columns(2)
            default_max = left.number_input("没写满级时按", min_value=1, max_value=99, value=vault.DEFAULT_MAX_LEVEL)
            note = right.text_input("备注", max_chars=500)
            submitted = st.form_submit_button("加入库存", type="primary")
    if not submitted:
        return
    try:
        parsed = vault.parse_weapon_lines(text)
    except ValueError as error:
        st.error(str(error))
        return
    _finish(persist(lambda current: vault.add_weapons(current, parsed, note, default_max=int(default_max)),
                    f"已加入 {len(parsed)} 把武器。"), name)


def _weapon_row(weapon):
    with st.container(border=True):
        text, action = st.columns([5, 0.9], vertical_alignment="center")
        name = weapon["skin"] + (f" - {weapon['gun']}" if weapon["gun"] else "")
        if weapon["level"] is not None:
            level = f"{weapon['level']}/{weapon['max_level']}级" if weapon["max_level"] else f"Lv.{weapon['level']}"
            color = "violet" if weapon["max_level"] and weapon["level"] >= weapon["max_level"] else "blue"
            badge = f":{color}-badge[{level}] "
        else:
            badge = ":gray-badge[等级未填] "
        dates = " · ".join(part for part in (
            f"开到 {weapon['obtained_on']}" if weapon["obtained_on"] else "",
            f"分解 {weapon['decomposed_on']}" if weapon["decomposed_on"] else "",
            weapon["note"]) if part)
        text.markdown(badge + name + (f"  \n{dates}" if dates else ""))
        with action.popover("修改", width="stretch"):
            with st.form(f"m39_wp_edit_{weapon['id']}"):
                skin = st.text_input("皮肤", value=weapon["skin"], max_chars=vault.MAX_NAME)
                gun = st.text_input("枪械", value=weapon["gun"], max_chars=vault.MAX_NAME)
                left, right = st.columns(2)
                level = left.number_input("当前等级", min_value=0, max_value=99, value=weapon["level"])
                max_level = right.number_input("满级", min_value=1, max_value=99, value=weapon["max_level"])
                status = st.selectbox("状态", vault.WEAPON_STATUSES, index=vault.WEAPON_STATUSES.index(weapon["status"]))
                note = st.text_input("备注", value=weapon["note"], max_chars=500)
                if st.form_submit_button("保存修改"):
                    _finish(persist(lambda document: vault.update_weapon(
                        document, weapon["id"], skin=skin, gun=gun, level=_clean_level(level),
                        max_level=_clean_level(max_level), status=status, note=note), "武器已更新。"))
            _delete_controls("weapons", weapon["id"], "武器")


def _weapon_tab(document):
    _weapon_form(document)
    held = vault.held_weapons(document)
    st.caption(f"持有 {len(held)} 把，按等级从高到低排列。")
    for weapon in held:
        _weapon_row(weapon)
    gone = vault.decomposed_weapons(document)
    if gone:
        panel = st.expander(f"已分解（{len(gone)}）", key="m39_wp_gone", on_change="rerun")
        if panel.open:
            with panel:
                for weapon in gone:
                    _weapon_row(weapon)


# ---------- 记事 ----------

def _note_form():
    name = "nt"
    with st.expander("写一条记事", expanded=not st.session_state["m39_document"]["notes"]):
        with st.form(f"m39_nt_form_{_nonce(name)}"):
            left, right = st.columns(2)
            moment = datetime.now(vault.BEIJING)
            day = left.date_input("日期", value=moment.date(), format="YYYY-MM-DD")
            clock = right.time_input("时间", value=moment.time().replace(second=0, microsecond=0, tzinfo=None),
                                     step=60)
            title = st.text_input("标题（可不填）", max_chars=vault.MAX_NAME * 2)
            content = st.text_area("内容", height=110, max_chars=vault.MAX_TEXT)
            shots = st.file_uploader("截图（可多张）", type=UPLOAD_TYPES, accept_multiple_files=True)
            submitted = st.form_submit_button("保存记事", type="primary")
    if not submitted:
        return
    at_minute = f"{day.isoformat()} {clock.strftime('%H:%M')}"
    if not (title.strip() or content.strip() or shots):
        st.error("标题、内容、截图至少填一项。")
        return
    _save_with_shots(lambda current, paths: vault.add_note(current, at_minute, title, content, paths),
                     shots, "记事已保存。", name)


def _note_row(note):
    with st.container(border=True):
        text, action = st.columns([5, 0.9], vertical_alignment="center")
        heading = note["title"] or (note["content"].splitlines()[0][:40] if note["content"] else "截图记事")
        text.markdown(f":gray-badge[{note['at']}] {heading}")
        with action.popover("修改", width="stretch"):
            with st.form(f"m39_nt_edit_{note['id']}"):
                title = st.text_input("标题", value=note["title"], max_chars=vault.MAX_NAME * 2)
                content = st.text_area("内容", value=note["content"], height=140, max_chars=vault.MAX_TEXT)
                if st.form_submit_button("保存修改"):
                    _finish(persist(lambda document: vault.update_note(
                        document, note["id"], title=title, content=content), "记事已更新。"))
            _delete_controls("notes", note["id"], "记事")
        has_more = note["content"] and (note["title"] or len(note["content"].splitlines()) > 1
                                        or len(note["content"]) > 40)
        if has_more or note["shots"]:
            label = "展开内容" + (f"与截图（{len(note['shots'])}）" if note["shots"] else "")
            panel = st.expander(label, key=f"m39_nt_open_{note['id']}", on_change="rerun")
            if panel.open:
                with panel:
                    if note["content"]:
                        st.text(note["content"])
                    _show_shots(note["shots"])


def _note_tab(document):
    _note_form()
    query = st.text_input("搜索记事", key="m39_nt_query", placeholder="标题或内容里的词")
    notes = vault.sorted_notes(document, query)
    if not notes:
        st.caption("没有匹配的记事。" if query else "还没有记事。")
    for note in notes:
        _note_row(note)


def main():
    title = "PUBG 仓库"
    st.set_page_config(page_title=title, page_icon="🎒", layout="wide")
    render_home_link()
    st.title(title)
    st.caption("记事与截图、G币到期提醒、开箱与分解记录、成长武器库存。数据保存在私有数据仓库。")
    state = st.session_state
    if "m39_document" not in state:
        result = cloud.load_document(secrets=st.secrets)
        if not result["ok"]:
            st.error(result["message"])
            st.button("重新读取", key="m39_reload", on_click=_reset_page)
            st.stop()
        state.update(m39_document=result["document"] or vault.empty_document(), m39_sha=result["sha"])
    for key, show in (("m39_error", st.error), ("m39_flash", st.success)):
        message = state.pop(key, None)
        if message:
            show(message)

    document = state["m39_document"]
    moment = datetime.now(vault.BEIJING)
    _summary(document, moment)
    tabs = st.tabs(TAB_NAMES, key=TAB_KEY, on_change="rerun")
    renderers = (lambda: _gcoin_tab(document, moment), lambda: _event_tab(document),
                 lambda: _weapon_tab(document), lambda: _note_tab(document))
    for tab, render in zip(tabs, renderers):
        if tab.open:
            with tab:
                render()
    st.button("刷新数据", key="m39_refresh", on_click=_reset_page, help="重新读取其他设备的最新记录")


main()
