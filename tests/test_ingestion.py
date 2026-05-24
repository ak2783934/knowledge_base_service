import hashlib
import io
import uuid
from unittest.mock import MagicMock, patch

import pytest

from app.ingestion.parser import DocumentParser, ParsedPage, SCANNED_TEXT_THRESHOLD
from app.ingestion.schema_builder import build_extraction_model, build_list_model, FIELD_TYPE_MAP
from app.ingestion.pipeline import _compute_identity_hash, _topological_order


# ── Parser unit tests (no DB, no LLM) ─────────────────────────────────────────

def _make_minimal_pdf(text: str = "Hello world") -> bytes:
    """Creates a minimal single-page PDF with selectable text using PyMuPDF."""
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), text)
    return doc.tobytes()


def test_parser_extracts_text_from_digital_pdf():
    file_bytes = _make_minimal_pdf("Case number: C-2024-001")
    parser = DocumentParser()
    pages = parser.parse(file_bytes)
    assert len(pages) == 1
    assert "C-2024-001" in pages[0].text
    assert pages[0].is_ocr is False
    assert pages[0].page_number == 1


def test_parser_detects_scanned_page_and_attempts_ocr():
    """A PDF with an image but no selectable text should trigger OCR."""
    import fitz
    doc = fitz.open()
    doc.new_page()  # blank page — no text
    file_bytes = doc.tobytes()

    fake_ocr_text = "Extracted via OCR"
    with patch("pytesseract.image_to_string", return_value=fake_ocr_text):
        with patch("PIL.Image.frombytes", return_value=MagicMock()):
            parser = DocumentParser()
            pages = parser.parse(file_bytes)

    assert pages[0].is_ocr is True


def test_parser_ocr_failure_returns_empty_string_not_exception():
    """OCR failure on one page must not crash the whole parse."""
    import fitz
    doc = fitz.open()
    doc.new_page()
    file_bytes = doc.tobytes()

    with patch("pytesseract.image_to_string", side_effect=RuntimeError("tesseract not found")):
        with patch("PIL.Image.frombytes", return_value=MagicMock()):
            parser = DocumentParser()
            pages = parser.parse(file_bytes)

    assert pages[0].text == ""  # graceful degradation
    assert pages[0].is_ocr is True


def test_parser_page_numbers_are_one_indexed():
    import fitz
    doc = fitz.open()
    for _ in range(3):
        page = doc.new_page()
        page.insert_text((50, 72), "page text " * 10)
    file_bytes = doc.tobytes()

    parser = DocumentParser()
    pages = parser.parse(file_bytes)
    assert [p.page_number for p in pages] == [1, 2, 3]


# ── Schema builder unit tests ──────────────────────────────────────────────────

def _make_mock_entity_type(name: str, fields: list[dict]) -> MagicMock:
    et = MagicMock()
    et.name = name
    et.description = f"A mock {name} entity type"
    mock_fields = []
    for f in fields:
        mf = MagicMock()
        mf.name = f["name"]
        mf.field_type = f["field_type"]
        mf.description = f.get("description", f"Description for {f['name']}")
        mf.is_required = f.get("required", False)
        mf.is_identifier = f.get("is_identifier", False)
        mock_fields.append(mf)
    et.field_definitions = mock_fields
    return et


def test_build_extraction_model_required_field():
    et = _make_mock_entity_type("Case", [
        {"name": "case_number", "field_type": "string", "required": True, "is_identifier": True},
    ])
    model = build_extraction_model(et)
    # Required field has no default
    with pytest.raises(Exception):
        model()  # missing required field


def test_build_extraction_model_optional_field_defaults_to_none():
    et = _make_mock_entity_type("Case", [
        {"name": "judge", "field_type": "string", "required": False},
    ])
    model = build_extraction_model(et)
    instance = model()
    assert instance.judge is None


def test_build_extraction_model_all_field_types():
    fields = [{"name": t, "field_type": t} for t in FIELD_TYPE_MAP]
    et = _make_mock_entity_type("AllTypes", fields)
    model = build_extraction_model(et)
    assert model is not None


def test_build_list_model_wraps_correctly():
    et = _make_mock_entity_type("Note", [
        {"name": "content", "field_type": "text", "required": True},
    ])
    item_model = build_extraction_model(et)
    list_model = build_list_model(item_model)
    instance = list_model(items=[])
    assert instance.items == []


# ── Pipeline helper unit tests ─────────────────────────────────────────────────

def test_identity_hash_is_deterministic():
    et = _make_mock_entity_type("Case", [
        {"name": "case_number", "field_type": "string", "is_identifier": True},
        {"name": "title", "field_type": "string", "is_identifier": False},
    ])
    data = {"case_number": "C-001", "title": "Smith v Jones"}
    h1 = _compute_identity_hash(data, et)
    h2 = _compute_identity_hash(data, et)
    assert h1 == h2
    assert len(h1) == 64  # SHA-256 hex


def test_identity_hash_excludes_non_identifier_fields():
    et = _make_mock_entity_type("Case", [
        {"name": "case_number", "field_type": "string", "is_identifier": True},
        {"name": "outcome", "field_type": "text", "is_identifier": False},
    ])
    data_a = {"case_number": "C-001", "outcome": "dismissed"}
    data_b = {"case_number": "C-001", "outcome": "settled"}
    # Same case_number → same hash despite different outcome
    assert _compute_identity_hash(data_a, et) == _compute_identity_hash(data_b, et)


def test_identity_hash_none_when_no_identifier_fields():
    et = _make_mock_entity_type("Note", [
        {"name": "content", "field_type": "text", "is_identifier": False},
    ])
    assert _compute_identity_hash({"content": "some text"}, et) is None


def test_topological_order_roots_first():
    def make_et(name, parent_id=None):
        et = MagicMock()
        et.id = uuid.uuid4()
        et.name = name
        et.parent_id = parent_id
        return et

    file_et = make_et("File")
    case_et = make_et("Case", parent_id=file_et.id)
    note_et = make_et("Note", parent_id=case_et.id)

    # Intentionally pass in reverse order
    ordered = _topological_order([note_et, case_et, file_et])
    names = [et.name for et in ordered]
    assert names.index("File") < names.index("Case")
    assert names.index("Case") < names.index("Note")


# ── Idempotency integration test (requires live DB) ───────────────────────────

@pytest.mark.integration
def test_ingest_same_file_twice_is_idempotent(pg_session, mock_llm):
    from app.ingestion.pipeline import IngestionPipeline

    file_bytes = _make_minimal_pdf("Case number: C-2024-001\nJudge: Hon. Smith")
    pipeline = IngestionPipeline(db=pg_session, llm=mock_llm, domain_name="legal")

    sf1 = pipeline.ingest(file_bytes, "test.pdf")
    sf2 = pipeline.ingest(file_bytes, "test.pdf")

    assert sf1.id == sf2.id
    assert sf2.status == "completed"
