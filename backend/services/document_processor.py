import logging
from functools import lru_cache

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from markitdown import MarkItDown
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cruds.db import DocumentRecord
from services.knowledge_mirror import sync_document_to_mirror
from services.document_search import store_embeddings, delete_embeddings
from services.token_credits import extract_token_usage, record_llm_usage
from openai import OpenAI
from settings import OPENAI_MODEL_NAME
from utils.models import openai_compatible_client, use_openrouter


log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_converter() -> MarkItDown:
    return MarkItDown(enable_plugins=False)

_CONTENT_SAMPLE_LIMIT = 4000


class EmptyDocumentContentError(ValueError):
    """Raised when text extraction produces no indexable content."""


class ContentSummary(BaseModel):
    """LLM-extracted metadata for an ingested document."""

    title: str = Field(
        description="Short title describing the document content."
    )
    description: str = Field(
        description=(
            "Description of the document content "
            "in 1-3 sentences."
        )
    )
    tags: list[str] = Field(
        description=(
            "Up to 5 keywords or short phrases "
            "that describe the document content."
        )
    )
    brand_name: str | None = Field(
        default=None,
        description="Brand name mentioned in the document, if any.",
    )


def _extract_metadata(
    text_content: str,
    filename: str,
    *,
    user_id: str | None = None,
    workspace_id: str | None = None,
) -> ContentSummary:
    """Use an LLM structured-output call to derive document metadata."""
    sample = text_content[:_CONTENT_SAMPLE_LIMIT]
    client, model_name = openai_compatible_client(OPENAI_MODEL_NAME)
    completion = client.beta.chat.completions.parse(
        model=model_name,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a document metadata extractor. "
                    "Given a filename and a text excerpt from a document, "
                    "produce a structured summary. "
                    "Return null for brand_name if no specific brand is evident."
                ),
            },
            {
                "role": "user",
                "content": f"Filename: {filename}\n\n{sample}",
            },
        ],
        response_format=ContentSummary,
    )
    usage = extract_token_usage(completion)
    if usage is not None:
        record_llm_usage(
            user_id=user_id,
            workspace_id=workspace_id,
            usage=usage,
            agent_id="document_processor",
            model=model_name,
            provider="openrouter" if use_openrouter() else "openai",
            meta={"source": "document_metadata_extraction"},
        )
    return completion.choices[0].message.parsed


def analyze_content(
    file_path: str,
    filename: str,
    *,
    user_id: str | None = None,
    workspace_id: str | None = None,
) -> tuple[ContentSummary, str]:
    """Convert a file to text and derive metadata via LLM."""
    converter = _get_converter()
    result = converter.convert(file_path)
    text_content = result.text_content
    metadata = _extract_metadata(
        text_content,
        filename,
        user_id=user_id,
        workspace_id=workspace_id,
    )
    return metadata, text_content


def _chunk_text(text_content: str) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        chunk_size=200, chunk_overlap=30
    )
    return splitter.create_documents([text_content])


def _ensure_indexable_content(
    text_content: str,
    *,
    filename: str,
) -> None:
    if not text_content or not text_content.strip():
        raise EmptyDocumentContentError(
            f"No textual content could be extracted from '{filename}'."
        )

    if not _chunk_text(text_content):
        raise EmptyDocumentContentError(
            f"Document '{filename}' produced no indexable text chunks."
        )


def process_document(
    db: Session,
    file_store,
    workspace_id: str,
    user_id: str | None = None,
) -> DocumentRecord:
    """Full pipeline: convert, extract metadata, chunk, embed, persist.

    Returns the newly created ORM record.
    """
    metadata, text_content = analyze_content(
        file_store.location_reference,
        file_store.source_reference,
        user_id=user_id,
        workspace_id=workspace_id,
    )
    _ensure_indexable_content(
        text_content,
        filename=file_store.source_reference,
    )
    doc_splits = _chunk_text(text_content)

    record = DocumentRecord(
        workspace_id=workspace_id,
        file_id=file_store.file_id,
        file_type=file_store.file_type,
        source_file_name=file_store.source_reference,
        title=metadata.title,
        description=metadata.description,
        table_name_synonyms=metadata.tags,
        data_size=len(doc_splits),
        is_active=True,
        meta={},
    )
    db.add(record)
    db.flush()

    embedding_meta = {
        "data_id": record.data_id,
        "workspace_id": workspace_id,
        "file_id": file_store.file_id,
        "title": metadata.title,
    }
    try:
        store_embeddings(doc_splits, record.data_id, embedding_meta)
    except Exception:
        db.rollback()
        raise

    db.commit()
    db.refresh(record)
    mirror_path = sync_document_to_mirror(
        record,
        text_content,
        file_path=file_store.location_reference,
    )
    record.content_output_file = str(mirror_path)
    log.info(
        "Document %s processed (%d chunks)",
        record.data_id, len(doc_splits),
    )
    return record


def reprocess_document(
    db: Session,
    record: DocumentRecord,
    file_store,
    user_id: str | None = None,
) -> DocumentRecord:
    """Re-extract and re-index an existing document."""
    delete_embeddings(record.data_id, record.data_size or 0)

    metadata, text_content = analyze_content(
        file_store.location_reference,
        file_store.source_reference,
        user_id=user_id,
        workspace_id=record.workspace_id,
    )
    _ensure_indexable_content(
        text_content,
        filename=file_store.source_reference,
    )
    doc_splits = _chunk_text(text_content)

    record.title = metadata.title
    record.description = metadata.description
    record.table_name_synonyms = metadata.tags
    record.data_size = len(doc_splits)
    record.source_file_name = file_store.source_reference
    record.file_type = file_store.file_type

    embedding_meta = {
        "data_id": record.data_id,
        "workspace_id": record.workspace_id,
        "file_id": file_store.file_id,
        "title": metadata.title,
    }
    try:
        store_embeddings(doc_splits, record.data_id, embedding_meta)
    except Exception:
        db.rollback()
        raise

    db.commit()
    db.refresh(record)
    mirror_path = sync_document_to_mirror(
        record,
        text_content,
        file_path=file_store.location_reference,
    )
    record.content_output_file = str(mirror_path)
    log.info(
        "Document %s reprocessed (%d chunks)",
        record.data_id, len(doc_splits),
    )
    return record
