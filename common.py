"""Shared file and HTTP operations for the three command-line scripts."""

import argparse
import csv
import logging
import math
import re
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PATENTS_URL = "https://patents.google.com"
PDF_BASE = "https://patentimages.storage.googleapis.com/"
SEED_FIELDS = ("start_date", "end_date", "seed_url")
PDF_FIELDS = ("Patent_number", "PDF_download_link")
PUBLICATION_NUMBER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")


class AccessDenied(Exception):
    """The remote service requires the batch to stop."""


def patent_url(publication):
    if not PUBLICATION_NUMBER.fullmatch(publication):
        raise ValueError("invalid publication number")
    return f"{PATENTS_URL}/patent/{publication.replace('-', '')}/en"


def nonnegative(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("expected a finite, non-negative number")
    return number


@contextmanager
def atomic_file(destination, mode="w", **options):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(
            mode=mode, dir=destination.parent, prefix=f".{destination.name}.",
            suffix=".part", delete=False, **options,
        ) as stream:
            temporary = Path(stream.name)
            yield stream
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_csv(path, required_fields, aliases=None):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = set(reader.fieldnames or ())
        aliases = aliases or {}
        source_fields = {field: field if field in fields else aliases.get(field, field) for field in required_fields}
        missing = {field for field, source in source_fields.items() if source not in fields}
        if missing:
            raise ValueError(f"{path}: missing CSV columns: {', '.join(sorted(missing))}")
        for line, row in enumerate(reader, start=2):
            if any(row[source] is None for source in source_fields.values()):
                raise ValueError(f"{path}:{line}: incomplete CSV row")
            for field, source in source_fields.items():
                row[field] = row[source]
            yield row


def write_csv(path, fields, rows):
    with atomic_file(path, encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def open_url(url, accept, attempts=2):
    """Retry a transient connection failure once and stop on access restrictions."""
    request = Request(url, headers={"Accept": accept, "User-Agent": "Google-Patent-Crawler/1.0"})
    for attempt in range(attempts):
        try:
            return urlopen(request, timeout=30)
        except HTTPError as error:
            challenge = False
            if error.code == 503:
                sample = error.read(8192).lower()
                challenge = b"<title>sorry" in sample or b"unusual traffic" in sample or b"/sorry/" in sample
            error.close()
            if challenge:
                raise AccessDenied(
                    "HTTP 503: Google returned a traffic challenge. "
                    "The batch stopped. Try again later or import a CSV from Google Patents."
                ) from error
            if error.code in (401, 403, 429):
                raise AccessDenied(f"HTTP {error.code} from the server. The batch stopped.") from error
            if error.code == 503 and attempt + 1 == attempts:
                raise OSError(
                    "HTTP 503: service unavailable after retrying. "
                    "Check the configured proxy and whether Google Patents opens normally."
                ) from error
            if error.code not in (500, 502, 503, 504) or attempt + 1 == attempts:
                raise
        except (URLError, TimeoutError) as error:
            if attempt + 1 == attempts:
                if isinstance(error, URLError) and "tunnel connection failed: 503" in str(error.reason).lower():
                    raise OSError(
                        "HTTP 503: the proxy could not open an HTTPS tunnel. "
                        "Check the proxy client, HTTP proxy port, and upstream connection."
                    ) from error
                raise
        logging.warning("Temporary HTTP failure. Retrying in 2 seconds.")
        time.sleep(2)
