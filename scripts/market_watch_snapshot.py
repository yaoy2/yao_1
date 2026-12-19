"""M35 portable intraday & close market-watch snapshot CLI.

Designed for cross-machine reproducibility after `git pull yaoy2/yao_1`:
- Auto-detects whether today is an A-share trading day (`sh000001` quote date).
- Auto-loads the latest sealed M35 `tactical_playbook` and `predictions` from
  private repo `yaoy2/yao_1-data` (via `gh` token / `utils.market_review_sync`)
  and extracts A-share / HK tickers dynamically (no private watchlist hardcoded).
- Pulls multi-source live quotes (Tencent `qt.gtimg.cn` & minute bars, Sina
  CFFEX futures / HK / FX / A50, Xuangubao breadth & limit-up/down counts).

Usage:
  python scripts/market_watch_snapshot.py --slot 10:30
  python scripts/market_watch_snapshot.py --slot 09:30 --include-global
  python scripts/market_watch_snapshot.py --check-trading-day
  python scripts/market_watch_snapshot.py --slot 15:00 --json
"""

from __future__ import annotations

import argparse
import calendar
import datetime
import json
from pathlib import Path
import re
import sys
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils import market_review as review  # noqa: E402
from utils import market_review_sync as cloud  # noqa: E402

CST = datetime.timezone(datetime.timedelta(hours=8))

INDEX_CODES: list[tuple[str, str]] = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000688", "科创50"),
    ("bj899050", "北证50"),
    ("sh000300", "沪深300"),
    ("sh000016", "上证50"),
    ("sh000905", "中证500"),
    ("sh000852", "中证1000"),
    ("sz399303", "国证2000"),
]

GLOBAL_CODES: list[tuple[str, str]] = [
    ("us.DJI", "道琼斯"),
    ("us.IXIC", "纳斯达克"),
    ("us.INX", "标普500"),
    ("usKWEB", "中概互联网ETF"),
]

FUTURES_SPOT_MAP: dict[str, str] = {
    "IF": "sh000300",
    "IH": "sh000016",
    "IC": "sh000905",
    "IM": "sh000852",
}

A_STOCK_RE = re.compile(r"(?<!\d)(00[0-3]\d{3}|30[01]\d{3}|60[0135]\d{3}|688\d{3}|689\d{3})(?!\d)")
HK_STOCK_RE = re.compile(r"(?<!\d)(\d{5})\.HK\b", re.IGNORECASE)
IGNORED_CODES = {"000001", "399001", "399006", "000688", "899050", "000300", "000016", "000905", "000852", "399303"}


def now_cst() -> datetime.datetime:
    return datetime.datetime.now(CST)


def third_friday(year: int, month: int) -> datetime.date:
    """Return the 3rd Friday of the given year/month (CFFEX delivery date)."""
    cal = calendar.monthcalendar(year, month)
    fridays = [week[calendar.FRIDAY] for week in cal if week[calendar.FRIDAY] != 0]
    return datetime.date(year, month, fridays[2])


def front_month_cffex_code(ref_date: datetime.date) -> str:
    """Return YYMM for the active CFFEX front-month equity index futures contract.

    Rolls to the next month strictly after the 3rd Friday settlement date.
    """
    cutoff = third_friday(ref_date.year, ref_date.month)
    year, month = ref_date.year, ref_date.month
    if ref_date > cutoff:
        month += 1
        if month > 12:
            year += 1
            month = 1
    return f"{year % 100:02d}{month:02d}"


def to_tencent_a_code(six_digit: str) -> str:
    code = six_digit.strip()
    if code.startswith(("6", "9")):
        return f"sh{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return f"sz{code}"


def extract_tickers_from_entry(entry: dict[str, Any] | None) -> tuple[list[str], list[str]]:
    """Extract unique A-share (6-digit) and HK (5-digit) tickers from a sealed entry."""
    if not isinstance(entry, dict):
        return [], []
    payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else entry
    blob = json.dumps(
        {
            "tactical_playbook": payload.get("tactical_playbook"),
            "predictions": payload.get("predictions"),
        },
        ensure_ascii=False,
    )
    a_codes: list[str] = []
    for m in A_STOCK_RE.findall(blob):
        if m not in IGNORED_CODES and m not in a_codes:
            a_codes.append(m)
    hk_codes: list[str] = []
    for m in HK_STOCK_RE.findall(blob):
        if m not in hk_codes:
            hk_codes.append(m)
    return a_codes, hk_codes


def compute_vwap(cum_amount_yuan: float, cum_volume: float, *, is_star_board: bool) -> float | None:
    """Compute intraday VWAP from Tencent minute cumulative amount & volume.

    Tencent minute data reports STAR board (688/689) volume in shares,
    whereas main/ChiNext boards report volume in lots (100 shares).
    """
    if cum_volume <= 0 or cum_amount_yuan <= 0:
        return None
    denom = cum_volume if is_star_board else cum_volume * 100.0
    return round(cum_amount_yuan / denom, 2)


