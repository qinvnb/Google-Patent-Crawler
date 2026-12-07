"""Download PDF files from Google Patent result CSVs."""

import argparse
import logging
import re
import shutil
import time
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.parse import unquote, urlsplit

from common import PDF_FIELDS, AccessDenied, atomic_file, nonnegative, open_url, patent_url, read_csv, write_csv

FAILURE_FIELDS = (*PDF_FIELDS, "Error")
LEGACY_CHINESE_FIELDS = {"Patent_number": "专利号", "PDF_download_link": "PDF下载链接"}
PDF_HOST = "patentimages.storage.googleapis.com"
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class PdfMetadata(HTMLParser):
    url = ""

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attributes = dict(attrs)
            if attributes.get("name") == "citation_pdf_url":
                self.url = attributes.get("content") or ""


def find_pdf(publication):
    metadata = PdfMetadata()
    with open_url(patent_url(publication), "text/html") as response:
        if urlsplit(response.geturl()).netloc != "patents.google.com":
            raise ValueError("unexpected redirect from the patent page")
        metadata.feed(response.read(256 * 1024).decode("utf-8", errors="replace"))
    return metadata.url


def pdf_name(patent, url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != PDF_HOST:
        raise ValueError("expected a Google Patents PDF URL")
    name = unquote(parsed.path.rsplit("/", 1)[-1])
    if not SAFE_NAME.fullmatch(patent) or not SAFE_NAME.fullmatch(name) or not name.lower().endswith(".pdf"):
        raise ValueError("invalid patent number or PDF filename")
    return f"{patent}_{name}"


def is_pdf(stream):
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    if stream.read(5) != b"%PDF-":
        return False
    stream.seek(max(0, size - 1024))
    return b"%%EOF" in stream.read()


def existing_pdf(path):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return is_pdf(stream)


def download_pdf(url, destination):
    with open_url(url, "application/pdf") as response:
        actual = urlsplit(response.geturl())
        if actual.scheme != "https" or actual.netloc != PDF_HOST:
            raise ValueError("PDF redirected outside Google Patents storage")
        with atomic_file(destination, "w+b") as stream:
            shutil.copyfileobj(response, stream, length=64 * 1024)
            expected = response.headers.get("Content-Length")
            if expected is not None and stream.tell() != int(expected):
                raise ValueError("incomplete PDF response")
            if not is_pdf(stream):
                raise ValueError("response was not a complete PDF")


def download_batch(result_files, output_dir, delay, limit, resolve_missing=False):
    downloaded = skipped = missing = attempts = 0
    failures = []
    try:
        for path in result_files:
            folder = output_dir / "downloaded_pdfs" / path.stem
            for row in read_csv(path, PDF_FIELDS, LEGACY_CHINESE_FIELDS):
                if attempts == limit:
                    return len(failures)
                patent, url = (row[field].strip() for field in PDF_FIELDS)
                if not url and not resolve_missing:
                    missing += 1
                    continue
                try:
                    if url:
                        destination = folder / pdf_name(patent, url)
                        already_saved = existing_pdf(destination)
                    else:
                        patent_url(patent)
                        already_saved = any(existing_pdf(file) for file in folder.glob(f"{patent}_*.pdf"))
                    if already_saved:
                        skipped += 1
                        continue
                    if attempts:
                        time.sleep(delay)
                    attempts += 1
                    if not url:
                        url = find_pdf(patent)
                        if not url:
                            missing += 1
                            continue
                        destination = folder / pdf_name(patent, url)
                        time.sleep(delay)
                    download_pdf(url, destination)
                    downloaded += 1
                    logging.info("Saved %s", destination)
                except (AccessDenied, OSError, HTTPException, ValueError) as error:
                    failures.append({"Patent_number": patent, "PDF_download_link": url, "Error": str(error)})
                    logging.error("%s: %s", patent, error)
                    if isinstance(error, AccessDenied):
                        raise
        return len(failures)
    finally:
        report = output_dir / "logs" / "download-failures.csv"
        write_csv(report, FAILURE_FIELDS, failures)
        logging.info(
            "%d downloaded, %d already present, %d without a PDF link, %d failed",
            downloaded, skipped, missing, len(failures),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    parser.add_argument("--input", type=Path, help="download from one result CSV instead of all monthly CSVs")
    parser.add_argument("--delay", type=nonnegative, default=2, help="seconds between downloads (default: %(default)s)")
    parser.add_argument("--limit", type=int, help="maximum number of new documents to attempt")
    parser.add_argument("--resolve-missing", action="store_true", help="look up missing PDF links on patent detail pages")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    files = [args.input] if args.input else sorted((args.output_dir / "patents").rglob("patents_from_*.csv"))
    if not files:
        logging.error("No result CSVs found. Run crawler.py or pass --input.")
        return 1
    try:
        return int(bool(download_batch(files, args.output_dir, args.delay, args.limit, args.resolve_missing)))
    except (AccessDenied, OSError, ValueError) as error:
        logging.error("%s", error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
