"""M35 · Market review calendar domain model, sealing, verification, and rendering."""

from calendar import Calendar
from copy import deepcopy
from datetime import date, datetime, timezone, timedelta
import hashlib
from html import escape
import json
import re


SCHEMA_VERSION = 1
DATA_PREFIX = "data/market_review"
INDEX_PATH = f"{DATA_PREFIX}/index.json"
ENTRIES_DIR = f"{DATA_PREFIX}/entries"
VERIFICATIONS_DIR = f"{DATA_PREFIX}/verifications"
POLICIES_DIR = f"{DATA_PREFIX}/policies"
POLICY_INDEX_PATH = f"{POLICIES_DIR}/index.json"
POLICY_DAYS_DIR = f"{POLICIES_DIR}/by_day"
WATCHLIST_PATH = f"{DATA_PREFIX}/watchlist.json"
MAX_DOCUMENT_BYTES = 1_500_000
MAX_ENTRIES = 4000
MAX_POLICIES = 10000
MAX_WATCHLIST_ITEMS = 200

BJ_TZ = timezone(timedelta(hours=8))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
WATCHLIST_A_CODE_RE = re.compile(r"^(?:00[0-3]\d{3}|30[01]\d{3}|60[0135]\d{3}|688\d{3}|689\d{3}|[48]\d{5}|92\d{4})$")
WATCHLIST_HK_CODE_RE = re.compile(r"^\d{5}\.HK$", re.IGNORECASE)

STANCE_TONES = {"neutral", "bullish", "bearish", "cautious"}
CHECK_TONES = {"true", "warn", "false"}
VERIFICATION_STATUSES = ("已命中", "部分命中", "已证伪", "观察中")
WEEKDAY_LABELS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

DEFAULT_REVIEW_WORKFLOW = (
    {
        "step": "01",
        "stage": "数据采集与事实复核",
        "model": "Codex · GPT 6.2-Sol Max",
        "duty": "拉取交易所一手行情、公告/财报原件及官方政策原文与精确时间戳，核验口径并完成事实 Review。",
    },
    {
        "step": "02",
        "stage": "深度分析与盯盘预案",
        "model": "Neon Extra",
        "duty": "基于核验后的一手数据完成微观结构推演、逻辑校验、次日/短期盯盘预案及 SHA-256 不可篡改封存。",
    },
    {
        "step": "03",
        "stage": "独立交叉复核（按需）",
        "model": "Claude Cross-Check",
        "duty": "针对核心假设、反方风险与盲区做独立交叉审查，关键异议与回应同步写入当日封存档案。",
    },
)


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def pretty_json(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def sha256_hex(value):
    data = value if isinstance(value, bytes) else value.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def now_beijing_iso():
    return datetime.now(BJ_TZ).replace(microsecond=0).isoformat()


def validate_iso_date(value):
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise ValueError(f"日期格式无效：{value!r}，必须为 YYYY-MM-DD。")
    date.fromisoformat(value)
    return value


def entry_repo_path(entry_date):
    return f"{ENTRIES_DIR}/{validate_iso_date(entry_date)}.json"


def verification_repo_path(entry_date):
    return f"{VERIFICATIONS_DIR}/{validate_iso_date(entry_date)}_checks.json"


def policy_day_md_path(published_date):
    return f"{POLICY_DAYS_DIR}/{validate_iso_date(published_date)}.md"


def normalize_watchlist_code(raw_code):
    """Normalize a 6-digit A-share or 5-digit .HK ticker for the private watchlist."""
    if not isinstance(raw_code, str) or not raw_code.strip():
        raise ValueError("自选股代码不能为空。")
    token = raw_code.strip().upper()
    if token.startswith(("SH", "SZ", "BJ")) and len(token) == 8 and token[2:].isdigit():
        token = token[2:]
    elif token.startswith("HK") and len(token) == 7 and token[2:].isdigit():
        token = f"{token[2:]}.HK"
    if WATCHLIST_A_CODE_RE.fullmatch(token):
        return token
    if WATCHLIST_HK_CODE_RE.fullmatch(token):
        return f"{token[:-3]}.HK"
    raise ValueError(f"不支持的股票代码格式：{raw_code!r}（仅支持 6 位 A 股代码或 5 位 .HK 港股代码）。")


def empty_watchlist():
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": "",
        "items": [],
    }


def validate_watchlist_item(item):
    if isinstance(item, str):
        item = {"code": item}
    if not isinstance(item, dict):
        raise ValueError("自选股条目必须是对象或代码字符串。")
    code = normalize_watchlist_code(str(item.get("code", "")))
    name = _require_str(item.get("name", ""), "股票名称", allow_empty=True, max_len=80).strip()
    note = _require_str(item.get("note", ""), "备注", allow_empty=True, max_len=500).strip()
    added_at = _require_str(item.get("added_at", ""), "加入时间", allow_empty=True, max_len=64).strip()
    return {
        "code": code,
        "name": name,
        "note": note,
        "added_at": added_at,
    }


def validate_watchlist(document):
    if not isinstance(document, dict):
        raise ValueError("自选股文档必须是 JSON 对象。")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"不支持的自选股 schema_version：{document.get('schema_version')!r}")
    raw_items = document.get("items")
    if not isinstance(raw_items, list):
        raise ValueError("自选股 items 必须是列表。")
    if len(raw_items) > MAX_WATCHLIST_ITEMS:
        raise ValueError(f"自选股数量超出上限（{MAX_WATCHLIST_ITEMS}）。")
    deduped = []
    seen = set()
    for raw in raw_items:
        clean = validate_watchlist_item(raw)
        if clean["code"] in seen:
            continue
        seen.add(clean["code"])
        deduped.append(clean)
    updated_at = _require_str(document.get("updated_at", ""), "更新时间", allow_empty=True, max_len=64).strip()
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": updated_at,
        "items": deduped,
    }


def _validate_http_url(value, label, *, allow_empty=True):
    url = _require_str(value or "", label, allow_empty=allow_empty, max_len=1000)
    if url and not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError(f"{label} 链接协议不受支持：{url}")
    return url


def _require_str(value, label, *, allow_empty=False, max_len=20000):
    if not isinstance(value, str):
        raise ValueError(f"{label} 必须是文本。")
    text = value.strip()
    if not allow_empty and not text:
        raise ValueError(f"{label} 不能为空。")
    if len(text) > max_len:
        raise ValueError(f"{label} 超过长度上限。")
    return text


def _require_list_of_str(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label} 必须是文本列表。")
    return [_require_str(item, f"{label} 项") for item in value if str(item).strip()]


