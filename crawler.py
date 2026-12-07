"""Collect Google Patents results and PDF links into monthly CSV files."""

import argparse
import csv
import json
import logging
import re
import time
from datetime import date
from hashlib import sha256
from html import unescape
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

from common import (
    PATENTS_URL, PDF_BASE, PDF_FIELDS, PUBLICATION_NUMBER, SEED_FIELDS, AccessDenied, atomic_file,
    nonnegative, open_url, patent_url, read_csv, write_csv,
)

RESULT_FIELDS = (*PDF_FIELDS, "Title", "Priority_date", "Publication_date", "Patent_URL")
DEFAULT_MAX_PAGES = 10


def result_url(seed_url, page):
    parsed = urlsplit(seed_url)
    if parsed.scheme != "https" or parsed.netloc != "patents.google.com" or parsed.path not in ("", "/"):
        raise ValueError("expected a Google Patents search URL")
    params = [(key, value) for key, value in parse_qsl(parsed.query) if key != "page"]
    if not params:
        raise ValueError("the Google Patents URL has no search parameters")
    if page:
        params.append(("page", str(page)))
    search = urlencode(params, safe=":/()")
    return f"{PATENTS_URL}/xhr/query?{urlencode({'url': search, 'exp': ''})}"


def parse_results(payload, page):
    try:
        results = payload["results"]
        pages = results["total_num_pages"]
        if type(pages) is not int or pages < 0 or results["num_page"] != page:
            raise ValueError("invalid page metadata")
        patents = [
            hit["patent"]
            for cluster in results["cluster"]
            for hit in cluster.get("result", [])
            if "patent" in hit
        ]
        if not all(isinstance(patent, dict) for patent in patents):
            raise ValueError("invalid patent record")
        if pages == 0 and results["total_num_results"] != 0:
            raise ValueError("nonempty results reported with no pages")
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise ValueError("unexpected Google Patents response format") from error
    return patents, pages, results.get("many_results", False)


def fetch_results(seed_url, page):
    with open_url(result_url(seed_url, page), "application/json") as response:
        return parse_results(json.load(response), page)


def row_from_patent(patent, start, end):
    publication = patent.get("publication_number", "")
    if not isinstance(publication, str) or not PUBLICATION_NUMBER.fullmatch(publication):
        return None
    priority = patent.get("priority_date") or ""
    if priority:
        day = date.fromisoformat(priority)
        if not start <= day <= end:
            return None
    pdf = patent.get("pdf") or ""
    return {
        "Patent_number": publication,
        "PDF_download_link": urljoin(PDF_BASE, pdf) if pdf else "",
        "Title": unescape(patent.get("title") or "").strip(),
        "Priority_date": priority,
        "Publication_date": patent.get("publication_date") or "",
        "Patent_URL": patent_url(publication),
    }


def collect_month(seed, start, end, max_pages, delay, fetch=fetch_results):
    rows = {}
    for page in range(max_pages):
        if page:
            time.sleep(delay)
        patents, total_pages, many_results = fetch(seed["seed_url"], page)
        for patent in patents:
            row = row_from_patent(patent, start, end)
            if row:
                previous = rows.get(row["Patent_number"])
                if not previous or not previous["PDF_download_link"]:
                    rows[row["Patent_number"]] = row
        if page + 1 >= total_pages:
            return list(rows.values()), many_results
    return list(rows.values()), True


def parse_seed_dates(seed):
    dates = []
    for field in SEED_FIELDS[:2]:
        value = seed[field]
        if not re.fullmatch(r"[0-9]{8}", value):
            raise ValueError(f"invalid {field}: {value!r}")
        dates.append(date.fromisoformat(f"{value[:4]}-{value[4:6]}-{value[6:]}"))
    if dates[0] > dates[1]:
        raise ValueError("the seed starts after it ends")
    return dates


def crawl(seeds_path, output_dir, max_pages, delay, refresh):
    seeds = []
    periods = set()
    for seed in read_csv(seeds_path, SEED_FIELDS):
        start, end = parse_seed_dates(seed)
        if (start, end) in periods:
            raise ValueError(f"multiple searches for {start} through {end} in {seeds_path}")
        periods.add((start, end))
        result_url(seed["seed_url"], 0)
        seeds.append((seed, start, end))
    if not seeds:
        raise ValueError(f"{seeds_path}: no search URLs. Run create_seeds.py first.")
    state_path = output_dir / "logs" / "crawl-state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    if not isinstance(state, dict):
        raise ValueError(f"invalid checkpoint: {state_path}")
    requested = False
    for seed, start, end in seeds:
        name = "patents_from_{start_date}_to_{end_date}.csv".format(**seed)
        destination = output_dir / "patents" / name
        signature = {"seed_url": seed["seed_url"], "max_pages": max_pages}
        if not refresh and destination.is_file() and state.get(name) == {
            **signature, "sha256": sha256(destination.read_bytes()).hexdigest(),
        }:
            logging.info("Skipping completed search: %s", name)
            continue
        if requested:
            time.sleep(delay)
        requested = True
        rows, capped = collect_month(seed, start, end, max_pages, delay)
        write_csv(destination, RESULT_FIELDS, rows)
        state[name] = {**signature, "sha256": sha256(destination.read_bytes()).hexdigest()}
        with atomic_file(state_path, encoding="utf-8") as stream:
            json.dump(state, stream, indent=2)
            stream.write("\n")
        logging.info("Saved %d publication records to %s", len(rows), destination)
        if capped:
            logging.warning("Result limit reached for %s. This CSV may be incomplete.", name)


def import_google_csv(source, output_dir):
    with source.open(encoding="utf-8-sig", newline="") as stream:
        header = next((
            row for row in csv.reader(stream)
            if any(cell.strip() for cell in row) and not row[0].strip().lower().startswith("search url")
        ), [])
        fields = [column.strip().lower() for column in header]
        id_field = next((name for name in ("id", "publication number") if name in fields), None)
        if id_field is None:
            raise ValueError(f"{source}: expected an id column in the Google Patents export")
        rows = {}
        for line, entry in enumerate(csv.DictReader(stream, fieldnames=fields), start=2):
            publication = (entry.get(id_field) or "").strip()
            if not PUBLICATION_NUMBER.fullmatch(publication):
                raise ValueError(f"{source}: invalid publication number in data row {line - 1}")
            rows[publication] = {
                "Patent_number": publication,
                "PDF_download_link": "",
                "Title": (entry.get("title") or "").strip(),
                "Priority_date": (entry.get("priority date") or "").strip(),
                "Publication_date": (entry.get("publication date") or "").strip(),
                "Patent_URL": patent_url(publication),
            }
    destination = output_dir / "patents" / f"patents_from_export_{source.stem}.csv"
    write_csv(destination, RESULT_FIELDS, rows.values())
    logging.info("Imported %d publication records to %s", len(rows), destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--seeds", type=Path, default=Path("seeds.csv"))
    source.add_argument("--import-csv", type=Path, help="convert a Google Patents CSV export")
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    parser.add_argument("--max-pages", type=int, choices=range(1, 101), default=DEFAULT_MAX_PAGES,
                        metavar="1-100", help="maximum pages per monthly search (default: %(default)s)")
    parser.add_argument("--delay", type=nonnegative, default=2, help="seconds between requests (default: %(default)s)")
    parser.add_argument("--refresh", action="store_true", help="repeat searches already saved")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.import_csv:
            import_google_csv(args.import_csv, args.output_dir)
        else:
            crawl(args.seeds, args.output_dir, args.max_pages, args.delay, args.refresh)
    except (AccessDenied, OSError, ValueError) as error:
        logging.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
