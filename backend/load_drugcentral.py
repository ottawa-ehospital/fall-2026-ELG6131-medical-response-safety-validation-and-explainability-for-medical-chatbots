"""
load_drugcentral.py - one-time loader: DrugCentral drug-target TSV -> rag_data.db (SQLite).

Usage (from the backend folder, venv active):
    python load_drugcentral.py path\\to\\drug.target.interaction.tsv.gz

Only mechanism-of-action rows are kept (MOA = 1) so the chat gets the drug's main targets
rather than hundreds of off-target assay results.
"""
import csv
import gzip
import sqlite3
import sys
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "rag_data.db"
REQUIRED = ["DRUG_NAME", "TARGET_NAME"]          # must exist in the file
OPTIONAL = ["TARGET_CLASS", "GENE", "ACTION_TYPE"]


def main(path: str):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        header = reader.fieldnames or []
        missing = [c for c in REQUIRED if c not in header]
        if missing:
            print(f"Missing columns {missing}. The file's columns are:\n{header}")
            print("Edit REQUIRED/OPTIONAL at the top of this script to match, then run again.")
            sys.exit(1)
        has_moa = "MOA" in header
        rows, seen = [], set()
        for r in reader:
            if has_moa and (r.get("MOA") or "").strip() != "1":
                continue
            name = (r["DRUG_NAME"] or "").strip()
            target = (r["TARGET_NAME"] or "").strip()
            if not name or not target:
                continue
            rec = (name.lower(), name, target,
                   (r.get("TARGET_CLASS") or "").strip(),
                   (r.get("GENE") or "").strip(),
                   (r.get("ACTION_TYPE") or "").strip())
            if rec not in seen:
                seen.add(rec)
                rows.append(rec)

    con = sqlite3.connect(DB_PATH)
    con.execute("DROP TABLE IF EXISTS dc_target")
    con.execute(
        "CREATE TABLE dc_target (drug_lc TEXT, drug_name TEXT, target_name TEXT, "
        "target_class TEXT, gene TEXT, action_type TEXT)"
    )
    con.executemany("INSERT INTO dc_target VALUES (?,?,?,?,?,?)", rows)
    con.execute("CREATE INDEX idx_dc_drug ON dc_target(drug_lc)")
    con.commit()
    con.close()
    print(f"Loaded {len(rows)} rows into {DB_PATH} (MOA filter {'on' if has_moa else 'off - no MOA column'}).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1])