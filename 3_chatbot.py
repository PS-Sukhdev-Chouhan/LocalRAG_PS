# import basics
import os
from pathlib import PureWindowsPath
from urllib.parse import unquote, urlparse
from dotenv import load_dotenv

# import streamlit
import streamlit as st

# import langchain
from langchain_chroma import Chroma
from langchain_ollama import OllamaEmbeddings
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

# Read model, Chroma, and provider settings from the project-root .env file.
load_dotenv()  

# The same embedding model must have been used when the documents were added
# to Chroma; it converts each incoming question into a searchable vector.

embeddings = OllamaEmbeddings(
    model=os.getenv("EMBEDDING_MODEL"),
)

# Connect to the persistent collection populated by the ingestion/sync scripts.

vector_store = Chroma(
    collection_name=os.getenv("COLLECTION_NAME"),
    embedding_function=embeddings,
    persist_directory=os.getenv("DATABASE_LOCATION"), 
)


# Build the answer-generation model selected by CHAT_MODEL and MODEL_PROVIDER.

llm = init_chat_model(
    os.getenv("CHAT_MODEL"),
    model_provider=os.getenv("MODEL_PROVIDER"),
    temperature=0
)

       


# The retrieved chunks are inserted as context; prior turns and the new question
# are passed separately so the model can use conversation history as well.
answer_prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a helpful assistant answering questions about the supplied context. "
            "Use only the context to answer. Write a concise, readable answer in plain text; "
            "do not return JSON, code, or tool-call text. If the context does not contain "
            'the answer, say "I don\'t know" and do not provide a source. Cite each factual '
            "answer with the source label shown in the context.\n\n"
            "Retrieved context:\n{context}",
        ),
        MessagesPlaceholder(variable_name="chat_history"),
        ("human", "{input}"),
    ]
)

def answer_question(question, chat_history):
    """Search Chroma for context and generate a grounded answer with source labels."""
    # similarity_search embeds the question and returns the two closest chunks.
    retrieved_docs = vector_store.similarity_search(question, k=2)
    if not retrieved_docs:
        return "I don't know."

    # Show concise file names for local-file URIs; keep web URLs intact.
    def source_label(source):
        parsed = urlparse(source)
        if parsed.scheme.lower() == "file":
            return PureWindowsPath(unquote(parsed.path)).name
        if "://" not in source:
            return PureWindowsPath(source).name
        return source

    # Keep source labels alongside chunk text so the answer can cite its evidence.
    context_parts = []
    sources = dict.fromkeys(
        source_label(doc.metadata["source"])
        for doc in retrieved_docs
        if doc.metadata.get("source")
    )
    for doc in retrieved_docs:
        source = doc.metadata.get("source")
        label = source_label(source) if source else "Unknown"
        context_parts.append(
            f"Source: {label}\nContent: {doc.page_content}"
        )
    context = "\n\n".join(context_parts)
    # Format the system instructions, prior turns, retrieved context, and question,
    # then send that complete message list to the configured chat model.
    response = llm.invoke(
        answer_prompt.format_messages(
            input=question,
            chat_history=chat_history,
            context=context,
        )
    )
    answer = response.content.strip()
    # Append source labels unless the model says the indexed context lacks an answer.
    if answer.lower().rstrip(".") != "i don't know":
        if sources:
            answer += "\n\n" + "\n".join(f"Source: {source}" for source in sources)
    return answer

# initiating streamlit app
st.set_page_config(page_title="Local RAG Chatbot", page_icon="🦜")
st.title("🦜 Local RAG Chatbot")

# Streamlit reruns this script after UI events; session_state preserves this
# conversation across those reruns for the current browser session.
if "messages" not in st.session_state:
    st.session_state.messages = []

# Re-render saved turns first so earlier messages remain visible after reruns.
for message in st.session_state.messages:
    if isinstance(message, HumanMessage):
        with st.chat_message("user"):
            st.markdown(message.content)
    elif isinstance(message, AIMessage):
        with st.chat_message("assistant"):
            st.markdown(message.content)


# This widget returns the submitted prompt, or None while the user is still typing.
user_question = st.chat_input("How are you?")


# did the user submit a prompt?
if user_question:

    # Display the prompt immediately and snapshot previous turns for this answer.
    with st.chat_message("user"):
        st.markdown(user_question)

        chat_history = list(st.session_state.messages)
        st.session_state.messages.append(HumanMessage(user_question))


    # Route the prompt into retrieval, prompt construction, and LLM generation.
    ai_message = answer_question(user_question, chat_history)

    # Render and save the answer; the next Streamlit rerun will replay both turns.
    with st.chat_message("assistant"):
        st.markdown(ai_message)

        st.session_state.messages.append(AIMessage(ai_message))

