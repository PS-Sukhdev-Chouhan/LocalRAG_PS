# LocalRAG_PS

A local retrieval-augmented generation (RAG) demo. The project can collect source content, split and embed it with Ollama, store the vectors in Chroma, and answer questions through a Streamlit chatbot.

## What is included

- `1_scraping_wikipedia.py` — collects data through Bright Data in `web` mode, or delegates to the local-file loader in `local` mode.
- `1_scraping_wikipedia_free.py` — loads CSV/Excel files in local mode or fetches Wikipedia articles using the keywords in `keywords.xlsx` in web mode. It writes JSON Lines to `datasets/data.txt` (or the configured dataset folder).
- `2_chunking_embedding_ingestion.py` — reads that JSONL file, splits records into chunks, embeds them, and stores them in Chroma.
- `csv_sync.py` — fetches SharePoint files or reads local files, incrementally reconciles them into Chroma, and can run daily on a schedule.
- `3_chatbot.py` — Streamlit chatbot with a retrieval tool and chat history.
- `example_retriever.py` — command-line vector search example.
- `example_chunking.py`, `example_embedding.py` — standalone LangChain examples.
- `testData/Hindi Movies Scraping Test Data.csv` — sample local data.

## Requirements

- Python 3.10 or newer.
- [Ollama](https://ollama.com/) installed and running locally. The configured embedding model and chat model must be available to Ollama. For example:

  ```powershell
  ollama pull nomic-embed-text
  ollama pull llama3.1
  ```

- A Bright Data API key only if using Bright Data web scraping.

The pinned Python packages are in `requirements.txt`. On Windows, create and activate a virtual environment, then install them:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation, run the virtual environment's executables directly, for example `.\venv\Scripts\python.exe` or `.\venv\Scripts\streamlit.exe`.

## Configuration

Create a `.env` file in the project root. Do not commit this file or put credentials in source code. The repository's `.gitignore` excludes `.env`, `venv/`, `datasets/`, and `chroma_db/`.

Example for the included local CSV and an Ollama chat model:

```dotenv
EMBEDDING_MODEL=nomic-embed-text
CHAT_MODEL=llama3.1
MODEL_PROVIDER=ollama

DATABASE_LOCATION=./chroma_db
COLLECTION_NAME=localrag
DATASET_STORAGE_FOLDER=./datasets/

DATA_SOURCE=local
LOCAL_FILES=testData
ENABLE_SHAREPOINT_SYNC=false
SHAREPOINT_TENANT_ID=
SHAREPOINT_CLIENT_ID=
SHAREPOINT_CLIENT_SECRET=
SHAREPOINT_FOLDER_URL=
SHAREPOINT_CACHE_DIR=./datasets/sharepoint_cache
CSV_SYNC_TIME=02:00

# Used only by the Bright Data workflow:
BRIGHTDATA_API_KEY=
SNAPSHOT_STORAGE_FILE=./snapshot.txt
```

Settings:

| Variable | Purpose |
| --- | --- |
| `EMBEDDING_MODEL` | Ollama model used to embed documents and search queries. Use the same model for ingestion and retrieval. |
| `CHAT_MODEL` | Chat model name accepted by the selected LangChain provider. |
| `MODEL_PROVIDER` | LangChain chat model provider, such as `ollama`. |
| `DATABASE_LOCATION` | Directory where Chroma persists its database. |
| `COLLECTION_NAME` | Chroma collection to use. Keep it consistent for ingestion and chatbot/retriever. |
| `DATASET_STORAGE_FOLDER` | Directory for scraper output. Include a trailing slash or backslash; the ingestion script appends `data.txt` directly. |
| `DATA_SOURCE` | `local` or `web` for the scraper workflows. The CSV sync uses `ENABLE_SHAREPOINT_SYNC` to select its source. |
| `LOCAL_FILES` | Local CSV/Excel paths, directories, or glob patterns separated by semicolons. Directories are scanned recursively and are used by `csv_sync.py` when SharePoint sync is disabled; they are also included when SharePoint sync is enabled. |
| `CSV_SYNC_TIME` | Daily sync time in local 24-hour `HH:MM` format. Defaults to `02:00`. |
| `CSV_SYNC_RETRY_MINUTES` | Minutes to wait before retrying a failed scheduled sync. Defaults to `5`. |
| `CSV_SYNC_MANIFEST` | Path to the saved row fingerprints used to detect additions, edits, and deletions. |
| `CSV_SYNC_LOG_FILE` | Append-only log file for sync results and failures. Defaults to `csv_sync.log`. |
| `CSV_ID_COLUMN` | Optional unique key column shared by the configured files. If unset, the sync tries `id`, `record_id`, `row_id`, `movie_name`, or `title`, then falls back to a content hash. |
| `SHAREPOINT_TENANT_ID` | Microsoft Entra tenant ID or verified tenant domain for app-only Graph authentication. |
| `SHAREPOINT_CLIENT_ID` | Application (client) ID of the Entra app registration. |
| `SHAREPOINT_CLIENT_SECRET` | Client secret for that app registration. Keep it in the ignored `.env` file. |
| `SHAREPOINT_FOLDER_URL` | SharePoint folder sharing URL. The sync recursively fetches CSV, XLS, and XLSX files from it. |
| `SHAREPOINT_CACHE_DIR` | Private local cache for downloaded source files. Defaults to `datasets/sharepoint_cache`. |
| `ENABLE_SHAREPOINT_SYNC` | Set to `true` to fetch SharePoint files during `csv_sync.py`; defaults to `false`, which syncs local `LOCAL_FILES` only. |
| `BRIGHTDATA_API_KEY` | Bright Data bearer token; required by `1_scraping_wikipedia.py` in web mode. |
| `SNAPSHOT_STORAGE_FILE` | File used to save/read the Bright Data snapshot ID in web mode. |

`keywords.xlsx` is used by the web scraping scripts and must contain `Keyword` and `Pages` columns. The Bright Data workflow also expects `BRIGHTDATA_API_KEY`, `SNAPSHOT_STORAGE_FILE`, and `DATASET_STORAGE_FOLDER` to be set.

### SharePoint access setup

Register an application in Microsoft Entra ID, add the Microsoft Graph **application** permission `Files.ReadWrite.All`, and grant tenant admin consent. Microsoft Graph currently requires this application permission for resolving sharing links through its Shares API. The sync code only lists and downloads files; it does not write to SharePoint. Microsoft documents the [client credentials flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow) and the [Shares API permissions and sharing-link encoding](https://learn.microsoft.com/en-us/graph/api/shares-get?view=graph-rest-1.0). Put the app's tenant ID, client ID, client secret, and the SharePoint folder sharing URL in the corresponding `.env` variables above. Do not paste secrets into source files or commit `.env`.

## Run the local-data workflow

From the project root, with Ollama running and `.env` configured with `ENABLE_SHAREPOINT_SYNC=true`, run a one-time SharePoint fetch and incremental sync:

```powershell
python csv_sync.py --once
streamlit run 3_chatbot.py
```

When `ENABLE_SHAREPOINT_SYNC=true`, each sync downloads CSV, XLS, and XLSX files recursively from `SHAREPOINT_FOLDER_URL` into `SHAREPOINT_CACHE_DIR`, then compares row fingerprints with `CSV_SYNC_MANIFEST`. Local sources in `LOCAL_FILES` are included too. New rows are added, changed rows replaced, and deleted rows or files removed from the existing Chroma collection. It does not clear the database. Set the flag to `false` to sync only local `LOCAL_FILES`; this is the default.

The manifest is written only after all Chroma updates complete. Deterministic vector IDs make a retry safe after a partial failure. A lock prevents concurrent sync processes. Failed scheduled runs retry after `CSV_SYNC_RETRY_MINUTES` until successful.

## Run automatic daily synchronization

Set `CSV_SYNC_TIME` in `.env` to the desired local time, then start the scheduler from the project root:

```powershell
python csv_sync.py
```

The scheduler syncs immediately at startup to catch changes made while it was stopped, then repeats once per day at `CSV_SYNC_TIME`. It fetches SharePoint only when `ENABLE_SHAREPOINT_SYNC=true`. Leave this process running for scheduled runs. To start it automatically after a Windows restart, create a Windows Task Scheduler task that runs `python csv_sync.py` at logon/startup with the project root as its working directory.

To sync on demand from another terminal:

```powershell
python csv_sync.py --once
```

Use `CSV_ID_COLUMN` to name a column whose values uniquely identify rows in every configured file. The included sample uses `Movie_Name`. The sync also auto-detects common ID/title column names. If no unique key is available, it uses a hash of the row contents, so an edit is processed as a deletion plus an addition. Rows with an explicit or auto-detected ID must have non-empty, unique keys.

After a successful sync, `python example_retriever.py "your query"` can search the updated collection. The Streamlit chatbot reads the same Chroma collection, so it does not need to be restarted after a sync.

## Run the Bright Data workflow

1. Set `DATA_SOURCE=web`, configure the Bright Data key and snapshot path in `.env`, and ensure `keywords.xlsx` has `Keyword` and `Pages` columns.
2. Run `python 1_scraping_wikipedia.py`. When no snapshot ID file exists, the script starts a dataset snapshot and saves its ID.
3. Run the script again later to check snapshot progress. When it is ready, the script downloads the data to `DATASET_STORAGE_FOLDER/data.txt`.
4. Run `python 2_chunking_embedding_ingestion.py`, then start the chatbot with `streamlit run 3_chatbot.py`.

The Bright Data script removes existing files in `DATASET_STORAGE_FOLDER` when checking a saved snapshot. Keep unrelated files out of that directory.

The direct Wikipedia script can also be used without Bright Data: set `DATA_SOURCE=web` and run `python 1_scraping_wikipedia_free.py`. It reads search terms and page limits from `keywords.xlsx` and writes the resulting article records to the configured dataset folder.

## Chatbot and retrieval examples

Start the UI:

```powershell
streamlit run 3_chatbot.py
```

Search the vector store from the terminal. The query is optional; without it, the example uses `what is langchain`:

```powershell
python example_retriever.py "Who starred in Jawan?"
```

The retriever returns the top five similar chunks with their source metadata. Retrieval ranks by embedding similarity, so results depend on the indexed data, query, and embedding model.

## Data and troubleshooting

- Run commands from the project root so `.env`, `keywords.xlsx`, and relative `LOCAL_FILES` paths resolve as expected.
- Confirm Ollama is running and that the names in `EMBEDDING_MODEL` and `CHAT_MODEL` match models available to it.
- If the scraper reports no local files, check `DATA_SOURCE`, `LOCAL_FILES`, and that each path exists relative to the project root.
- If ingestion cannot find `data.txt`, confirm the scraper completed and `DATASET_STORAGE_FOLDER` includes a trailing path separator.
- If retrieval gives unexpected results, confirm data was ingested into the same Chroma directory and collection used by the chatbot, and that the embedding model is consistent.
- To use a non-Ollama chat provider, install its LangChain provider package in addition to `requirements.txt` and set `MODEL_PROVIDER` and `CHAT_MODEL` accordingly.

## Security

Keep API keys in `.env`; never commit `.env`, credentials, generated datasets, or the local vector database. Review `.gitignore` before adding generated or private data to Git.
