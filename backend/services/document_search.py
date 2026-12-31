import logging

from langchain_core.documents import Document
from langchain_core.messages import AIMessage
from langchain_postgres import PGVector
from langgraph.graph import END, START, StateGraph

from cruds.db import engine
from endpoints.schemas import StreamState
from utils.models import cached_embeddings

log = logging.getLogger(__name__)

vector_store = PGVector(
    embeddings=cached_embeddings(),
    collection_name="document_vector_store",
    connection=engine,
    use_jsonb=True,
)


def store_embeddings(
    doc_splits: list[Document],
    document_id: int,
    metadata: dict,
):
    if not doc_splits:
        log.warning(
            "Skipping embedding upsert for document %s because no chunks were produced",
            document_id,
        )
        return

    for doc in doc_splits:
        doc.metadata.update(metadata)

    ids = [
        f"{document_id}_{i}" for i in range(len(doc_splits))
    ]
    vector_store.add_documents(doc_splits, ids=ids)


def delete_embeddings(document_id: int, chunk_count: int):
    ids = [f"{document_id}_{i}" for i in range(chunk_count)]
    vector_store.delete(ids)


def search_similar(query: str, k: int = 20) -> list[Document]:
    return vector_store.similarity_search(query, k=k)


def _similar_documents_node(state: StreamState):
    search_key = ""
    if "question" in state:
        search_key = state["question"].content

    log.info("Document RAG search key: %s", search_key)
    docs = search_similar(search_key)

    sep = "\n\n---\n\n"
    if docs:
        doc_texts = sep.join(d.page_content for d in docs)
        content = (
            "# Context Documents\n\n"
            "The following documents contain relevant information "
            "that may help answer the user's question:\n\n"
            f"{doc_texts}\n\n---\n\n"
            "**Instructions:** Use the above context documents to provide "
            "accurate and relevant information. "
            "If the documents don't contain relevant "
            "information for the user's question, "
            "please indicate this clearly."
        )
    else:
        content = (
            "# Context Documents\n\n"
            "No relevant documents were found in the "
            "knowledge base for this query."
        )

    return {"messages": [AIMessage(content=content)]}


def rag_graph():
    builder = StateGraph(StreamState)
    builder.add_node("similar_documents", _similar_documents_node)
    builder.add_edge(START, "similar_documents")
    builder.add_edge("similar_documents", END)
    return builder.compile()
