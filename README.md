# Google-Patent-Crawler

[中文说明](readme-zh.md)

Search Google Patents by CPC code, keywords, or publication number. Save monthly search results as CSV files, then download the available patent PDFs. The three scripts use the Python 3.10+ standard library.

## Try one publication

Run the following from the repository root. This searches for one publication with a priority date in January 2006 and attempts at most one PDF download.

```sh
python create_seeds.py --query CN101000001A --start 2006-01 --language ALL --page-size 10
python crawler.py --max-pages 1
python crawler_download_patents_pdfs.py --limit 1
```

For a classification search, run `python create_seeds.py --cpc H01L --start 2024-01 --end 2024-03`. With no arguments, the generator uses `H01L`, the year 2001, and the Chinese-language filter. `--language ALL` removes that filter. `--start` and `--end` refer to completed months, and each search filters by priority date.

## Search, resume, and download

1. `create_seeds.py` writes `seeds.csv`. Use `--output` to choose a different file.
2. `crawler.py` reads that file and writes monthly results to `patents/patents_from_<start>_to_<end>.csv`. A month is saved only after its requested pages finish. Repeat the command to skip saved months for the same search and page limit, or pass `--refresh` to search again. A warning indicates when a result set was capped.
3. `crawler_download_patents_pdfs.py` reads the result CSVs and saves validated PDFs under `downloaded_pdfs/`. Existing valid PDFs are skipped. Failed attempts are written to `logs/download-failures.csv` for the current run. The downloader accepts the original two-column CSV files from both the English and Chinese branches.

Both network scripts accept `--output-dir`. Use a separate directory for each search topic if you want to keep results from the same months. To pass a non-default seed file, use `crawler.py --seeds path/to/seeds.csv`.

Automated search uses the JSON endpoint behind the Google Patents web interface. Its availability can change. If Google throttles the request or returns a traffic challenge, the scripts stop and keep completed output.

## Proxy and HTTP 503

Both network scripts use Python's default proxy settings. If your browser connects through a local proxy, set its HTTP or mixed proxy port in the same PowerShell session before running the scripts. Replace `7890` with the port displayed by your proxy client.

```powershell
$env:HTTPS_PROXY = 'http://127.0.0.1:7890'
python crawler.py --max-pages 1
```

Use the HTTP or mixed port even though Google Patents uses HTTPS. When the message mentions an HTTPS tunnel, check that the proxy is running and the port is correct. A Google traffic challenge is a response from Google. Wait and try again later, or use the CSV export below.

## Use a Google Patents CSV export

You can export the current search from Google Patents using **Download (CSV)**. Google documents a limit of the first 1,000 results for this export. [Google Patents search results help](https://support.google.com/faqs/answer/7049588?hl=en)

```sh
python crawler.py --import-csv google-patents.csv
python crawler_download_patents_pdfs.py --input patents/patents_from_export_google-patents.csv --resolve-missing --limit 1
```

Import works offline. With `--resolve-missing`, the downloader reads the PDF link from each public patent detail page when available, then downloads the corresponding file. Start with a small limit to verify access before processing more documents.

If you already have direct PDF URLs from Google Patents, put them in a CSV with the columns `Patent_number,PDF_download_link` and pass it to the downloader with `--input`.

## Run the tests

```sh
python -m unittest -v
```
