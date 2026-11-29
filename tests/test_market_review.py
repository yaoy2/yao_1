"""Unit tests for M35 market review sealing, verification, calendar, and rendering."""

from copy import deepcopy
import unittest

from utils import market_review as review


def sample_payload():
    return {
        "title": "期指空杀空辟谣、存储财报排雷与后市推演",
        "subtitle": "从一线行情与三季报原件出发，还原 11/27 暴涨真相并界定 CPO 修复边界。",
        "market_stance": {
            "label": "短期冲高巨震 · 中期结构分化",
            "tone": "cautious",
            "horizon": "2026-11-30 至 2027 Q1",
        },
        "tags": ["股指期货", "存储周期", "CPO光模块"],
        "key_takeaways": [
            {
                "label": "盘面真相",
                "tone": "true",
                "headline": "11/27 暴涨由午间国常会驱动，期指翻升水触发正套双开",
                "detail": "四品种总持仓暴增 88,478 手，推翻无多头说法。",
            },
            {
                "label": "风险预警",
                "tone": "warn",
                "headline": "佰维存储面临低 PE 周期陷阱，中际旭创看估值修复",
                "detail": "NAND 现货已跌超 20%，高杠杆模组厂中线承压。",
            },
        ],
        "discussion_flow": [
            {
                "stage": "第一轮",
                "topic": "核查「天地良心冲」聊天记录与 GPT 批注",
                "user_focus": "梳理、核实、逻辑校验并评价 GPT 批注",
                "summary": "调取中金所 CSV 与官方三季报 PDF 逐项核实。",
                "details": ["确认周四未涨停、周五才涨停", "补算四品种主力基差"],
            }
        ],
        "fact_checks": [
            {
                "chain": "暴涨归因链",
                "claim": "感恩节平空导致周四期指涨停",
                "verdict": "倒果为因",
                "verdict_tone": "false",
                "finding": "周四四品种 16 合约均未涨停，周五午间国常会才是第一催化。",
                "evidence": "中金所 11/26 最高涨幅 2.44%，11/27 IM/IC 收涨停。",
            }
        ],
        "data_tables": [
            {
                "id": "profit_vs_ocf",
                "title": "2026 前三季利润与现金流对照",
                "subtitle": "单位：亿元",
                "columns": ["公司", "归母净利", "经营现金流"],
                "rows": [["佰维存储", "+87.68", "-100.41"], ["中际旭创", "+222.38", "+80.08"]],
                "note": "模组厂与头部光模块现金流高度分化。",
                "chart": {
                    "type": "diverging_bar",
                    "title": "净利润与经营现金流",
                    "unit": "亿元",
                    "series_a_label": "归母净利润",
                    "series_b_pos_label": "经营现金流净流入",
                    "series_b_neg_label": "经营现金流净流出",
                    "items": [
                        {"name": "佰维存储", "sub": "负债率68.3%", "a": 87.68, "b": -100.41},
                        {"name": "中际旭创", "sub": "光模块龙头", "a": 222.38, "b": 80.08},
                    ],
                },
            }
        ],
        "market_outlook": {
            "summary": "短期防冲高分歧，中期看政策托底下的结构修复。",
            "horizons": [
                {
                    "window": "11/30 – 本周",
                    "label": "冲高巨震换手",
                    "tone": "cautious",
                    "thesis": "两融 80% 生效叠加套牢盘兑现。",
                    "drivers": ["国常会稳市", "两融下调至80%"],
                    "risks": ["单日大涨后浮盈兑现", "11月PMI验证"],
                }
            ],
            "sector_matrix": [
                {
                    "sector": "光模块/CPO",
                    "representative": "中际旭创",
                    "stance": "阶段性估值修复",
                    "tone": "bullish",
                    "valuation_context": "回撤65%-70%，PE约19-20倍",
                    "logic": "现金流充沛且有回购，但 H 股与套牢盘决定难 V 型新高。",
                    "boundary": "按波段修复与箱体震荡对待。",
                }
            ],
        },
        "predictions": [
            {
                "id": "P1",
                "category": "量能生命线",
                "horizon": "2026-11-30 至 12-04",
                "target_date": "2026-12-04",
                "statement": "两市日成交额稳在 1.5 万亿以上则修复延续。",
                "metric": "沪深两市日成交额",
                "pass_criteria": "周内多数交易日成交 >= 1.5 万亿且守住 11/27 阳线半身位",
                "fail_criteria": "迅速缩量至 1.2 万亿以下并有效跌破 3550",
            },
            {
                "id": "P2",
                "category": "存储周期排雷",
                "horizon": "2026-12 至 2027-01",
                "target_date": "2027-01-31",
                "statement": "NAND 下行将压制高杠杆模组厂年报毛利与减值。",
                "metric": "NAND 现货价与年报业绩预告",
                "pass_criteria": "2027 Q1 合约价转跌且高库存模组厂减值/盈利承压",
                "fail_criteria": "NAND 迅速反转大涨且佰维经营现金流大幅转正",
            },
        ],
        "special_sections": [
            {
                "id": "gpt_review",
                "title": "对 GPT 批注的复盘评价",
                "badge": "批注审计",
                "score": "7.8 / 10",
                "summary": "事实核查扎实零幻觉，但缺微观基差视角与核心归因。",
                "strengths": ["一手信源扎实", "三档判定克制"],
                "gaps": [
                    {
                        "title": "漏算期指基差翻升水",
                        "detail": "未能正面解释 IF/IH/IC 增仓正套与 IM 减仓挤仓分化。",
                        "ref": "整体逻辑分析",
                    }
                ],
            }
        ],
        "sources": [
            {
                "id": "S1",
                "title": "中金所 2026-11-27 每日行情",
                "publisher": "中国金融期货交易所",
                "category": "交易所一手数据",
                "verified_on": "2026-11-29",
                "status": "已拉取原件验算",
                "url": "http://www.cffex.com.cn/fzjy/mrhq/202611/27/20261127_1.csv",
                "key_fact": "四品种总持仓暴增 88,478 手，IC/IM 全线封板。",
            }
        ],
        "tactical_playbook": {
            "target_window": "2026-11-30（周一）及本周",
            "focus_summary": "重点盯两融首日承接、11月官方PMI、1.5万亿量能线与IM2612开板基差。",
            "watch_metrics": [
                {
                    "name": "两市日成交额",
                    "timing": "10:30 预估 / 收盘",
                    "bull_signal": ">= 1.5 万亿（承接强劲）",
                    "bear_signal": "< 1.2 万亿（缩量反抽）",
                    "meaning": "决定能否从超跌反弹升级为波段修复。",
                }
            ],
            "scenarios": [
                {
                    "code": "预案 B",
                    "name": "冲高回踩 · 宽幅震荡（基准）",
                    "tone": "cautious",
                    "probability": "55%",
                    "trigger": "早盘冲高遇套牢盘回落，成交 1.5-1.8 万亿，沪指守住 3550。",
                    "verdict": "良性换手洗盘，政策底有效。",
                    "action": "高开不追高，回踩低吸正现金流核心，借反弹降高杠杆模组仓位。",
                }
            ],
        },
        "policy_refs": ["2026-11-27-01", "2026-11-27-02"],
        "workflow_review": {
            "protocol": "Codex 数据采集复核 → Neon Extra 深度分析 → Claude 交叉复核（按需）",
            "participants": [
                {
                    "stage": "数据采集与事实复核",
                    "model": "Codex · GPT 6.2-Sol Max",
                    "status": "默认接管（首期由主分析官代核）",
                    "summary": "负责交易所行情、三季报原件与官方政策原文采集及口径 Review。",
                },
                {
                    "stage": "深度分析与盯盘预案",
                    "model": "Neon Extra",
                    "status": "已完成",
                    "summary": "完成微观基差拆解、存储排雷、次日盯盘预案与封存。",
                },
                {
                    "stage": "独立交叉复核",
                    "model": "Claude Cross-Check",
                    "status": "按需触发",
                    "summary": "重大拐点或高分歧时提供反方盲区审查。",
                },
            ],
        },
    }


