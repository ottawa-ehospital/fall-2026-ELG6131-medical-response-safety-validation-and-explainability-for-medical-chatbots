"""
ddinter_lookup.py

Looks things up in the ddinter MySQL database from Python.
Uses the same .env file (MYSQL_PASSWORD=...) as risk_assessment.py.
   

IMPORTANT: If pairs are not listed in DDInter, that does not mean they are safe together. It just means DDInter has no information on them.
If interaction is listed in DDInter, but severity is "Unknown", that means the interaction is known but not rated. It does not mean it is safe.
"""

import os
import mysql.connector
from dotenv import load_dotenv

load_dotenv()

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": os.environ.get("MYSQL_PASSWORD", ""),
    "database": "ddinter",
}

# Most serious first, so we can report the worst one if a pair has several
SEVERITY_ORDER = ["Major", "Moderate", "Minor", "Unknown"]

# Synonym / canonical name normalization for DDInter
DDINTER_ALIASES = {
    "ACETYLSALICYLIC": "ACETYLSALICYLIC ACID",
    "ASPIRIN": "ACETYLSALICYLIC ACID",
    "ASA": "ACETYLSALICYLIC ACID",
    "IBOPRUFEEN": "IBUPROFEN",
}

_INTERACTION_CACHE = {}


def _normalize_name(name: str) -> str:
    cleaned = " ".join((name or "").strip().upper().split())
    return DDINTER_ALIASES.get(cleaned, cleaned)


def _candidate_names(name: str) -> list[str]:
    raw = " ".join((name or "").strip().upper().split())
    norm = _normalize_name(raw)
    candidates = []
    for item in (norm, raw):
        if item and item not in candidates:
            candidates.append(item)
    return candidates


def _query_db_pair(cur, a: str, b: str) -> list:
    cur.execute(
        """
        SELECT DISTINCT severity
        FROM ddinter_interactions
        WHERE (UPPER(TRIM(drug_a)) = %s AND UPPER(TRIM(drug_b)) = %s)
           OR (UPPER(TRIM(drug_a)) = %s AND UPPER(TRIM(drug_b)) = %s)
        """,
        (a, b, b, a),
    )
    return [row[0] for row in cur.fetchall()]


def check_interaction(drug_a, drug_b):
    """Look up a drug pair in DDInter. The order of the two names doesn't matter."""
    cand_a = _candidate_names(drug_a)
    cand_b = _candidate_names(drug_b)

    if not cand_a or not cand_b:
        return {
            "status": "not_found",
            "severity": None,
            "note": "Pair not listed in DDInter. This does not mean the drugs are safe together.",
        }

    cache_key = tuple(sorted([cand_a[0], cand_b[0]]))
    if cache_key in _INTERACTION_CACHE:
        return _INTERACTION_CACHE[cache_key]

    found = []
    conn = mysql.connector.connect(**DB_CONFIG)
    try:
        cur = conn.cursor()
        tried = set()
        for a in cand_a:
            for b in cand_b:
                if a == b:
                    continue
                pair_key = tuple(sorted([a, b]))
                if pair_key in tried:
                    continue
                tried.add(pair_key)
                rows = _query_db_pair(cur, a, b)
                if rows:
                    found = rows
                    break
            if found:
                break
    finally:
        conn.close()

    if not found:
        result = {
            "status": "not_found",
            "severity": None,
            "note": "Pair not listed in DDInter. This does not mean the drugs are safe together.",
        }
        _INTERACTION_CACHE[cache_key] = result
        return result

    for level in SEVERITY_ORDER:
        if level in found:
            severity = level
            break
    else:
        severity = found[0]

    if severity == "Unknown":
        note = "Interaction is listed in DDInter, but its severity is not rated."
    else:
        note = f"Interaction is listed in DDInter with severity: {severity}."

    result = {"status": "found", "severity": severity, "note": note}
    _INTERACTION_CACHE[cache_key] = result
    return result


if __name__ == "__main__":
    print("ddinter_lookup.py is running")
    print(check_interaction("Losartan", "Alosetron"))
    print(check_interaction("IBUPROFEN", "ACETYLSALICYLIC"))