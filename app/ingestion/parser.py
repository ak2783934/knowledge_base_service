import csv
import io
import logging
from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF

logger = logging.getLogger(__name__)

SCANNED_TEXT_THRESHOLD = 50
OCR_RENDER_SCALE = 2.0

_SUPPORTED_EXTENSIONS = {".pdf", ".csv", ".xlsx", ".xls"}
_CSV_ROWS_PER_PAGE = 50


@dataclass
class ParsedPage:
    page_number: int  # 1-indexed
    text: str
    is_ocr: bool
    char_count: int


# ── PDF parser ────────────────────────────────────────────────────────────────

class DocumentParser:
    """
    Per-page hybrid parser: PyMuPDF for digital text, Tesseract fallback for
    scanned pages. A single PDF with mixed pages is handled correctly.
    """

    def parse(self, file_bytes: bytes) -> list[ParsedPage]:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        pages: list[ParsedPage] = []
        try:
            for idx in range(doc.page_count):
                page = doc[idx]
                text = page.get_text().strip()
                is_ocr = False

                if len(text) < SCANNED_TEXT_THRESHOLD:
                    logger.debug(
                        "Page %d: sparse text (%d chars), falling back to OCR",
                        idx + 1, len(text),
                    )
                    text = self._ocr_page(page)
                    is_ocr = True

                pages.append(
                    ParsedPage(
                        page_number=idx + 1,
                        text=text,
                        is_ocr=is_ocr,
                        char_count=len(text),
                    )
                )
        finally:
            doc.close()

        scanned_count = sum(1 for p in pages if p.is_ocr)
        logger.info("Parsed %d pages (%d via OCR)", len(pages), scanned_count)
        return pages

    def _ocr_page(self, page: fitz.Page) -> str:
        try:
            import pytesseract
            from PIL import Image
        except ImportError as e:
            raise RuntimeError(
                "pytesseract and Pillow are required for scanned PDF support."
            ) from e

        try:
            mat = fitz.Matrix(OCR_RENDER_SCALE, OCR_RENDER_SCALE)
            pix = page.get_pixmap(matrix=mat)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            return pytesseract.image_to_string(img, lang="eng").strip()
        except Exception as e:
            logger.warning("OCR failed on page %d: %s", page.number + 1, e)
            return ""


# ── CSV parser ────────────────────────────────────────────────────────────────

class CSVParser:
    """
    Converts CSV rows into text pages for LLM extraction.
    Each page contains up to _CSV_ROWS_PER_PAGE rows formatted as
    key: value pairs so the extractor can reason about them naturally.
    """

    def parse(self, file_bytes: bytes) -> list[ParsedPage]:
        text = file_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)
        if not rows:
            logger.warning("CSV file contains no data rows")
            return []

        pages: list[ParsedPage] = []
        page_num = 0
        for i in range(0, len(rows), _CSV_ROWS_PER_PAGE):
            page_num += 1
            chunk = rows[i : i + _CSV_ROWS_PER_PAGE]
            lines: list[str] = []
            for j, row in enumerate(chunk):
                lines.append(f"[Row {i + j + 1}]")
                for key, value in row.items():
                    if value and str(value).strip():
                        lines.append(f"  {key}: {value}")
                lines.append("")
            page_text = "\n".join(lines).strip()
            pages.append(
                ParsedPage(
                    page_number=page_num,
                    text=page_text,
                    is_ocr=False,
                    char_count=len(page_text),
                )
            )

        logger.info("Parsed CSV: %d rows → %d pages", len(rows), len(pages))
        return pages


# ── XLSX parser ───────────────────────────────────────────────────────────────

class XLSXParser:
    """
    Converts each Excel sheet into text pages, one page per _CSV_ROWS_PER_PAGE rows.
    Multiple sheets are concatenated in sheet order.
    """

    def parse(self, file_bytes: bytes) -> list[ParsedPage]:
        try:
            import openpyxl
        except ImportError as e:
            raise RuntimeError("openpyxl is required for XLSX ingestion.") from e

        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
        pages: list[ParsedPage] = []
        page_num = 0

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            all_rows = list(ws.iter_rows(values_only=True))
            if not all_rows:
                continue

            headers = [str(h) if h is not None else f"col_{i}"
                       for i, h in enumerate(all_rows[0])]
            data_rows = all_rows[1:]

            for i in range(0, len(data_rows), _CSV_ROWS_PER_PAGE):
                page_num += 1
                chunk = data_rows[i : i + _CSV_ROWS_PER_PAGE]
                lines = [f"Sheet: {sheet_name}"]
                for j, row in enumerate(chunk):
                    lines.append(f"[Row {i + j + 1}]")
                    for header, value in zip(headers, row):
                        if value is not None and str(value).strip():
                            lines.append(f"  {header}: {value}")
                    lines.append("")

                page_text = "\n".join(lines).strip()
                pages.append(
                    ParsedPage(
                        page_number=page_num,
                        text=page_text,
                        is_ocr=False,
                        char_count=len(page_text),
                    )
                )

        wb.close()
        logger.info("Parsed XLSX: %d sheet(s) → %d pages", len(wb.sheetnames), len(pages))
        return pages


# ── Factory ───────────────────────────────────────────────────────────────────

def get_parser(filename: str) -> DocumentParser | CSVParser | XLSXParser:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return DocumentParser()
    if ext == ".csv":
        return CSVParser()
    if ext in (".xlsx", ".xls"):
        return XLSXParser()
    raise ValueError(
        f"Unsupported file type '{ext}'. Supported: {', '.join(_SUPPORTED_EXTENSIONS)}"
    )


def is_supported(filename: str) -> bool:
    return Path(filename).suffix.lower() in _SUPPORTED_EXTENSIONS
