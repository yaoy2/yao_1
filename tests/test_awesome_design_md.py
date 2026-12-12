import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from utils.awesome_design_md import (
    REPOSITORY_ROOT,
    discover_designs,
    filter_designs,
    heading_names,
    split_frontmatter,
)


ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "20_21_awesome_design_md.py"


class AwesomeDesignMdTest(unittest.TestCase):
    def test_local_snapshot_discovers_design_systems(self):
        items = discover_designs()
        self.assertGreaterEqual(len(items), 70)
        self.assertIn("apple", {item["slug"] for item in items})
        self.assertTrue(all(item["design_path"].is_file() for item in items))

    def test_local_snapshot_is_a_deployable_parent_repository_asset(self):
        self.assertFalse((REPOSITORY_ROOT / ".git").exists())
        source_note = (REPOSITORY_ROOT / "SOURCE.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/VoltAgent/awesome-design-md", source_note)
        self.assertIn("8147538b4226ae41e2487a9179e3bcc1f68e8554", source_note)

    def test_frontmatter_is_separated_from_markdown_body(self):
        metadata, body = split_frontmatter(
            "---\nname: Demo-design-analysis\ndescription: A demo\n---\n\n## Colors\n"
        )
        self.assertEqual("Demo-design-analysis", metadata["name"])
        self.assertEqual("A demo", metadata["description"])
        self.assertEqual("## Colors", body)
        self.assertEqual(["Colors"], heading_names(body))

    def test_discovery_skips_folders_without_design_md(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "design-md" / "valid").mkdir(parents=True)
            (root / "design-md" / "valid" / "DESIGN.md").write_text(
                "---\nname: Valid\n---\n\n## Overview\n", encoding="utf-8"
            )
            (root / "design-md" / "ignored").mkdir()
            items = discover_designs(root)
            self.assertEqual(["valid"], [item["slug"] for item in items])

    def test_cache_refreshes_only_changed_files_and_preserves_independent_records(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for slug in ("first", "second"):
                folder = root / "design-md" / slug
                folder.mkdir(parents=True)
                (folder / "DESIGN.md").write_text("---\nname: Red\n---\n", encoding="utf-8")
            with patch.object(Path, "read_text", autospec=True, side_effect=Path.read_text) as read:
                items = discover_designs(root)
                items[0]["title"] = "Changed by caller"
                self.assertEqual("Red", discover_designs(root)[0]["title"])
                self.assertEqual(2, read.call_count)
                first = items[0]["design_path"]
                initial = first.stat()
                first.write_text("---\nname: Tan\n---\n", encoding="utf-8")
                os.utime(first, ns=(initial.st_atime_ns, initial.st_mtime_ns + 1_000_000))
                (first.parent / "README.md").touch()
                updated = discover_designs(root)
                self.assertEqual(3, read.call_count)
                self.assertEqual(["Tan", "Red"], [item["title"] for item in updated])
                self.assertTrue(updated[0]["readme_path"].exists())
                self.assertEqual(["first"], list(filter_designs(updated, " FIRST  tan ")))

    def test_m21_page_renders_the_bundled_catalog_without_a_machine_path(self):
        app = AppTest.from_file(str(PAGE), default_timeout=10)
        app.run()

        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertEqual(3, len(app.metric))
        captions = "\n".join(item.value for item in app.caption)
        self.assertIn("仓库来源：assets/awesome-design-md/design-md/", captions)
        self.assertIn("/DESIGN.md", captions)
        self.assertNotIn(str(ROOT), captions)
        app.text_input[0].set_value("no-such-design-xyz").run()
        self.assertFalse(app.exception)
        self.assertFalse(app.selectbox)
        self.assertTrue(app.info)
        app.text_input[0].set_value("Apple").run()
        self.assertFalse(app.exception)
        self.assertIn("apple", app.selectbox[0].value)


if __name__ == "__main__":
    unittest.main()
