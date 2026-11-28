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

# load environment variables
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


###############################   INITIALIZE CHAT MODEL   #######################################################################################################

llm = init_chat_model(
    os.getenv("CHAT_MODEL"),
    model_provider=os.getenv("MODEL_PROVIDER"),
    temperature=0
)

       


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
    """Retrieve relevant chunks, then ask the chat model to answer from them."""
    retrieved_docs = vector_store.similarity_search(question, k=2)
    if not retrieved_docs:
        return "I don't know."

    def source_label(source):
        parsed = urlparse(source)
        if parsed.scheme.lower() == "file":
            return PureWindowsPath(unquote(parsed.path)).name
        if "://" not in source:
            return PureWindowsPath(source).name
        return source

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
    response = llm.invoke(
        answer_prompt.format_messages(
            input=question,
            chat_history=chat_history,
            context=context,
        )
    )
    answer = response.content.strip()
    if answer.lower().rstrip(".") != "i don't know":
        if sources:
            answer += "\n\n" + "\n".join(f"Source: {source}" for source in sources)
    return answer

# initiating streamlit app
st.set_page_config(page_title="Local RAG Chatbot", page_icon="🦜")
st.title("🦜 Local RAG Chatbot")

# initialize chat history
if "messages" not in st.session_state:
    st.session_state.messages = []

# display chat messages from history on app rerun
for message in st.session_state.messages:
    if isinstance(message, HumanMessage):
        with st.chat_message("user"):
            st.markdown(message.content)
    elif isinstance(message, AIMessage):
        with st.chat_message("assistant"):
            st.markdown(message.content)


# create the bar where we can type messages
user_question = st.chat_input("How are you?")


# did the user submit a prompt?
if user_question:

    # add the message from the user (prompt) to the screen with streamlit
    with st.chat_message("user"):
        st.markdown(user_question)

        chat_history = list(st.session_state.messages)
        st.session_state.messages.append(HumanMessage(user_question))


    # invoking the agent
    ai_message = answer_question(user_question, chat_history)

    # adding the response from the llm to the screen (and chat)
    with st.chat_message("assistant"):
        st.markdown(ai_message)

        st.session_state.messages.append(AIMessage(ai_message))

