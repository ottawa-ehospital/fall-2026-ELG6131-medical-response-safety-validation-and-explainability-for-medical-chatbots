"""
ingest_monographs.py - one-time loader: Health Canada product monographs -> rag_data.db (SQLite).

For each drug it:
  1. finds single-ingredient marketed products in your dpd_marketed MySQL database (dpd_drug + dpd_ingred),
  2. downloads the monograph PDF  https://pdf.hres.ca/dpd_pm/<8-digit DRUG_CODE>.PDF  (skips products with no PDF),
  3. extracts the "DRUG INTERACTIONS" section, splits it into short passages,
  4. stores the passages in the monograph_chunk table.

Setup (once, venv active):   pip install pypdf
Usage (from the backend folder):
    python ingest_monographs.py                      # the default list of demo drugs below
    python ingest_monographs.py warfarin ibuprofen   # only these drugs
    python ingest_monographs.py --docs 3 warfarin    # keep up to 3 monographs per drug (default 2)

Needs MYSQL_PASSWORD in backend\\.env (the same one the validator uses) and an internet connection.
Re-running a drug replaces its old passages.
"""
import argparse
import io
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env")

DB_PATH = HERE / "rag_data.db"
MONOGRAPH_URL = "https://pdf.hres.ca/dpd_pm/{code:08d}.PDF"
MAX_DOCS_PER_DRUG = 2          # monographs kept per drug
MAX_CANDIDATES = 25            # products tried per drug before giving up
CHUNK_CHARS = 700              # passage size
MAX_PDF_BYTES = 40_000_000
PAUSE_SECONDS = 0.5            # be polite to the server

# Use the same spelling as your DDInter drug names (case does not matter).
DEFAULT_DRUGS = [
    "Warfarin", "Acetylsalicylic acid", "Ibuprofen", "Naproxen", "Diclofenac", "Acetaminophen",
    "Clopidogrel", "Apixaban", "Rivaroxaban", "Metformin", "Atorvastatin", "Simvastatin",
    "Amlodipine", "Lisinopril", "Ramipril", "Digoxin", "Amiodarone", "Fluconazole",
    "Clarithromycin", "Ciprofloxacin", "Fluoxetine", "Sertraline", "Tramadol", "Methotrexate",
    "Carbamazepine", "Phenytoin", "Lithium", "Omeprazole", "Prednisone", "Levothyroxine",
]

# ---------- section extraction ----------
# The heading is a line by itself: "DRUG INTERACTIONS", "9 DRUG INTERACTIONS" or, in older monographs, "Drug Interactions".
# Lines with anything else on them ("Drug interactions Overview", table-of-contents lines with page numbers) don't match.
SECTION_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s+)?DRUG\s+INTERACTIONS\s*$", re.I)
END_HEADINGS = [
    "ACTION AND CLINICAL PHARMACOLOGY", "DOSAGE AND ADMINISTRATION", "OVERDOSAGE",
    "STORAGE, STABILITY AND DISPOSAL", "STORAGE AND STABILITY", "SPECIAL HANDLING INSTRUCTIONS",
    "DOSAGE FORMS, STRENGTHS, COMPOSITION AND PACKAGING", "DETAILED PHARMACOLOGY", "CLINICAL TRIALS",
    "MICROBIOLOGY", "NON-CLINICAL TOXICOLOGY", "PHARMACEUTICAL INFORMATION", "PHARMACOLOGY",
    "TOXICOLOGY", "WARNINGS AND PRECAUTIONS", "ADVERSE REACTIONS", "CONTRAINDICATIONS", "INDICATIONS",
    "PART II", "PART III", "SUPPORTING PRODUCT MONOGRAPHS", "PATIENT MEDICATION INFORMATION", "REFERENCES",
]
_END_ALT = "|".join(re.escape(h) for h in END_HEADINGS)
# upper-case heading (may have extra words) OR the exact heading in any case, alone on its line
END_RE_UPPER = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s+)?(?:" + _END_ALT + r")\b[^.\d]*$")
END_RE_EXACT = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s+)?(?:" + _END_ALT + r")\s*$", re.I)


def is_end_heading(line: str) -> bool:
    return bool(END_RE_UPPER.match(line) or END_RE_EXACT.match(line))
NOISE_RE = re.compile(r"^(?:page\s+\d+\s+of\s+\d+|\d+)$", re.I)


def pdf_to_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        print("pypdf is not installed. Run:  pip install pypdf")
        sys.exit(1)
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


# names a monograph may use for the drug (besides the name you passed in)
SYNONYMS = {
    "acetylsalicylic acid": ["aspirin", "asa", "acetylsalicylic"],
    "acetaminophen": ["paracetamol"],
}


