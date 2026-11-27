#################################################################################################################################################################
###############################   1.  IMPORTING MODULES AND INITIALIZING VARIABLES   ############################################################################
#################################################################################################################################################################

from dotenv import load_dotenv
import os
import argparse
import pandas as pd
from langchain_chroma import Chroma
from langchain_ollama import OllamaEmbeddings


pd.options.mode.chained_assignment = None

load_dotenv()

###############################   INITIALIZE EMBEDDINGS MODEL  #################################################################################################

embeddings = OllamaEmbeddings(
    model=os.getenv("EMBEDDING_MODEL"),
)

###############################   INITIALIZE CHROMA VECTOR STORE   #############################################################################################

vector_store = Chroma(
    collection_name=os.getenv("COLLECTION_NAME"),
    embedding_function=embeddings,
    persist_directory=os.getenv("DATABASE_LOCATION"), 
)

parser = argparse.ArgumentParser(description="Search the local movie vector store.")
parser.add_argument(
    "query",
    nargs="?",
    default="what is langchain",
    help="Text to search for (default: %(default)s)",
)
query = parser.parse_args().query

results = vector_store.similarity_search(query, k=5)

print(f"Query: {query}\n")
for doc in results:
    print(f"* {doc.page_content} [{doc.metadata}]")
