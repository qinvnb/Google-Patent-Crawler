# Google-Patent-Crawler

[中文说明](https://github.com/qinvnb/Google-Patent-Crawler/tree/zh-cn)

Search Google Patents by International Patent Classification (IPC) code and year. The scripts generate monthly searches for Chinese-language results, collect patent metadata and PDF links, and download the available PDFs.

## Set up on Windows

Install Python 3 and Google Chrome, then run these commands from the repository root in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

In [`create_seeds.py`](create_seeds.py), set `PATENT_NUMBER` to an IPC code such as `H01L`, then set `START_YEAR` and `END_YEAR`. Set `CHROME_PATH` in [`crawler.py`](crawler.py) to your Chrome executable. The default is `C:\Program Files\Google\Chrome\Application\chrome.exe`.

## Generate, collect, and download

Run all three commands from the repository root so the scripts can find each other's output.

```powershell
.\.venv\Scripts\python.exe create_seeds.py
.\.venv\Scripts\python.exe crawler.py
.\.venv\Scripts\python.exe crawler_download_patents_pdfs.py
```

1. `create_seeds.py` writes completed months and their search URLs to `seeds.csv`.
2. `crawler.py` opens Chrome and writes result files to `patents/patents_from_<start>_to_<end>.csv`. Progress is recorded in `logs/record.csv`.
3. `crawler_download_patents_pdfs.py` reads the result files and saves PDFs under `downloaded_pdfs/`. Failed downloads are recorded in `logs/failed_file.csv`.

For a first run, use one IPC code and set both years to the same year. If the crawler produces no result CSVs, open one URL from `seeds.csv` in Chrome to check whether it returns results.
