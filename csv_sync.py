"""Reconcile configured local CSV/Excel files with the Chroma collection.

Run once with ``python csv_sync.py --once`` or keep it running with
``python csv_sync.py --schedule`` for a daily sync at CSV_SYNC_TIME.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import logging
import os
import shutil
import time
import base64
from contextlib import contextmanager
from datetime import datetime, time as datetime_time, timedelta
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import pandas as pd
import requests
from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_ollama import OllamaEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
log_path = Path(os.getenv("CSV_SYNC_LOG_FILE", "csv_sync.log"))
if not log_path.is_absolute():
    log_path = ROOT / log_path
log_path.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=os.getenv("CSV_SYNC_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")],
)
LOGGER = logging.getLogger("csv_sync")
GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
SUPPORTED_EXTENSIONS = {".csv", ".xls", ".xlsx"}
SPLITTER = RecursiveCharacterTextSplitter(
    chunk_size=1000, chunk_overlap=200, length_function=len
)


@contextmanager
def single_runner():
    """Keep two CLI processes from reconciling the same manifest together."""
    lock_path = ROOT / ".csv_sync.lock"
    with lock_path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"0")
            lock_file.flush()
        lock_file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as exc:
            raise RuntimeError("Another csv_sync.py process is already running") from exc
        try:
            yield
        finally:
            lock_file.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def configured_paths() -> list[Path]:
    raw = os.getenv("LOCAL_FILES", "")
    paths = []
    has_dynamic_source = False
    for item in raw.split(";"):
        value = item.strip().strip("\"'")
        if not value:
            continue
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = ROOT / candidate
        if any(character in value for character in "*?["):
            has_dynamic_source = True
        if candidate.is_dir():
            has_dynamic_source = True
            paths.extend(
                path.resolve()
                for path in candidate.rglob("*")
                if path.is_file() and path.suffix.lower() in {".csv", ".xlsx", ".xls"}
            )
        else:
            pattern = str(candidate)
            matches = [Path(item).resolve() for item in glob.glob(pattern, recursive=True)]
            paths.extend(path for path in matches if path.is_file())
            if not matches:
                paths.append(candidate.resolve())
    if not paths and not has_dynamic_source:
        raise ValueError("Set LOCAL_FILES to one or more CSV/Excel paths in .env")
    if len(set(paths)) != len(paths):
        raise ValueError("LOCAL_FILES contains the same source path more than once")
    return paths


def graph_token() -> str:
    tenant_id = os.getenv("SHAREPOINT_TENANT_ID", "").strip()
    client_id = os.getenv("SHAREPOINT_CLIENT_ID", "").strip()
    client_secret = os.getenv("SHAREPOINT_CLIENT_SECRET", "")
    missing = [
        name for name, value in (
            ("SHAREPOINT_TENANT_ID", tenant_id),
            ("SHAREPOINT_CLIENT_ID", client_id),
            ("SHAREPOINT_CLIENT_SECRET", client_secret),
        ) if not value
    ]
    if missing:
        raise ValueError("Missing SharePoint setting(s) in .env: " + ", ".join(missing))
    try:
        response = requests.post(
            f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
            timeout=30,
        )
    except requests.RequestException:
        raise RuntimeError("Could not contact Microsoft identity platform") from None
    if not response.ok:
        raise RuntimeError(
            f"Microsoft token request failed ({response.status_code}): "
            f"{response.text[:500]}"
        )
    token = response.json().get("access_token")
    if not token:
        raise RuntimeError("Microsoft token response did not include an access token")
    return token


def graph_get_json(url: str, token: str) -> dict[str, Any]:
    try:
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
    except requests.RequestException:
        raise RuntimeError("Microsoft Graph request failed due to a network error") from None
    if not response.ok:
        try:
            detail = response.json().get("error", {}).get("message", "")
        except ValueError:
            detail = ""
        detail = f": {detail[:500]}" if detail else ""
        raise RuntimeError(f"Microsoft Graph request failed ({response.status_code}){detail}")
    return response.json()


def graph_get_bytes(url: str, token: str) -> bytes:
    try:
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=120,
        )
    except requests.RequestException:
        raise RuntimeError("SharePoint file download failed due to a network error") from None
    if not response.ok:
        raise RuntimeError(f"SharePoint file download failed ({response.status_code})")
    return response.content


def share_token(sharing_url: str) -> str:
    encoded = base64.urlsafe_b64encode(sharing_url.encode("utf-8")).decode("ascii").rstrip("=")
    return "u!" + encoded


def list_folder_files(token: str, folder: dict[str, Any]) -> list[tuple[dict[str, Any], Path]]:
    drive_id = folder.get("parentReference", {}).get("driveId")
    folder_id = folder.get("id")
    if not drive_id or not folder_id:
        raise RuntimeError("SharePoint folder link did not resolve to a drive folder")
    files: list[tuple[dict[str, Any], Path]] = []

    def visit(item: dict[str, Any], relative: Path) -> None:
        if "folder" in item:
            endpoint = f"{GRAPH_ROOT}/drives/{drive_id}/items/{item['id']}/children?$select=id,name,file,folder"
            while endpoint:
                page = graph_get_json(endpoint, token)
                for child in page.get("value", []):
                    name = Path(str(child.get("name", ""))).name
                    if name in {"", ".", ".."}:
                        raise RuntimeError("SharePoint returned an invalid file name")
                    visit(child, relative / name)
                endpoint = page.get("@odata.nextLink", "")
        elif "file" in item and Path(str(item.get("name", ""))).suffix.lower() in SUPPORTED_EXTENSIONS:
            files.append((item, relative))

    visit(folder, Path())
    return files


def refresh_sharepoint_cache() -> list[Path]:
    sharing_url = os.getenv("SHAREPOINT_FOLDER_URL", "").strip().strip("\"'")
    if not sharing_url:
        raise ValueError("Set SHAREPOINT_FOLDER_URL to a SharePoint folder sharing link in .env")
    token = graph_token()
    encoded_share = requests.utils.quote(share_token(sharing_url), safe="!")
    endpoint = (
        f"{GRAPH_ROOT}/shares/{encoded_share}/driveItem"
        "?$select=id,name,folder,file,parentReference"
    )
    folder = graph_get_json(endpoint, token)
    if "folder" not in folder:
        raise ValueError("SHAREPOINT_FOLDER_URL must link to a folder, not an individual file")
    remote_files = list_folder_files(token, folder)
    cache = Path(os.getenv("SHAREPOINT_CACHE_DIR", "datasets/sharepoint_cache"))
    if not cache.is_absolute():
        cache = ROOT / cache
    cache = cache.resolve()
    staging = cache.with_name(cache.name + ".download_stage")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    staged_files: list[tuple[Path, Path]] = []
    drive_id = folder["parentReference"]["driveId"]
    for item, relative in remote_files:
        staged_path = staging / relative
        staged_path.parent.mkdir(parents=True, exist_ok=True)
        download_url = f"{GRAPH_ROOT}/drives/{drive_id}/items/{item['id']}/content"
        staged_path.write_bytes(graph_get_bytes(download_url, token))
        staged_files.append((staged_path, cache / relative))

    # Only modify the live cache after every remote file has been listed and downloaded.
    cache.mkdir(parents=True, exist_ok=True)
    expected = {destination.resolve() for _, destination in staged_files}
    for staged_path, destination in staged_files:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".download_tmp")
        shutil.copyfile(staged_path, temporary)
        temporary.replace(destination)
    for existing in cache.rglob("*"):
        if existing.is_file() and existing.suffix.lower() in SUPPORTED_EXTENSIONS and existing.resolve() not in expected:
            existing.unlink()
    shutil.rmtree(staging)
    LOGGER.info("Fetched %d SharePoint data file(s)", len(staged_files))
    return sorted(
        path.resolve()
        for path in cache.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def clean_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def load_table(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path, sep=None, engine="python", dtype=object)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(path, dtype=object)
    raise ValueError(f"Unsupported source type {suffix!r}: {path}")


def rows_from_file(path: Path) -> dict[str, dict[str, Any]]:
    table = load_table(path)
    rows = [
        {str(column): clean_value(value) for column, value in raw.items()}
        for raw in table.to_dict(orient="records")
    ]
    configured_id = os.getenv("CSV_ID_COLUMN", "").strip()
    columns = {str(column).casefold(): column for column in table.columns}
    id_column = columns.get(configured_id.casefold()) if configured_id else None
    if configured_id and id_column is None:
        raise ValueError(f"CSV_ID_COLUMN={configured_id!r} is missing from {path.name}")
    if id_column is None:
        for candidate in ("id", "record_id", "row_id", "movie_name", "title"):
            possible = columns.get(candidate)
            if possible and all(row.get(str(possible)) not in (None, "") for row in rows):
                values = [str(row[str(possible)]).strip() for row in rows]
                if len(values) == len(set(values)):
                    id_column = str(possible)
                    break

    result: dict[str, dict[str, Any]] = {}
    for row_number, row in enumerate(rows, start=1):
        fields = [
            f"{column}: {value}"
            for column, value in row.items()
            if value is not None and str(value).strip()
        ]
        if not fields:
            continue
        if id_column:
            row_key = str(row[id_column]).strip()
            if not row_key:
                raise ValueError(f"Blank {id_column!r} at row {row_number} in {path}")
        else:
            # Without a stable ID, changed rows are treated as deletion + addition.
            # The content hash remains deterministic across runs and row ordering.
            row_key = hashlib.sha256(canonical_json(row).encode("utf-8")).hexdigest()
        if row_key in result:
            raise ValueError(
                f"Duplicate row key {row_key!r} in {path}; set CSV_ID_COLUMN to a unique column"
            )
        title = next(
            (str(row[key]) for key in ("Movie_Name", "title", "Title") if row.get(key)),
            f"{path.stem} row {row_number}",
        )
        text = "\n".join(fields)
        result[row_key] = {
            "fingerprint": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "title": title,
            "raw_text": text,
        }
    return result


def source_uri(path: Path) -> str:
    # Match the file URI used by the existing local-file ingestion workflow.
    return path.as_uri()


def row_vector_ids(source_key: str, row_key: str, chunk_count: int) -> list[str]:
    namespace = uuid5(NAMESPACE_URL, source_key + "\0" + row_key)
    return [str(uuid5(namespace, str(index))) for index in range(chunk_count)]


def remove_row(store: Chroma, source_key: str, row_key: str) -> None:
    found = store.get(where={"source_file": source_key, "row_id": row_key})
    if found.get("ids"):
        store.delete(ids=found["ids"])


def remove_legacy_source(store: Chroma, path: Path) -> None:
    # One-time migration: the old ingester stored only a source URL and random IDs.
    old = store.get(where={"source": source_uri(path)})
    if old.get("ids"):
        store.delete(ids=old["ids"])
        LOGGER.info("Replaced %d legacy vector(s) for %s", len(old["ids"]), path.name)


def write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def sync_once() -> None:
    sharepoint_enabled = os.getenv("ENABLE_SHAREPOINT_SYNC", "false").strip().lower() in {
        "1", "true", "yes", "on"
    }
    paths = configured_paths()
    if sharepoint_enabled:
        paths = refresh_sharepoint_cache()
        if os.getenv("LOCAL_FILES", "").strip():
            paths.extend(configured_paths())
        paths = sorted(set(paths))
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Configured source file not found: {path}")

    manifest_path = Path(os.getenv("CSV_SYNC_MANIFEST", "datasets/csv_sync_manifest.json"))
    if not manifest_path.is_absolute():
        manifest_path = ROOT / manifest_path
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        previous = {"sources": {}}

    current_sources: dict[str, dict[str, dict[str, Any]]] = {}
    for path in paths:
        current_sources[str(path)] = rows_from_file(path)

    database = os.getenv("DATABASE_LOCATION")
    collection = os.getenv("COLLECTION_NAME")
    embedding_model = os.getenv("EMBEDDING_MODEL")
    if not all((database, collection, embedding_model)):
        raise ValueError("Set DATABASE_LOCATION, COLLECTION_NAME, and EMBEDDING_MODEL in .env")
    store = Chroma(
        collection_name=collection,
        embedding_function=OllamaEmbeddings(model=embedding_model),
        persist_directory=str((ROOT / database).resolve()) if not Path(database).is_absolute() else database,
    )

    old_sources: dict[str, Any] = previous.get("sources", {})
    added = updated = deleted = unchanged = 0
    for source_key in sorted(set(old_sources) | set(current_sources)):
        path = Path(source_key)
        before = old_sources.get(source_key, {})
        after = current_sources.get(source_key, {})
        removed_keys = set(before) - set(after)
        changed_keys = {
            key for key in set(before) & set(after)
            if before[key]["fingerprint"] != after[key]["fingerprint"]
        }
        new_keys = set(after) - set(before)

        # Migrate old rows on the first successful sync of each source.
        if source_key not in old_sources and source_key in current_sources:
            remove_legacy_source(store, path)

        for row_key in sorted(removed_keys | changed_keys):
            remove_row(store, source_key, row_key)
        for row_key in sorted(changed_keys | new_keys):
            row = after[row_key]
            docs = SPLITTER.create_documents(
                [row["raw_text"]],
                metadatas=[{
                    "source": source_uri(path),
                    "source_file": source_key,
                    "row_id": row_key,
                    "title": row["title"],
                }],
            )
            if docs:
                store.add_documents(
                    documents=docs,
                    ids=row_vector_ids(source_key, row_key, len(docs)),
                )

        if not after and before:
            # The source was removed from LOCAL_FILES; clear its remaining indexed rows.
            found = store.get(where={"source_file": source_key})
            if found.get("ids"):
                store.delete(ids=found["ids"])
        added += len(new_keys)
        updated += len(changed_keys)
        deleted += len(removed_keys)
        unchanged += len(set(before) & set(after) - changed_keys)

    manifest_sources = {
        source: {row_id: {"fingerprint": row["fingerprint"]} for row_id, row in rows.items()}
        for source, rows in current_sources.items()
    }
    write_manifest(manifest_path, {"version": 1, "sources": manifest_sources})
    LOGGER.info(
        "Sync complete: %d added, %d updated, %d deleted, %d unchanged; %d source file(s)",
        added, updated, deleted, unchanged, len(current_sources),
    )


def parse_schedule(value: str) -> datetime_time:
    try:
        return datetime.strptime(value.strip(), "%H:%M").time()
    except ValueError as exc:
        raise ValueError("CSV_SYNC_TIME must use 24-hour HH:MM format, for example 02:30") from exc


def scheduled_loop() -> None:
    run_at = parse_schedule(os.getenv("CSV_SYNC_TIME", "02:00"))
    retry_minutes = max(1, int(os.getenv("CSV_SYNC_RETRY_MINUTES", "5")))
    LOGGER.info("Daily sync time is %s local time; running startup catch-up sync", run_at.strftime("%H:%M"))
    while True:
        try:
            sync_once()
            break
        except Exception:
            LOGGER.exception("Startup sync failed; retrying in %d minute(s)", retry_minutes)
            time.sleep(retry_minutes * 60)
    while True:
        now = datetime.now().astimezone()
        next_run = datetime.combine(now.date(), run_at, tzinfo=now.tzinfo)
        if next_run <= now:
            next_run += timedelta(days=1)
        delay = max(1, (next_run - now).total_seconds())
        LOGGER.info("Next scheduled sync at %s", next_run.strftime("%Y-%m-%d %H:%M %Z"))
        time.sleep(delay)
        while True:
            try:
                sync_once()
                break
            except Exception:
                LOGGER.exception("Scheduled sync failed; retrying in %d minute(s)", retry_minutes)
                time.sleep(retry_minutes * 60)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch configured source data and incrementally sync it to Chroma."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="run one sync now and exit")
    mode.add_argument("--schedule", action="store_true", help="run at CSV_SYNC_TIME every day (default)")
    args = parser.parse_args()
    try:
        with single_runner():
            if args.once:
                sync_once()
            else:
                scheduled_loop()
    except KeyboardInterrupt:
        LOGGER.info("Stopped")


if __name__ == "__main__":
    main()