def compute_yod_turnover(
    today_rows: list[str],
    prev_rows: list[str],
    *,
    full_prev_turnover_yi: float | None = None,
) -> dict[str, Any]:
    """Compare today's latest minute cumulative turnover against previous trading day at the same HHMM."""
    if not today_rows or not prev_rows:
        return {}
    cur = today_rows[-1].split()
    cur_hm = cur[0]
    matched_prev = [r.split() for r in prev_rows if r.split()[0] <= cur_hm]
    prev_at = matched_prev[-1] if matched_prev else prev_rows[0].split()
    prev_final = prev_rows[-1].split()

    today_yi = float(cur[3]) / 1e8
    prev_same_yi = float(prev_at[3]) / 1e8
    prev_full_yi = full_prev_turnover_yi if full_prev_turnover_yi is not None else float(prev_final[3]) / 1e8
    chg_pct = ((today_yi / prev_same_yi) - 1.0) * 100.0 if prev_same_yi > 0 else None
    projected_yi = (prev_full_yi * (today_yi / prev_same_yi)) if prev_same_yi > 0 else None
    return {
        "minute": cur_hm,
        "today_yi": round(today_yi, 2),
        "prev_same_minute_yi": round(prev_same_yi, 2),
        "prev_full_day_yi": round(prev_full_yi, 2),
        "yod_change_pct": round(chg_pct, 2) if chg_pct is not None else None,
        "projected_full_day_yi": round(projected_yi, 2) if projected_yi is not None else None,
    }


def load_latest_playbook() -> dict[str, Any]:
    """Load the newest sealed M35 entry's playbook & predictions from private repo."""
    try:
        idx_res = cloud.load_index()
        if not idx_res.get("ok"):
            return {"ok": False, "message": idx_res.get("message", "无法读取私有库索引")}
        entries = sorted(
            idx_res["index"].get("entries", []),
            key=lambda x: (x.get("date", ""), x.get("sealed_at", "")),
        )
        if not entries:
            return {"ok": False, "message": "私有复盘库暂无已封存记录"}
        latest_meta = entries[-1]
        entry_res = cloud.load_entry(latest_meta["date"], index_record=latest_meta)
        if not entry_res.get("ok"):
            return {"ok": False, "message": entry_res.get("message", "读取最新复盘失败")}
        integrity = entry_res.get("integrity") or {}
        if not integrity.get("ok"):
            issues = "；".join(integrity.get("issues") or []) or "SHA-256 或索引一致性校验未通过"
            return {
                "ok": False,
                "date": latest_meta.get("date"),
                "message": f"最新封存预案（{latest_meta.get('date')}）完整性校验失败，已拒绝采用：{issues}",
            }
        entry = entry_res["entry"]
        payload = entry.get("payload") or {}
        a_codes, hk_codes = extract_tickers_from_entry(entry)
        return {
            "ok": True,
            "date": entry.get("date"),
            "sealed_at": entry.get("sealed_at"),
            "tactical_playbook": payload.get("tactical_playbook") or {},
            "predictions": payload.get("predictions") or [],
            "extracted_a_codes": a_codes,
            "extracted_hk_codes": hk_codes,
        }
    except Exception as exc:
        return {"ok": False, "message": f"读取私有库失败：{exc}"}


def load_private_watchlist() -> dict[str, Any]:
    """Load the mutable personal M35 watchlist from private repo yaoy2/yao_1-data."""
    try:
        res = cloud.load_watchlist()
        if not res.get("ok"):
            return {"ok": False, "message": res.get("message", "无法读取私有自选股列表")}
        wl = res.get("watchlist") or {}
        items = list(wl.get("items") or [])
        a_codes: list[str] = []
        hk_codes: list[str] = []
        by_code: dict[str, dict[str, Any]] = {}
        for item in items:
            code = str(item.get("code") or "").strip().upper()
            if not code:
                continue
            by_code[code] = item
            if code.endswith(".HK") and len(code[:-3]) == 5:
                hk = code[:-3]
                if hk not in hk_codes:
                    hk_codes.append(hk)
            elif len(code) == 6 and code.isdigit():
                if code not in a_codes:
                    a_codes.append(code)
        return {
            "ok": True,
            "updated_at": wl.get("updated_at") or "",
            "items": items,
            "by_code": by_code,
            "a_codes": a_codes,
            "hk_codes": hk_codes,
        }
    except Exception as exc:
        return {"ok": False, "message": f"读取私有自选股失败：{exc}"}


def parse_watchlist_spec(raw: str) -> dict[str, str]:
    """Parse CLI watchlist token `CODE`, `CODE:NAME`, or `CODE:NAME:NOTE`."""
    parts = [p.strip() for p in raw.split(":", 2)]
    code = review.normalize_watchlist_code(parts[0])
    name = parts[1] if len(parts) > 1 else ""
    note = parts[2] if len(parts) > 2 else ""
    return {"code": code, "name": name, "note": note}