def sample_policy_items():
    return [
        {
            "id": "2026-11-27-01",
            "number": "#01",
            "published_date": "2026-11-27",
            "published_time": "12:25",
            "published_at_iso": "2026-11-27T12:25:00+08:00",
            "time_note": "中国政府网刊发",
            "institution": "国务院",
            "source_label": "国务院 · 新华社通稿",
            "title": "李强主持召开国务院常务会议 听取推动高质量发展综合督查情况汇报等",
            "context": "场合为 11 月 27 日上午的国务院常务会议。",
            "quote": "加强输入性风险防范应对。",
            "links": [
                {
                    "label": "中国政府网通稿全文",
                    "url": "https://www.gov.cn/yaowen/liebiao/202611/content_7087445.htm",
                    "primary": True,
                }
            ],
            "theme": "金融防风险",
            "keywords": ["输入性风险", "防范应对", "国务院常务会议"],
            "review_dates": ["2026-11-29"],
        },
        {
            "id": "2026-11-27-02",
            "number": "#02",
            "published_date": "2026-11-27",
            "published_time": "19:10:03",
            "published_at_iso": "2026-11-27T19:10:03+08:00",
            "time_note": "证监会官网发布",
            "institution": "中国证监会",
            "source_label": "中国证券监督管理委员会",
            "title": "中国证监会传达学习贯彻国务院常务会议精神",
            "context": "场合为 11 月 27 日证监会党委（扩大）会议。",
            "quote": "强化跨境跨市场跨行业风险监测应对",
            "links": [
                {
                    "label": "证监会通稿全文",
                    "url": "https://www.csrc.gov.cn/csrc/c100028/c7673674/content.shtml",
                    "primary": True,
                }
            ],
            "theme": "金融防风险",
            "keywords": ["输入性风险", "跨境跨市场跨行业", "风险监测应对"],
            "review_dates": ["2026-11-29"],
        },
        {
            "id": "2026-11-27-03",
            "number": "#03",
            "published_date": "2026-11-27",
            "published_time": "",
            "published_at_iso": "2026-11-27",
            "time_note": "央行原页仅标日期",
            "institution": "中国人民银行",
            "source_label": "中国人民银行",
            "title": "中国人民银行发布《中国金融稳定报告（2026）》",
            "context": "这段话见报告 PDF 第 5 页。",
            "quote": "严控增量、妥处存量、严防“爆雷”，牢牢守住不发生系统性金融风险的底线。",
            "links": [
                {
                    "label": "央行报告全文 PDF",
                    "url": "https://www.pbc.gov.cn/goutongjiaoliu/113456/113469/2026112718161199485/2026112721521153607.pdf",
                    "primary": True,
                }
            ],
            "evidence": {
                "text": "当日 20:05:29 已有公开报道。",
                "link_label": "报道时间出处",
                "link_url": "https://api3.cls.cn/share/article/2546927?app=&os=CailianpressWeb&sv=874",
            },
            "theme": "金融防风险",
            "keywords": ["严防“爆雷”", "系统性金融风险", "金融稳定报告"],
            "review_dates": ["2026-11-29"],
        },
    ]


