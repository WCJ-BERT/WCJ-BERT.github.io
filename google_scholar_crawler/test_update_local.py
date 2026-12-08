"""Verify publishing without touching the user's checkout or remote."""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest


class LocalPublisherTests(unittest.TestCase):
    def test_publish_preserves_branch_history(self):
        source = Path(__file__).with_name("update_local.py")
        self.assertTrue(source.exists(), "Local publishing entry point is missing")
        spec = importlib.util.spec_from_file_location("local_publisher", source)
        publisher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(publisher)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            remote = root / "remote.git"
            subprocess.run(
                ["git", "init", "--bare", str(remote)], check=True, capture_output=True
            )
            seed = root / "seed"
            subprocess.run(
                ["git", "clone", str(remote), str(seed)],
                check=True,
                capture_output=True,
            )

            def git(*args):
                return subprocess.run(
                    ["git", "-C", str(seed), *args],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            git("checkout", "-b", "google-scholar-stats")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            (seed / "gs_data.json").write_text('{"citedby": 1}')
            git("add", ".")
            git("commit", "-m", "initial")
            original = git("rev-parse", "HEAD")
            git("push", "origin", "google-scholar-stats")
            results = root / "results"
            results.mkdir()
            (results / "gs_data.json").write_text(json.dumps({"citedby": 335}))
            (results / "gs_data_shieldsio.json").write_text(
                json.dumps({"message": "335"})
            )
            commit = publisher.publish_results(results, str(remote))
            git("fetch", "origin")
            self.assertEqual(git("rev-parse", "origin/google-scholar-stats^"), original)
            self.assertEqual(git("rev-parse", "origin/google-scholar-stats"), commit)
            published = json.loads(
                git("show", "origin/google-scholar-stats:gs_data.json")
            )
            self.assertEqual(published["citedby"], 335)


if __name__ == "__main__":
    unittest.main()
