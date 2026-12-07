"""Generate a Google Patents search URL for each completed month."""

import argparse
import calendar
import re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

from common import PATENTS_URL, SEED_FIELDS, write_csv

PATENT_NUMBER = "H01L"
START_YEAR = 2001
END_YEAR = 2001


def parse_month(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        raise argparse.ArgumentTypeError("expected YYYY-MM")
    try:
        return date.fromisoformat(f"{value}-01")
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"invalid month: {value}") from error


def monthly_seeds(start, end, query, language, page_size, today=None):
    today = today or date.today()
    month = start
    while month <= end:
        last_day = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        if last_day > today:
            break
        # Include both edges even if the service treats date operators as exclusive.
        next_month = last_day + timedelta(days=1)
        params = {
            "q": query,
            "after": "priority:" + (month - timedelta(days=1)).strftime("%Y%m%d"),
            "before": "priority:" + next_month.strftime("%Y%m%d"),
            "num": page_size,
        }
        if language:
            params["language"] = language
        yield {
            "start_date": month.strftime("%Y%m%d"),
            "end_date": last_day.strftime("%Y%m%d"),
            "seed_url": f"{PATENTS_URL}/?{urlencode(params)}",
        }
        month = next_month


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    search = parser.add_mutually_exclusive_group()
    search.add_argument("--cpc", default=PATENT_NUMBER, help="classification code (default: %(default)s)")
    search.add_argument("--query", help="Google Patents search text or publication number")
    parser.add_argument("--start", type=parse_month, help="first month in YYYY-MM")
    parser.add_argument("--end", type=parse_month, help="last month in YYYY-MM")
    parser.add_argument("--language", default="CHINESE", help="search language or ALL (default: %(default)s)")
    parser.add_argument("--page-size", type=int, choices=(10, 25, 50, 100), default=100)
    parser.add_argument("--output", type=Path, default=Path("seeds.csv"))
    args = parser.parse_args()
    start = args.start or date(START_YEAR, 1, 1)
    end = args.end or args.start or date(END_YEAR, 12, 1)
    if end < start or start.year <= 1 or end.year >= 9999:
        parser.error("expected an ascending month range between years 0002 and 9998")
    if args.query is not None:
        query = args.query.strip()
    else:
        query = f"cpc:{args.cpc.strip().upper()}" if args.cpc.strip() else ""
    if not query:
        parser.error("expected a search query or classification code")
    language = args.language.strip().upper()
    rows = list(monthly_seeds(start, end, query, "" if language == "ALL" else language, args.page_size))
    if not rows:
        parser.error("no completed month in the selected date range")
    try:
        write_csv(args.output, SEED_FIELDS, rows)
    except OSError as error:
        parser.exit(1, f"{error}\n")
    print(f"Wrote {len(rows)} search URLs to {args.output}")


if __name__ == "__main__":
    main()