def validate_payload(payload):
    if not isinstance(payload, dict):
        raise ValueError("复盘正文必须为 JSON 对象。")

    title = _require_str(payload.get("title"), "标题", max_len=160)
    subtitle = _require_str(payload.get("subtitle", ""), "副标题", allow_empty=True, max_len=400)

    stance = payload.get("market_stance")
    if not isinstance(stance, dict):
        raise ValueError("缺少市场定调 market_stance。")
    tone = str(stance.get("tone", "neutral")).strip()
    if tone not in STANCE_TONES:
        raise ValueError(f"市场定调 tone 无效：{tone!r}")
    clean_stance = {
        "label": _require_str(stance.get("label"), "市场定调标签", max_len=80),
        "tone": tone,
        "horizon": _require_str(stance.get("horizon", ""), "定调适用窗口", allow_empty=True, max_len=120),
    }

    tags = _require_list_of_str(payload.get("tags", []), "标签")

    takeaways = payload.get("key_takeaways")
    if not isinstance(takeaways, list) or not takeaways:
        raise ValueError("至少需要 1 条核心结论 key_takeaways。")
    clean_takeaways = []
    for item in takeaways:
        if not isinstance(item, dict):
            raise ValueError("核心结论条目格式无效。")
        item_tone = str(item.get("tone", "neutral")).strip()
        if item_tone not in STANCE_TONES | CHECK_TONES:
            raise ValueError(f"核心结论 tone 无效：{item_tone!r}")
        clean_takeaways.append({
            "label": _require_str(item.get("label"), "结论分类", max_len=40),
            "tone": item_tone,
            "headline": _require_str(item.get("headline"), "结论标题", max_len=240),
            "detail": _require_str(item.get("detail", ""), "结论说明", allow_empty=True, max_len=2000),
        })

    flow = payload.get("discussion_flow", [])
    if not isinstance(flow, list):
        raise ValueError("discussion_flow 必须是列表。")
    clean_flow = []
    for item in flow:
        if not isinstance(item, dict):
            raise ValueError("讨论脉络条目格式无效。")
        clean_flow.append({
            "stage": _require_str(item.get("stage"), "讨论阶段", max_len=40),
            "topic": _require_str(item.get("topic"), "议题标题", max_len=180),
            "user_focus": _require_str(item.get("user_focus", ""), "提问焦点", allow_empty=True, max_len=400),
            "summary": _require_str(item.get("summary"), "脉络摘要", max_len=2000),
            "details": _require_list_of_str(item.get("details", []), "脉络要点"),
        })

    fact_checks = payload.get("fact_checks", [])
    if not isinstance(fact_checks, list):
        raise ValueError("fact_checks 必须是列表。")
    clean_checks = []
    for item in fact_checks:
        if not isinstance(item, dict):
            raise ValueError("逻辑校验条目格式无效。")
        vtone = str(item.get("verdict_tone", "warn")).strip()
        if vtone not in CHECK_TONES:
            raise ValueError(f"核查 verdict_tone 无效：{vtone!r}")
        clean_checks.append({
            "chain": _require_str(item.get("chain"), "所属链条", max_len=80),
            "claim": _require_str(item.get("claim"), "原论点", max_len=400),
            "verdict": _require_str(item.get("verdict"), "判定标签", max_len=40),
            "verdict_tone": vtone,
            "finding": _require_str(item.get("finding"), "核查结论", max_len=2000),
            "evidence": _require_str(item.get("evidence", ""), "核验依据", allow_empty=True, max_len=4000),
        })

    data_tables = payload.get("data_tables", [])
    if not isinstance(data_tables, list):
        raise ValueError("data_tables 必须是列表。")
    clean_tables = []
    for item in data_tables:
        if not isinstance(item, dict):
            raise ValueError("数据台账条目格式无效。")
        cols = _require_list_of_str(item.get("columns", []), "表格列")
        rows = item.get("rows", [])
        if not cols or not isinstance(rows, list):
            raise ValueError("数据台账缺少列或行。")
        clean_rows = []
        for row in rows:
            if not isinstance(row, list) or len(row) != len(cols):
                raise ValueError("数据台账行宽与列数不匹配。")
            clean_rows.append([str(cell) for cell in row])
        table_obj = {
            "id": _require_str(item.get("id"), "台账ID", max_len=60),
            "title": _require_str(item.get("title"), "台账标题", max_len=160),
            "subtitle": _require_str(item.get("subtitle", ""), "台账说明", allow_empty=True, max_len=240),
            "columns": cols,
            "rows": clean_rows,
            "note": _require_str(item.get("note", ""), "台账注记", allow_empty=True, max_len=1500),
        }
        if isinstance(item.get("chart"), dict):
            table_obj["chart"] = deepcopy(item["chart"])
        clean_tables.append(table_obj)

    outlook = payload.get("market_outlook", {})
    if not isinstance(outlook, dict):
        raise ValueError("market_outlook 必须是对象。")
    horizons = []
    for h in outlook.get("horizons", []):
        if not isinstance(h, dict):
            raise ValueError("时间窗推演条目格式无效。")
        htone = str(h.get("tone", "neutral")).strip()
        if htone not in STANCE_TONES:
            raise ValueError(f"时间窗 tone 无效：{htone!r}")
        horizons.append({
            "window": _require_str(h.get("window"), "时间窗口", max_len=60),
            "label": _require_str(h.get("label"), "窗口定性", max_len=80),
            "tone": htone,
            "thesis": _require_str(h.get("thesis"), "核心推演", max_len=2000),
            "drivers": _require_list_of_str(h.get("drivers", []), "驱动因素"),
            "risks": _require_list_of_str(h.get("risks", []), "压制与风险"),
        })
    sectors = []
    for s in outlook.get("sector_matrix", []):
        if not isinstance(s, dict):
            raise ValueError("赛道矩阵条目格式无效。")
        stone = str(s.get("tone", "neutral")).strip()
        if stone not in STANCE_TONES | CHECK_TONES:
            raise ValueError(f"赛道 tone 无效：{stone!r}")
        sectors.append({
            "sector": _require_str(s.get("sector"), "赛道/类别", max_len=80),
            "representative": _require_str(s.get("representative"), "代表标的", max_len=120),
            "stance": _require_str(s.get("stance"), "策略定性", max_len=80),
            "tone": stone,
            "valuation_context": _require_str(s.get("valuation_context", ""), "估值与位置", allow_empty=True, max_len=600),
            "logic": _require_str(s.get("logic"), "核心逻辑", max_len=2000),
            "boundary": _require_str(s.get("boundary", ""), "操作边界", allow_empty=True, max_len=1000),
        })
    clean_outlook = {
        "summary": _require_str(outlook.get("summary", ""), "后市总览", allow_empty=True, max_len=2000),
        "horizons": horizons,
        "sector_matrix": sectors,
    }

    predictions = payload.get("predictions", [])
    if not isinstance(predictions, list):
        raise ValueError("predictions 必须是列表。")
    pred_ids = set()
    clean_predictions = []
    for p in predictions:
        if not isinstance(p, dict):
            raise ValueError("预测指标条目格式无效。")
        pid = _require_str(p.get("id"), "预测ID", max_len=60)
        if pid in pred_ids:
            raise ValueError(f"预测 ID 重复：{pid}")
        pred_ids.add(pid)
        clean_predictions.append({
            "id": pid,
            "category": _require_str(p.get("category"), "指标类别", max_len=60),
            "horizon": _require_str(p.get("horizon"), "验证窗口", max_len=80),
            "target_date": _require_str(p.get("target_date", ""), "目标核验日", allow_empty=True, max_len=40),
            "statement": _require_str(p.get("statement"), "可证伪判断", max_len=600),
            "metric": _require_str(p.get("metric"), "观测指标", max_len=400),
            "pass_criteria": _require_str(p.get("pass_criteria"), "命中标准", max_len=400),
            "fail_criteria": _require_str(p.get("fail_criteria"), "证伪标准", max_len=400),
        })

    special_sections = payload.get("special_sections", [])
    if not isinstance(special_sections, list):
        raise ValueError("special_sections 必须是列表。")
    clean_special = []
    for sec in special_sections:
        if not isinstance(sec, dict):
            raise ValueError("专题模块格式无效。")
        gaps = []
        for g in sec.get("gaps", []):
            if not isinstance(g, dict):
                raise ValueError("专题短板条目格式无效。")
            gaps.append({
                "title": _require_str(g.get("title"), "短板标题", max_len=160),
                "detail": _require_str(g.get("detail"), "短板说明", max_len=2000),
                "ref": _require_str(g.get("ref", ""), "参考位置", allow_empty=True, max_len=160),
            })
        clean_special.append({
            "id": _require_str(sec.get("id"), "专题ID", max_len=60),
            "title": _require_str(sec.get("title"), "专题标题", max_len=160),
            "badge": _require_str(sec.get("badge", ""), "专题徽章", allow_empty=True, max_len=60),
            "score": _require_str(sec.get("score", ""), "评分", allow_empty=True, max_len=40),
            "summary": _require_str(sec.get("summary"), "专题综述", max_len=2000),
            "strengths": _require_list_of_str(sec.get("strengths", []), "优点"),
            "gaps": gaps,
        })

    sources = payload.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("至少需要 1 条核验信息来源 sources。")
    clean_sources = []
    for src in sources:
        if not isinstance(src, dict):
            raise ValueError("信息来源条目格式无效。")
        url = _validate_http_url(src.get("url", ""), "来源链接", allow_empty=True)
        clean_sources.append({
            "id": _require_str(src.get("id"), "来源编号", max_len=30),
            "title": _require_str(src.get("title"), "来源名称", max_len=200),
            "publisher": _require_str(src.get("publisher"), "发布机构", max_len=120),
            "category": _require_str(src.get("category"), "来源类别", max_len=60),
            "verified_on": validate_iso_date(src.get("verified_on")),
            "status": _require_str(src.get("status"), "核验状态", max_len=60),
            "url": url,
            "key_fact": _require_str(src.get("key_fact"), "关键核验事实", max_len=800),
        })

    # Optional prominent next-day / short-term tactical playbook
    clean_playbook = None
    raw_playbook = payload.get("tactical_playbook")
    if raw_playbook is not None:
        if not isinstance(raw_playbook, dict):
            raise ValueError("tactical_playbook 必须是 JSON 对象。")
        watch_metrics = []
        for wm in raw_playbook.get("watch_metrics", []):
            if not isinstance(wm, dict):
                raise ValueError("盯盘验证指标条目格式无效。")
            watch_metrics.append({
                "name": _require_str(wm.get("name"), "盯盘指标名", max_len=80),
                "timing": _require_str(wm.get("timing", ""), "观察时点", allow_empty=True, max_len=80),
                "bull_signal": _require_str(wm.get("bull_signal"), "偏强信号", max_len=240),
                "bear_signal": _require_str(wm.get("bear_signal"), "转弱信号", max_len=240),
                "meaning": _require_str(wm.get("meaning", ""), "盘面含义", allow_empty=True, max_len=400),
            })
        scenarios = []
        for sc in raw_playbook.get("scenarios", []):
            if not isinstance(sc, dict):
                raise ValueError("应对预案条目格式无效。")
            sctone = str(sc.get("tone", "neutral")).strip()
            if sctone not in STANCE_TONES | CHECK_TONES:
                raise ValueError(f"预案 tone 无效：{sctone!r}")
            scenarios.append({
                "code": _require_str(sc.get("code"), "预案编号", max_len=30),
                "name": _require_str(sc.get("name"), "预案名称", max_len=120),
                "tone": sctone,
                "probability": _require_str(sc.get("probability", ""), "概率评估", allow_empty=True, max_len=40),
                "trigger": _require_str(sc.get("trigger"), "触发盘面信号", max_len=600),
                "verdict": _require_str(sc.get("verdict"), "盘面定性", max_len=400),
                "action": _require_str(sc.get("action"), "应对与调整方案", max_len=800),
            })
        clean_playbook = {
            "target_window": _require_str(raw_playbook.get("target_window"), "盯盘适用窗口", max_len=120),
            "focus_summary": _require_str(raw_playbook.get("focus_summary", ""), "盯盘总纲", allow_empty=True, max_len=800),
            "watch_metrics": watch_metrics,
            "scenarios": scenarios,
        }

    policy_refs = _require_list_of_str(payload.get("policy_refs", []), "关联政策原文ID")

    # Optional multi-model review workflow provenance (Codex data review -> Neon Extra analysis -> Claude cross-check)
    clean_workflow = None
    raw_wf = payload.get("workflow_review")
    if raw_wf is not None:
        if not isinstance(raw_wf, dict):
            raise ValueError("workflow_review 必须是 JSON 对象。")
        participants = []
        for item in raw_wf.get("participants", []):
            if not isinstance(item, dict):
                raise ValueError("workflow_review.participants 条目格式无效。")
            participants.append({
                "stage": _require_str(item.get("stage"), "协作环节", max_len=80),
                "model": _require_str(item.get("model"), "负责模型", max_len=100),
                "status": _require_str(item.get("status", "已完成"), "环节状态", max_len=40),
                "summary": _require_str(item.get("summary", ""), "环节说明", allow_empty=True, max_len=600),
            })
        clean_workflow = {
            "protocol": _require_str(
                raw_wf.get("protocol", "Codex 数据采集复核 → Neon Extra 深度分析 → Claude 交叉复核"),
                "协作流程",
                max_len=240,
            ),
            "participants": participants,
        }

    result = {
        "title": title,
        "subtitle": subtitle,
        "market_stance": clean_stance,
        "tags": tags,
        "key_takeaways": clean_takeaways,
        "discussion_flow": clean_flow,
        "fact_checks": clean_checks,
        "data_tables": clean_tables,
        "market_outlook": clean_outlook,
        "predictions": clean_predictions,
        "special_sections": clean_special,
        "sources": clean_sources,
    }
    if clean_playbook is not None:
        result["tactical_playbook"] = clean_playbook
    if policy_refs:
        result["policy_refs"] = policy_refs
    if clean_workflow is not None:
        result["workflow_review"] = clean_workflow
    return result


