"""Create JSONL source data from local files or fetch Wikipedia articles.

The output is JSON Lines in the same format consumed by
2_chunking_embedding_ingestion.py: one object per document with url, title,
and raw_text fields.
"""

import json
import os
import time

import pandas as pd
import requests
from dotenv import load_dotenv
from pathlib import Path


load_dotenv()

KEYWORDS_FILE = "keywords.xlsx"
API_URL = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "LocalRAGWikipediaScraper/1.0 (educational project)"

dataset_folder = os.getenv("DATASET_STORAGE_FOLDER", "datasets/")
os.makedirs(dataset_folder, exist_ok=True)
output_file = os.path.join(dataset_folder, "data.txt")

data_source = os.getenv("DATA_SOURCE", "web").strip().lower()
if data_source not in {"local", "web"}:
    raise ValueError("DATA_SOURCE must be either 'local' or 'web'")

if data_source == "local":
    configured_paths = [
        Path(item.strip().strip('"\''))
        for item in os.getenv("LOCAL_FILES", "").split(";")
        if item.strip()
    ]
    if not configured_paths:
        raise ValueError("DATA_SOURCE=local requires at least one path in LOCAL_FILES")

    supported_extensions = {".csv", ".xlsx", ".xls"}
    local_files = []
    for source_path in configured_paths:
        if source_path.is_dir():
            local_files.extend(
                sorted(
                    path for path in source_path.iterdir()
                    if path.is_file() and path.suffix.lower() in supported_extensions
                )
            )
        else:
            local_files.append(source_path)
    if not local_files:
        raise ValueError(
            "LOCAL_FILES did not contain any supported .csv, .xlsx, or .xls files"
        )

    document_count = 0
    with open(output_file, "w", encoding="utf-8") as output:
        for file_path in local_files:
            if not file_path.is_file():
                raise FileNotFoundError(f"Local source file not found: {file_path}")

            extension = file_path.suffix.lower()
            if extension == ".csv":
                # Detect comma, semicolon, or tab delimiters.
                table = pd.read_csv(file_path, sep=None, engine="python")
            elif extension in {".xlsx", ".xls"}:
                table = pd.read_excel(file_path)
            else:
                raise ValueError(
                    f"Unsupported local file type {extension!r} for {file_path}. "
                    "Supported types are .csv, .xlsx, and .xls."
                )

            for row_number, row in enumerate(table.to_dict(orient="records"), start=1):
                values = [
                    f"{column}: {value}"
                    for column, value in row.items()
                    if pd.notna(value) and str(value).strip()
                ]
                if not values:
                    continue

                title = str(
                    row.get("Movie_Name") or row.get("title")
                    or f"{file_path.stem} row {row_number}"
                )
                record = {
                    "url": file_path.resolve().as_uri(),
                    "title": title,
                    "raw_text": "\n".join(values),
                }
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                document_count += 1

    print(f"Saved {document_count} local record(s) to {output_file}")
    raise SystemExit(0)

keywords = pd.read_excel(KEYWORDS_FILE)
required_columns = {"Keyword", "Pages"}
missing_columns = required_columns.difference(keywords.columns)
if missing_columns:
    raise ValueError(
        f"{KEYWORDS_FILE} is missing required column(s): "
        + ", ".join(sorted(missing_columns))
    )

session = requests.Session()
session.headers.update({"User-Agent": USER_AGENT})

article_count = 0
with open(output_file, "w", encoding="utf-8") as output:
    for row in keywords.itertuples(index=False):
        keyword = str(getattr(row, "Keyword")).strip()
        if not keyword or keyword.lower() == "nan":
            continue

        try:
            page_limit = int(row.Pages)
        except (TypeError, ValueError):
            raise ValueError(f"Pages must be a positive whole number for {keyword!r}")
        if page_limit < 1:
            raise ValueError(f"Pages must be positive for {keyword!r}")

        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": keyword,
            "gsrnamespace": 0,
            "gsrlimit": min(page_limit, 50),
            "prop": "extracts|info",
            "explaintext": 1,
            "inprop": "url",
            "format": "json",
            "formatversion": 2,
        }

        fetched = 0
        while fetched < page_limit:
            response = session.get(API_URL, params=params, timeout=30)
            response.raise_for_status()
            payload = response.json()
            pages = payload.get("query", {}).get("pages", [])

            for page in pages:
                text = (page.get("extract") or "").strip()
                if not text:
                    continue

                record = {
                    "url": page.get("fullurl") or (
                        "https://en.wikipedia.org/wiki/"
                        + requests.utils.quote(
                            page["title"].replace(" ", "_"), safe="()_-"
                        )
                    ),
                    "title": page["title"],
                    "raw_text": text,
                }
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                article_count += 1
                print(f"Saved: {record['title']} ({keyword})")

            fetched += len(pages)
            continuation = payload.get("continue")
            # Be considerate when querying the public Wikimedia API.
            time.sleep(1)
            if not pages or not continuation or fetched >= page_limit:
                break

            params.update(continuation)

print(f"Saved {article_count} article(s) to {output_file}")
