"""The shared SDK validates PDFs while preserving historical image attachments."""

import pytest

from tests.receipt_images import jpeg, pdf, png, webp
from whab.domain.errors import StoreError
from whab.plugins import receipt_media_type


# Generated PDF bytes can differ between workers. Keep test IDs stable for sharding.
@pytest.mark.parametrize("raw,media_type", [
    pytest.param(jpeg(), "image/jpeg", id="jpeg"),
    pytest.param(png(), "image/png", id="png"),
    pytest.param(pdf(), "application/pdf", id="pdf"),
    pytest.param(pdf(encrypted=True), "application/pdf", id="encrypted-pdf"),
    pytest.param(webp(), "image/webp", id="legacy-webp"),
])
def test_shared_receipt_types_include_valid_pdf_and_legacy_webp(raw, media_type):
    assert receipt_media_type(raw) == media_type


@pytest.mark.parametrize("raw", [
    pytest.param(b"%PDF-1.7\n%%EOF", id="empty"),
    pytest.param(pdf()[:-8], id="truncated"),
    pytest.param(pdf()+b"<html>bad</html>", id="trailing-data"),
    pytest.param(b"%PDF-1.7\nnot a document\n%%EOF", id="malformed"),
    pytest.param(b"%PDF-1.7\n"+b"x"*(5*1024*1024), id="oversized"),
])
def test_malformed_and_oversized_pdf_are_rejected(raw):
    with pytest.raises(StoreError, match="receipt"):
        receipt_media_type(raw)