def seal_entry(entry_date, payload, *, sealed_at=None, prev_entry_sha256=""):
    """Create a cryptographically sealed, immutable daily review snapshot."""
    clean_date = validate_iso_date(entry_date)
    clean_payload = validate_payload(payload)
    prev_hash = str(prev_entry_sha256 or "").strip()
    if prev_hash and not SHA256_RE.fullmatch(prev_hash):
        raise ValueError("prev_entry_sha256 必须为空或 64 位十六进制 SHA-256。")
    seal_ts = _require_str(sealed_at or now_beijing_iso(), "封存时间", max_len=40)
    content_hash = sha256_hex(canonical_json(clean_payload))
    return {
        "schema_version": SCHEMA_VERSION,
        "date": clean_date,
        "sealed_at": seal_ts,
        "immutable": True,
        "prev_entry_sha256": prev_hash,
        "content_sha256": content_hash,
        "payload": clean_payload,
    }


def validate_sealed_entry(entry):
    if not isinstance(entry, dict) or entry.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("复盘档案格式或版本不受支持。")
    validate_iso_date(entry.get("date"))
    _require_str(entry.get("sealed_at"), "封存时间", max_len=40)
    prev_hash = entry.get("prev_entry_sha256", "")
    if prev_hash and (not isinstance(prev_hash, str) or not SHA256_RE.fullmatch(prev_hash)):
        raise ValueError("前序封存哈希无效。")
    content_hash = entry.get("content_sha256")
    if not isinstance(content_hash, str) or not SHA256_RE.fullmatch(content_hash):
        raise ValueError("封存内容哈希无效。")
    validate_payload(entry.get("payload"))
    return entry


