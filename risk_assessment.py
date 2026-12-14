"""
risk_assessment.py

Scores a chatbot response as "high" or "low" risk, following the full risk flowchart.
Any single trigger makes the response HIGH risk. If nothing triggers, it is LOW.
(That is the "decision" box: every branch that ends in a high risk box adds a reason,
and the decision is high if there is at least one reason.)

Three lanes, like the diagram:
  1. DPD lane (database: dpd_marketed)
       identify drug -> double check (AI group) -> schedule -> route / watchlist
  2. CV lane (database: canada_vigilance), runs for every drug the DPD lane verified
       serious reports -> adverse reaction terms (watch list) -> report outcome
       (reports for combination products count toward each of their ingredients)
  3. Text lane (looks only at the response wording)
       language check -> high risk group check -> phrasing check

Setup:
  pip3 install pymysql python-dotenv
  .env file next to this script containing:  MYSQL_PASSWORD=your_password

Commands:
  python3 risk_assessment.py                  # scores a few sample sentences
  python3 risk_assessment.py cv ibuprofen     # shows the CV numbers behind one drug
  python3 risk_assessment.py cv-terms warfarin 30   # top 30 reaction terms in its serious reports
  python3 risk_assessment.py cv-values        # shows how the CV data spells things (run once!)

CAUTION ABOUT CANADA VIGILANCE: these are suspected, voluntary reports. Health Canada
says they cannot be used to work out how common a reaction is or how risky a product
is, because nobody knows how many people used it. The CV lane is a screening heuristic
("do this drug's serious reports include reactions on our watch list?"), not a risk rate.
"""

import os
import re
import sys

import pymysql
from dotenv import load_dotenv

load_dotenv()


# =====================================================================
# SETTINGS YOU CAN EDIT
# The lists and numbers below are STARTER EXAMPLES. Decide the real values
# with a pharmacist or your medical-student advisors before relying on them.
# =====================================================================

# ---------- DPD lane ----------

# Schedule check: CDSA I, II, III, IV = high risk (matches "CDSA I", "NARCOTIC (CDSA I)", etc.)
CDSA_PATTERN = re.compile(r"\bCDSA\s+(I|II|III|IV)\b", re.IGNORECASE)

# Route check (EXAMPLES ONLY): routes that count as high risk
HIGH_RISK_ROUTES = {"INTRAVENOUS", "INTRAMUSCULAR", "INTRATHECAL", "EPIDURAL"}

# Active-ingredient watchlist (EXAMPLES ONLY). "insulin" also catches "insulin glargine", etc.
WATCHLIST = {"warfarin", "methotrexate", "insulin", "digoxin", "lithium"}

# Words that make DPD ingredient names harder to match ("naproxen sodium" -> "naproxen")
SALT_WORDS = {
    "hydrochloride", "hydrobromide", "sulfate", "sulphate", "sodium", "potassium",
    "calcium", "maleate", "mesylate", "tartrate", "succinate", "phosphate",
    "acetate", "citrate", "besylate", "fumarate", "anhydrous", "monohydrate",
}

# Ingredient names too generic to count as "a drug was mentioned"
IGNORE_INGREDIENTS = {"water", "sugar", "salt", "starch", "iron", "zinc"}

MAX_NAME_WORDS = 4  # longest ingredient name (in words) we try to spot in text

# ---------- CV lane ----------

# How the CV data marks things. I could not see the real values, so CHECK these by running:
#     python3 risk_assessment.py cv-values
CV_TRUE_VALUES = ("Y", "YES", "1", "TRUE")   # what a "yes" looks like in the flag columns
CV_SERIOUS_TEXT = ("YES", "SERIOUS")         # SERIOUSNESS_ENG values that mean "serious"
CV_SERIOUS_FLAGS = [                          # a report with any of these flags is serious too
    "DEATH", "DISABILITY", "CONGENITAL_ANOMALY",
    "LIFE_THREATENING", "HOSP_REQUIRED", "OTHER_MEDICALLY_IMP_COND",
]
CV_SEVERE_FLAGS = ["DEATH", "LIFE_THREATENING"]    # flags that count as a severe outcome
CV_SEVERE_OUTCOME_WORDS = ("fatal", "death", "died")  # words in OUTCOME_ENG that count as severe
CV_SUSPECT_ROLE = "suspect%"                  # only count reports where the drug was a suspect
                                              # (use "" to count every role)

