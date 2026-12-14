"""
dpd_lookup.py

Looks up drug details in the local Health Canada DPD MySQL database.
Uses the same .env file (MYSQL_PASSWORD=...) as risk_assessment.py.

Try it:
    python3 dpd_lookup.py                   # defaults to TYLENOL
    python3 dpd_lookup.py warfarin          # looks up all strengths of warfarin by brand name
    python3 dpd_lookup.py tylenol 500       # looks up TYLENOL specifically with 500mg strength
    python3 dpd_lookup.py 02242365          # looks up by Drug Identification Number (DIN)
"""

import os
import sys

import pymysql
from dotenv import load_dotenv

load_dotenv()

_conn = None


def get_conn():
    """One shared connection to the dpd_marketed database."""
    global _conn
    if _conn is None:
        _conn = pymysql.connect(
            host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
            user=os.environ.get("MYSQL_USER", "root"),
            password=os.environ["MYSQL_PASSWORD"],
            database=os.environ.get("DPD_DATABASE", "dpd_marketed"),
            charset="utf8mb4",
        )
    else:
        _conn.ping(reconnect=True)
    return _conn

NON_DRUG_WORDS = {
"headache", "water", "sleep", "family", "daily","day", "days", "maximum", "minimum",
"pain", "fever", "cough", "energy", "skin", "hair", "acid", "original", "blood",
"cold", "flu", "sore", "throat", "stomach", "heart", "liver", "kidney",
}

def lookup_drug_details(search_term, target_dosage=None):
    """
    Looks up drug details in the local Health Canada DPD database.

    Supports:
    - DIN searches
    - Brand name searches
    - Warfarin active ingredient searches
    """

    search_term = str(search_term).strip()

    if not search_term:
        return []

    # Normalize dosage (e.g. "5mg" becomes "5")
    if target_dosage:
        target_dosage = str(target_dosage).lower().replace("mg", "").strip()

    # --------------------------------------------------
    # SPECIAL CASE: WARFARIN INGREDIENT SEARCH
    # --------------------------------------------------

    if search_term.upper() in ("WARFARIN", "WARFARIN SODIUM"):

        sql = """
            SELECT
                NULL AS din,
                NULL AS brand_name,
                1 AS num_active_ingredients,
                i.INGREDIENT AS active_ingredients,
                CONCAT(i.STRENGTH, ' ', i.STRENGTH_UNIT) AS dosage,
                NULL AS routes,
                NULL AS schedules
            FROM dpd_ingred i
            WHERE i.INGREDIENT LIKE %s
        """

        params = [f"%{search_term}%"]

        if target_dosage:
            sql += " AND i.STRENGTH = %s"
            params.append(target_dosage)

    # --------------------------------------------------
    # NORMAL DPD LOOKUP: DIN OR BRAND NAME
    # --------------------------------------------------

    else:

        if search_term.isdigit():
            where_clause = "WHERE d.DRUG_IDENTIFICATION_NUMBER = %s"
            params = [search_term]
        else:
            where_clause = "WHERE d.BRAND_NAME LIKE %s"
            params = [f"%{search_term}%"]

        sql = f"""
            SELECT
                d.DRUG_IDENTIFICATION_NUMBER AS din,
                d.BRAND_NAME AS brand_name,
                d.NUMBER_OF_AIS AS num_active_ingredients,
                GROUP_CONCAT(DISTINCT i.INGREDIENT SEPARATOR ', ') AS active_ingredients,
                GROUP_CONCAT(DISTINCT i.STRENGTH, ' ', i.STRENGTH_UNIT SEPARATOR ', ') AS dosage,
                GROUP_CONCAT(DISTINCT r.ROUTE_OF_ADMINISTRATION SEPARATOR ', ') AS routes,
                GROUP_CONCAT(DISTINCT s.SCHEDULE SEPARATOR ', ') AS schedules
            FROM dpd_drug d
            LEFT JOIN dpd_ingred i ON i.DRUG_CODE = d.DRUG_CODE
            LEFT JOIN dpd_route r ON r.DRUG_CODE = d.DRUG_CODE
            LEFT JOIN dpd_schedule s ON s.DRUG_CODE = d.DRUG_CODE
            {where_clause}
            GROUP BY
                d.DRUG_CODE,
                d.DRUG_IDENTIFICATION_NUMBER,
                d.BRAND_NAME,
                d.NUMBER_OF_AIS
        """

        if target_dosage:
            sql += " HAVING dosage LIKE %s"
            params.append(f"%{target_dosage}%")

    # --------------------------------------------------
    # EXECUTE QUERY
    # --------------------------------------------------

    with get_conn().cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(sql, tuple(params))
        return cur.fetchall()



if __name__ == "__main__":
    # Handle optional positioning arguments via sys.argv
    search_term = sys.argv[1] if len(sys.argv) > 1 else "amiodarone"
    
    # Extract dosage if present (e.g., cleans '500mg' down to '500')
    raw_dosage = sys.argv[2] if len(sys.argv) > 2 else "20"
    #target_dosage=60
    target_dosage = raw_dosage.lower().replace("mg", "").strip() if raw_dosage else None

    if target_dosage:
        print(f"\nQuerying DPD database for: '{search_term.upper()}' at strength containing '{target_dosage}'")
    else:
        print(f"\nQuerying DPD database for: '{search_term.upper()}'")
        
    results = lookup_drug_details(search_term, target_dosage)

    #for drug in results:
      #  print(drug["brand_name"])
       # print("Dosage:", repr(drug["dosage"]))

    if results:
        print(f"-> Found {len(results)} matching product configuration(s):\n")

        
        for idx, drug in enumerate(results, start=1):
            print(f"[{idx}] {drug['brand_name']} (DIN: {drug['din']})")
            print(f" DIN: {drug['din']}")
            print(f"    Active Ingredient(s): {drug['active_ingredients']} (Total AI Count: {drug['num_active_ingredients']})")
            print(f"    Dosage / Strength:    {drug['dosage']}")
            print(f"    Route:                {drug['routes']}")
            print(f"    Schedule:             {drug['schedules'] or 'N/A'}")
            print("-" * 60)


       
    else:
        suffix = f" with strength matching '{target_dosage}'" if target_dosage else ""
        print(f"-> No entry found for: '{search_term}'{suffix} in the database.\n")