class MarketReviewModelTest(unittest.TestCase):
    def test_seal_and_verify_integrity_detects_any_tampering(self):
        sealed = review.seal_entry("2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00")
        index_rec = review.build_index_record(sealed)
        check = review.verify_entry_integrity(sealed, index_record=index_rec)
        self.assertTrue(check["ok"])
        self.assertEqual(check["computed_sha256"], sealed["content_sha256"])

        # Tampering with even one character breaks integrity immediately
        tampered = deepcopy(sealed)
        tampered["payload"]["title"] += "（事后修改）"
        bad = review.verify_entry_integrity(tampered, index_record=index_rec)
        self.assertFalse(bad["ok"])
        self.assertTrue(any("SHA-256" in msg for msg in bad["issues"]))

        # Recomputing entry hash without updating index still fails index cross-check
        tampered["content_sha256"] = review.sha256_hex(review.canonical_json(tampered["payload"]))
        bad_idx = review.verify_entry_integrity(tampered, index_record=index_rec)
        self.assertFalse(bad_idx["ok"])
        self.assertTrue(any("索引" in msg for msg in bad_idx["issues"]))

    def test_validation_rejects_bad_urls_dates_and_duplicate_predictions(self):
        bad_src = sample_payload()
        bad_src["sources"][0]["url"] = "javascript:alert(1)"
        with self.assertRaises(ValueError):
            review.validate_payload(bad_src)

        with self.assertRaises(ValueError):
            review.seal_entry("2026/11/29", sample_payload())

        dup_pred = sample_payload()
        dup_pred["predictions"].append(deepcopy(dup_pred["predictions"][0]))
        with self.assertRaises(ValueError):
            review.validate_payload(dup_pred)

    def test_verification_summary_uses_latest_check_per_prediction(self):
        sealed = review.seal_entry("2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00")
        ver_doc = review.validate_verification_doc(
            {
                "schema_version": 1,
                "entry_date": "2026-11-29",
                "entry_sha256": sealed["content_sha256"],
                "checks": [
                    {
                        "check_id": "c1",
                        "prediction_id": "P1",
                        "checked_on": "2026-12-01",
                        "status": "观察中",
                        "actual_data": "首日成交 1.9 万亿",
                        "lesson": "",
                        "sources": ["交易所行情"],
                    },
                    {
                        "check_id": "c2",
                        "prediction_id": "P1",
                        "checked_on": "2026-12-04",
                        "status": "已命中",
                        "actual_data": "全周日均成交 1.78 万亿，守住 3580",
                        "lesson": "量能锚点有效",
                        "sources": ["交易所行情"],
                    },
                ],
            },
            expected_date="2026-11-29",
            expected_entry_sha256=sealed["content_sha256"],
        )
        summary = review.summarize_verifications(["P1", "P2"], ver_doc)
        self.assertEqual({"hit": 1, "partial": 0, "miss": 0, "pending": 1}, summary)

    def test_calendar_search_svg_and_markdown_export(self):
        sealed = review.seal_entry("2026-11-29", sample_payload(), sealed_at="2026-11-29T21:30:00+08:00")
        idx = {"schema_version": 1, "updated_at": sealed["sealed_at"], "entries": [review.build_index_record(sealed)]}
        self.assertEqual([(2026, 11)], review.available_months(idx))
        weeks = review.month_calendar_weeks(2026, 11)
        self.assertTrue(all(len(w) == 7 for w in weeks))
        self.assertEqual(1, len(review.search_index(idx, query="存储", tag="CPO光模块")))
        self.assertEqual(1, len(review.search_full_entries({"2026-11-29": sealed}, idx, query="国常会")))
        svg = review.render_diverging_bar_svg(sealed["payload"]["data_tables"][0]["chart"])
        self.assertIn("<svg", svg)
        self.assertIn("佰维存储", svg)
        self.assertIn("中际旭创", svg)
        md = review.export_entry_markdown(sealed, policy_items=[review.validate_policy_item(i) for i in sample_policy_items()])
        self.assertIn(sealed["content_sha256"], md)
        self.assertIn("中金所 2026-11-27 每日行情", md)
        self.assertIn("盯盘重点与应对预案", md)
        self.assertIn("Codex · GPT 6.2-Sol Max", md)
        self.assertIn("加强输入性风险防范应对。", md)

    def test_policy_archive_validation_search_and_html_markdown_export(self):
        validated = [review.validate_policy_item(item) for item in sample_policy_items()]
        p_index = review.validate_policy_index(
            {
                "schema_version": 1,
                "updated_at": "2026-11-29T22:00:00+08:00",
                "scope_notes": {"2026-11-27": "通稿按官网发布时间排列。"},
                "items": list(reversed(validated)),
            }
        )
        # Timed items come before date-only report within same day
        ordered = review.sort_policy_items(p_index["items"], chronological=True)
        self.assertEqual(["2026-11-27-01", "2026-11-27-02", "2026-11-27-03"], [x["id"] for x in ordered])

        # Quote tamper detection
        tampered = deepcopy(validated[0])
        tampered["quote"] = "被修改过的政策原话"
        with self.assertRaises(ValueError):
            review.validate_policy_item(tampered)

        # Multi-dimensional search
        self.assertEqual(2, len(review.search_policies(p_index, keyword="输入性风险")))
        self.assertEqual(1, len(review.search_policies(p_index, query="爆雷", institution="中国人民银行")))
        self.assertEqual(3, len(review.search_policies(p_index, start_date="2026-11-27", end_date="2026-11-27")))
        self.assertEqual(0, len(review.search_policies(p_index, start_date="2026-12-01")))
        kw_counts = dict(review.policy_keyword_counts(p_index))
        self.assertEqual(2, kw_counts["输入性风险"])

        # Markdown & editorial HTML generation
        md_day = review.render_policy_day_markdown("2026-11-27", ordered)
        self.assertIn("加强输入性风险防范应对。", md_day)
        self.assertIn(ordered[0]["quote_sha256"], md_day)
        html_doc = review.render_policy_timeline_html(ordered)
        self.assertIn("<!doctype html>", html_doc)
        self.assertIn("#12243b", html_doc)
        self.assertIn("严控增量、妥处存量、严防“爆雷”", html_doc)
        self.assertIn("报道时间出处", html_doc)


if __name__ == "__main__":
    unittest.main()