def fetch_tencent_quotes(session: requests.Session, codes: list[str]) -> dict[str, dict[str, Any]]:
    if not codes:
        return {}
    resp = session.get("https://qt.gtimg.cn/q=" + ",".join(codes), timeout=10)
    resp.encoding = "gbk"
    out: dict[str, dict[str, Any]] = {}
    for ln in resp.text.strip().splitlines():
        if "~" not in ln or "=" not in ln:
            continue
        left, _, right = ln.partition("=")
        qkey = left.replace("v_", "").strip()
        parts = right.strip('";').split("~")
        if len(parts) < 38:
            continue
        try:
            last = float(parts[3]) if parts[3] else None
            pre = float(parts[4]) if parts[4] else None
            op = float(parts[5]) if parts[5] else None
            pct = float(parts[32]) if parts[32] else None
            hi = float(parts[33]) if parts[33] else None
            lo = float(parts[34]) if parts[34] else None
            amt_yi = round(float(parts[37]) / 1e4, 2) if parts[37] else None
            turn = float(parts[38]) if len(parts) > 38 and parts[38] else None
            bid1_p = float(parts[9]) if parts[9] else None
            bid1_v = int(float(parts[10])) if parts[10] else 0
            bid5_wan = 0.0
            ask5_wan = 0.0
            for idx_lvl in range(5):
                bp_i = 9 + idx_lvl * 2
                ap_i = 19 + idx_lvl * 2
                if len(parts) > bp_i + 1 and parts[bp_i] and parts[bp_i + 1]:
                    bid5_wan += float(parts[bp_i]) * float(parts[bp_i + 1]) * 100.0 / 1e4
                if len(parts) > ap_i + 1 and parts[ap_i] and parts[ap_i + 1]:
                    ask5_wan += float(parts[ap_i]) * float(parts[ap_i + 1]) * 100.0 / 1e4
            float_mcap_yi = float(parts[44]) if len(parts) > 44 and parts[44] else None
            open_pct = round((op - pre) / pre * 100.0, 2) if (op and pre) else None
            out[qkey] = {
                "code": parts[2],
                "name": parts[1],
                "last": last,
                "pct": pct,
                "open": op,
                "open_pct": open_pct,
                "high": hi,
                "low": lo,
                "pre_close": pre,
                "amount_yi": amt_yi,
                "turnover_pct": turn,
                "float_mcap_yi": round(float_mcap_yi, 2) if float_mcap_yi is not None else None,
                "bid1_price": bid1_p,
                "bid1_lots": bid1_v,
                "bid1_yi": round((bid1_p or 0.0) * bid1_v * 100.0 / 1e8, 2) if (bid1_p and bid1_v) else 0.0,
                "bid5_wan": round(bid5_wan, 1),
                "ask5_wan": round(ask5_wan, 1),
                "quote_time": parts[30] if len(parts) > 30 else "",
            }
        except ValueError:
            continue
    return out


def compute_kline_profile(
    klines: list[list[Any]],
    *,
    last_price: float | None = None,
) -> dict[str, Any]:
    """Compute 14-day ATR%, 60-day drawdown from high, and key multi-day levels from Tencent daily klines."""
    parsed: list[tuple[str, float, float, float, float]] = []
    for row in klines or []:
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            continue
        try:
            parsed.append((str(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4])))
        except (TypeError, ValueError):
            continue
    if not parsed:
        return {}
    tr_pcts: list[float] = []
    for idx in range(1, len(parsed)):
        _, _op, _cl, hi, lo = parsed[idx]
        prev_cl = parsed[idx - 1][2]
        if prev_cl <= 0:
            continue
        tr = max(hi - lo, abs(hi - prev_cl), abs(lo - prev_cl))
        tr_pcts.append(tr / prev_cl * 100.0)
    recent_tr = tr_pcts[-14:]
    atr14_pct = round(sum(recent_tr) / len(recent_tr), 2) if recent_tr else None
    win60 = parsed[-60:]
    win20 = parsed[-20:]
    high60 = max(r[3] for r in win60)
    low60 = min(r[4] for r in win60)
    high20 = max(r[3] for r in win20)
    low20 = min(r[4] for r in win20)
    ref_price = last_price if (isinstance(last_price, (int, float)) and last_price > 0) else parsed[-1][2]
    drawdown60_pct = round((ref_price / high60 - 1.0) * 100.0, 1) if high60 > 0 else None
    return {
        "bars": len(parsed),
        "atr14_pct": atr14_pct,
        "high60": round(high60, 2),
        "low60": round(low60, 2),
        "high20": round(high20, 2),
        "low20": round(low20, 2),
        "drawdown60_pct": drawdown60_pct,
    }