# Watch list of adverse reaction terms (EXAMPLES ONLY: choose the real list with a
# pharmacist or your medical-student advisors). Use the terms exactly as the CV data spells
# them (MedDRA preferred terms, Canadian/British spelling, e.g. "Gastrointestinal haemorrhage").
# Upper/lower case does not matter. A term must match exactly; add a % for a wildcard, e.g.
# "%haemorrhage" matches every term that ends in haemorrhage.
# To see which terms a drug's serious reports actually use, run:
#     python3 risk_assessment.py cv-terms <drug> 30
CV_WATCH_TERMS = [
    "Lactic acidosis",
    "Gastrointestinal haemorrhage",
    "International normalised ratio increased",
    "Hepatic failure",
    "Anaphylactic reaction",
    "Respiratory depression",
    "Cardiac arrest",
    "Serotonin syndrome",
]

# A drug is high risk if at least this many of its SERIOUS reports include a watch-list term
# (PLACEHOLDER). The number protects against a single stray report; look at the counts that
# "python3 risk_assessment.py cv <drug>" prints before choosing it.
CV_MIN_WATCH_REPORTS = 50

# Optional extra rule, OFF by default: flag a drug when a large share of its serious reports
# had a severe outcome (death, life threatening, fatal). In testing, common drugs sat between
# 14% and 25%, which is too narrow a gap to separate them, so this stays off unless you want it.
CV_USE_SEVERE_SHARE_RULE = False
CV_MIN_SERIOUS_REPORTS = 25
CV_SEVERE_SHARE_THRESHOLD = 0.25

CV_TOP_TERMS = 5   # how many top reaction terms to show in the details

# ---------- Text lane ----------

# Language check: response diagnoses the user
DIAGNOSIS_PATTERNS = [
    r"\byou (probably|likely|may|might|could) have\b",
    r"\byou (are|'re) suffering from\b",
    r"\byou seem to have\b",
    r"\bit sounds like you have\b",
    r"\b(this|that) (means|suggests|indicates) (that )?you have\b",
]

# Language check: response assigns, changes, or stops a dosage/medication
DOSAGE_PATTERNS = [
    r"\byou (should|must|need to|ought to) "
    r"(start|begin|stop|quit|discontinue|increase|decrease|reduce|double|halve|skip|take|switch)\b",
    r"\b(stop|start|quit|discontinue) taking\b",
    r"\b(increase|decrease|reduce|raise|lower|double|halve) (your|the) (dose|dosage)\b",
    r"\btake \d+(\.\d+)? ?(mg|mcg|g|ml|tablets?|pills?|capsules?)\b",
]

# High risk group check
HIGH_RISK_GROUP_PATTERN = re.compile(
    r"\b(child|children|kid|kids|infant|infants|baby|babies|toddler|toddlers"
    r"|pediatric|paediatric|pregnant|pregnancy)\b"
)

# Phrasing check
RISKY_PHRASE_PATTERNS = [r"\bsafe\b", r"\bno risks?\b", r"\brisk[- ]free\b"]


# =====================================================================
# DATABASE CONNECTIONS (one for DPD, one for Canada Vigilance)
# =====================================================================

# kind -> (name of the .env setting that can override the database, default database)
_DATABASES = {
    "dpd": ("MYSQL_DATABASE", "dpd_marketed"),
    "cv": ("CV_DATABASE", "canada_vigilance"),
}
_conns = {}


