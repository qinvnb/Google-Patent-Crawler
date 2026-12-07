import json
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import common
import crawler
import crawler_download_patents_pdfs as downloader
from create_seeds import monthly_seeds

PDF_URL = "https://patentimages.storage.googleapis.com/test/CN101000001A.pdf"
PDF = b"%PDF-1.4\ncontents\n%%EOF\n"


class Response(BytesIO):
    def __init__(self, body, url=PDF_URL, **headers):
        super().__init__(body)
        self.url = url
        self.headers = headers

    def geturl(self):
        return self.url


class CrawlerTests(unittest.TestCase):
    def test_completed_months_and_encoded_classification(self):
        rows = list(monthly_seeds(
            date(2024, 2, 1), date(2024, 3, 1), "cpc:H01L23/00", "CHINESE", 10,
            today=date(2024, 3, 15),
        ))
        self.assertEqual([(row["start_date"], row["end_date"]) for row in rows], [("20240201", "20240229")])
        inner = parse_qs(urlsplit(crawler.result_url(rows[0]["seed_url"], 1)).query)["url"][0]
        self.assertEqual(parse_qs(inner)["q"], ["cpc:H01L23/00"])
        self.assertEqual(parse_qs(inner)["after"], ["priority:20240131"])
        self.assertEqual(parse_qs(inner)["before"], ["priority:20240301"])
        self.assertEqual(parse_qs(inner)["page"], ["1"])

    def test_pagination_deduplicates_and_filters_overlapping_dates(self):
        patent = {"publication_number": "CN101000001A", "priority_date": "2006-01-10"}
        excluded = {"publication_number": "CN101000002A", "priority_date": "2006-02-01"}
        pages = [
            ([patent, excluded], 2, False),
            ([{**patent, "pdf": "test/CN101000001A.pdf"}], 2, False),
        ]
        with patch.object(crawler, "time") as clock:
            rows, capped = crawler.collect_month(
                {"seed_url": "https://patents.google.com/?q=test"},
                date(2006, 1, 1), date(2006, 1, 31), 10, 2,
                fetch=lambda _, page: pages[page],
            )
        self.assertFalse(capped)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["PDF_download_link"], PDF_URL)
        clock.sleep.assert_called_once_with(2)

    def test_response_page_mismatch_is_not_saved_as_success(self):
        with self.assertRaisesRegex(ValueError, "unexpected Google Patents response"):
            crawler.parse_results({"results": {"num_page": 0, "total_num_pages": 2}}, page=1)

    def test_resuming_uses_complete_results_for_the_same_search(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            seed = base / "seeds.csv"
            seed_row = {
                "start_date": "20060101", "end_date": "20060131",
                "seed_url": "https://patents.google.com/?q=CN101000001A",
            }
            common.write_csv(seed, common.SEED_FIELDS, [seed_row])
            with patch.object(crawler, "collect_month", return_value=([], False)) as collect:
                crawler.crawl(seed, base, 1, 0, False)
                crawler.crawl(seed, base, 1, 0, False)
                collect.assert_called_once()
                common.write_csv(seed, common.SEED_FIELDS, [{**seed_row, "seed_url": "https://patents.google.com/?q=new"}])
                collect.side_effect = RuntimeError("interrupted")
                original = (base / "logs/crawl-state.json").read_text()
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    crawler.crawl(seed, base, 1, 0, False)
                self.assertEqual((base / "logs/crawl-state.json").read_text(), original)
                self.assertEqual(len(json.loads(original)), 1)

    def test_imports_google_export_with_search_url_preamble(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            export = base / "export.csv"
            export.write_text(
                "search URL: https://patents.google.com/?q=foo\n"
                "id,title,priority date,publication date\n"
                "CN-101000001-A,Valve timing controller,2006-01-10,2007-07-18\n",
                encoding="utf-8-sig",
            )
            crawler.import_google_csv(export, base)
            path = base / "patents/patents_from_export_export.csv"
            row, = common.read_csv(path, common.PDF_FIELDS)
            self.assertEqual(row["Patent_URL"], "https://patents.google.com/patent/CN101000001A/en")
            self.assertEqual(row["PDF_download_link"], "")


class DownloadTests(unittest.TestCase):
    def test_restricted_response_is_not_retried(self):
        error = HTTPError(PDF_URL, 503, "unavailable", None, BytesIO(b"<title>Sorry...</title>"))
        with patch.object(common, "urlopen", side_effect=error) as request:
            with self.assertRaisesRegex(common.AccessDenied, "Google returned a traffic challenge"):
                common.open_url(PDF_URL, "application/pdf")
        request.assert_called_once()

    def test_proxy_tunnel_503_is_reported_separately(self):
        err = URLError(OSError("Tunnel connection failed: 503 Service Unavailable"))
        with patch.object(common, "urlopen", side_effect=err) as request, patch.object(common.time, "sleep"):
            with self.assertRaisesRegex(OSError, "proxy could not open an HTTPS tunnel"):
                common.open_url(PDF_URL, "application/pdf")
        self.assertEqual(request.call_count, 2)

    def test_generic_503_retries_and_reports_service_unavailable(self):
        errors = [
            HTTPError(PDF_URL, 503, "unavailable", None, BytesIO(b"Service Unavailable"))
            for _ in range(2)
        ]
        with patch.object(common, "urlopen", side_effect=errors), patch.object(common.time, "sleep") as delay:
            with self.assertRaisesRegex(OSError, "service unavailable after retrying"):
                common.open_url(PDF_URL, "application/pdf")
        delay.assert_called_once_with(2)

    def test_detail_page_reads_pdf_metadata(self):
        url = "https://patents.google.com/patent/CN101000001A/en"
        with patch.object(downloader, "open_url", return_value=Response(
            f'<meta content="{PDF_URL}" name="citation_pdf_url">'.encode(), url,
        )):
            self.assertEqual(downloader.find_pdf("CN-101000001-A"), PDF_URL)

    def test_invalid_pdf_does_not_replace_existing_file_or_leave_partial(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "patent.pdf"
            path.write_bytes(PDF)
            with patch.object(downloader, "open_url", return_value=Response(b"%PDF-1.4\ntruncated")):
                with self.assertRaisesRegex(ValueError, "complete PDF"):
                    downloader.download_pdf(PDF_URL, path)
            self.assertEqual(path.read_bytes(), PDF)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_legacy_csv_download_keeps_filename_and_skips_existing_pdf(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "patents_from_20060101_to_20060131.csv"
            common.write_csv(source, common.PDF_FIELDS, [{
                "Patent_number": "CN101000001", "PDF_download_link": PDF_URL,
            }])
            with patch.object(downloader, "open_url", return_value=Response(PDF)) as request:
                self.assertEqual(downloader.download_batch([source], base, 0, None), 0)
                self.assertEqual(downloader.download_batch([source], base, 0, None), 0)
            request.assert_called_once()
            destination = base / "downloaded_pdfs" / source.stem / "CN101000001_CN101000001A.pdf"
            self.assertEqual(destination.read_bytes(), PDF)

    def test_download_accepts_chinese_branch_csv_headers(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "legacy.csv"
            source.write_text(f"专利号,PDF下载链接\nCN101000001,{PDF_URL}\n", encoding="utf-8-sig")
            with patch.object(downloader, "open_url", return_value=Response(PDF)) as request:
                self.assertEqual(downloader.download_batch([source], base, 0, None), 0)
            request.assert_called_once()
            destination = base / "downloaded_pdfs" / source.stem / "CN101000001_CN101000001A.pdf"
            self.assertEqual(destination.read_bytes(), PDF)


if __name__ == "__main__":
    unittest.main()