def classify_stock_archetype(quote: dict[str, Any], kline_profile: dict[str, Any]) -> str:
    """Return a concise quantitative trading-archetype hint per docs/guides/m35_trading_framework.md."""
    atr = kline_profile.get("atr14_pct")
    mcap = quote.get("float_mcap_yi")
    amt_yi = quote.get("amount_yi")
    depth_wan = (quote.get("bid5_wan") or 0.0) + (quote.get("ask5_wan") or 0.0)
    is_large_liquid = (isinstance(mcap, (int, float)) and mcap >= 800) or (
        isinstance(amt_yi, (int, float)) and amt_yi >= 30
    )
    if isinstance(atr, (int, float)):
        if atr <= 3.2 and isinstance(mcap, (int, float)) and mcap >= 300:
            return "E·低波权重"
        if is_large_liquid:
            return "A·高波大票" if atr >= 7.0 else "A·机构大票"
        if atr >= 7.5 and (isinstance(mcap, (int, float)) and mcap < 150) and (depth_wan == 0 or depth_wan < 500):
            return "D·高波薄盘"
        if atr >= 5.0:
            return "B·高弹中盘"
    return "A/B·常规"


def fetch_tencent_kline_profile(
    session: requests.Session,
    code: str,
    *,
    days: int = 60,
    last_price: float | None = None,
) -> dict[str, Any]:
    try:
        resp = session.get(
            f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{days},qfq",
            timeout=10,
        )
        node = (resp.json().get("data") or {}).get(code) or {}
        klines = node.get("qfqday") or node.get("day") or []
        return compute_kline_profile(klines, last_price=last_price)
    except Exception:
        return {}


def fetch_tencent_day_series(session: requests.Session, code: str) -> dict[str, Any]:
    resp = session.get(f"https://web.ifzq.gtimg.cn/appstock/app/day/query?code={code}", timeout=10)
    data = resp.json()
    days = data.get("data", {}).get(code, {}).get("data") or []
    if not days:
        return {}
    today = days[0]
    prev = days[1] if len(days) > 1 else None
    today_rows = today.get("data") or []
    prev_rows = (prev.get("data") or []) if prev else []
    cur = today_rows[-1].split() if today_rows else []
    is_star = code.startswith(("sh688", "sh689"))
    vwap = compute_vwap(float(cur[3]), float(cur[2]), is_star_board=is_star) if len(cur) >= 4 else None
    checkpoints = {}
    for hm in ("0930", "1000", "1030", "1100", "1130", "1330", "1400", "1430", "1445", "1500"):
        matched = [r.split() for r in today_rows if r.split()[0] <= hm]
        if matched and matched[-1][0] >= hm[:-2] + "00":
            checkpoints[hm] = float(matched[-1][1])
    return {
        "date": str(today.get("date", "")),
        "vwap": vwap,
        "checkpoints": checkpoints,
        "yod": compute_yod_turnover(today_rows, prev_rows),
    }