def verify_entry_integrity(entry, index_record=None):
    """Verify cryptographic seal against payload and optional index record."""
    issues = []
    try:
        validate_sealed_entry(entry)
    except ValueError as exc:
        return {"ok": False, "computed_sha256": "", "issues": [str(exc)]}

    computed = sha256_hex(canonical_json(entry["payload"]))
    if computed != entry["content_sha256"]:
        issues.append("正文 SHA-256 与档案封存哈希不一致，疑似内容已被改动。")
    if index_record is not None:
        if index_record.get("date") != entry["date"]:
            issues.append("索引日期与档案日期不匹配。")
        if index_record.get("content_sha256") != entry["content_sha256"]:
            issues.append("索引登记的哈希与档案哈希不一致。")
        if index_record.get("sealed_at") != entry["sealed_at"]:
            issues.append("索引登记的封存时间与档案不一致。")
        if index_record.get("prev_entry_sha256", "") != entry.get("prev_entry_sha256", ""):
            issues.append("索引登记的前序哈希链与档案不一致。")
    return {"ok": not issues, "computed_sha256": computed, "issues": issues}


def empty_index():
    return {"schema_version": SCHEMA_VERSION, "updated_at": "", "entries": []}


def validate_index(index_doc):
    if not isinstance(index_doc, dict) or index_doc.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("复盘索引版本无效。")
    entries = index_doc.get("entries")
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise ValueError("复盘索引条目列表无效。")
    seen = set()
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("索引条目格式无效。")
        d = validate_iso_date(item.get("date"))
        if d in seen:
            raise ValueError(f"索引存在重复日期：{d}")
        seen.add(d)
        if item.get("path") != entry_repo_path(d):
            raise ValueError(f"索引路径不规范：{item.get('path')}")
        if not SHA256_RE.fullmatch(str(item.get("content_sha256", ""))):
            raise ValueError(f"索引条目 {d} 缺少有效 SHA-256。")
        prev = str(item.get("prev_entry_sha256", ""))
        if prev and not SHA256_RE.fullmatch(prev):
            raise ValueError(f"索引条目 {d} 前序哈希无效。")
    return index_doc


def build_index_record(sealed_entry, verification_doc=None):
    payload = sealed_entry["payload"]
    d = sealed_entry["date"]
    pred_ids = [p["id"] for p in payload.get("predictions", [])]
    v_summary = summarize_verifications(pred_ids, verification_doc)
    record = {
        "date": d,
        "path": entry_repo_path(d),
        "title": payload["title"],
        "subtitle": payload.get("subtitle", ""),
        "market_stance": payload["market_stance"],
        "tags": list(payload.get("tags", [])),
        "sealed_at": sealed_entry["sealed_at"],
        "content_sha256": sealed_entry["content_sha256"],
        "prev_entry_sha256": sealed_entry.get("prev_entry_sha256", ""),
        "prediction_count": len(pred_ids),
        "source_count": len(payload.get("sources", [])),
        "policy_count": len(payload.get("policy_refs", [])),
        "has_playbook": bool(payload.get("tactical_playbook")),
        "verification_summary": v_summary,
    }
    if verification_doc and verification_doc.get("checks"):
        record["verification_path"] = verification_repo_path(d)
    return record


