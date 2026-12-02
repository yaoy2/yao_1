import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from utils import github_cli


class GitHubCliSessionTests(unittest.TestCase):
    def test_background_calls_do_not_open_console_windows(self):
        reply = SimpleNamespace(stdout='HTTP/2.0 200 OK\r\nX: y\r\n\r\n{"ok": true}')
        with patch.object(github_cli.subprocess, "run", return_value=reply) as run:
            response = github_cli.GitHubCliSession("gh").get(
                "https://api.github.com/repos/o/r/contents/a.md", params={"ref": "main"})
        self.assertEqual(200, response.status_code)
        self.assertEqual({"ok": True}, response.json())
        command = run.call_args.args[0]
        self.assertEqual(["gh", "api", "--hostname", "github.com"], command[:4])
        self.assertEqual("repos/o/r/contents/a.md?ref=main", command[-1])
        self.assertEqual(getattr(subprocess, "CREATE_NO_WINDOW", 0), run.call_args.kwargs["creationflags"])

    def test_only_github_api_is_reachable(self):
        with patch.object(github_cli.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                github_cli.GitHubCliSession("gh").get("https://example.com/repos/o/r")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
