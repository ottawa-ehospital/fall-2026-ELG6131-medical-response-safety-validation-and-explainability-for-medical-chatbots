"""
load_mecddi.py - one-time loader: MecDDI download files -> rag_data.db (SQLite).

Put ALL the MecDDI CSVs you downloaded in one folder, then run (from the backend folder):
    python load_mecddi.py "C:\\RAG Database\\MecDDI"

Files are recognised by their columns, not their names:
  * general information  (Drug_ID, Drug_Name, Synonymous, ...)   -> drug names
  * interaction pairs    (A_Drug_ID, B_Drug_ID, no category)      -> pairs MecDDI lists as interacting
  * mechanism files      (A_Drug_ID, B_Drug_ID, Mechanism_Category) -> why a pair interacts (category only)
Any number of mechanism files can be in the folder; load as many of the 7 as you downloaded.
"""
import csv
import sqlite3
import sys
from collections import Counter
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "rag_data.db"


def read_csv(path):
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        return header, list(reader)


def ordered(a, b):
    """Pairs are stored once, with the smaller id first, so (A,B) and (B,A) are the same row."""
    return (a, b) if a <= b else (b, a)


def main(folder):
    folder = Path(folder)
    if not folder.is_dir():
        print(f"Folder not found: {folder}")
        sys.exit(1)

    drugs, pairs, mech = {}, set(), set()
    per_category = Counter()

    for path in sorted(folder.glob("*.csv")):
        header, rows = read_csv(path)
        cols = set(header)
        if {"Drug_ID", "Drug_Name", "Synonymous"} <= cols:
            for r in rows:
                if r["Drug_ID"] and r["Drug_Name"]:
                    drugs[r["Drug_ID"].strip()] = r["Drug_Name"].strip()
            print(f"general information: {path.name} ({len(rows)} drugs)")
        elif {"A_Drug_ID", "B_Drug_ID", "Mechanism_Category"} <= cols:
            n = 0
            for r in rows:
                a, b, cat = r["A_Drug_ID"].strip(), r["B_Drug_ID"].strip(), r["Mechanism_Category"].strip()
                if a and b and cat and a != b:
                    x, y = ordered(a, b)
                    if (x, y, cat) not in mech:
                        mech.add((x, y, cat))
                        per_category[cat] += 1
                        n += 1
            print(f"mechanism file:      {path.name} ({n} pairs)")
        elif {"A_Drug_ID", "B_Drug_ID"} <= cols:
            for r in rows:
                a, b = r["A_Drug_ID"].strip(), r["B_Drug_ID"].strip()
                if a and b and a != b:
                    pairs.add(ordered(a, b))
            print(f"interaction pairs:   {path.name} ({len(rows)} rows)")
        else:
            print(f"skipped (columns not recognised): {path.name} -> {header[:6]}")

    if not drugs or not pairs:
        print("Need the general information file AND the interaction pair file in the folder. Nothing written.")
        sys.exit(1)

    # a pair that has a mechanism file entry is an interacting pair even if the pair file omitted it
    pairs |= {(x, y) for x, y, _ in mech}

    con = sqlite3.connect(DB_PATH)
    for t in ("mecddi_drug", "mecddi_pair", "mecddi_mechanism"):
        con.execute(f"DROP TABLE IF EXISTS {t}")
    con.execute("CREATE TABLE mecddi_drug (drug_id TEXT PRIMARY KEY, name TEXT, name_lc TEXT)")
    con.execute("CREATE TABLE mecddi_pair (a_id TEXT, b_id TEXT, PRIMARY KEY (a_id, b_id))")
    con.execute("CREATE TABLE mecddi_mechanism (a_id TEXT, b_id TEXT, category TEXT, PRIMARY KEY (a_id, b_id, category))")
    con.executemany("INSERT INTO mecddi_drug VALUES (?,?,?)", [(i, n, n.lower()) for i, n in drugs.items()])
    con.executemany("INSERT INTO mecddi_pair VALUES (?,?)", sorted(pairs))
    con.executemany("INSERT INTO mecddi_mechanism VALUES (?,?,?)", sorted(mech))
    con.execute("CREATE INDEX idx_mecddi_drug_name ON mecddi_drug(name_lc)")
    con.commit()
    con.close()

    print(f"\nLoaded {len(drugs)} drugs, {len(pairs)} interacting pairs, {len(mech)} mechanism entries into {DB_PATH}")
    for cat, n in per_category.most_common():
        print(f"  {cat}: {n}")
    if len(per_category) < 7:
        print(f"Note: {len(per_category)} of 7 mechanism categories loaded. Add the other mechanism CSVs to the folder and run again.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1])