def validate_verification_doc(doc, expected_date=None, expected_entry_sha256=None):
    if not isinstance(doc, dict) or doc.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("事后回验文件版本无效。")
    entry_date = validate_iso_date(doc.get("entry_date"))
    if expected_date and entry_date != expected_date:
        raise ValueError("回验日期与目标复盘日期不一致。")
    entry_sha = str(doc.get("entry_sha256", ""))
    if not SHA256_RE.fullmatch(entry_sha):
        raise ValueError("回验文件缺少原档 SHA-256 绑定。")
    if expected_entry_sha256 and entry_sha != expected_entry_sha256:
        raise ValueError("回验文件绑定的原档哈希与当前原档不匹配。")
    checks = doc.get("checks")
    if not isinstance(checks, list):
        raise ValueError("回验记录列表格式无效。")
    seen = set()
    clean_checks = []
    for item in checks:
        if not isinstance(item, dict):
            raise ValueError("单条回验记录格式无效。")
        cid = _require_str(item.get("check_id"), "回验ID", max_len=80)
        if cid in seen:
            raise ValueError(f"回验 ID 重复：{cid}")
        seen.add(cid)
        status = _require_str(item.get("status"), "回验状态", max_len=20)
        if status not in VERIFICATION_STATUSES:
            raise ValueError(f"回验状态无效：{status}")
        clean_checks.append({
            "check_id": cid,
            "prediction_id": _require_str(item.get("prediction_id"), "关联预测ID", max_len=60),
            "checked_on": validate_iso_date(item.get("checked_on")),
            "status": status,
            "actual_data": _require_str(item.get("actual_data"), "实测事实", max_len=2000),
            "lesson": _require_str(item.get("lesson", ""), "复盘反思", allow_empty=True, max_len=1500),
            "sources": _require_list_of_str(item.get("sources", []), "回验来源"),
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "entry_date": entry_date,
        "entry_sha256": entry_sha,
        "checks": clean_checks,
    }


def latest_checks_by_prediction(verification_doc):
    """Map prediction_id -> latest verification check (by checked_on, then order)."""
    latest = {}
    if not verification_doc:
        return latest
    for idx, check in enumerate(verification_doc.get("checks", [])):
        pid = check["prediction_id"]
        prev = latest.get(pid)
        if prev is None or (check["checked_on"], idx) >= (prev[0]["checked_on"], prev[1]):
            latest[pid] = (check, idx)
    return {pid: pair[0] for pid, pair in latest.items()}


def summarize_verifications(prediction_ids, verification_doc=None):
    latest = latest_checks_by_prediction(verification_doc)
    counts = {"hit": 0, "partial": 0, "miss": 0, "pending": 0}
    mapping = {"已命中": "hit", "部分命中": "partial", "已证伪": "miss", "观察中": "pending"}
    for pid in prediction_ids:
        status = latest[pid]["status"] if pid in latest else "观察中"
        counts[mapping.get(status, "pending")] += 1
    return counts


def month_calendar_weeks(year, month):
    """Return list of weeks (each 7 dates, Monday=0..Sunday=6) covering a month."""
    return Calendar(firstweekday=0).monthdatescalendar(int(year), int(month))


def available_months(index_doc):
    """Return sorted unique (year, month) tuples descending from index entries."""
    months = set()
    for item in index_doc.get("entries", []):
        d = date.fromisoformat(item["date"])
        months.add((d.year, d.month))
    return sorted(months, reverse=True)


def search_index(index_doc, query="", tag=""):
    terms = [t.casefold() for t in str(query or "").split() if t.strip()]
    tag_clean = str(tag or "").strip()
    results = []
    for item in index_doc.get("entries", []):
        if tag_clean and tag_clean not in item.get("tags", []):
            continue
        blob = " ".join([
            item.get("date", ""),
            item.get("title", ""),
            item.get("subtitle", ""),
            item.get("market_stance", {}).get("label", ""),
            " ".join(item.get("tags", [])),
        ]).casefold()
        if all(term in blob for term in terms):
            results.append(item)
    return results


def search_full_entries(entries_by_date, index_doc, query="", tag=""):
    """Deep full-text search across sealed payloads when entries are loaded."""
    terms = [t.casefold() for t in str(query or "").split() if t.strip()]
    tag_clean = str(tag or "").strip()
    found = []
    for meta in index_doc.get("entries", []):
        if tag_clean and tag_clean not in meta.get("tags", []):
            continue
        d = meta["date"]
        entry = entries_by_date.get(d)
        if entry is None:
            blob = canonical_json(meta).casefold()
        else:
            blob = canonical_json(entry["payload"]).casefold()
        if all(term in blob for term in terms):
            found.append(meta)
    return found


def aggregate_predictions(index_doc, entries_by_date, verifications_by_date):
    """Flatten all predictions across sealed entries with their latest verification status."""
    rows = []
    for meta in index_doc.get("entries", []):
        d = meta["date"]
        entry = entries_by_date.get(d)
        if not entry:
            continue
        latest = latest_checks_by_prediction(verifications_by_date.get(d))
        for pred in entry["payload"].get("predictions", []):
            check = latest.get(pred["id"])
            rows.append({
                "date": d,
                "entry_title": entry["payload"]["title"],
                "prediction": pred,
                "status": check["status"] if check else "观察中",
                "check": check,
            })
    return rows


def render_diverging_bar_svg(chart):
    """Render a clean, self-contained diverging dual-bar SVG chart (e.g., profit vs cash flow)."""
    items = chart.get("items", [])
    if not items:
        return ""
    unit = str(chart.get("unit", ""))
    series_a = str(chart.get("series_a_label", "指标A"))
    series_b_pos = str(chart.get("series_b_pos_label", "指标B(正)"))
    series_b_neg = str(chart.get("series_b_neg_label", "指标B(负)"))

    values = []
    for item in items:
        values.append(float(item.get("a", 0)))
        values.append(float(item.get("b", 0)))
    min_val = min(0.0, *values)
    max_val = max(0.0, *values)
    pad_l = max(abs(min_val) * 0.35, 20.0) if min_val < 0 else 10.0
    pad_r = max(max_val * 0.18, 20.0)
    dom_min = min_val - pad_l
    dom_max = max_val + pad_r
    span = max(dom_max - dom_min, 1.0)

    plot_l, plot_r = 140.0, 650.0
    plot_w = plot_r - plot_l
    px = lambda v: plot_l + ((v - dom_min) / span) * plot_w
    zero_x = px(0.0)

    row_h = 40
    top_y = 28
    height = top_y + len(items) * row_h + 26

    svg = [
        f'<svg viewBox="0 0 690 {height}" width="100%" style="max-width:740px;height:auto;display:block;" '
        f'role="img" aria-label="{escape(chart.get("title", "数据对照图"))}">',
        # Legend
        '<g font-size="11" fill="#515154" font-family="-apple-system,BlinkMacSystemFont,PingFang SC,Microsoft YaHei,sans-serif">',
        f'<rect x="12" y="6" width="10" height="10" rx="2" fill="#2563eb"/>'
        f'<text x="27" y="15">{escape(series_a)}</text>',
        f'<rect x="165" y="6" width="10" height="10" rx="2" fill="#16a34a"/>'
        f'<text x="180" y="15">{escape(series_b_pos)}</text>',
        f'<rect x="335" y="6" width="10" height="10" rx="2" fill="#dc2626"/>'
        f'<text x="350" y="15">{escape(series_b_neg)}</text>',
        "</g>",
        f'<line x1="{zero_x:.1f}" y1="{top_y - 2}" x2="{zero_x:.1f}" y2="{height - 20}" '
        'stroke="#1d1d1f" stroke-width="1.2" opacity="0.55"/>',
    ]

    for idx, item in enumerate(items):
        y = top_y + idx * row_h
        name = escape(str(item.get("name", "")))
        note = escape(str(item.get("sub", "")))
        va = float(item.get("a", 0))
        vb = float(item.get("b", 0))

        # Label
        svg.append(
            f'<text x="126" y="{y + 13}" text-anchor="end" fill="#1d1d1f" font-size="12" font-weight="600">{name}</text>'
            f'<text x="126" y="{y + 26}" text-anchor="end" fill="#6e6e73" font-size="10">{note}</text>'
        )
        # Bar A
        ax0, ax1 = min(zero_x, px(va)), max(zero_x, px(va))
        aw = max(ax1 - ax0, 2.0)
        svg.append(f'<rect x="{ax0:.1f}" y="{y + 2}" width="{aw:.1f}" height="11" rx="2.5" fill="#2563eb"/>')
        a_txt = f"{va:+.2f}" if va != 0 else "0"
        if va >= 0:
            svg.append(f'<text x="{ax1 + 5:.1f}" y="{y + 11}" fill="#1d1d1f" font-size="10.5" font-family="ui-monospace,Consolas,monospace">{a_txt}</text>')
        else:
            svg.append(f'<text x="{ax0 - 5:.1f}" y="{y + 11}" text-anchor="end" fill="#1d1d1f" font-size="10.5" font-family="ui-monospace,Consolas,monospace">{a_txt}</text>')

        # Bar B
        bx0, bx1 = min(zero_x, px(vb)), max(zero_x, px(vb))
        bw = max(bx1 - bx0, 2.0)
        b_color = "#16a34a" if vb >= 0 else "#dc2626"
        svg.append(f'<rect x="{bx0:.1f}" y="{y + 16}" width="{bw:.1f}" height="11" rx="2.5" fill="{b_color}"/>')
        b_txt = f"{vb:+.2f}" if vb != 0 else "0"
        if vb >= 0:
            svg.append(f'<text x="{bx1 + 5:.1f}" y="{y + 25}" fill="{b_color}" font-size="10.5" font-weight="600" font-family="ui-monospace,Consolas,monospace">{b_txt}</text>')
        else:
            svg.append(f'<text x="{bx0 - 5:.1f}" y="{y + 25}" text-anchor="end" fill="{b_color}" font-size="10.5" font-weight="600" font-family="ui-monospace,Consolas,monospace">{b_txt}</text>')

    if unit:
        svg.append(f'<text x="{plot_r:.1f}" y="{height - 5}" text-anchor="end" fill="#86868b" font-size="10">单位：{escape(unit)}</text>')
    svg.append("</svg>")
    return "".join(svg)


def export_entry_markdown(entry, verification_doc=None, policy_items=None):
    """Export a single sealed daily entry, tactical playbook, policy quotes, and checks to Markdown."""
    p = entry["payload"]
    lines = [
        f"# {entry['date']} · {p['title']}",
        "",
        f"> **封存时间**：`{entry['sealed_at']}` · **SHA-256**：`{entry['content_sha256']}` · **市场定调**：{p['market_stance']['label']}",
        "",
    ]
    if p.get("subtitle"):
        lines.extend([p["subtitle"], ""])

    wf = p.get("workflow_review")
    if wf:
        lines.append(f"**协作流程**：{wf['protocol']}")
        for part in wf.get("participants", []):
            desc = f" — {part['summary']}" if part.get("summary") else ""
            lines.append(f"- {part['stage']}：`{part['model']}`（{part['status']}）{desc}")
        lines.append("")

    playbook = p.get("tactical_playbook")
    if playbook:
        lines.append(f"## 盯盘重点与应对预案（{playbook['target_window']}）")
        if playbook.get("focus_summary"):
            lines.append(playbook["focus_summary"])
        if playbook.get("watch_metrics"):
            lines.extend(["", "| 盯盘指标 | 观察时点 | 偏强信号 | 转弱信号 | 含义 |", "| --- | --- | --- | --- | --- |"])
            for wm in playbook["watch_metrics"]:
                lines.append(
                    f"| {wm['name']} | {wm.get('timing', '')} | {wm['bull_signal']} | {wm['bear_signal']} | {wm.get('meaning', '')} |"
                )
        for sc in playbook.get("scenarios", []):
            prob = f"（{sc['probability']}）" if sc.get("probability") else ""
            lines.append(f"- **{sc['code']} · {sc['name']}{prob}**")
            lines.append(f"  - 触发信号：{sc['trigger']}")
            lines.append(f"  - 盘面定性：{sc['verdict']}")
            lines.append(f"  - 应对调整：{sc['action']}")
        lines.append("")

    lines.append("## 一、核心结论")
    for item in p.get("key_takeaways", []):
        lines.append(f"- **[{item['label']}] {item['headline']}**：{item['detail']}")

    if p.get("discussion_flow"):
        lines.extend(["", "## 二、讨论脉络"])
        for step in p["discussion_flow"]:
            lines.append(f"### {step['stage']} · {step['topic']}")
            if step.get("user_focus"):
                lines.append(f"- 焦点：{step['user_focus']}")
            lines.append(step["summary"])
            for detail in step.get("details", []):
                lines.append(f"  - {detail}")

    if p.get("fact_checks"):
        lines.extend(["", "## 三、事实核实与逻辑校验"])
        for chk in p["fact_checks"]:
            lines.append(f"- **{chk['chain']}**（{chk['verdict']}）：{chk['claim']}")
            lines.append(f"  - 结论：{chk['finding']}")
            if chk.get("evidence"):
                lines.append(f"  - 依据：{chk['evidence']}")

    if p.get("data_tables"):
        lines.extend(["", "## 四、核实数据台账"])
        for tbl in p["data_tables"]:
            lines.extend([f"### {tbl['title']}", ""])
            lines.append("| " + " | ".join(tbl["columns"]) + " |")
            lines.append("| " + " | ".join(["---"] * len(tbl["columns"])) + " |")
            for row in tbl["rows"]:
                lines.append("| " + " | ".join(row) + " |")
            if tbl.get("note"):
                lines.extend(["", f"> {tbl['note']}"])

    outlook = p.get("market_outlook", {})
    if outlook.get("summary") or outlook.get("horizons") or outlook.get("sector_matrix"):
        lines.extend(["", "## 五、后市推断"])
        if outlook.get("summary"):
            lines.append(outlook["summary"])
        for h in outlook.get("horizons", []):
            lines.append(f"### {h['window']} · {h['label']}")
            lines.append(h["thesis"])
        for s in outlook.get("sector_matrix", []):
            lines.append(f"- **{s['sector']}（{s['representative']}）** — `{s['stance']}`：{s['logic']}")

    if p.get("predictions"):
        lines.extend(["", "## 六、可证伪观测指标与回验"])
        latest = latest_checks_by_prediction(verification_doc)
        for pred in p["predictions"]:
            chk = latest.get(pred["id"])
            status = chk["status"] if chk else "观察中"
            lines.append(f"- **[{status}] {pred['category']}（{pred['horizon']}）**：{pred['statement']}")
            lines.append(f"  - 命中：{pred['pass_criteria']} ｜ 证伪：{pred['fail_criteria']}")
            if chk:
                lines.append(f"  - 事后回验（{chk['checked_on']}）：{chk['actual_data']} {chk.get('lesson', '')}")

    if p.get("special_sections"):
        lines.extend(["", "## 七、专题复盘"])
        for sec in p["special_sections"]:
            score = f"（{sec['score']}）" if sec.get("score") else ""
            lines.append(f"### {sec['title']}{score}")
            lines.append(sec["summary"])
            for s in sec.get("strengths", []):
                lines.append(f"- 亮点：{s}")
            for g in sec.get("gaps", []):
                lines.append(f"- 短板：{g['title']} — {g['detail']}")

    lines.extend(["", "## 八、信息来源与核验记录"])
    for src in p.get("sources", []):
        link = f"（{src['url']}）" if src.get("url") else ""
        lines.append(
            f"- `[{src['id']}]` **{src['title']}**｜{src['publisher']}｜{src['status']}（{src['verified_on']}）{link}：{src['key_fact']}"
        )

    if policy_items:
        lines.extend(["", "## 九、关联官方政策与表态原文"])
        for item in policy_items:
            stamp = f"{item['published_date']} {item['published_time']}".strip()
            lines.append(f"### {item['number']} · {stamp} · {item['institution']} — {item['title']}")
            lines.append(f"> {item['quote']}")
            lines.append(f"- 场合：{item['context']}")
            if item.get("keywords"):
                lines.append("- 关键词：" + "、".join(item["keywords"]))
    return "\n".join(lines).strip() + "\n"


# ---------------------------------------------------------------------------
# Policy & Official Quotes Archive (Markdown archival + Timeline HTML + Search)
# ---------------------------------------------------------------------------


def policy_quote_fingerprint(item):
    """SHA-256 over immutable verbatim fields of an official policy quote."""
    core = {
        "published_date": item["published_date"],
        "published_time": item.get("published_time", ""),
        "institution": item["institution"],
        "title": item["title"],
        "quote": item["quote"],
    }
    return sha256_hex(canonical_json(core))


def validate_policy_item(item):
    if not isinstance(item, dict):
        raise ValueError("政策原文条目必须是 JSON 对象。")
    pid = _require_str(item.get("id"), "政策条目ID", max_len=64)
    pub_date = validate_iso_date(item.get("published_date"))
    pub_time = _require_str(item.get("published_time", ""), "发布时间", allow_empty=True, max_len=20)
    pub_at_iso = _require_str(item.get("published_at_iso", pub_date), "ISO时间", max_len=40)
    number = _require_str(item.get("number", "#01"), "序号", max_len=16)
    time_note = _require_str(item.get("time_note", ""), "时间口径说明", allow_empty=True, max_len=80)
    institution = _require_str(item.get("institution"), "发布机构", max_len=80)
    source_label = _require_str(item.get("source_label", institution), "来源署名", max_len=120)
    title = _require_str(item.get("title"), "官方标题", max_len=300)
    context = _require_str(item.get("context", ""), "场合说明", allow_empty=True, max_len=1000)
    quote = _require_str(item.get("quote"), "核心原文引用", max_len=8000)
    theme = _require_str(item.get("theme", "金融政策"), "政策主题", max_len=80)
    keywords = _require_list_of_str(item.get("keywords", []), "提法关键词")
    review_dates = [validate_iso_date(d) for d in item.get("review_dates", [])]

    raw_links = item.get("links", [])
    if not isinstance(raw_links, list) or not raw_links:
        raise ValueError(f"政策条目 {pid} 至少需要 1 个官方原文链接。")
    clean_links = []
    for lk in raw_links:
        if not isinstance(lk, dict):
            raise ValueError("政策链接格式无效。")
        clean_links.append({
            "label": _require_str(lk.get("label"), "链接标题", max_len=100),
            "url": _validate_http_url(lk.get("url"), "官方链接", allow_empty=False),
            "primary": bool(lk.get("primary", False)),
        })

    clean_evidence = None
    raw_ev = item.get("evidence")
    if isinstance(raw_ev, dict) and raw_ev.get("text"):
        clean_evidence = {
            "text": _require_str(raw_ev.get("text"), "旁证说明", max_len=300),
            "link_label": _require_str(raw_ev.get("link_label", ""), "旁证链接标题", allow_empty=True, max_len=100),
            "link_url": _validate_http_url(raw_ev.get("link_url", ""), "旁证链接", allow_empty=True),
        }

    clean = {
        "id": pid,
        "number": number,
        "published_date": pub_date,
        "published_time": pub_time,
        "published_at_iso": pub_at_iso,
        "time_note": time_note,
        "institution": institution,
        "source_label": source_label,
        "title": title,
        "context": context,
        "quote": quote,
        "links": clean_links,
        "theme": theme,
        "keywords": keywords,
        "review_dates": sorted(set(review_dates)),
        "day_md_path": policy_day_md_path(pub_date),
    }
    if clean_evidence is not None:
        clean["evidence"] = clean_evidence

    computed = policy_quote_fingerprint(clean)
    existing_fp = item.get("quote_sha256")
    if existing_fp and existing_fp != computed:
        raise ValueError(f"政策条目 {pid} 原文 SHA-256 校验不匹配，疑似原话被改动。")
    clean["quote_sha256"] = computed
    return clean


def empty_policy_index():
    return {"schema_version": SCHEMA_VERSION, "updated_at": "", "scope_notes": {}, "items": []}


def validate_policy_index(doc):
    if not isinstance(doc, dict) or doc.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("政策原文索引版本无效。")
    raw_items = doc.get("items")
    if not isinstance(raw_items, list) or len(raw_items) > MAX_POLICIES:
        raise ValueError("政策原文索引条目无效。")
    seen = set()
    clean_items = []
    for item in raw_items:
        clean = validate_policy_item(item)
        if clean["id"] in seen:
            raise ValueError(f"政策条目 ID 重复：{clean['id']}")
        seen.add(clean["id"])
        clean_items.append(clean)
    scope_notes = doc.get("scope_notes", {})
    if not isinstance(scope_notes, dict):
        scope_notes = {}
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": str(doc.get("updated_at", "")),
        "scope_notes": {str(k): str(v) for k, v in scope_notes.items()},
        "items": clean_items,
    }


