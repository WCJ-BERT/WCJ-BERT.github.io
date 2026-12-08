"""Regression tests for public profile parsing and safe publication."""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "citation_crawler", Path(__file__).with_name("main.py")
)


class CrawlerTests(unittest.TestCase):
    def setUp(self):
        self.crawler = importlib.util.module_from_spec(SPEC)
        try:
            SPEC.loader.exec_module(self.crawler)
        except ImportError as error:
            self.fail(f"Crawler still requires the failing legacy dependency: {error}")
        self.html = """<div id="gsc_prf_in">Test Author</div>
          <table id="gsc_rsb_st"><tr><th></th><th>All</th><th>Since 2021</th></tr>
          <tr><td>Citations</td><td class="gsc_rsb_std">1,234</td><td class="gsc_rsb_std">234</td></tr>
          <tr><td>h-index</td><td class="gsc_rsb_std">6</td><td class="gsc_rsb_std">5</td></tr>
          <tr><td>i10-index</td><td class="gsc_rsb_std">4</td><td class="gsc_rsb_std">3</td></tr></table>
          <tr class="gsc_a_tr"><td><a class="gsc_a_at" href="/citations?citation_for_view=test:paper1">Paper One</a></td>
          <td><a class="gsc_a_ac">12*</a></td><td><span class="gsc_a_h">2026</span></td></tr>
          <tr class="gsc_a_tr"><td><a class="gsc_a_at" href="/citations?citation_for_view=test:paper2">Paper Two</a></td>
          <td><a class="gsc_a_ac"></a></td><td><span class="gsc_a_h"></span></td></tr>
          <button id="gsc_bpf_more" disabled>Show more</button>"""

    def test_parse_profile_preserves_frontend_fields(self):
        data = self.crawler.parse_profile(self.html, "test")
        self.assertEqual(data["name"], "Test Author")
        self.assertEqual(data["citedby"], 1234)
        self.assertEqual(data["hindex"], 6)
        self.assertEqual(data["publications"]["test:paper1"]["num_citations"], 12)
        self.assertEqual(data["publications"]["test:paper2"]["num_citations"], 0)
        self.assertFalse(data.pop("has_more"))

    def test_blocked_or_incomplete_pages_are_rejected(self):
        for html in (
            "<html>unusual traffic</html>",
            self.html.replace('id="gsc_rsb_st"', 'id="missing"'),
            self.html.replace("test:paper1", "someone_else:paper1"),
        ):
            with self.subTest(html=html[:40]), self.assertRaises(ValueError):
                self.crawler.parse_profile(html, "test")

    def test_collects_all_pages(self):
        first = self.html.replace(" disabled", "")
        second = self.html.replace("paper1", "paper3").replace("paper2", "paper4")
        with patch.object(
            self.crawler, "fetch_page", side_effect=[first, second]
        ) as fetch:
            data = self.crawler.collect_profile("test")
        self.assertEqual(fetch.call_args_list[1].args, ("test", 100))
        self.assertEqual(len(data["publications"]), 4)

    def test_failed_fetch_preserves_existing_results(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gs_data.json"
            path.write_text('{"citedby": 99}')
            with patch.object(
                self.crawler, "collect_profile", side_effect=RuntimeError("blocked")
            ), self.assertRaises(RuntimeError):
                self.crawler.main("test", Path(directory))
            self.assertEqual(json.loads(path.read_text()), {"citedby": 99})

    def test_network_failures_have_a_finite_retry_budget(self):
        with patch.object(
            self.crawler.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired("curl", 30),
        ) as run, patch.object(self.crawler.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "after 3 attempts"):
                self.crawler.fetch_page("test")
        self.assertEqual(run.call_count, 3)
        self.assertEqual(run.call_args.kwargs["timeout"], 30)

    def test_repeated_pagination_is_rejected(self):
        with patch.object(
            self.crawler, "fetch_page", return_value=self.html.replace(" disabled", "")
        ):
            with self.assertRaisesRegex(ValueError, "no new publications"):
                self.crawler.collect_profile("test")

    def test_success_writes_consistent_json_and_badge(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            self.crawler, "fetch_page", return_value=self.html
        ):
            self.crawler.main("test", Path(directory))
            data = json.loads((Path(directory) / "gs_data.json").read_text())
            badge = json.loads((Path(directory) / "gs_data_shieldsio.json").read_text())
            self.assertEqual(badge["message"], str(data["citedby"]))
            self.assertIn("updated", data)


if __name__ == "__main__":
    unittest.main()
