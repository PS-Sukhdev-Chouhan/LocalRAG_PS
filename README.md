# LocalRAG_PS

A local retrieval-augmented generation (RAG) demo. The project can collect source content, split and embed it with Ollama, store the vectors in Chroma, and answer questions through a Streamlit chatbot.

## What is included

- `1_scraping_wikipedia.py` — collects data through Bright Data in `web` mode, or delegates to the local-file loader in `local` mode.
- `1_scraping_wikipedia_free.py` — loads CSV/Excel files in local mode or fetches Wikipedia articles using the keywords in `keywords.xlsx` in web mode. It writes JSON Lines to `datasets/data.txt` (or the configured dataset folder).
- `2_chunking_embedding_ingestion.py` — reads that JSONL file, splits records into chunks, embeds them, and stores them in Chroma.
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
LOCAL_FILES=testData/Hindi Movies Scraping Test Data.csv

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
| `DATA_SOURCE` | `local` or `web`. Defaults to `web` when omitted. |
| `LOCAL_FILES` | Local CSV/Excel file paths, separated by semicolons. Used when `DATA_SOURCE=local`. |
| `BRIGHTDATA_API_KEY` | Bright Data bearer token; required by `1_scraping_wikipedia.py` in web mode. |
| `SNAPSHOT_STORAGE_FILE` | File used to save/read the Bright Data snapshot ID in web mode. |

`keywords.xlsx` is used by the web scraping scripts and must contain `Keyword` and `Pages` columns. The Bright Data workflow also expects `BRIGHTDATA_API_KEY`, `SNAPSHOT_STORAGE_FILE`, and `DATASET_STORAGE_FOLDER` to be set.

## Run the local-data workflow

From the project root, with Ollama running and `.env` configured for `DATA_SOURCE=local`, run the free scraper directly:

```powershell
python 1_scraping_wikipedia_free.py
python 2_chunking_embedding_ingestion.py
streamlit run 3_chatbot.py
```

The scraper converts each non-empty CSV/Excel row to a JSONL record containing `url`, `title`, and `raw_text`. Supported input types are `.csv`, `.xls`, and `.xlsx`. `LOCAL_FILES` can contain more than one path, separated by semicolons.

The ingestion script **deletes the existing `DATABASE_LOCATION` directory before creating the vector store**. Running it rebuilds the database from the current `datasets/data.txt`; back up the directory first if its contents matter.

## Update a CSV and validate the results

When you edit the current CSV, the workflow reloads it on the next scraper run. If you add another CSV or move the file, update `LOCAL_FILES` in `.env` first. Keep `DATA_SOURCE=local`.

From the project root, stop the chatbot if it is running, then run these steps in order:

```powershell
# Convert the CSV rows into datasets/data.txt
python 1_scraping_wikipedia_free.py

# Rebuild the Chroma database from the updated data
python 2_chunking_embedding_ingestion.py

# Search for a known item in the updated data
python example_retriever.py "Who starred in Jawan?"

# Start the chatbot against the rebuilt database
streamlit run 3_chatbot.py
```

To validate the update:

1. Confirm the scraper reports that it saved records to `datasets/data.txt` (or the folder set by `DATASET_STORAGE_FOLDER`). You can open that JSONL file and check that the edited or added row appears.
2. Check that ingestion completes without errors. It prints each source URL as it processes the records.
3. Search for a specific changed or newly added record with `example_retriever.py`. Confirm the expected content and CSV source appear near the top of the results.
4. Ask the chatbot about the same record and confirm the answer matches the CSV and includes its source. Restart the chatbot after ingestion so it uses the rebuilt database.

The ingestion step recreates the **entire** Chroma database; it does not update only the changed CSV rows. Back up the existing database first if you need to preserve it.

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