def sort_policy_items(items, *, chronological=True):
    """Order policy quotes: dated items without exact clock time stay at the end of their day."""
    def key(item):
        has_clock = bool(item.get("published_time"))
        # Within a day: timed items first in clock order, date-only items at end of day
        time_key = (0, item["published_time"]) if has_clock else (1, "99:99:99")
        return (item["published_date"], time_key, item.get("number", ""), item["id"])

    ordered = sorted(items, key=key)
    if chronological:
        return ordered
    # Reverse by date, while keeping within-day timeline order readable
    dates_desc = sorted({item["published_date"] for item in ordered}, reverse=True)
    result = []
    for d in dates_desc:
        result.extend(item for item in ordered if item["published_date"] == d)
    return result


def search_policies(
    policy_index,
    *,
    query="",
    institution="",
    theme="",
    keyword="",
    start_date="",
    end_date="",
    review_date="",
):
    items = policy_index.get("items", []) if isinstance(policy_index, dict) else list(policy_index)
    terms = [t.casefold() for t in str(query or "").split() if t.strip()]
    inst = str(institution or "").strip()
    th = str(theme or "").strip()
    kw = str(keyword or "").strip()
    s_date = validate_iso_date(start_date) if start_date else ""
    e_date = validate_iso_date(end_date) if end_date else ""
    r_date = validate_iso_date(review_date) if review_date else ""

    matched = []
    for item in items:
        pd = item["published_date"]
        if s_date and pd < s_date:
            continue
        if e_date and pd > e_date:
            continue
        if inst and item["institution"] != inst:
            continue
        if th and item["theme"] != th:
            continue
        if kw and kw not in item.get("keywords", []) and kw.casefold() not in item["quote"].casefold():
            continue
        if r_date and r_date not in item.get("review_dates", []):
            continue
        if terms:
            blob = " ".join([
                item["published_date"],
                item["institution"],
                item["source_label"],
                item["title"],
                item.get("context", ""),
                item["quote"],
                item.get("theme", ""),
                " ".join(item.get("keywords", [])),
            ]).casefold()
            if not all(term in blob for term in terms):
                continue
        matched.append(item)
    return sort_policy_items(matched, chronological=False)


