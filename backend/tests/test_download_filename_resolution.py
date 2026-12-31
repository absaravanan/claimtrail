import endpoints.assets as assets
import tools.misc as misc


def test_resolve_download_filename_prefers_content_disposition():
    filename, source = misc._resolve_download_filename(
        file_url=(
            "https://example.com/file-stores/download/1470/error-report.zip"
        ),
        requested_filename=None,
        content_disposition='attachment; filename="browser_export.xlsx"',
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )

    assert filename == "browser_export.xlsx"
    assert source == "content_disposition"


def test_resolve_download_filename_renames_zip_url_to_xlsx_when_header_missing():
    filename, source = misc._resolve_download_filename(
        file_url=(
            "https://example.com/file-stores/download/1470/error-report.zip"
        ),
        requested_filename=None,
        content_disposition=None,
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )

    assert filename == "error-report.xlsx"
    assert source == "url"


def test_unique_download_path_appends_timestamp_preserving_extension(
    monkeypatch,
    tmp_path,
):
    existing_file = tmp_path / "error-report.xlsx"
    existing_file.write_bytes(b"existing")

    monkeypatch.setattr(misc.time, "time", lambda: 1774098948.447)

    dest_path, filename = misc._unique_download_path(
        str(tmp_path),
        "error-report.xlsx",
    )

    assert filename == "error-report_1774098948447.xlsx"
    assert (
        dest_path
        == str(tmp_path / "error-report_1774098948447.xlsx")
    )


def test_content_disposition_value_supports_unicode_filename():
    header = assets._content_disposition_value(
        "Levi’s-Jeans-Marketing-Plan.pdf"
    )

    assert (
        header
        == (
            "attachment; filename=\"Levis-Jeans-Marketing-Plan.pdf\"; "
            "filename*=UTF-8''Levi%E2%80%99s-Jeans-Marketing-Plan.pdf"
        )
    )
    assert header.encode("latin-1")


def test_resolve_download_filename_prefers_rfc5987_filename_star():
    filename, source = misc._resolve_download_filename(
        file_url=(
            "https://example.com/file-stores/download/158/"
            "Levi%E2%80%99s-Jeans-Marketing-Plan.pdf"
        ),
        requested_filename=None,
        content_disposition=(
            "attachment; filename=\"Levis-Jeans-Marketing-Plan.pdf\"; "
            "filename*=UTF-8''Levi%E2%80%99s-Jeans-Marketing-Plan.pdf"
        ),
        content_type="application/pdf",
    )

    assert filename == "Levi’s-Jeans-Marketing-Plan.pdf"
    assert source == "content_disposition"
