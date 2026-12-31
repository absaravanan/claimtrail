from services import document_processor


def test_ensure_indexable_content_rejects_empty_text():
    try:
        document_processor._ensure_indexable_content(
            "",
            filename="empty.pdf",
        )
    except document_processor.EmptyDocumentContentError as exc:
        assert "No textual content could be extracted" in str(exc)
    else:
        raise AssertionError("Expected EmptyDocumentContentError")


def test_ensure_indexable_content_accepts_non_empty_text():
    document_processor._ensure_indexable_content(
        "The assembly includes a detachable cutting head.",
        filename="assembly-notes.md",
    )