def is_monograph_of(text: str, drug: str) -> bool:
    """Guard against PDFs that belong to a different product: the drug must be named in the document."""
    low = text.lower()
    variants = [drug.lower()] + SYNONYMS.get(drug.lower(), [])
    total = sum(len(re.findall(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", low)) for v in variants)
    return total >= 5


def first_line(text: str, width: int = 70) -> str:
    for ln in text.splitlines():
        ln = re.sub(r"\s+", " ", ln).strip()
        if ln:
            return ln[:width]
    return ""


def extract_interaction_section(text: str) -> str:
    """Text of the DRUG INTERACTIONS section, or '' if it can't be found."""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not NOISE_RE.match(ln)]
    proper, loose = [], []
    for i, line in enumerate(lines):
        if not SECTION_RE.match(line):
            continue
        body, ended = [], False
        for nxt in lines[i + 1:]:
            if is_end_heading(nxt):
                ended = True
                break
            body.append(nxt)
        joined = " ".join(body).strip()
        (proper if ended and len(joined) >= 200 else loose).append(joined)
    if proper:
        return proper[-1]          # the real section comes after the table of contents
    if loose:
        return max(loose, key=len)[:6000]
    return ""


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list:
    sentences = re.split(r"(?<=[.!?;:])\s+", text.strip())
    chunks, cur = [], ""
    for s in sentences:
        if cur and len(cur) + len(s) + 1 > size:
            chunks.append(cur)
            cur = s
        else:
            cur = (cur + " " + s).strip()
    if cur:
        chunks.append(cur)
    out = []
    for c in chunks:                               # very long unbroken runs (flattened tables)
        while len(c) > size * 2:
            cut = c.rfind(" ", 0, size * 2)
            cut = cut if cut > 0 else size * 2
            out.append(c[:cut].strip())
            c = c[cut:].strip()
        if c:
            out.append(c)
    return out


# MySQL (dpd_marketed) 
def find_products(cur, drug: str) -> list:
    """[(drug_code, brand, din)] single-ingredient human products first; plain match as a fallback."""
    like = drug.upper() + "%"
    for extra in ("AND d.CLASS = 'Human' AND d.NUMBER_OF_AIS = '1'", ""):
        cur.execute(
            "SELECT DISTINCT d.DRUG_CODE, d.BRAND_NAME, d.DRUG_IDENTIFICATION_NUMBER "
            "FROM dpd_drug d JOIN dpd_ingred i ON i.DRUG_CODE = d.DRUG_CODE "
            f"WHERE i.INGREDIENT LIKE %s {extra} ORDER BY d.BRAND_NAME LIMIT {MAX_CANDIDATES}",
            (like,),
        )
        rows = cur.fetchall()
        if rows:
            return rows
    return []


# download + store 
def download_monograph(client, code: int):
    url = MONOGRAPH_URL.format(code=int(code))
    try:
        r = client.get(url)
    except httpx.HTTPError as e:
        print(f"    {url}: {type(e).__name__}")
        return None, url
    if r.status_code != 200 or not r.content.startswith(b"%PDF") or len(r.content) > MAX_PDF_BYTES:
        return None, url               # no monograph on file for this product
    return r.content, url


def init_table(con):
    con.execute(
        "CREATE TABLE IF NOT EXISTS monograph_chunk (drug_lc TEXT, drug_code INTEGER, brand TEXT, din TEXT, "
        "section TEXT, chunk_idx INTEGER, text TEXT, source_url TEXT)"
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_monograph_drug ON monograph_chunk(drug_lc)")


def store_pdf(con, drug: str, data: bytes, url: str, brand: str, din: str, code: int) -> bool:
    """Check the PDF really is this drug's monograph, extract its interactions section, store the passages."""
    text = pdf_to_text(data)
    title = first_line(text)
    if not is_monograph_of(text, drug):
        print(f"    {brand} ({code}): PDF does not look like a {drug} monograph (starts: {title!r}), skipped")
        return False
    section = extract_interaction_section(text)
    if not section:
        print(f"    {brand} ({code}): no DRUG INTERACTIONS section found (starts: {title!r}), skipped")
        return False
    chunks = chunk_text(section)
    con.executemany(
        "INSERT INTO monograph_chunk VALUES (?,?,?,?,?,?,?,?)",
        [(drug.lower(), int(code), brand, din, "DRUG INTERACTIONS", i, c, url) for i, c in enumerate(chunks)],
    )
    con.commit()
    print(f"    stored {brand} (DIN {din}): {len(chunks)} passages | PDF starts: {title!r}")
    return True


def ingest_drug(cur, client, con, drug: str, max_docs: int = MAX_DOCS_PER_DRUG) -> int:
    """Looks products up in dpd_marketed and builds the PDF link from DRUG_CODE.
    WARNING: on your data this link pattern returned other products' monographs, so prefer --urls."""
    products = find_products(cur, drug)
    print(f"{drug}: {len(products)} product(s) in dpd_marketed")
    con.execute("DELETE FROM monograph_chunk WHERE drug_lc = ?", (drug.lower(),))
    stored = 0
    for code, brand, din in products:
        if stored >= max_docs:
            break
        data, url = download_monograph(client, code)
        time.sleep(PAUSE_SECONDS)
        if data is None:
            continue
        if store_pdf(con, drug, data, url, brand, din, code):
            stored += 1
    if stored == 0:
        print(f"    WARNING: nothing stored for {drug}")
    return stored


def ingest_from_urls(path: str, client, con) -> dict:
    """
    Reads a CSV of monograph links you collected from the Health Canada Drug Product Database:
        drug,url[,brand[,din]]        e.g.   Warfarin,https://pdf.hres.ca/dpd_pm/00012345.PDF,COUMADIN,01234567
    Lines starting with # and blank lines are ignored. A drug may appear on several lines.
    """
    import csv

    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.reader(f):
            if not r or not r[0].strip() or r[0].strip().startswith("#") or len(r) < 2:
                continue
            rows.append((r[0].strip(), r[1].strip(), (r[2].strip() if len(r) > 2 else "") or "manual",
                         r[3].strip() if len(r) > 3 else ""))
    summary = {}
    for drug in dict.fromkeys(d for d, _, _, _ in rows):
        con.execute("DELETE FROM monograph_chunk WHERE drug_lc = ?", (drug.lower(),))
        summary[drug] = 0
    for drug, url, brand, din in rows:
        print(f"{drug}: {url}")
        try:
            r = client.get(url)
        except httpx.HTTPError as e:
            print(f"    download failed: {type(e).__name__}")
            continue
        time.sleep(PAUSE_SECONDS)
        if r.status_code != 200 or not r.content.startswith(b"%PDF") or len(r.content) > MAX_PDF_BYTES:
            print(f"    not a PDF (status {r.status_code}), skipped")
            continue
        m = re.search(r"(\d+)\.pdf$", url, re.I)
        code = int(m.group(1)) if m else 0
        if store_pdf(con, drug, r.content, url, brand, din, code):
            summary[drug] += 1
    return summary


def main():
    ap = argparse.ArgumentParser(description="Ingest Health Canada product monographs into rag_data.db")
    ap.add_argument("drugs", nargs="*", help="drug names (default: the built-in demo list)")
    ap.add_argument("--docs", type=int, default=MAX_DOCS_PER_DRUG, help="monographs to keep per drug")
    ap.add_argument("--urls", help="CSV of drug,url[,brand,din] links you collected (recommended; no MySQL needed)")
    args = ap.parse_args()

    if args.urls:
        con = sqlite3.connect(DB_PATH)
        init_table(con)
        try:
            with httpx.Client(
                timeout=60, follow_redirects=True, headers={"User-Agent": "ehealth-medbot-course-project"}
            ) as client:
                summary = ingest_from_urls(args.urls, client, con)
        finally:
            con.close()
        print("\nSummary (monographs stored per drug):")
        for drug, n in summary.items():
            print(f"  {drug}: {n}")
        return

    drugs = args.drugs or DEFAULT_DRUGS

    try:
        import mysql.connector
        conn = mysql.connector.connect(
            host="localhost", user="root", password=os.environ.get("MYSQL_PASSWORD", ""), database="dpd_marketed"
        )
    except Exception as e:
        print(f"Could not connect to MySQL (dpd_marketed): {e}")
        print("Check MYSQL_PASSWORD in backend\\.env and that the MySQL service is running.")
        sys.exit(1)

    con = sqlite3.connect(DB_PATH)
    init_table(con)
    summary = {}
    try:
        with httpx.Client(
            timeout=60, follow_redirects=True, headers={"User-Agent": "ehealth-medbot-course-project"}
        ) as client:
            cur = conn.cursor()
            for drug in drugs:
                summary[drug] = ingest_drug(cur, client, con, drug, args.docs)
    finally:
        con.close()
        conn.close()

    print("\nSummary (monographs stored per drug):")
    for drug, n in summary.items():
        print(f"  {drug}: {n}")
    missing = [d for d, n in summary.items() if n == 0]
    if missing:
        print("No monograph stored for:", ", ".join(missing))


if __name__ == "__main__":
    main()