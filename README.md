# Google 专利爬虫

[English](https://github.com/qinvnb/Google-Patent-Crawler/blob/main/README.md)

按 CPC 分类号、关键词或公开号检索 Google Patents，按月保存专利结果，再下载可用的 PDF。需要 **Python 3.10 或更高版本**，三个脚本均使用 Python 标准库。

## 先试一个公开号

在项目目录打开 PowerShell，下面的示例查询优先权日在 2006 年 1 月的公开号 `CN101000001A`。如果第二步显示已保存一条记录，再运行第三步下载 PDF。

```powershell
python create_seeds.py --query CN101000001A --start 2006-01 --language ALL --page-size 10
python crawler.py --max-pages 1
python crawler_download_patents_pdfs.py --limit 1
```

按分类号搜索时，可用 `python create_seeds.py --cpc H01L --start 2024-01 --end 2024-03`。日期范围按优先权日筛选，只生成已经结束的月份。不带参数时使用 `H01L`、2001 年和中文专利过滤，`--language ALL` 可取消语言过滤。

## 查看输出与续跑

- `seeds.csv` 是按月生成的查询清单，可用 `--output` 指定位置。使用其他路径时，给 `crawler.py` 传入 `--seeds 路径`。
- `patents/patents_from_<起始日>_to_<结束日>.csv` 是月度结果。一个月的计划页全部读取成功后才会写入。相同查询和页数上限下重跑会跳过已完成月份，`--refresh` 可重新查询。达到页数上限时会提示结果可能不完整。
- `downloaded_pdfs/` 存放通过校验的 PDF，重跑会跳过已有的有效文件。`logs/download-failures.csv` 记录本次失败的下载。两个联网脚本都支持 `--output-dir`，不同主题可使用各自的目录。
- 旧中文版 CSV 的 `专利号,PDF下载链接` 和旧英文版的 `Patent_number,PDF_download_link` 都可直接传给下载器，无需改表头。

## 代理和 HTTP 503

Python 会读取现有代理设置。如果浏览器使用本机代理，可在运行脚本的同一个 PowerShell 窗口指定代理。将 `7890` 改成你的代理客户端显示的 **HTTP 或混合端口**。

```powershell
$env:HTTPS_PROXY = 'http://127.0.0.1:7890'
python crawler.py --max-pages 1
```

看到 `proxy could not open an HTTPS tunnel` 时，检查代理客户端和端口。看到 `Google returned a traffic challenge` 时，程序会保留已完成的数据并停止。可以稍后再试，也可以在浏览器中导出 CSV 后离线导入。

## 导入 Google Patents 导出的 CSV

在 Google Patents 搜索结果页选择 **Download (CSV)**。Google 文档说明一次可导出最多 1,000 条结果。 [Google Patents 帮助](https://support.google.com/faqs/answer/7049588?hl=en)

```powershell
python crawler.py --import-csv google-patents.csv
python crawler_download_patents_pdfs.py --input patents/patents_from_export_google-patents.csv --resolve-missing --limit 1
```

导入 CSV 不需要联网。`--resolve-missing` 会联网查找详情页上的 PDF 链接。手头已有 PDF 直链时，把公开号和链接存成两列 CSV，再直接用下载器的 `--input` 读取。

## 运行测试

```powershell
python -m unittest -v
```