def policy_keyword_counts(policy_index):
    items = policy_index.get("items", []) if isinstance(policy_index, dict) else list(policy_index)
    counts = {}
    for item in items:
        for kw in item.get("keywords", []):
            counts[kw] = counts.get(kw, 0) + 1
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def render_policy_day_markdown(published_date, items, *, scope_note=""):
    """Serialize one day's (or any filtered list's) official quotes to clean, verifiable Markdown."""
    ordered = sort_policy_items(items, chronological=True)
    header_date = published_date or "跨日政策汇编"
    lines = [
        f"# 金融风险与稳市表态原文｜{header_date}",
        "",
        f"> 归档口径：{scope_note or '通稿条目按官网发布时间排列；仅标日期的报告列于当日末尾。原话逐字保留并附 SHA-256 校验。'}",
        "",
    ]
    for item in ordered:
        clock = item["published_time"] or item["published_date"]
        note = f"（{item['time_note']}）" if item.get("time_note") else ""
        lines.extend([
            f"## {item['number']} · {item['published_date']} {clock} {note}",
            "",
            f"- **机构**：{item['source_label']}",
            f"- **标题**：{item['title']}",
            f"- **主题**：{item['theme']}",
            f"- **提法关键词**：{' · '.join(item.get('keywords', [])) or '—'}",
            f"- **关联复盘日**：{', '.join(item.get('review_dates', [])) or '—'}",
            f"- **原话 SHA-256**：`{item['quote_sha256']}`",
            "",
        ])
        if item.get("context"):
            lines.extend([item["context"], ""])
        lines.extend([f"> {item['quote']}", ""])
        link_parts = [f"[{lk['label']}]({lk['url']})" for lk in item.get("links", [])]
        if link_parts:
            lines.append("**官方原文链接**：" + " ｜ ".join(link_parts))
        if item.get("evidence"):
            ev = item["evidence"]
            ev_link = f" [{ev['link_label']}]({ev['link_url']})" if ev.get("link_url") else ""
            lines.append(f"**旁证**：{ev['text']}{ev_link}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def render_policy_timeline_html(
    items,
    *,
    title="金融风险与稳市表态原文",
    subtitle="",
    date_banner="",
    scope_note="通稿条目按官网发布时间排列。仅标日期的报告按发布日期列在当日末尾。",
):
    """Render standalone timeline HTML matching the user's editorial policy timeline aesthetic."""
    ordered = sort_policy_items(items, chronological=True)
    if not date_banner and ordered:
        dates = sorted({it["published_date"] for it in ordered})
        if len(dates) == 1:
            dt = date.fromisoformat(dates[0])
            date_banner = f"{dt.year} 年 {dt.month} 月 {dt.day} 日 · 北京时间"
        else:
            date_banner = f"{dates[0]} 至 {dates[-1]} · 共 {len(ordered)} 条官方原文"
    if not subtitle and ordered:
        insts = []
        for it in ordered:
            if it["institution"] not in insts:
                insts.append(it["institution"])
        subtitle = " · ".join(insts)

    multi_day = len({it["published_date"] for it in ordered}) > 1
    articles = []
    for idx, item in enumerate(ordered, start=1):
        num = item.get("number") or f"#{idx:02d}"
        if item.get("published_time"):
            time_disp = f"{item['published_date'][5:]} {item['published_time']}" if multi_day else item["published_time"]
        else:
            dt = date.fromisoformat(item["published_date"])
            time_disp = f"{dt.year}-{dt.month:02d}-{dt.day:02d}" if multi_day else f"{dt.month} 月 {dt.day} 日"

        link_tags = []
        for lk in item.get("links", []):
            cls = ' class="original"' if lk.get("primary") else ""
            link_tags.append(
                f'<a{cls} href="{escape(lk["url"], quote=True)}" target="_blank" rel="noopener noreferrer">'
                f'{escape(lk["label"])}</a>'
            )

        ev_html = ""
        if item.get("evidence"):
            ev = item["evidence"]
            ev_link = (
                f' <a href="{escape(ev["link_url"], quote=True)}" target="_blank" rel="noopener noreferrer">'
                f'{escape(ev.get("link_label") or "出处")}</a>'
                if ev.get("link_url")
                else ""
            )
            ev_html = f'<p class="evidence">{escape(ev["text"])}{ev_link}</p>'

        kw_html = ""
        if item.get("keywords"):
            chips = "".join(f'<span class="kw">#{escape(k)}</span>' for k in item["keywords"])
            kw_html = f'<div class="kws"><span class="theme-chip">{escape(item["theme"])}</span>{chips}</div>'

        articles.append(
            f'<article id="{escape(item["id"], quote=True)}">'
            f'<div class="stamp"><span class="number">{escape(num)}</span>'
            f'<time datetime="{escape(item.get("published_at_iso", item["published_date"]), quote=True)}">{escape(time_disp)}</time>'
            f'<small>{escape(item.get("time_note", ""))}</small></div>'
            f'<div><p class="source">{escape(item["source_label"])}</p>'
            f'<h2>{escape(item["title"])}</h2>'
            f'<p class="context">{escape(item.get("context", ""))}</p>'
            f'<blockquote>{escape(item["quote"])}</blockquote>'
            f'{kw_html}'
            f'<div class="links">{"".join(link_tags)}</div>'
            f'{ev_html}</div></article>'
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>{escape(title)}｜{escape(date_banner)}</title>
<style>
:root{{color-scheme:light;--bg:#f3f6fa;--ink:#172940;--muted:#4f6379;--line:#d8e3ee;--accent:#08685f;--blue:#145787;font:16px/1.62 "Microsoft YaHei UI","PingFang SC","Noto Sans CJK SC",system-ui,sans-serif}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink)}}
.wrap{{width:min(960px,calc(100% - 40px));margin-inline:auto}}
header{{background:#12243b;color:#fff;padding:33px 0 32px;border-bottom:4px solid #31b8a3}}
header p{{margin:0;color:#d5e3ef;font-size:.94rem}}
header .date{{color:#a4d5df;font-variant-numeric:tabular-nums}}
h1{{margin:8px 0 6px;font-size:clamp(1.75rem,4.8vw,2.55rem);line-height:1.22;letter-spacing:.025em}}
main{{padding-block:20px 30px}}
article{{display:grid;grid-template-columns:138px minmax(0,1fr);gap:18px;padding:19px;margin-bottom:12px;border:1px solid var(--line);border-radius:10px;background:#fff;box-shadow:0 2px 9px #253b4b09}}
.stamp{{padding-right:12px;border-right:1px solid var(--line);font-variant-numeric:tabular-nums}}
.number{{display:block;color:var(--accent);font-weight:700;font-size:.82rem}}
.stamp time{{display:block;font-size:1.08rem;font-weight:700}}
.stamp small,.source{{color:var(--muted);font-size:.83rem}}
.source{{margin:0}}
h2{{margin:2px 0 5px;font-size:1.12rem;line-height:1.48;overflow-wrap:anywhere}}
.context,.evidence{{margin:5px 0;font-size:.89rem;color:var(--muted)}}
blockquote{{margin:11px 0;padding:8px 12px;border-left:3px solid #2b9487;background:#edf6f4;border-radius:0 5px 5px 0;color:#173d39;font-size:.95rem}}
.kws{{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 0}}
.theme-chip{{font-size:.76rem;font-weight:600;padding:2px 8px;border-radius:999px;background:#e6f1fa;color:#145787}}
.kw{{font-size:.76rem;padding:2px 7px;border-radius:999px;background:#f1f5f9;color:#475569}}
.links{{display:flex;align-items:center;flex-wrap:wrap;gap:6px 14px;margin:13px 0 0}}
a{{color:var(--blue);text-underline-offset:.23em}}
a:focus-visible{{outline:3px solid #267bab;outline-offset:3px}}
.links a{{font-size:.89rem}}
.links .original{{display:inline-block;padding:6px 11px;border-radius:5px;background:#145787;color:#fff;text-decoration:none;font-weight:650}}
.links .original:hover{{background:#103f62;text-decoration:underline}}
.scope{{margin:15px 2px 0;font-size:.8rem;color:var(--muted)}}
@media(max-width:570px){{.wrap{{width:calc(100% - 22px)}}header{{padding:24px 0 22px}}main{{padding-top:12px}}article{{grid-template-columns:1fr;gap:10px;padding:13px}}.stamp{{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px 12px;border:0;border-bottom:1px solid var(--line);padding:0 0 7px}}.stamp time{{font-size:1rem}}}}
@media print{{body{{background:#fff}}header{{padding:0 0 9px;background:#fff;color:#111;border-color:#555}}header p,header .date{{color:#222}}.wrap{{width:100%}}article{{break-inside:avoid;box-shadow:none}}.links .original{{background:#fff;color:#111;text-decoration:underline;padding:0}}}}
</style>
</head>
<body>
<header>
 <div class="wrap">
  <p class="date">{escape(date_banner)}</p>
  <h1>{escape(title)}</h1>
  <p>{escape(subtitle)}</p>
 </div>
</header>
<main class="wrap" aria-label="官方原文时间线">
 {''.join(articles)}
 <p class="scope">{escape(scope_note)}</p>
</main>
</body>
</html>
"""
