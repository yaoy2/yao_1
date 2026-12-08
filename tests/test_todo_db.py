import os
import tempfile
import unittest
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch

from utils import todo_db


@contextmanager
def patched_todo_storage(tmpdir):
    tmp_path = Path(tmpdir)
    with (
        patch.object(todo_db, "DB_PATH", str(tmp_path / "todos.db")),
        patch.object(todo_db, "BACKUP_MD_PATH", str(tmp_path / "todo_items_backup.md")),
    ):
        yield tmp_path


class TodoDbTest(unittest.TestCase):
    def test_init_leaves_current_backup_untouched_and_repairs_mismatched_records(self):
        with tempfile.TemporaryDirectory() as tmpdir, patched_todo_storage(tmpdir):
            todo_db.init_db()
            todo_db.add_todo("原有待办")
            backup = Path(todo_db.BACKUP_MD_PATH)
            os.utime(backup, (946684800, 946684800))
            original = backup.read_bytes(), backup.stat().st_mtime_ns

            todo_db.init_db()
            self.assertEqual(original, (backup.read_bytes(), backup.stat().st_mtime_ns))

            backup.write_text(todo_db.build_markdown_backup([]), encoding="utf-8")
            todo_db.init_db()
            self.assertIn("原有待办", backup.read_text(encoding="utf-8"))
            todo_db.add_todo("新增待办")
            self.assertIn("新增待办", backup.read_text(encoding="utf-8"))

    def test_add_todo_uses_today_and_writes_markdown_backup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir) as tmp_path:
                todo_db.init_db()
                todo_db.add_todo("下周一下午3点交学院材料")

                records = todo_db.get_todos()
                backup_text = (tmp_path / "todo_items_backup.md").read_text(encoding="utf-8")

        self.assertEqual(1, len(records))
        self.assertEqual(date.today().isoformat(), records[0]["record_date"])
        self.assertIn("下周一下午3点交学院材料", backup_text)
        self.assertIn("# 待办清单备份", backup_text)

    def test_extract_due_fields_from_common_chinese_text(self):
        base_date = date(2026, 6, 29)

        self.assertEqual(("2026-07-01", "14:30"), todo_db.extract_due_fields("2026-07-01 14:30 交表", base_date))
        self.assertEqual(("2026-07-01", "15:00"), todo_db.extract_due_fields("7月1日下午3点交材料", base_date))
        self.assertEqual(("2026-06-29", ""), todo_db.extract_due_fields("今天处理材料", base_date))
        self.assertEqual(("2026-06-30", "10:30"), todo_db.extract_due_fields("明天上午10点半提醒", base_date))
        self.assertEqual(("2026-07-01", ""), todo_db.extract_due_fields("后天联系学生", base_date))
        self.assertEqual(("2026-07-02", ""), todo_db.extract_due_fields("大后天提交汇总", base_date))
        self.assertEqual(("2026-07-06", ""), todo_db.extract_due_fields("下周一开协调会", base_date))

    def test_search_matches_content_record_date_due_date_and_due_time(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                todo_db.add_todo("提交竞赛报名表", record_date="2026-06-29", due_date="2026-07-01", due_time="15:00")

                self.assertEqual(1, len(todo_db.get_todos(keyword="竞赛")))
                self.assertEqual(1, len(todo_db.get_todos(keyword="2026-06-29")))
                self.assertEqual(1, len(todo_db.get_todos(keyword="2026-07-01")))
                self.assertEqual(1, len(todo_db.get_todos(keyword="15:00")))
                self.assertEqual([], todo_db.get_todos(keyword="不存在"))

    def test_colon_time_respects_chinese_period_and_existing_24_hour_values(self):
        examples = {
            "明天下午3:30交材料": "15:30",
            "晚上8：15开会": "20:15",
            "中午1:00集合": "13:00",
            "上午09:30集合": "09:30",
            "下午15:30交材料": "15:30",
            "12:00集合": "12:00",
            "23:59完成": "23:59",
            "15点 30分开会": "15:30",
        }
        for text, expected_time in examples.items():
            with self.subTest(text=text):
                self.assertEqual(expected_time, todo_db.extract_due_fields(text)[1])

    def test_invalid_time_is_not_partially_parsed_into_a_valid_deadline(self):
        for text in ("25:30交材料", "15:80开会", "123点开会", "15点80分开会", "15点800分开会",
                     "15点 800分开会", "15点 8000分开会"):
            with self.subTest(text=text):
                self.assertEqual("", todo_db.extract_due_fields(text)[1])

    def test_inferred_afternoon_time_is_preserved_in_database_and_backup(self):
        with tempfile.TemporaryDirectory() as tmpdir, patched_todo_storage(tmpdir) as tmp_path:
            todo_db.init_db()
            todo_db.add_todo("明天下午3:30提交材料")
            record = todo_db.get_todos()[0]
            restored = todo_db.parse_markdown_backup((tmp_path / "todo_items_backup.md").read_text(encoding="utf-8"))
        self.assertEqual("15:30", record["due_time"])
        self.assertEqual("15:30", restored[0]["due_time"])

    def test_update_todo_persists_due_date_time_to_database_and_backup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir) as tmp_path:
                todo_db.init_db()
                record_id = todo_db.add_todo("更新截止时间", record_date="2026-06-29")

                changed = todo_db.update_todo(record_id, due_date="2026-07-02", due_time="16:30")
                record = todo_db.get_todos(view="all")[0]
                backup_text = (tmp_path / "todo_items_backup.md").read_text(encoding="utf-8")

        self.assertEqual(1, changed)
        self.assertEqual("2026-07-02", record["due_date"])
        self.assertEqual("16:30", record["due_time"])
        self.assertIn("2026-07-02", backup_text)
        self.assertIn("16:30", backup_text)

    def test_complete_todo_archives_without_deleting(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                todo_db.add_todo("完成后归档")
                record_id = todo_db.get_todos()[0]["id"]

                changed = todo_db.complete_todo(record_id)
                active_records = todo_db.get_todos()
                archived_records = todo_db.get_todos(view="archived")
                all_records = todo_db.get_todos(view="all")

        self.assertEqual(1, changed)
        self.assertEqual([], active_records)
        self.assertEqual(1, len(archived_records))
        self.assertEqual(1, len(all_records))
        self.assertEqual("done", archived_records[0]["status"])
        self.assertTrue(archived_records[0]["is_archived"])
        self.assertTrue(archived_records[0]["completed_at"])

    def test_deleted_todo_blocks_stale_remote_backup_reimport(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                todo_db.add_todo("删除后不能被远端旧备份导回", record_date="2026-06-29")
                stale_remote_records = todo_db.get_todos(view="all")
                record_id = stale_remote_records[0]["id"]

                changed = todo_db.delete_todo(record_id)
                inserted = todo_db.import_todo_records(stale_remote_records)
                active_records = todo_db.get_todos()
                deleted_records = todo_db.get_todos(view="all")

        self.assertEqual(1, changed)
        self.assertEqual(0, inserted)
        self.assertEqual([], active_records)
        self.assertEqual("deleted", deleted_records[0]["status"])
        self.assertTrue(deleted_records[0]["is_archived"])

    def test_all_view_keeps_pending_above_done_then_newest_first(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                old_id = todo_db.add_todo("较早登记的未完成", record_date="2026-06-29")
                newer_id = todo_db.add_todo("较晚登记的未完成", record_date="2026-06-29")
                todo_db.complete_todo(newer_id)

                records = todo_db.get_todos(view="all")

        self.assertEqual(["较早登记的未完成", "较晚登记的未完成"], [record["content"] for record in records])
        self.assertEqual("pending", records[0]["status"])
        self.assertEqual("done", records[1]["status"])
        self.assertEqual(old_id, records[0]["id"])

    def test_list_view_hides_archived_pending_split_parents(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                parent_id = todo_db.add_todo("# 今日重点待办\n- 第一条\n- 第二条", record_date="2026-06-29")
                todo_db.split_multiline_todos()
                first_id = next(record["id"] for record in todo_db.get_todos(view="active") if record["content"] == "第一条")
                todo_db.complete_todo(first_id)

                list_records = todo_db.get_todos(view="list")
                all_records = todo_db.get_todos(view="all")

        self.assertEqual(["第二条", "第一条"], [record["content"] for record in list_records])
        self.assertIn(parent_id, [record["id"] for record in all_records])
        self.assertNotIn(parent_id, [record["id"] for record in list_records])

    def test_display_views_group_by_completion_then_sort_deadlines_without_changing_records(self):
        with tempfile.TemporaryDirectory() as tmpdir, patched_todo_storage(tmpdir) as tmp_path:
            todo_db.init_db()
            for content, due_date, due_time, done in (
                ("年末报送", "2026-12-31", "", False),
                ("上午报送", "2026-10-27", "09:00", False),
                ("往年已办", "2025-12-31", "", True),
                ("下午报送", "2026-10-27", "17:00", False),
                ("无日期事项", "", "", False),
                ("跨年已办", "2027-01-01", "", True),
                ("只有日期", "2026-10-27", "", False),
                ("下午另一事项", "2026-10-27", "17:00", False),
                ("往年未办", "2025-11-30", "", False),
                ("无日期已办", "", "", True),
                ("上午已办", "2026-10-27", "09:00", True),
                ("下午已办", "2026-10-27", "17:00", True),
                ("仅日期已办", "2026-10-27", "", True),
            ):
                record_id = todo_db.add_todo(content, due_date=due_date, due_time=due_time)
                if done:
                    todo_db.complete_todo(record_id)
            before = todo_db.get_todos(view="all")
            backup_before = (tmp_path / "todo_items_backup.md").read_bytes()

            for view, expected in {
                "active": ["年末报送", "下午另一事项", "下午报送", "上午报送", "只有日期", "往年未办", "无日期事项"],
                "list": ["年末报送", "下午另一事项", "下午报送", "上午报送", "只有日期", "往年未办", "无日期事项",
                         "跨年已办", "下午已办", "上午已办", "仅日期已办", "往年已办", "无日期已办"],
                "archived": ["跨年已办", "下午已办", "上午已办", "仅日期已办", "往年已办", "无日期已办"],
            }.items():
                with self.subTest(view=view):
                    self.assertEqual(expected, [record["content"] for record in todo_db.get_todos(view=view)])
            self.assertEqual(
                ["年末报送", "下午报送", "上午报送"],
                [record["content"] for record in todo_db.get_todos(keyword="报送", view="list")],
            )
            self.assertEqual(
                ["年末报送", "往年未办", "跨年已办", "往年已办"],
                [record["content"] for record in todo_db.get_todos(keyword="年", view="list")],
            )
            self.assertEqual(before, todo_db.get_todos(view="all"))
            self.assertEqual(backup_before, (tmp_path / "todo_items_backup.md").read_bytes())

    def test_list_reorders_after_completing_and_reopening_a_todo(self):
        with tempfile.TemporaryDirectory() as tmpdir, patched_todo_storage(tmpdir):
            todo_db.init_db()
            undated_id = todo_db.add_todo("无日期待办")
            dated_id = todo_db.add_todo("远期待办", due_date="2027-01-01")

            self.assertEqual([dated_id, undated_id], [record["id"] for record in todo_db.get_todos(view="list")])
            todo_db.complete_todo(dated_id)
            self.assertEqual([undated_id, dated_id], [record["id"] for record in todo_db.get_todos(view="list")])
            todo_db.reopen_todo(dated_id)
            self.assertEqual([dated_id, undated_id], [record["id"] for record in todo_db.get_todos(view="list")])

    def test_add_todos_from_text_splits_markdown_list_and_skips_heading(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                ids = todo_db.add_todos_from_text(
                    """
                    # 今日重点待办
                    - 处理高静交际费 300 元
                    - 处理眉山打车费 400 元
                    """
                )
                records = todo_db.get_todos(view="all")

        self.assertEqual(2, len(ids))
        self.assertEqual(["处理眉山打车费 400 元", "处理高静交际费 300 元"], [record["content"] for record in records])
        self.assertNotIn("今日重点待办", [record["content"] for record in records])

    def test_init_db_splits_existing_multiline_todo_and_hides_original(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir) as tmp_path:
                (tmp_path / "todo_items_backup.md").write_text(
                    "\n".join(
                        [
                            "# 待办清单备份",
                            "",
                            "## TODO-7",
                            "",
                            "- 发布日期：2026-06-29",
                            "- 截止日期：2026-06-30",
                            "- 截止时间：13:20",
                            "- 状态：pending",
                            "- 归档：否",
                            "- 完成时间：",
                            "- 创建时间：2026-06-29 09:00:00",
                            "- 更新时间：2026-06-29 09:00:00",
                            "",
                            "### 内容",
                            "",
                            "# 今日重点待办",
                            "- 第一条",
                            "- 第二条",
                            "",
                        ]
                    ),
                    encoding="utf-8",
                )

                todo_db.init_db()
                active_records = todo_db.get_todos(view="active")
                all_records = todo_db.get_todos(view="all")

        self.assertEqual(["第二条", "第一条"], [record["content"] for record in active_records])
        self.assertEqual(3, len(all_records))
        self.assertEqual(1, sum(1 for record in all_records if record["content"].startswith("# 今日重点待办")))
        self.assertTrue(next(record for record in all_records if record["content"].startswith("# 今日重点待办"))["is_archived"])

    def test_init_db_restores_records_from_markdown_backup_when_empty(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir) as tmp_path:
                (tmp_path / "todo_items_backup.md").write_text(
                    "\n".join(
                        [
                            "# 待办清单备份",
                            "",
                            "## TODO-7",
                            "",
                            "- 发布日期：2026-06-29",
                            "- 截止日期：2026-07-01",
                            "- 截止时间：15:00",
                            "- 状态：pending",
                            "- 归档：否",
                            "- 完成时间：",
                            "- 创建时间：2026-06-29 09:00:00",
                            "- 更新时间：2026-06-29 09:00:00",
                            "",
                            "### 内容",
                            "",
                            "从备份恢复的待办",
                            "",
                        ]
                    ),
                    encoding="utf-8",
                )

                todo_db.init_db()
                records = todo_db.get_todos()

        self.assertEqual(1, len(records))
        self.assertEqual("从备份恢复的待办", records[0]["content"])
        self.assertEqual("2026-07-01", records[0]["due_date"])
        self.assertEqual("15:00", records[0]["due_time"])

    def test_import_todo_records_merges_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                todo_db.add_todo("本地待办", record_date="2026-06-29")

                inserted = todo_db.import_todo_records(
                    [
                        {"record_date": "2026-06-29", "content": "本地待办", "status": "pending"},
                        {"record_date": "2026-06-30", "content": "远端待办", "status": "pending"},
                    ]
                )
                records = todo_db.get_todos(view="all")

        self.assertEqual(1, inserted)
        self.assertEqual(2, len(records))
        self.assertIn("远端待办", [record["content"] for record in records])

    def test_large_import_reuses_one_snapshot_read_and_preserves_all_records(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                records = [
                    {"uid": f"batch-{index}", "record_date": "2026-09-30",
                     "content": f"批量待办 {index}", "status": "pending",
                     "created_at": f"2026-09-30 09:{index // 60:02d}:{index % 60:02d}",
                     "updated_at": f"2026-09-30 09:{index // 60:02d}:{index % 60:02d}"}
                    for index in range(1000)
                ]
                with patch.object(todo_db, "get_todos", wraps=todo_db.get_todos) as read_all:
                    changed = todo_db.import_todo_records(records)
                self.assertEqual(1000, changed)
                self.assertEqual(1000, len(todo_db.get_todos(view="all")))
                # The import itself does not refresh the complete table per row;
                # the single read is the backup write after a successful import.
                self.assertLessEqual(read_all.call_count, 1)

    def test_identityless_import_updates_latest_matching_candidate(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir):
                todo_db.init_db()
                todo_db._insert_todo_record({
                    "uid": "explicit-old", "record_date": "2026-09-30", "content": "同日同内容",
                    "status": "pending", "created_at": "2026-09-30 09:00:00",
                    "updated_at": "2026-09-30 09:00:00",
                })
                todo_db._insert_todo_record({
                    "uid": "explicit-new", "record_date": "2026-09-30", "content": "同日同内容",
                    "status": "pending", "created_at": "2026-09-30 10:00:00",
                    "updated_at": "2026-09-30 10:00:00",
                })
                changed = todo_db.import_todo_records([{
                    "record_date": "2026-09-30", "content": "同日同内容", "status": "done",
                    "updated_at": "2026-10-01 09:00:00",
                }])
                records = {record["uid"]: record for record in todo_db.get_todos(view="all")}
                self.assertEqual(1, changed)
                self.assertEqual("pending", records["explicit-old"]["status"])
                self.assertEqual("done", records["explicit-new"]["status"])

    def test_failed_batch_import_rolls_back_all_rows_and_backup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patched_todo_storage(tmpdir) as tmp_path:
                todo_db.init_db()
                before_backup = (tmp_path / "todo_items_backup.md").read_bytes()
                records = [
                    {"uid": f"rollback-{index}", "record_date": "2026-09-30",
                     "content": f"回滚待办 {index}", "status": "pending"}
                    for index in range(3)
                ]
                original_insert = todo_db._insert_todo_record
                calls = {"count": 0}

                def fail_on_second(record, conn=None):
                    calls["count"] += 1
                    if calls["count"] == 2:
                        raise RuntimeError("synthetic import failure")
                    return original_insert(record, conn=conn)

                with patch.object(todo_db, "_insert_todo_record", side_effect=fail_on_second):
                    with self.assertRaisesRegex(RuntimeError, "synthetic import failure"):
                        todo_db.import_todo_records(records)
                self.assertEqual([], todo_db.get_todos(view="all"))
                self.assertEqual(before_backup, (tmp_path / "todo_items_backup.md").read_bytes())

    def test_identityless_import_uses_the_same_order_as_the_visible_list(self):
        for timestamps in (("2026-09-30 09:00:00.900", "2026-09-30 09:00:00.100"),
                           ("2026-09-30 09:00:00", "2026-09-30 10:00:00+02:00")):
            with self.subTest(timestamps=timestamps), tempfile.TemporaryDirectory() as directory:
                with patched_todo_storage(directory):
                    todo_db.init_db()
                    for index, created in enumerate(timestamps):
                        todo_db._insert_todo_record({"uid": f"explicit-{index}", "content": "同内容",
                                                    "record_date": "2026-09-30", "created_at": created,
                                                    "updated_at": "2026-09-30 09:00:00"})
                    expected_uid = todo_db.get_todos(view="all")[0]["uid"]
                    todo_db.import_todo_records([{"content": "同内容", "record_date": "2026-09-30",
                                                 "status": "done", "updated_at": "2026-10-01 09:00:00"}])
                    completed = [record for record in todo_db.get_todos(view="all") if record["status"] == "done"]
                    self.assertEqual([record["uid"] for record in completed], [expected_uid])

    def test_page_uses_auth_search_dates_completion_archive_and_github_sync(self):
        page_path = Path(__file__).resolve().parents[1] / "pages" / "14_todos.py"
        page_source = page_path.read_text(encoding="utf-8")

        self.assertIn("budget_auth", page_source)
        self.assertIn("todo_text", page_source)
        self.assertIn("date_input", page_source)
        self.assertIn("selectbox", page_source)
        self.assertNotIn("time_input", page_source)
        self.assertIn("keyword", page_source)
        self.assertIn("complete_todo", page_source)
        self.assertIn("add_todos_from_text", page_source)
        self.assertIn("restore_todo_backup_from_github()", page_source)
        self.assertIn("merge_remote_todos_from_github(remote_result)", page_source)
        self.assertIn("sync_todo_backup_to_github()", page_source)

    def test_page_renders_single_list_with_due_date_time_inputs_per_row(self):
        page_path = Path(__file__).resolve().parents[1] / "pages" / "14_todos.py"
        page_source = page_path.read_text(encoding="utf-8")

        self.assertIn('todo_db.get_todos(keyword=keyword, view="list")', page_source)
        self.assertNotIn("_created_time(record)", page_source)
        self.assertNotIn("def _created_time", page_source)
        self.assertIn("_compact_date_label", page_source)
        self.assertIn("%m-%d", page_source)
        self.assertNotIn('format="MM-DD"', page_source)
        self.assertIn("_full_date_from_compact", page_source)
        self.assertIn("st.text_input", page_source)
        self.assertIn("todo-row-text", page_source)
        self.assertIn("todo-date-inline", page_source)
        self.assertIn("spacer_col", page_source)
        self.assertIn('st.container(key=f"todo-row-', page_source)
        self.assertIn("font-weight: 400", page_source)
        self.assertIn("min-height: 32px", page_source)
        self.assertIn("min-height: 44px", page_source)
        self.assertIn('DUE_TIME_OPTIONS = ["", "09:30", "10:00", "11:30", "14:00", "17:00"]', page_source)
        self.assertIn("_due_time_options", page_source)
        self.assertIn("st.selectbox", page_source)
        self.assertIn('div[data-baseweb="input"]', page_source)
        self.assertIn('div[data-baseweb="select"]', page_source)
        self.assertIn('[class*="st-key-todo-row-"] div[data-baseweb="input"]', page_source)
        self.assertNotIn("height: 20px !important", page_source)
        self.assertNotIn("todo-date-stack", page_source)
        self.assertNotIn("todo-row-separator", page_source)
        self.assertNotIn("font-weight: 650", page_source)
        self.assertNotIn("st.markdown('<div class=\"todo-row-separator\"", page_source)
        self.assertNotIn('st.radio("视图"', page_source)
        self.assertIn("due_date_col", page_source)
        self.assertIn("due_time_col", page_source)
        self.assertIn("save_col", page_source)
        self.assertIn("delete_col", page_source)
        self.assertIn("todo_due_date_", page_source)
        self.assertIn("todo_due_time_", page_source)
        self.assertIn("save_todo_due_fields", page_source)
        self.assertIn("delete_todo_record", page_source)
        self.assertIn("toggle_todo_done", page_source)
        self.assertIn("on_click=save_todo_due_fields", page_source)
        self.assertIn("on_click=delete_todo_record", page_source)
        self.assertIn("on_change=toggle_todo_done", page_source)
        self.assertNotIn("action=save_", page_source)
        self.assertNotIn("action=delete_", page_source)
        self.assertNotIn("st.query_params.get(\"action\")", page_source)
        self.assertNotIn("todo-icon-btn", page_source)
        self.assertIn('[class*="st-key-delete_todo_"] button', page_source)
        self.assertIn("stored_due_date", page_source)
        self.assertIn("stored_due_time", page_source)
        self.assertNotIn("_due_label", page_source)


if __name__ == "__main__":
    unittest.main()
