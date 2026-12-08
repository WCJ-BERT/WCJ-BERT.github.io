"""Fetch citation statistics from the author's public Google Scholar profile."""

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import parse_qs, urlencode, urlparse

from bs4 import BeautifulSoup


LOGGER = logging.getLogger(__name__)


def number(text: str) -> int:
    """Parse Scholar counts, including thousands separators and merge markers."""
    value = text.strip().rstrip("*").replace(",", "").strip()
    if not value.isdigit():
        raise ValueError(f"Invalid citation statistic: {text!r}")
    return int(value)


def parse_profile(html: str | bytes, author_id: str) -> dict:
    """Reject block/error pages rather than publishing empty statistics."""
    soup = BeautifulSoup(html, "html.parser")
    name = soup.select_one("#gsc_prf_in")
    stats = soup.select("#gsc_rsb_st tr")
    if name is None or not name.get_text(strip=True) or len(stats) < 4:
        raise ValueError("Response is not a complete public Scholar profile")
    data = {"scholar_id": author_id, "name": name.get_text(strip=True)}
    for row, key in zip(stats[1:4], ("citedby", "hindex", "i10index")):
        values = row.select(".gsc_rsb_std")
        if len(values) != 2:
            raise ValueError(f"Missing Scholar statistic: {key}")
        data[key] = number(values[0].get_text())
        data[key + "5y"] = number(values[1].get_text())
    publications = {}
    for row in soup.select(".gsc_a_tr"):
        title = row.select_one(".gsc_a_at")
        count = row.select_one(".gsc_a_ac")
        if title is None or count is None:
            raise ValueError("Incomplete publication row")
        query = parse_qs(urlparse(title.get("href", "")).query)
        paper_id = query.get("citation_for_view", [""])[0]
        if not paper_id.startswith(author_id + ":"):
            raise ValueError("Publication does not belong to the requested author")
        year = row.select_one(".gsc_a_y")
        if year is None:
            year = row.select_one(".gsc_a_h")
        publications[paper_id] = {
            "author_pub_id": paper_id,
            "num_citations": (
                number(count.get_text()) if count.get_text(strip=True) else 0
            ),
            "bib": {
                "title": title.get_text(strip=True),
                "pub_year": year.get_text(strip=True) if year else "",
            },
        }
    if not publications:
        raise ValueError("Profile contains no publications; refusing empty update")
    more = soup.select_one("#gsc_bpf_more")
    if more is None:
        raise ValueError("Missing pagination state; cannot verify complete profile")
    data["publications"] = publications
    data["has_more"] = not more.has_attr("disabled")
    return data


def fetch_page(author_id: str, start: int = 0) -> bytes:
    """Use a bounded public-page request with no automatic proxy discovery."""
    params = urlencode(
        {"user": author_id, "hl": "en", "pagesize": 100, "cstart": start}
    )
    url = "https://scholar.google.com/citations?" + params
    for attempt in range(3):
        try:
            response = subprocess.run(
                [
                    "curl",
                    "--fail",
                    "--location",
                    "--silent",
                    "--show-error",
                    "--connect-timeout",
                    "10",
                    "--max-time",
                    "25",
                    url,
                ],
                capture_output=True,
                check=True,
                timeout=30,
            )
            if not response.stdout:
                raise ValueError("Scholar returned an empty response")
            return response.stdout
        except (subprocess.SubprocessError, ValueError) as error:
            detail = getattr(error, "stderr", b"") or b""
            LOGGER.warning(
                "Fetch attempt %d/3 failed: %s %s",
                attempt + 1,
                error,
                detail.decode(errors="replace").strip(),
            )
            if attempt == 2:
                raise RuntimeError(
                    "Cannot fetch public Scholar profile after 3 attempts"
                ) from error
            time.sleep(2**attempt)
    raise RuntimeError("Unreachable fetch state")


def collect_profile(author_id: str) -> dict:
    """Fetch every publication page before producing a publishable snapshot."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", author_id):
        raise ValueError("GOOGLE_SCHOLAR_ID must be a nonempty Scholar author ID")
    author = None
    for start in range(0, 1000, 100):
        LOGGER.info("Fetching public Scholar profile, publication offset %d", start)
        page = parse_profile(fetch_page(author_id, start), author_id)
        more = page.pop("has_more")
        if author is None:
            author = page
        else:
            before = len(author["publications"])
            author["publications"].update(page["publications"])
            if len(author["publications"]) == before:
                raise ValueError("Pagination returned no new publications")
        if not more:
            author["updated"] = datetime.now(timezone.utc).isoformat()
            return author
    raise ValueError("Profile exceeds pagination limit; refusing a partial update")


def main(author_id: str, output_dir: Path = Path("results")) -> None:
    author = collect_profile(author_id)
    badge = {
        "schemaVersion": 1,
        "label": "citations",
        "message": str(author["citedby"]),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    for filename, data in (("gs_data.json", author), ("gs_data_shieldsio.json", badge)):
        temporary = output_dir / (filename + ".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(output_dir / filename)
    LOGGER.info(
        "Fetched %s: %d citations, %d publications",
        author["name"],
        author["citedby"],
        len(author["publications"]),
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    main(os.environ.get("GOOGLE_SCHOLAR_ID", ""))
