"""
Generate synthetic legal seed documents for the Knowledge Base Service demo.

Produces 10 files in data/seed/:
  - 6 digital PDFs  (PyMuPDF can extract text directly)
  - 2 scanned PDFs  (image-only, forces OCR path)
  - 1 CSV           (case index spreadsheet)
  - 1 XLSX          (party registry)

Usage (run from repo root):
    pip install fpdf2 openpyxl Pillow
    python scripts/generate_seed_data.py
"""

from __future__ import annotations

import csv
import io
import os
import sys
import tempfile
from pathlib import Path

OUT_DIR = Path(__file__).parent.parent / "data" / "seed"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _font(size: int = 24):
    """Return a PIL ImageFont, preferring a system TTF with the given size."""
    from PIL import ImageFont
    candidates = [
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            pass
    return ImageFont.load_default()


def _scanned_page_bytes(text: str, width: int = 2480, height: int = 3508) -> bytes:
    """Render text as a JPEG image (A4 @ 300 DPI). Tesseract reads this."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = _font(32)

    x, y = 150, 150
    line_h = 48

    for paragraph in text.split("\n"):
        if not paragraph.strip():
            y += line_h // 2
            continue
        words = paragraph.split()
        line = ""
        for word in words:
            test = f"{line} {word}".strip()
            try:
                bbox = draw.textbbox((0, 0), test, font=font)
                w = bbox[2] - bbox[0]
            except AttributeError:  # older Pillow
                w = len(test) * 18
            if w > width - 300 and line:
                draw.text((x, y), line, fill="black", font=font)
                y += line_h
                line = word
            else:
                line = test
        if line:
            draw.text((x, y), line, fill="black", font=font)
            y += line_h

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _make_scanned_pdf(pages: list[str], out_path: Path) -> None:
    """Create a PDF where every page is a JPEG image (no text layer)."""
    from fpdf import FPDF

    pdf = FPDF()
    tmp_files: list[str] = []
    try:
        for page_text in pages:
            jpg = _scanned_page_bytes(page_text)
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
                f.write(jpg)
                tmp_files.append(f.name)
            pdf.add_page()
            pdf.image(tmp_files[-1], x=0, y=0, w=210, h=297)
        pdf.output(str(out_path))
    finally:
        for p in tmp_files:
            try:
                os.unlink(p)
            except OSError:
                pass


def _make_digital_pdf(content: str, out_path: Path, title: str = "") -> None:
    """Create a standard digital PDF with selectable text."""
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    # Explicit usable width — avoids multi_cell(0) width-calculation bugs
    # across different fpdf2 versions.
    w = pdf.w - 2 * 20  # A4 width (210mm) minus 20mm left+right margins

    if title:
        pdf.set_font("helvetica", "B", 16)
        pdf.set_x(20)
        pdf.multi_cell(w, 10, title)
        pdf.ln(4)

    pdf.set_font("helvetica", size=11)
    for paragraph in content.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        for line in paragraph.split("\n"):
            line = line.strip()
            if not line:
                pdf.ln(3)
                continue
            pdf.set_x(20)
            if line.isupper() and len(line) > 3:
                pdf.set_font("helvetica", "B", 12)
                pdf.multi_cell(w, 8, line)
                pdf.set_font("helvetica", size=11)
            else:
                pdf.multi_cell(w, 7, line)
        pdf.ln(3)

    pdf.output(str(out_path))


# ── Document content ──────────────────────────────────────────────────────────

DOCUMENTS: list[dict] = [

    # ── Digital PDFs ──────────────────────────────────────────────────────────

    {
        "filename": "smith_v_jones_2024.pdf",
        "kind": "digital",
        "title": "Case File: Smith v. Jones",
        "content": """\
SUPERIOR COURT OF CALIFORNIA, LOS ANGELES COUNTY

FILE INFORMATION
File Number: FILE-2024-001
File Title: Smith v. Jones Civil Matter
Court: Superior Court of California, Los Angeles County
Filing Date: 2024-01-15
Document Type: case file

CASE INFORMATION
Case Number: C-2024-001
Case Title: Smith v. Jones
Case Type: civil
Status: dismissed
Judge: Judge Sarah Miller
Filing Date: 2024-01-15
Disposition Date: 2024-06-30

PARTIES

Party Name: John Smith
Party Type: plaintiff
Attorney: Baker and Associates
Contact Email: jsmith@example.com

Party Name: Jane Jones
Party Type: defendant
Attorney: Clark Law Firm
Contact Email: jjones@example.com

CASE NOTES

Note Date: 2024-01-15
Note Author: Court Clerk
Note Type: administrative
Note Text: Initial complaint filed by plaintiff John Smith alleging breach of contract.

Note Date: 2024-04-01
Note Author: Judge Sarah Miller
Note Type: proceeding
Note Text: Discovery phase complete. All parties have submitted required documentation.

Note Date: 2024-06-30
Note Author: Court Clerk
Note Type: disposition
Note Text: Case dismissed following settlement agreement reached between parties. No further proceedings required.
""",
    },

    {
        "filename": "doe_v_state_2024.pdf",
        "kind": "digital",
        "title": "Case File: Doe v. State",
        "content": """\
SUPERIOR COURT OF CALIFORNIA, SACRAMENTO COUNTY

FILE INFORMATION
File Number: FILE-2024-002
File Title: People v. Doe Criminal Matter
Court: Superior Court of California, Sacramento County
Filing Date: 2024-02-20
Document Type: case file

CASE INFORMATION
Case Number: C-2024-002
Case Title: Doe v. State
Case Type: criminal
Status: pending
Judge: Judge Michael Torres
Filing Date: 2024-02-20

PARTIES

Party Name: John Doe
Party Type: defendant
Attorney: Public Defender Office
Contact Email: pdoffice@saccourt.gov

Party Name: State of California
Party Type: plaintiff
Attorney: DA Williams
Contact Email: dawilliams@sacda.gov

CASE NOTES

Note Date: 2024-02-25
Note Author: Court Clerk
Note Type: administrative
Note Text: Arraignment scheduled for March 1, 2024.

Note Date: 2024-03-01
Note Author: Judge Michael Torres
Note Type: proceeding
Note Text: Plea of not guilty entered by defendant John Doe. Preliminary hearing set for April 15, 2024.

Note Date: 2024-04-15
Note Author: Court Clerk
Note Type: proceeding
Note Text: Preliminary hearing continued to May 20, 2024 at request of defense counsel.
""",
    },

    {
        "filename": "techcorp_merger_2024.pdf",
        "kind": "digital",
        "title": "Case File: TechCorp Merger Review",
        "content": """\
UNITED STATES DISTRICT COURT, NORTHERN DISTRICT OF CALIFORNIA

FILE INFORMATION
File Number: FILE-2024-003
File Title: TechCorp Inc Merger Application
Court: United States District Court, Northern District of California
Filing Date: 2024-03-10
Document Type: corporate filing

CASE INFORMATION
Case Number: C-2024-003
Case Title: TechCorp Merger Review
Case Type: corporate
Status: completed
Judge: Judge Patricia Chen
Filing Date: 2024-03-10
Disposition Date: 2024-09-15

PARTIES

Party Name: TechCorp Inc
Party Type: petitioner
Attorney: Morrison LLP
Contact Email: techcorp@morrisonllp.com

Party Name: RegulatoryCo
Party Type: respondent
Attorney: State Attorney General Office
Contact Email: ag@state.gov

CASE NOTES

Note Date: 2024-03-10
Note Author: Court Clerk
Note Type: administrative
Note Text: Merger application received from TechCorp Inc for proposed acquisition of InnovateTech Ltd.

Note Date: 2024-04-01
Note Author: Judge Patricia Chen
Note Type: proceeding
Note Text: Antitrust review initiated. Market analysis ordered from independent experts.

Note Date: 2024-07-22
Note Author: Expert Panel
Note Type: proceeding
Note Text: Market analysis report submitted. Panel found no significant competitive harm with proposed conditions.

Note Date: 2024-09-15
Note Author: Judge Patricia Chen
Note Type: disposition
Note Text: Merger approved with conditions. TechCorp Inc must divest three product lines within 18 months.
""",
    },

    {
        "filename": "riverside_property_2023.pdf",
        "kind": "digital",
        "title": "Case File: Riverside Property Dispute",
        "content": """\
SUPERIOR COURT OF CALIFORNIA, RIVERSIDE COUNTY

FILE INFORMATION
File Number: FILE-2023-015
File Title: Riverside Property Dispute
Court: Superior Court of California, Riverside County
Filing Date: 2023-07-22
Document Type: case file

CASE INFORMATION
Case Number: C-2023-015
Case Title: Riverside Property Dispute
Case Type: civil
Status: settled
Judge: Judge Robert Kim
Filing Date: 2023-07-22
Disposition Date: 2023-12-10

PARTIES

Party Name: Green Development LLC
Party Type: plaintiff
Attorney: Harrison and Co
Contact Email: contact@harrisonco.com

Party Name: City of Riverside
Party Type: defendant
Attorney: City Counsel Office
Contact Email: counsel@riverside.gov

CASE NOTES

Note Date: 2023-07-22
Note Author: Court Clerk
Note Type: administrative
Note Text: Complaint filed alleging zoning violation related to commercial development on disputed parcel 14-B.

Note Date: 2023-10-05
Note Author: Judge Robert Kim
Note Type: proceeding
Note Text: Mediation ordered after failed settlement conference. Professional mediator appointed.

Note Date: 2023-12-10
Note Author: Mediator Office
Note Type: disposition
Note Text: Settlement agreement signed. City of Riverside to purchase disputed land at appraised value of 1.2 million dollars. Case closed.
""",
    },

    {
        "filename": "henderson_custody_2024.pdf",
        "kind": "digital",
        "title": "Case File: Henderson Custody Dispute",
        "content": """\
SUPERIOR COURT OF CALIFORNIA, ORANGE COUNTY
FAMILY LAW DIVISION

FILE INFORMATION
File Number: FILE-2024-007
File Title: Henderson Custody Matter
Court: Superior Court of California, Orange County
Filing Date: 2024-04-05
Document Type: case file

CASE INFORMATION
Case Number: C-2024-007
Case Title: Henderson Custody Dispute
Case Type: family
Status: pending
Judge: Judge Lisa Park
Filing Date: 2024-04-05

PARTIES

Party Name: David Henderson
Party Type: petitioner
Attorney: Family Law Associates
Contact Email: dhenderson@email.com

Party Name: Maria Henderson
Party Type: respondent
Attorney: Gonzalez Law Group
Contact Email: mhenderson@email.com

CASE NOTES

Note Date: 2024-04-05
Note Author: Court Clerk
Note Type: administrative
Note Text: Custody petition filed by David Henderson seeking primary physical custody of two minor children.

Note Date: 2024-04-20
Note Author: Judge Lisa Park
Note Type: proceeding
Note Text: Temporary custody order issued granting equal parenting time pending final hearing.

Note Date: 2024-06-15
Note Author: Mediator Office
Note Type: proceeding
Note Text: First mediation session completed. Parties unable to reach agreement. Second session scheduled for August 2024.
""",
    },

    {
        "filename": "warren_appeals_2023.pdf",
        "kind": "digital",
        "title": "Case File: Warren v. State Appeal",
        "content": """\
COURT OF APPEAL, SECOND APPELLATE DISTRICT, STATE OF CALIFORNIA

FILE INFORMATION
File Number: FILE-2023-041
File Title: Warren v. State Criminal Appeal
Court: Court of Appeal, Second Appellate District
Filing Date: 2023-09-01
Document Type: appellate filing

CASE INFORMATION
Case Number: A-2023-041
Case Title: Warren v. State
Case Type: appeals
Status: completed
Judge: Judge Margaret Davis
Filing Date: 2023-09-01
Disposition Date: 2024-02-28

PARTIES

Party Name: Robert Warren
Party Type: appellant
Attorney: Liberty Law Firm
Contact Email: rwarren@libertylawfirm.com

Party Name: State of California
Party Type: appellee
Attorney: Attorney General Office
Contact Email: ag@doj.ca.gov

CASE NOTES

Note Date: 2023-09-01
Note Author: Court Clerk
Note Type: administrative
Note Text: Notice of appeal filed challenging conviction in lower court case CR-2022-318. Grounds: ineffective assistance of counsel and insufficient evidence.

Note Date: 2024-01-15
Note Author: Court Clerk
Note Type: proceeding
Note Text: Oral arguments held before three-judge panel. Both parties presented 30-minute arguments.

Note Date: 2024-02-28
Note Author: Judge Margaret Davis
Note Type: disposition
Note Text: Appeal denied. Original verdict upheld. Panel found no reversible error in trial court proceedings.
""",
    },

    # ── Scanned PDFs ──────────────────────────────────────────────────────────

    {
        "filename": "estate_probate_1998.pdf",
        "kind": "scanned",
        "pages": [
            """\
PROBATE COURT OF COOK COUNTY, ILLINOIS

FILE INFORMATION
File Number: FILE-1998-023
File Title: Estate of Eleanor Whitfield
Court: Probate Court of Cook County Illinois
Filing Date: 1998-03-15
Document Type: probate filing

CASE INFORMATION
Case Number: P-1998-023
Case Title: Estate of Eleanor Whitfield
Case Type: probate
Status: completed
Judge: Judge Harold Brown
Filing Date: 1998-03-15
Disposition Date: 1999-01-20

PARTIES

Party Name: Thomas Whitfield
Party Type: executor
Attorney: Estate Law Partners
Contact Email: estatepartners@law.com
""",
            """\
CASE NOTES - Estate of Eleanor Whitfield

Note Date: 1998-03-15
Note Author: Court Clerk
Note Type: administrative
Note Text: Probate petition filed by Thomas Whitfield as named executor in decedent will dated 1995-11-30.

Note Date: 1998-06-01
Note Author: Estate Appraiser
Note Type: proceeding
Note Text: Estate assets valued at 2.4 million dollars. Primary assets include residential property and investment portfolio.

Note Date: 1998-09-15
Note Author: Judge Harold Brown
Note Type: proceeding
Note Text: All creditor claims resolved. Final accounting submitted and approved.

Note Date: 1999-01-20
Note Author: Judge Harold Brown
Note Type: disposition
Note Text: Final distribution order signed. Estate distributed to beneficiaries per terms of will. Probate closed.
""",
        ],
    },

    {
        "filename": "metro_bankruptcy_2022.pdf",
        "kind": "scanned",
        "pages": [
            """\
UNITED STATES BANKRUPTCY COURT
EASTERN DISTRICT OF NEW YORK

FILE INFORMATION
File Number: FILE-2022-089
File Title: Metro Retail Corp Chapter 11
Court: United States Bankruptcy Court Eastern District of New York
Filing Date: 2022-08-14
Document Type: bankruptcy filing

CASE INFORMATION
Case Number: B-2022-089
Case Title: Metro Retail Corp Bankruptcy
Case Type: bankruptcy
Status: completed
Judge: Judge Sandra Collins
Filing Date: 2022-08-14
Disposition Date: 2023-03-31
""",
            """\
PARTIES - Metro Retail Corp Bankruptcy

Party Name: Metro Retail Corp
Party Type: debtor
Attorney: Restructuring Partners LLP
Contact Email: metroretail@restructuringpartners.com

Party Name: Bank of Commerce
Party Type: creditor
Attorney: Financial Law Group
Contact Email: bankofcommerce@financiallawgroup.com

CASE NOTES

Note Date: 2022-08-14
Note Author: Court Clerk
Note Type: administrative
Note Text: Chapter 11 voluntary petition filed by Metro Retail Corp listing 340 million dollars in liabilities.

Note Date: 2022-11-30
Note Author: Restructuring Partners LLP
Note Type: proceeding
Note Text: Reorganization plan submitted proposing store closures and debt restructuring over 36 months.

Note Date: 2023-01-15
Note Author: Judge Sandra Collins
Note Type: proceeding
Note Text: Reorganization plan confirmed after creditor vote. Bank of Commerce approved plan with modifications.

Note Date: 2023-03-31
Note Author: Judge Sandra Collins
Note Type: disposition
Note Text: Discharge granted. Metro Retail Corp emerges from Chapter 11 with restructured debt obligations.
""",
        ],
    },
]

# ── CSV: case index ───────────────────────────────────────────────────────────

CSV_ROWS = [
    {
        "case_number": "C-2024-008",
        "case_title": "Nguyen v. Pacific Insurance",
        "case_type": "civil",
        "status": "pending",
        "judge": "Judge Alan Foster",
        "filing_date": "2024-05-12",
        "court": "Superior Court of California, San Diego County",
    },
    {
        "case_number": "C-2024-009",
        "case_title": "Lopez Construction Dispute",
        "case_type": "civil",
        "status": "dismissed",
        "judge": "Judge Alan Foster",
        "filing_date": "2024-06-03",
        "court": "Superior Court of California, San Diego County",
    },
    {
        "case_number": "C-2024-010",
        "case_title": "State v. Martinez",
        "case_type": "criminal",
        "status": "pending",
        "judge": "Judge Rachel Huang",
        "filing_date": "2024-06-18",
        "court": "Superior Court of California, Fresno County",
    },
    {
        "case_number": "C-2024-011",
        "case_title": "Walker Employment Dispute",
        "case_type": "civil",
        "status": "settled",
        "judge": "Judge Rachel Huang",
        "filing_date": "2024-07-01",
        "court": "Superior Court of California, Fresno County",
    },
    {
        "case_number": "C-2024-012",
        "case_title": "Park v. City of Oakland",
        "case_type": "civil",
        "status": "pending",
        "judge": "Judge Daniel Brooks",
        "filing_date": "2024-08-19",
        "court": "Superior Court of California, Alameda County",
    },
]

# ── XLSX: party registry ──────────────────────────────────────────────────────

XLSX_ROWS = [
    ("C-2024-008", "Aaron Nguyen",         "plaintiff",  "Chen & Partners",        "anguyen@email.com"),
    ("C-2024-008", "Pacific Insurance Co", "defendant",  "Thornton Law Group",     "legal@pacins.com"),
    ("C-2024-009", "Lopez Construction",   "plaintiff",  "Rodriguez Legal",        "lopezcon@email.com"),
    ("C-2024-009", "Westside Developers",  "defendant",  "Grant & Weiss",          "legal@westsidedev.com"),
    ("C-2024-010", "Carlos Martinez",      "defendant",  "Public Defender Office", "pdoffice@fresno.gov"),
    ("C-2024-010", "State of California",  "plaintiff",  "DA Patel",               "dapatel@fresnoDA.gov"),
    ("C-2024-011", "Emma Walker",          "plaintiff",  "Workers Rights Law",     "ewalker@email.com"),
    ("C-2024-011", "Fresno Tech Corp",     "defendant",  "Corporate Defense LLP",  "legal@fresnotech.com"),
    ("C-2024-012", "James Park",           "plaintiff",  "Civil Rights Advocates", "jpark@email.com"),
    ("C-2024-012", "City of Oakland",      "defendant",  "City Attorney Office",   "cityatty@oakland.gov"),
]


# ── Generation ────────────────────────────────────────────────────────────────

def generate() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    try:
        from fpdf import FPDF  # noqa: F401
    except ImportError:
        print("ERROR: fpdf2 not installed. Run: pip install fpdf2")
        sys.exit(1)

    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        print("ERROR: Pillow not installed. Run: pip install Pillow")
        sys.exit(1)

    try:
        import openpyxl  # noqa: F401
    except ImportError:
        print("ERROR: openpyxl not installed. Run: pip install openpyxl")
        sys.exit(1)

    # PDFs
    for doc in DOCUMENTS:
        out = OUT_DIR / doc["filename"]
        if doc["kind"] == "digital":
            _make_digital_pdf(doc["content"], out, title=doc["title"])
            print(f"  [digital] {out.name}")
        else:
            _make_scanned_pdf(doc["pages"], out)
            print(f"  [scanned] {out.name}")

    # CSV
    csv_path = OUT_DIR / "case_index_q3_2024.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(CSV_ROWS[0].keys()))
        writer.writeheader()
        writer.writerows(CSV_ROWS)
    print(f"  [csv]     {csv_path.name}")

    # XLSX
    xlsx_path = OUT_DIR / "party_registry_2024.xlsx"
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Parties"
    ws.append(["case_number", "party_name", "party_type", "attorney", "contact_email"])
    for row in XLSX_ROWS:
        ws.append(list(row))
    wb.save(str(xlsx_path))
    print(f"  [xlsx]    {xlsx_path.name}")

    print(f"\nGenerated {len(DOCUMENTS) + 2} files in {OUT_DIR}")
    print("\nNext steps:")
    print("  1. docker compose up --build")
    print("  2. bash scripts/pull_models.sh")
    print("  3. docker compose exec api alembic upgrade head")
    print("  4. Load schema: python scripts/load_schema.py domain_schemas/legal_demo.json")
    print("  5. Ingest all seed docs:")
    print("     for f in data/seed/*; do")
    print('       curl -sX POST http://localhost:8000/api/v1/domains/legal/ingest \\')
    print('            -F "file=@$f"; echo; done')
    print("  6. Index: curl -X POST http://localhost:8000/api/v1/domains/legal/index")
    print("  7. Eval:  python eval/run_eval.py")


if __name__ == "__main__":
    generate()
