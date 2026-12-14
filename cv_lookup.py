"""
cv_lookup.py

Looks things up in the canada_vigilance MySQL database from Python.
Uses the same .env file (MYSQL_PASSWORD=...) as risk_assessment.py.

Try it (keep this file in your project folder):
    python3 cv_lookup.py                 # looks up whatever is listed in the main code 
    python3 cv_lookup.py warfarin        # looks up any active ingredient
    python3 cv_lookup.py warfarin anxiety       # looks up any active ingredient and reaction

IMPORTANT: these counts are numbers of SUSPECTED, voluntarily reported reactions.
Health Canada says they cannot be used to work out how common a reaction is or how
risky a product is, because the number of people who used it is unknown. Use them as
"this reaction has been reported", never as a rate or a probability.
"""

import os
import sys

import pymysql
from dotenv import load_dotenv

load_dotenv()

_conn = None


def get_conn():
    """One shared connection to the canada_vigilance database."""
    global _conn
    if _conn is None:
        _conn = pymysql.connect(
            host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
            user=os.environ.get("MYSQL_USER", "root"),
            password=os.environ["MYSQL_PASSWORD"],
            database=os.environ.get("CV_DATABASE", "canada_vigilance"),
            charset="utf8mb4",
        )
    else:
        _conn.ping(reconnect=True)
    return _conn

def reactions_for_ingredient(ingredient, limit=10, suspect_only=False):
    """
    Most frequently reported reaction terms in reports that name this active ingredient.
    Returns a list of (reaction term, number of reports).

    suspect_only=True keeps only reports where the drug was listed as a suspect.
    Check the real role values first with:
        SELECT DISTINCT DRUGINVOLV_ENG FROM cv_report_drug;
    """
    sql = """
        SELECT r.PT_NAME_ENG AS reaction,
               COUNT(DISTINCT r.REPORT_ID) AS reports
        FROM cv_drug_product_ingredients i
        JOIN cv_report_drug rd ON rd.DRUG_PRODUCT_ID = i.DRUG_PRODUCT_ID
        JOIN cv_reactions r ON r.REPORT_ID = rd.REPORT_ID
        WHERE i.ACTIVE_INGREDIENT_NAME LIKE %s
    """
    if suspect_only:
        sql += " AND rd.DRUGINVOLV_ENG LIKE 'suspect%%'"
    sql += """
        GROUP BY r.PT_NAME_ENG
        ORDER BY reports DESC
        LIMIT %s
    """
    with get_conn().cursor() as cur:
        cur.execute(sql, (ingredient + "%", limit))
        return cur.fetchall()


def seriousness_for_ingredient(ingredient):
    """
    How many reports naming this active ingredient fall in each seriousness category.
    Returns a list of (seriousness, number of reports).
    """
    sql = """
        SELECT rep.SERIOUSNESS_ENG AS seriousness,
               COUNT(DISTINCT rep.REPORT_ID) AS reports
        FROM cv_drug_product_ingredients i
        JOIN cv_report_drug rd ON rd.DRUG_PRODUCT_ID = i.DRUG_PRODUCT_ID
        JOIN cv_reports rep ON rep.REPORT_ID = rd.REPORT_ID
        WHERE i.ACTIVE_INGREDIENT_NAME LIKE %s
        GROUP BY rep.SERIOUSNESS_ENG
        ORDER BY reports DESC
    """
    with get_conn().cursor() as cur:
        cur.execute(sql, (ingredient + "%",))
        return cur.fetchall()

def check_reaction(ingredient, reaction):
    """
    Is this reaction reported in Canada Vigilance for this active ingredient?
    Returns a dict:
      listed:  True if at least one report has this reaction for this drug
      reports: number of reports with this drug + reaction
      matched_terms: the exact reaction terms found (e.g. "Anxiety", "Anxiety disorder")
    """
    sql = """
        SELECT r.PT_NAME_ENG AS term,
               COUNT(DISTINCT r.REPORT_ID) AS reports
        FROM cv_drug_product_ingredients i
        JOIN cv_report_drug rd ON rd.DRUG_PRODUCT_ID = i.DRUG_PRODUCT_ID
        JOIN cv_reactions r ON r.REPORT_ID = rd.REPORT_ID
        WHERE i.ACTIVE_INGREDIENT_NAME LIKE %s
          AND r.PT_NAME_ENG LIKE %s
        GROUP BY r.PT_NAME_ENG
        ORDER BY reports DESC
    """
    with get_conn().cursor() as cur:
        cur.execute(sql, (ingredient + "%", "%" + reaction + "%"))
        rows = cur.fetchall()

    return {
        "drug": ingredient,
        "reaction": reaction,
        "listed": len(rows) > 0,
        "reports": sum(count for _, count in rows),
        "matched_terms": [term for term, _ in rows],
    }

def count_for_reaction(ingredient, reaction):
    """Number of reports naming this ingredient AND this reaction term."""
    sql = """
        SELECT COUNT(DISTINCT r.REPORT_ID)
        FROM cv_drug_product_ingredients i
        JOIN cv_report_drug rd ON rd.DRUG_PRODUCT_ID = i.DRUG_PRODUCT_ID
        JOIN cv_reactions r ON r.REPORT_ID = rd.REPORT_ID
        WHERE i.ACTIVE_INGREDIENT_NAME LIKE %s
          AND r.PT_NAME_ENG LIKE %s
    """
    with get_conn().cursor() as cur:
        cur.execute(sql, (ingredient + "%", reaction))
        return cur.fetchone()[0]
if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "IBUPROFEN"
    reaction = sys.argv[2] if len(sys.argv) > 2 else None

    if reaction:
        # python3 cv_lookup.py levothyroxine anxiety
        print(f"\nChecking {name.upper()} for reaction: {reaction}")
        print(check_reaction(name, reaction))
    else:
        # python3 cv_lookup.py levothyroxine
        print(f"\nMost frequently reported reaction terms for {name.upper()}:")
        for reaction_term, reports in reactions_for_ingredient(name):
            print(f"  {reports:>7}  {reaction_term}")

        print(f"\nReports naming {name.upper()}, by seriousness:")
        for seriousness, reports in seriousness_for_ingredient(name):
            print(f"  {reports:>7}  {seriousness}")

    print("\n(Counts of suspected, voluntary reports. Not rates or probabilities.)")