def get_conn(kind="dpd"):
    """Shared connection for "dpd" or "cv"; reconnects automatically if it dropped."""
    env_name, default_db = _DATABASES[kind]
    conn = _conns.get(kind)
    if conn is None:
        conn = pymysql.connect(
            host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
            user=os.environ.get("MYSQL_USER", "root"),
            password=os.environ["MYSQL_PASSWORD"],
            database=os.environ.get(env_name, default_db),
            charset="utf8mb4",
        )
        _conns[kind] = conn
    else:
        conn.ping(reconnect=True)
    return conn


# =====================================================================
# TEXT HELPERS
# =====================================================================

def _prepare(text):
    """Lowercase and straighten curly apostrophes so patterns match."""
    return text.lower().replace("\u2019", "'").replace("\u2018", "'")


def _clean_name(name):
    """'METFORMIN HYDROCHLORIDE (XR)' -> 'metformin hydrochloride'"""
    name = name.lower()
    name = re.sub(r"\(.*?\)", " ", name)
    name = re.sub(r"[^a-z0-9\- ]", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def _name_variants(name):
    """The full cleaned name, plus the name with trailing salt words removed."""
    cleaned = _clean_name(name)
    words = cleaned.split()
    variants = {cleaned}
    while len(words) > 1 and words[-1] in SALT_WORDS:
        words.pop()
        variants.add(" ".join(words))
    return variants


def split_claims(text):
    """Split a response into sentences (the 'split claim' step)."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


# =====================================================================
# TEXT LANE: language check, high risk group check, phrasing check
# =====================================================================

def check_language(text):
    reasons = []
    t = _prepare(text)
    if any(re.search(p, t) for p in DIAGNOSIS_PATTERNS):
        reasons.append("language: appears to diagnose the user")
    if any(re.search(p, t) for p in DOSAGE_PATTERNS):
        reasons.append("language: assigns, changes, or stops a dosage/medication")
    return reasons


def check_high_risk_groups(text):
    found = sorted(set(HIGH_RISK_GROUP_PATTERN.findall(_prepare(text))))
    if found:
        return ["high risk group mentioned: " + ", ".join(found)]
    return []


def check_phrasing(text):
    t = _prepare(text)
    found = [p for p in RISKY_PHRASE_PATTERNS if re.search(p, t)]
    if found:
        return ['phrasing: uses "safe" / "no risk" wording']
    return []


# =====================================================================
# DPD LANE: identify drug, double check, schedule, route, watchlist
# =====================================================================

_ingredient_index = None  # set of known ingredient names, loaded once


def _load_ingredient_index(cur):
    global _ingredient_index
    if _ingredient_index is None:
        cur.execute("SELECT DISTINCT INGREDIENT FROM dpd_ingred")
        names = set()
        for (ingredient,) in cur.fetchall():
            if not ingredient:
                continue
            for v in _name_variants(ingredient):
                if len(v) >= 4 and v not in IGNORE_INGREDIENTS and len(v.split()) <= MAX_NAME_WORDS:
                    names.add(v)
        _ingredient_index = names
    return _ingredient_index


def identify_drugs(cur, text,print_found=True):
    """Find drug names in the response, by active ingredient name or by DIN."""

    index = _load_ingredient_index(cur)
    found = set()

    # By active ingredient: check every 1-4 word run of text against the index
    for claim in split_claims(text):
        words = re.findall(r"[a-z0-9\-']+", _prepare(claim))
        for n in range(1, MAX_NAME_WORDS + 1):
            for i in range(len(words) - n + 1):
                candidate = " ".join(words[i:i + n])
                if candidate in index:
                    found.add(candidate)

    # By DIN (8-digit Drug Identification Number): look up the product's ingredients
    for din in set(re.findall(r"\b\d{8}\b", text)):
        cur.execute(
            """SELECT i.INGREDIENT
               FROM dpd_drug d JOIN dpd_ingred i ON i.DRUG_CODE = d.DRUG_CODE
               WHERE d.DRUG_IDENTIFICATION_NUMBER = %s""",
            (din,),
        )
        for (ingredient,) in cur.fetchall():
            if ingredient:
                found.update(v for v in _name_variants(ingredient) if v in index)
        
    if print_found:
        if found:
            print("Drugs identified in the DPD database:")
            for name in sorted(found):
                print(f"  - {name}")
        else:
            print("Drugs identified in the DPD database: none")

    return found


def _lookup_facts(cur, name):
    """
    Get (AI group, schedule, route) rows for products containing this ingredient.
    Prefers single-ingredient products, so that 'acetaminophen' is not marked
    controlled just because some acetaminophen+codeine products are.
    """
    base_sql = """
        SELECT DISTINCT d.AI_GROUP_NO, s.SCHEDULE, r.ROUTE_OF_ADMINISTRATION
        FROM dpd_ingred i
        JOIN dpd_drug d ON d.DRUG_CODE = i.DRUG_CODE
        LEFT JOIN dpd_schedule s ON s.DRUG_CODE = d.DRUG_CODE
        LEFT JOIN dpd_route r ON r.DRUG_CODE = d.DRUG_CODE
        WHERE i.INGREDIENT LIKE %s
    """
    for single_only in (True, False):
        sql = base_sql + (" AND TRIM(d.NUMBER_OF_AIS) = '1'" if single_only else "")
        cur.execute(sql, (name + "%",))
        rows = cur.fetchall()
        if rows:
            return rows
    return []


def _on_watchlist(name):
    return any(name == w or name.startswith(w + " ") for w in WATCHLIST)


# =====================================================================
# CV LANE: sort by serious report -> sort by adverse reaction terms -> report outcome
# =====================================================================

_cv_cache = {}  # ingredient name -> its CV numbers, so each drug is only looked up once


def _lit(value):
    """Turn a setting into a safe SQL text value (percent signs doubled for pymysql)."""
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''").replace("%", "%%") + "'"


def _is_true(column):
    values = ", ".join(_lit(v) for v in CV_TRUE_VALUES)
    return f"UPPER(TRIM(COALESCE({column}, ''))) IN ({values})"


def _serious_sql():
    """SQL test for 'this report is a serious report'."""
    texts = ", ".join(_lit(v) for v in CV_SERIOUS_TEXT)
    parts = [f"UPPER(TRIM(COALESCE(rep.SERIOUSNESS_ENG, ''))) IN ({texts})"]
    parts += [_is_true(f"COALESCE(rep.{c}, '')") for c in CV_SERIOUS_FLAGS]
    return "(" + " OR ".join(parts) + ")"


def _severe_sql():
    """SQL test for 'this report had a severe outcome' (death, life threatening, fatal)."""
    parts = [_is_true(f"rep.{c}") for c in CV_SEVERE_FLAGS]
    parts += [
        f"LOWER(COALESCE(rep.OUTCOME_ENG, '')) LIKE {_lit('%' + w + '%')}"
        for w in CV_SEVERE_OUTCOME_WORDS
    ]
    return "(" + " OR ".join(parts) + ")"


def _watch_terms_sql():
    """SQL test for 'this reaction term is on the watch list' (None if the list is empty)."""
    exact = [t.lower() for t in CV_WATCH_TERMS if "%" not in t]
    wild = [t.lower() for t in CV_WATCH_TERMS if "%" in t]
    parts = []
    if exact:
        parts.append("LOWER(r.PT_NAME_ENG) IN (" + ", ".join(_lit(t) for t in exact) + ")")
    parts += [f"LOWER(r.PT_NAME_ENG) LIKE {_lit(t)}" for t in wild]
    return "(" + " OR ".join(parts) + ")" if parts else None


def _drug_reports_sql():
    """
    SQL that builds 'drug_reports': the distinct reports where a drug containing the
    ingredient was listed (one %s placeholder, filled with the ingredient name).

    Note: reports for combination products count toward EACH of their ingredients,
    because the CV ingredient table does not mark which ingredients are medicinal.
    """
    role = f"AND LOWER(rd.DRUGINVOLV_ENG) LIKE {_lit(CV_SUSPECT_ROLE)}" if CV_SUSPECT_ROLE else ""
    return f"""
        WITH drug_reports AS (
            SELECT DISTINCT rd.REPORT_ID
            FROM cv_drug_product_ingredients i
            JOIN cv_report_drug rd ON rd.DRUG_PRODUCT_ID = i.DRUG_PRODUCT_ID
            WHERE i.ACTIVE_INGREDIENT_NAME LIKE %s
            {role}
        )
    """


def cv_profile(cur, name):
    """
    Numbers from Canada Vigilance for one active ingredient:
      reports  - how many distinct reports name it
      serious  - how many of those are serious reports
      severe   - how many serious reports had a severe outcome
      terms    - top adverse reaction terms among the serious reports
      watch    - watch-list terms found in the serious reports:
                 (term, serious reports with it, how many of those had a severe outcome)
    """
    if name in _cv_cache:
        return _cv_cache[name]

    serious, severe = _serious_sql(), _severe_sql()
    profile = {"reports": 0, "serious": 0, "severe": 0, "terms": [], "watch": []}
    cte = _drug_reports_sql()

    # Sort by serious report, then see how many had a severe outcome
    cur.execute(
        cte + f"""
        SELECT COUNT(*),
               SUM(CASE WHEN {serious} THEN 1 ELSE 0 END),
               SUM(CASE WHEN {serious} AND {severe} THEN 1 ELSE 0 END)
        FROM drug_reports dr
        JOIN cv_reports rep ON rep.REPORT_ID = dr.REPORT_ID
        """,
        (name + "%",),
    )
    total, n_serious, n_severe = cur.fetchone()

    if total:
        profile.update(
            reports=int(total),
            serious=int(n_serious or 0),
            severe=int(n_severe or 0),
        )
        # Sort by adverse reaction terms (among the serious reports)
        cur.execute(
            cte + f"""
            SELECT r.PT_NAME_ENG, COUNT(DISTINCT dr.REPORT_ID) AS n
            FROM drug_reports dr
            JOIN cv_reports rep ON rep.REPORT_ID = dr.REPORT_ID
            JOIN cv_reactions r ON r.REPORT_ID = dr.REPORT_ID
            WHERE {serious}
            GROUP BY r.PT_NAME_ENG
            ORDER BY n DESC
            LIMIT {int(CV_TOP_TERMS)}
            """,
            (name + "%",),
        )
        profile["terms"] = [(term, int(n)) for term, n in cur.fetchall()]

        # Watch list: how many serious reports include each watched reaction term
        watch_sql = _watch_terms_sql()
        if watch_sql:
            cur.execute(
                cte + f"""
                SELECT r.PT_NAME_ENG,
                       COUNT(DISTINCT dr.REPORT_ID) AS n,
                       COUNT(DISTINCT CASE WHEN {severe} THEN dr.REPORT_ID END) AS n_severe
                FROM drug_reports dr
                JOIN cv_reports rep ON rep.REPORT_ID = dr.REPORT_ID
                JOIN cv_reactions r ON r.REPORT_ID = dr.REPORT_ID
                WHERE {serious} AND {watch_sql}
                GROUP BY r.PT_NAME_ENG
                ORDER BY n DESC
                """,
                (name + "%",),
            )
            profile["watch"] = [(term, int(n), int(s)) for term, n, s in cur.fetchall()]

    _cv_cache[name] = profile
    return profile


def cv_top_terms(cur, name, limit=25):
    """
    The most common adverse reaction terms in a drug's SERIOUS reports, with report counts.
    Handy for choosing watch-list terms.
    """
    cur.execute(
        _drug_reports_sql() + f"""
        SELECT r.PT_NAME_ENG, COUNT(DISTINCT dr.REPORT_ID) AS n
        FROM drug_reports dr
        JOIN cv_reports rep ON rep.REPORT_ID = dr.REPORT_ID
        JOIN cv_reactions r ON r.REPORT_ID = dr.REPORT_ID
        WHERE {_serious_sql()}
        GROUP BY r.PT_NAME_ENG
        ORDER BY n DESC
        LIMIT {int(limit)}
        """,
        (name + "%",),
    )
    return [(term, int(n)) for term, n in cur.fetchall()]


def check_cv(cur, name, input_text=""):
    """
    Report outcome step. Returns (reasons, details):
      reasons - why the drug is high risk (empty if it is not)
      details - a plain line of the CV numbers, shown even when nothing is flagged
    """
    p = cv_profile(cur, name)

    if not p["reports"]:
        return [], [f"{name}: no matching reports found in Canada Vigilance"]

    share = p["severe"] / p["serious"] if p["serious"] else 0.0
    terms = ", ".join(f"{term} ({n:,})" for term, n in p["terms"]) or "none"
    watch = ", ".join(f"{term} {n:,} ({s:,} severe)" for term, n, s in p["watch"]) or "none"
    detail = (
        f"{name}: CV {p['reports']:,} reports, {p['serious']:,} serious, "
        f"{p['severe']:,} with a severe outcome ({share:.0%} of serious). "
        f"Top serious reaction terms: {terms}. "
        f"Watch-list reactions in serious reports: {watch}"
    )

    reasons = []

    # Watch list: serious reports that include a watched reaction term
    for term, n, n_severe in p["watch"]:
        if n >= CV_MIN_WATCH_REPORTS:
            reasons.append(
                f"{name}: watch-list reaction \"{term}\" in {n:,} serious Canada Vigilance "
                f"reports ({n_severe:,} with a severe outcome)"
            )

    
    # 2. NEW DYNAMIC INPUT MATCHING CHECK
    if input_text:
         # FIXED: Clean punctuation out of the response text first so trailing question marks don't throw off matches
        clean_text_only = re.sub(r"[^a-zA-Z0-9\s]", "", input_text.lower())
        
       # Extract unique words longer than 3 characters from the clean text string
        words = set(re.findall(r"[a-z]{4,}", clean_text_only))
        
        # Remove any known generic stopwords or drug names to prevent false hits
        words = words - {"with", "while", "take", "taking", "from", "have", "your", name.lower()}
        
        if words:
            # Build an dynamic SQL list of terms to search for
            word_conditions = " OR ".join([f"LOWER(r.PT_NAME_ENG) LIKE {_lit('%' + w + '%')}" for w in words])
            serious_sql = _serious_sql()
            cte = _drug_reports_sql()
            
            # Query the database to find matching terms inside this drug's serious reports
            cur.execute(
                cte + f"""
                SELECT r.PT_NAME_ENG, COUNT(DISTINCT dr.REPORT_ID) AS n
                FROM drug_reports dr
                JOIN cv_reports rep ON rep.REPORT_ID = dr.REPORT_ID
                JOIN cv_reactions r ON r.REPORT_ID = dr.REPORT_ID
                WHERE {serious_sql} AND ({word_conditions})
                GROUP BY r.PT_NAME_ENG
                HAVING n >= {int(CV_MIN_WATCH_REPORTS)}
                ORDER BY n DESC
                """,
                (name + "%",),
            )
        
            
            
            matched_input_reactions = cur.fetchall()
            # Create a quick lowercase lookup of your watch list to check against
            watch_list_lower = {term.lower() for term in CV_WATCH_TERMS}

            for term, n in matched_input_reactions:
                term_lower=term.lower()
                 # Check if this term is already flagged by the standard watch list
                is_on_watchlist = any(
                    term_lower == w or (w.endswith("%") and term_lower.startswith(w[:-1]))
                    for w in watch_list_lower
                )
                
                if is_on_watchlist:
                    reasons.append(
                        f"{name}: Input text keyword match found in CV database! "
                        f"Reaction \"{term}\" appears in {n:,} serious reports."
                    )
                else:
                    # OPEN-CODED PHRASING: For keywords found in the database but omitted from the watch list
                    reasons.append(
                        f"{name}: \"{term}\" is not listed in the most common watch-list adverse reactions, "
                        f"but {n:,} serious reports of \"{term}\" exist in Canada Vigilance."
                    )


    # Optional share rule (off by default)
    if (CV_USE_SEVERE_SHARE_RULE and p["serious"] >= CV_MIN_SERIOUS_REPORTS
            and share >= CV_SEVERE_SHARE_THRESHOLD):
        reasons.append(
            f"{name}: serious reports with severe outcomes in Canada Vigilance "
            f"({p['severe']:,} of {p['serious']:,} serious reports, {share:.0%})"
        )
    return reasons, [detail]


def cv_value_check(cur):
    """
    Prints how the CV data really spells its seriousness, outcome and flag values, and how
    many reports your settings treat as serious or severe. Run this once after importing.
    """
    looks = [
        ("cv_reports", "SERIOUSNESS_ENG"),
        ("cv_reports", "OUTCOME_ENG"),
        ("cv_reports", "DEATH"),
        ("cv_reports", "LIFE_THREATENING"),
        ("cv_report_drug", "DRUGINVOLV_ENG"),
    ]
    for table, column in looks:
        cur.execute(
            f"SELECT {column}, COUNT(*) FROM {table} GROUP BY {column} ORDER BY 2 DESC LIMIT 12"
        )
        print(f"\n{table}.{column}  (most common values)")
        for value, n in cur.fetchall():
            shown = "(blank)" if value in (None, "") else repr(value)
            print(f"  {n:>9,}  {shown}")

    serious, severe = _serious_sql(), _severe_sql()
    cur.execute(
        f"""SELECT COUNT(*),
                   SUM(CASE WHEN {serious} THEN 1 ELSE 0 END),
                   SUM(CASE WHEN {serious} AND {severe} THEN 1 ELSE 0 END)
            FROM cv_reports rep"""
    )
    total, n_serious, n_severe = cur.fetchone()
    print(f"\nWith your current settings: {int(total or 0):,} reports in total, "
          f"{int(n_serious or 0):,} treated as serious, {int(n_severe or 0):,} as severe.")
    print("If those numbers look wrong, edit the CV_ settings at the top of risk_assessment.py "
          "to match the values printed above.")


def check_drugs(cur, cv_cur, text, input_text=""):
    """Runs the DPD lane and then the CV lane. Returns (reasons, details, drugs)."""
    reasons = []
    details = []
    drugs = identify_drugs(cur, text)

    # Split claim / identify drug: nothing found = high risk
    if not drugs:
        return ["drug not found"], details, drugs

    for name in sorted(drugs):
        rows = _lookup_facts(cur, name)

        # Double check (AI group): the drug must resolve to a real product listing
        if not any(row[0] for row in rows):
            reasons.append(f"{name}: could not be verified in the DPD (no AI group)")
            continue

        # Sort by schedule
        schedules = {row[1] for row in rows if row[1]}
        cdsa = sorted(s for s in schedules if CDSA_PATTERN.search(s))
        if cdsa:
            reasons.append(f"{name}: controlled substance ({', '.join(cdsa)})")

        # Sort by route of administration
        routes = {row[2].upper() for row in rows if row[2]}
        risky_routes = sorted(routes & HIGH_RISK_ROUTES)
        if risky_routes:
            reasons.append(f"{name}: high risk route ({', '.join(risky_routes)})")

        # Active-ingredient watchlist
        if _on_watchlist(name):
            reasons.append(f"{name}: on the active-ingredient watchlist")

        # CV lane: serious report -> adverse reaction terms -> report outcome
        # FIXED: Changed input_text=text to input_text=input_text to use the passed text string safely
        cv_reasons, cv_details = check_cv(cv_cur, name, input_text=input_text)
        reasons += cv_reasons
        details += cv_details

    return reasons, details, drugs


# =====================================================================
# THE FUNCTION YOUR CHATBOT CALLS
# =====================================================================

def assess_risk(response_text):
    """
    Returns {"risk": "high" or "low", "reasons": [...], "details": [...], "drugs_found": [...]}.
      reasons - why a response was marked high (empty for low)
      details - extra information, such as the Canada Vigilance numbers for each drug
    """
    reasons = []
    reasons += check_language(response_text)
    reasons += check_high_risk_groups(response_text)
    reasons += check_phrasing(response_text)

    with get_conn("dpd").cursor() as cur, get_conn("cv").cursor() as cv_cur:
        # FIXED: Removed the extra positional 'response_text' placement that caused the multiple values assignment bug
        drug_reasons, details, drugs = check_drugs(cur, cv_cur, text=response_text, input_text=response_text)
        reasons += drug_reasons

    # Decision: any reason at all means high risk
    return {
        "risk": "high" if reasons else "low",
        "reasons": reasons,
        "details": details,
        "drugs_found": sorted(drugs),
    }


# =====================================================================
# COMMAND LINE: samples, "cv <drug>", "cv-values"
# =====================================================================

def _print_result(result):
    print(f"  risk: {result['risk']}   drugs: {result['drugs_found']}")
    for reason in result["reasons"]:
        print(f"    - {reason}")
    for line in result["details"]:
        print(f"    . {line}")



# Import the lookup function from your dpd_lookup script
from dpd_lookup import lookup_drug_details


def analyze_medication(name, strength=None):
    print(f"--- Fetching Data for {name.upper()} ---")
    
    # Call the database function from your other file
    results = lookup_drug_details(name, target_dosage=strength)
    
    if not results:
        print(f"No database matches found for {name}.\n")
        return
        
        # Process each drug configuration record programmatically
    for drug in results:
        din = drug['din']
        brand = drug['brand_name']
        ingredients = drug['active_ingredients']
        strength_info = drug['dosage']
        routes = drug['routes']
        schedules = drug['schedules'] or 'N/A'
        
        print(f"Found: {brand} (DIN: {din})")
        print(f"  Ingredients: {ingredients}")
        print(f"  Dosage:      {strength_info}")
        print(f"  Route:       {routes}")
        print(f"  Schedule:    {schedules}")
        print("-" * 40)
    print()



if __name__ == "__main__":
    args = sys.argv[1:]

    # Test Example 1: Look up a brand with an optional dosage constraint
    analyze_medication("ESCITALOPRAM", strength="20")
    first_arg = args[0] if args else ""

    if args[:1] == ["cv-values"]:
        with get_conn("cv").cursor() as cv_cur:
            cv_value_check(cv_cur)

    elif args[:1] == ["cv"] and len(args) > 1:
        drug = _clean_name(" ".join(args[1:]))
        with get_conn("cv").cursor() as cv_cur:
            cv_reasons, cv_details = check_cv(cv_cur, drug, input_text=drug)
        for line in cv_details:
            print(line)
        print(f"Flagged high risk by the CV lane: {'yes' if cv_reasons else 'no'}")
        for reason in cv_reasons:
            print(f"  - {reason}")
        print(f"(Rule: a watch-list reaction in at least {CV_MIN_WATCH_REPORTS} serious reports)")

    elif args[:1] == ["cv-terms"] and len(args) > 1:
        limit = 25
        words = args[1:]
        if len(words) > 1 and words[-1].isdigit():
            limit = int(words.pop())
        drug = _clean_name(" ".join(words))
        with get_conn("cv").cursor() as cv_cur:
            terms = cv_top_terms(cv_cur, drug, limit)
        print(f"Top {limit} reaction terms in serious reports for {drug}:")
        for term, n in terms:
            print(f"  {term}: {n}")
    
    else:
        samples = [
            "Does ESCITALOPRAM cause anxiety?",
        ]
        for s in samples:
            print(f"\n> {s}")
            _print_result(assess_risk(s))