def fetch_sina_futures_and_hk(
    session: requests.Session,
    futures_yymm: str,
    hk_codes: list[str],
    spot_quotes: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    symbols = [f"CFF_RE_{k}{futures_yymm}" for k in ("IF", "IH", "IC", "IM")]
    symbols += ["rt_hkHSI", "rt_hkHSTECH", "hf_CHA50CFD", "fx_shkdcny", "fx_susdcnh"]
    symbols += [f"rt_hk{c}" for c in hk_codes]
    resp = session.get(
        "https://hq.sinajs.cn/list=" + ",".join(symbols),
        headers={"Referer": "https://finance.sina.com.cn"},
        timeout=10,
    )
    resp.encoding = "gbk"
    futures: dict[str, Any] = {}
    hk: dict[str, Any] = {}
    macro: dict[str, Any] = {}
    for ln in resp.text.strip().splitlines():
        if "=" not in ln:
            continue
        left, _, right = ln.partition("=")
        sym = left.replace("var hq_str_", "").strip()
        raw = right.strip('";')
        if not raw:
            continue
        p = raw.split(",")
        if sym.startswith("CFF_RE_") and len(p) >= 16:
            prefix = sym[7:9]
            contract = sym[7:]
            try:
                last = float(p[3])
                pre_close = float(p[13])
                oi = int(float(p[6]))
                pre_oi = int(float(p[15]))
                spot_code = FUTURES_SPOT_MAP.get(prefix)
                spot_last = (spot_quotes.get(spot_code) or {}).get("last") if spot_code else None
                futures[contract] = {
                    "last": last,
                    "pct": round((last - pre_close) / pre_close * 100.0, 2) if pre_close else None,
                    "high": float(p[1]),
                    "low": float(p[2]),
                    "oi": oi,
                    "oi_change": oi - pre_oi,
                    "basis": round(last - spot_last, 2) if spot_last is not None else None,
                }
            except ValueError:
                continue
        elif sym.startswith("rt_hk") and len(p) >= 13:
            code = sym[5:]
            try:
                hk[code] = {
                    "name": p[1],
                    "open": float(p[2]),
                    "pre_close": float(p[3]),
                    "high": float(p[4]),
                    "low": float(p[5]),
                    "last": float(p[6]),
                    "pct": round(float(p[8]), 2),
                    "amount_hkd_yi": round(float(p[11]) / 1e8, 2) if p[11] else None,
                    "time": f"{p[17]} {p[18]}" if len(p) > 18 else "",
                }
            except ValueError:
                continue
        elif sym == "hf_CHA50CFD" and len(p) >= 9:
            try:
                last = float(p[0])
                pre = float(p[7])
                macro["A50"] = {
                    "last": last,
                    "pct": round((last - pre) / pre * 100.0, 2) if pre else None,
                    "time": p[6],
                }
            except ValueError:
                continue
        elif sym in ("fx_shkdcny", "fx_susdcnh") and len(p) >= 9:
            try:
                macro[sym[4:].upper()] = {"last": float(p[1]), "time": p[0]}
            except ValueError:
                continue
    return {"futures": futures, "hk": hk, "macro": macro}


def fetch_breadth(session: requests.Session) -> dict[str, Any]:
    """Fetch real-time market breadth & limit-up/down counts from Xuangubao flash API."""
    try:
        resp = session.get(
            "https://flash-api.xuangubao.cn/api/market_indicator/line",
            params={
                "fields": "rise_count,fall_count,limit_up_count,limit_down_count,limit_up_broken_count,limit_up_broken_ratio"
            },
            timeout=8,
        )
        rows = resp.json().get("data") or []
        if not rows:
            return {"ok": False, "message": "空数据"}
        latest = rows[-1]
        rise = int(latest.get("rise_count") or 0)
        fall = int(latest.get("fall_count") or 0)
        return {
            "ok": True,
            "source": "xuangubao",
            "rise_count": rise,
            "fall_count": fall,
            "rise_fall_ratio": round(rise / max(fall, 1), 2),
            "limit_up_count": int(latest.get("limit_up_count") or 0),
            "limit_down_count": int(latest.get("limit_down_count") or 0),
            "limit_up_broken_count": int(latest.get("limit_up_broken_count") or 0),
            "limit_up_broken_pct": round(float(latest.get("limit_up_broken_ratio") or 0.0) * 100.0, 1),
            "timestamp": datetime.datetime.fromtimestamp(int(latest["timestamp"]), CST).strftime("%Y-%m-%d %H:%M:%S")
            if latest.get("timestamp")
            else "",
        }
    except Exception as exc:
        return {"ok": False, "message": str(exc)}


def collect_snapshot(
    *,
    slot: str = "manual",
    include_global: bool = False,
    extra_codes: list[str] | None = None,
    futures_month: str | None = None,
    skip_playbook: bool = False,
    skip_watchlist: bool = False,
    check_only: bool = False,
) -> dict[str, Any]:
    now = now_cst()
    today_ymd = now.strftime("%Y%m%d")
    session = requests.Session()
    session.headers.update(
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    )

    sh_probe = fetch_tencent_quotes(session, ["sh000001"]).get("sh000001") or {}
    quote_date = str(sh_probe.get("quote_time", ""))[:8]
    is_trading_day = quote_date == today_ymd and (sh_probe.get("amount_yi") or 0) > 0

    result: dict[str, Any] = {
        "snapshot_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "slot": slot,
        "today": now.strftime("%Y-%m-%d"),
        "sh000001_quote_date": quote_date,
        "is_trading_day": is_trading_day,
    }
    if check_only or not is_trading_day:
        return result

    playbook_info = {"ok": False, "message": "skipped"} if skip_playbook else load_latest_playbook()
    watchlist_info = (
        {"ok": False, "message": "skipped"}
        if (skip_watchlist or skip_playbook)
        else load_private_watchlist()
    )
    a_codes = list(playbook_info.get("extracted_a_codes") or [])
    hk_codes = list(playbook_info.get("extracted_hk_codes") or [])
    watchlist_a_codes = list(watchlist_info.get("a_codes") or [])
    watchlist_hk_codes = list(watchlist_info.get("hk_codes") or [])
    for c in watchlist_a_codes:
        if c not in a_codes:
            a_codes.append(c)
    for c in watchlist_hk_codes:
        if c not in hk_codes:
            hk_codes.append(c)
    for raw in extra_codes or []:
        tok = raw.strip().upper()
        if tok.endswith(".HK") and len(tok[:-3]) == 5:
            if tok[:-3] not in hk_codes:
                hk_codes.append(tok[:-3])
        elif len(tok) == 6 and tok.isdigit() and tok not in a_codes:
            a_codes.append(tok)

    q_codes = [c for c, _ in INDEX_CODES] + [to_tencent_a_code(c) for c in a_codes]
    if include_global:
        q_codes += [c for c, _ in GLOBAL_CODES]
    quotes = fetch_tencent_quotes(session, q_codes)

    sh_day = fetch_tencent_day_series(session, "sh000001")
    sz_day = fetch_tencent_day_series(session, "sz399001")
    sh_yod = sh_day.get("yod") or {}
    sz_yod = sz_day.get("yod") or {}
    two_today = round((sh_yod.get("today_yi") or 0) + (sz_yod.get("today_yi") or 0), 2)
    two_prev_same = round((sh_yod.get("prev_same_minute_yi") or 0) + (sz_yod.get("prev_same_minute_yi") or 0), 2)
    two_prev_full = round((sh_yod.get("prev_full_day_yi") or 0) + (sz_yod.get("prev_full_day_yi") or 0), 2)
    bj_yi = (quotes.get("bj899050") or {}).get("amount_yi") or 0.0
    two_yod_pct = round((two_today / two_prev_same - 1.0) * 100.0, 2) if two_prev_same > 0 else None
    two_proj = round(two_prev_full * (two_today / two_prev_same), 2) if two_prev_same > 0 else None

    stock_details: dict[str, Any] = {}
    for c in a_codes:
        tcode = to_tencent_a_code(c)
        q = quotes.get(tcode) or {}
        day_info = fetch_tencent_day_series(session, tcode)
        kline_info = fetch_tencent_kline_profile(session, tcode, last_price=q.get("last"))
        archetype = classify_stock_archetype(q, kline_info) if (q or kline_info) else ""
        stock_details[c] = {
            **q,
            "vwap": day_info.get("vwap"),
            "yod": day_info.get("yod"),
            "checkpoints": day_info.get("checkpoints"),
            "kline": kline_info,
            "archetype": archetype,
        }

    yymm = futures_month or front_month_cffex_code(now.date())
    sina_data = fetch_sina_futures_and_hk(session, yymm, hk_codes, quotes)
    breadth = fetch_breadth(session)

    result.update(
        {
            "futures_month": yymm,
            "playbook": {
                "ok": playbook_info.get("ok"),
                "date": playbook_info.get("date"),
                "target_window": (playbook_info.get("tactical_playbook") or {}).get("target_window"),
                "focus_summary": (playbook_info.get("tactical_playbook") or {}).get("focus_summary"),
                "scenarios": (playbook_info.get("tactical_playbook") or {}).get("scenarios") or [],
                "message": playbook_info.get("message") if not playbook_info.get("ok") else "",
            },
            "watchlist": {
                "ok": watchlist_info.get("ok"),
                "updated_at": watchlist_info.get("updated_at") or "",
                "a_codes": watchlist_a_codes,
                "hk_codes": watchlist_hk_codes,
                "message": watchlist_info.get("message") if not watchlist_info.get("ok") else "",
            },
            "indices": {c: quotes.get(c) for c, _ in INDEX_CODES if c in quotes},
            "turnover": {
                "minute": sh_yod.get("minute"),
                "sh_yi": sh_yod.get("today_yi"),
                "sz_yi": sz_yod.get("today_yi"),
                "bj_yi": bj_yi,
                "two_market_yi": two_today,
                "three_market_yi": round(two_today + bj_yi, 2),
                "prev_same_minute_two_yi": two_prev_same,
                "prev_full_day_two_yi": two_prev_full,
                "yod_change_pct": two_yod_pct,
                "projected_full_day_two_yi": two_proj,
            },
            "breadth": breadth,
            "futures": sina_data["futures"],
            "hk": sina_data["hk"],
            "macro": sina_data["macro"],
            "tracked_stocks": stock_details,
            "global": {c: quotes.get(c) for c, _ in GLOBAL_CODES if c in quotes} if include_global else {},
        }
    )
    return result


def _fmt_num(value: Any, fmt: str = "", *, suffix: str = "", default: str = "-") -> str:
    if value is None or isinstance(value, bool):
        return default
    try:
        rendered = format(value, fmt) if fmt else str(value)
    except (TypeError, ValueError):
        return default
    return f"{rendered}{suffix}"


def render_markdown(snap: dict[str, Any]) -> str:
    lines = [f"# M35 实时盘口快照（{snap['snapshot_time']} · 档位 `{snap['slot']}`）"]
    if not snap.get("is_trading_day"):
        lines.append(
            f"\n> 今日（{snap['today']}）非 A 股交易日或尚未成交（`sh000001` 行情日期 `{snap.get('sh000001_quote_date')}`），自动跳过。"
        )
        return "\n".join(lines)

    pb = snap.get("playbook") or {}
    if pb.get("ok"):
        lines.append(f"\n- **已衔接私有库最新预案**：`{pb.get('date')}`（目标窗口：{pb.get('target_window') or '-'}）")
        if pb.get("focus_summary"):
            lines.append(f"- **盯盘总纲**：{pb['focus_summary']}")
    elif pb.get("message"):
        lines.append(f"\n- **预案读取提示**：{pb['message']}")

    tv = snap.get("turnover") or {}
    br = snap.get("breadth") or {}
    lines.append("\n## 一、量能与市场广度")
    lines.append(
        f"- **截至 `{tv.get('minute') or '-'}` 成交**：沪 `{_fmt_num(tv.get('sh_yi'), suffix='亿')}` + 深 `{_fmt_num(tv.get('sz_yi'), suffix='亿')}` = "
        f"**两市 `{_fmt_num(tv.get('two_market_yi'), suffix='亿')}`**（三市 `{_fmt_num(tv.get('three_market_yi'), suffix='亿')}`），"
        f"较前一日同分钟 `{_fmt_num(tv.get('prev_same_minute_two_yi'), suffix='亿')}` **{_fmt_num(tv.get('yod_change_pct'), suffix='%')}**，"
        f"按同比例外推全天约 **`{_fmt_num(tv.get('projected_full_day_two_yi'), suffix='亿')}`**。"
    )
    if br.get("ok"):
        lines.append(
            f"- **广度（{br.get('source') or '-'}）**：涨 **`{_fmt_num(br.get('rise_count'))}`** / 跌 **`{_fmt_num(br.get('fall_count'))}`**（比 **`{_fmt_num(br.get('rise_fall_ratio'))}`**）；"
            f"涨停 **`{_fmt_num(br.get('limit_up_count'))}`** / 跌停 **`{_fmt_num(br.get('limit_down_count'))}`** / 炸板 **`{_fmt_num(br.get('limit_up_broken_count'))}`**（炸板率 `{_fmt_num(br.get('limit_up_broken_pct'), suffix='%')}`）。"
        )

    lines.append("\n## 二、主要指数")
    lines.append("| 指数 | 现价 | 涨跌幅 | 开盘(幅度) | 最高 / 最低 | 成交额 |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: |")
    for code, default_name in INDEX_CODES:
        it = (snap.get("indices") or {}).get(code)
        if not it:
            continue
        lines.append(
            f"| {it.get('name') or default_name} | {_fmt_num(it.get('last'))} | {_fmt_num(it.get('pct'), '+.2f', suffix='%')} | "
            f"{_fmt_num(it.get('open'))} ({_fmt_num(it.get('open_pct'), '+.2f', suffix='%')}) | "
            f"{_fmt_num(it.get('high'))} / {_fmt_num(it.get('low'))} | {_fmt_num(it.get('amount_yi'), suffix='亿')} |"
        )

    lines.append(f"\n## 三、中金所期指（主力 `{snap.get('futures_month') or '-'}`）与跨市场")
    for contract, f in (snap.get("futures") or {}).items():
        if not f:
            continue
        lines.append(
            f"- **`{contract}`**：`{_fmt_num(f.get('last'))}`（`{_fmt_num(f.get('pct'), '+.2f', suffix='%')}`），"
            f"基差 **`{_fmt_num(f.get('basis'), '+.2f')}`**，持仓 `{_fmt_num(f.get('oi'))}`（日内 `{_fmt_num(f.get('oi_change'), '+d')}` 手）"
        )
    hk = snap.get("hk") or {}
    macro = snap.get("macro") or {}
    hkdcny = (macro.get("HKDCNY") or {}).get("last")
    if hk:
        for k, v in hk.items():
            if not v:
                continue
            last_val = v.get("last")
            cny_note = (
                f"（折人民币 `{_fmt_num(last_val * hkdcny, '.2f')}`）"
                if (isinstance(hkdcny, (int, float)) and not isinstance(hkdcny, bool)
                    and isinstance(last_val, (int, float)) and not isinstance(last_val, bool)
                    and k.isdigit())
                else ""
            )
            lines.append(
                f"- **港股 `{k}` {v.get('name') or k}**：`{_fmt_num(last_val)}`（`{_fmt_num(v.get('pct'), '+.2f', suffix='%')}`）{cny_note}，"
                f"区间 `{_fmt_num(v.get('low'))}–{_fmt_num(v.get('high'))}`"
            )
    if macro:
        parts = [f"{k}=`{_fmt_num((v or {}).get('last'))}`" for k, v in macro.items()]
        lines.append("- **跨市场**：" + " · ".join(parts))

    stocks = snap.get("tracked_stocks") or {}
    wl_info = snap.get("watchlist") or {}
    wl_a_set = set(wl_info.get("a_codes") or [])
    if stocks:
        heading = (
            "## 四、核心跟踪标的（自动取自最新封存预案 + 私有自选股 ★）"
            if wl_a_set
            else "## 四、核心跟踪标的（自动取自最新封存预案）"
        )
        lines.append(f"\n{heading}")
        lines.append("| 标的 | 现价(涨跌幅) | 开盘 | 区间 / VWAP | 成交额(同分缩放) | 换手 / 买一封单 | 属性(ATR14 · 60D回撤 · 5档) |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: |")
        for code, s in stocks.items():
            s = s or {}
            yod = (s.get("yod") or {}).get("yod_change_pct")
            yod_str = _fmt_num(yod, "+.1f", suffix="%")
            bid1_yi = s.get("bid1_yi")
            seal_str = (
                f"封单 {_fmt_num(bid1_yi, suffix='亿')}"
                if isinstance(bid1_yi, (int, float)) and not isinstance(bid1_yi, bool) and bid1_yi >= 0.05
                else "-"
            )
            kl = s.get("kline") or {}
            atr_str = _fmt_num(kl.get("atr14_pct"), ".1f", suffix="%")
            dd60_str = _fmt_num(kl.get("drawdown60_pct"), "+.1f", suffix="%")
            b5 = s.get("bid5_wan")
            a5 = s.get("ask5_wan")
            depth_str = (
                f"{_fmt_num(b5, '.0f')}/{_fmt_num(a5, '.0f')}万"
                if (isinstance(b5, (int, float)) and isinstance(a5, (int, float)))
                else "-"
            )
            arch = s.get("archetype") or "-"
            profile_str = f"{arch} ({atr_str} · {dd60_str} · {depth_str})" if (kl or arch != "-") else "-"
            star = " ★" if code in wl_a_set else ""
            lines.append(
                f"| {s.get('name') or code} `{code}`{star} | {_fmt_num(s.get('last'))} ({_fmt_num(s.get('pct'), '+.2f', suffix='%')}) | "
                f"{_fmt_num(s.get('open'))} ({_fmt_num(s.get('open_pct'), '+.2f', suffix='%')}) | "
                f"{_fmt_num(s.get('low'))}–{_fmt_num(s.get('high'))} / {_fmt_num(s.get('vwap'))} | "
                f"{_fmt_num(s.get('amount_yi'), suffix='亿')} ({yod_str}) | {_fmt_num(s.get('turnover_pct'), suffix='%')} / {seal_str} | {profile_str} |"
            )

    if snap.get("global"):
        lines.append("\n## 五、隔夜美股参考")
        for g_code, g in snap["global"].items():
            if not g:
                continue
            lines.append(f"- **{g.get('name') or g_code}**：`{_fmt_num(g.get('last'))}`（`{_fmt_num(g.get('pct'), '+.2f', suffix='%')}`）")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M35 portable intraday/close market-watch snapshot CLI")
    parser.add_argument("--slot", default="manual", help="Scheduled time slot label, e.g. 09:30, 10:30, 14:45, 15:00")
    parser.add_argument("--include-global", action="store_true", help="Include overnight US benchmark quotes")
    parser.add_argument("--extra-codes", nargs="*", default=[], help="Extra 6-digit A-share or 5-digit .HK codes")
    parser.add_argument("--futures-month", default=None, help="Override CFFEX contract YYMM (default: auto front-month)")
    parser.add_argument("--skip-playbook", action="store_true", help="Skip loading latest playbook from private repo")
    parser.add_argument("--skip-watchlist", action="store_true", help="Skip loading personal watchlist from private repo")
    parser.add_argument("--watchlist-list", action="store_true", help="Show personal M35 watchlist stored in private repo")
    parser.add_argument(
        "--watchlist-add",
        nargs="+",
        default=None,
        help="Add/update tickers in private repo watchlist (format: CODE or CODE:NAME or CODE:NAME:NOTE)",
    )
    parser.add_argument(
        "--watchlist-remove",
        nargs="+",
        default=None,
        help="Remove tickers from private repo watchlist by code",
    )
    parser.add_argument("--check-trading-day", action="store_true", help="Only check whether today is a trading day")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Print structured JSON instead of Markdown")
    args = parser.parse_args(argv)
    if not json.loads((ROOT / "config/m35_watch_schedule.json").read_text(encoding="utf-8"))["enabled"]:
        parser.error("M35 已停用，不再执行看盘任务。")

    if args.watchlist_add or args.watchlist_remove:
        add_items = [parse_watchlist_spec(tok) for tok in (args.watchlist_add or [])]
        res = cloud.update_watchlist(add_items=add_items, remove_codes=args.watchlist_remove or [])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.watchlist_list:
        res = cloud.load_watchlist()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    snap = collect_snapshot(
        slot=args.slot,
        include_global=args.include_global,
        extra_codes=args.extra_codes,
        futures_month=args.futures_month,
        skip_playbook=args.skip_playbook,
        skip_watchlist=args.skip_watchlist,
        check_only=args.check_trading_day,
    )
    if args.as_json:
        print(json.dumps(snap, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(snap))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
