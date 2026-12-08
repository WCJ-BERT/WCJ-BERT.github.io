"""Fetch locally and optionally publish statistics with a normal Git push."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from main import main as collect


REMOTE = "https://github.com/WCJ-BERT/WCJ-BERT.github.io.git"
BRANCH = "google-scholar-stats"
FILES = ("gs_data.json", "gs_data_shieldsio.json")


def git(directory: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(directory), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result.stdout.strip()


def publish_results(results: Path, remote: str = REMOTE) -> str:
    """Publish in a disposable checkout, preserving history and local changes."""
    with tempfile.TemporaryDirectory(prefix="wcj-citation-publish-") as directory:
        checkout = Path(directory) / "checkout"
        subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", BRANCH, remote, str(checkout)],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        for filename in FILES:
            shutil.copyfile(results / filename, checkout / filename)
        git(checkout, "add", "--", *FILES)
        git(
            checkout,
            "-c",
            "user.name=Citation updater",
            "-c",
            "user.email=citation-updater@users.noreply.github.com",
            "commit",
            "-m",
            "chore(data): update Scholar citation statistics",
        )
        commit = git(checkout, "rev-parse", "HEAD")
        git(checkout, "push", "origin", BRANCH)
        remote_head = git(checkout, "ls-remote", "--heads", "origin", BRANCH).split()[0]
        if remote_head != commit:
            raise RuntimeError(
                "Remote citation branch does not match the pushed commit"
            )
        return commit


def run(author_id: str, publish: bool = False) -> None:
    with tempfile.TemporaryDirectory(prefix="wcj-citation-fetch-") as directory:
        results = Path(directory)
        collect(author_id, results)
        data = json.loads((results / "gs_data.json").read_text())
        badge = json.loads((results / "gs_data_shieldsio.json").read_text())
        if badge["message"] != str(data["citedby"]):
            raise ValueError("Citation JSON and badge disagree")
        print(
            f"{data['name']}: {data['citedby']} citations, "
            f"{len(data['publications'])} publications; updated {data['updated']}"
        )
        if publish:
            print("Published and verified commit:", publish_results(results))
        else:
            print("Dry run: no remote changes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--author-id", required=True)
    parser.add_argument("--publish", action="store_true")
    arguments = parser.parse_args()
    run(arguments.author_id, arguments.publish)
