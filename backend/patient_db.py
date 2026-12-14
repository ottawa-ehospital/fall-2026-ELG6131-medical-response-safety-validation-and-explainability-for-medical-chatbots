"""
patient_db.py - reads the fictional patient database (MySQL: medical_patients_demo) for the RAG.

The login token carries only a pseudo_id. The patient tables are keyed by phone number, so a small
link table in rag_data.db (patient_link: pseudo_id -> phone_number) joins them. It is filled once
when the user logs in with their phone number (link_patient). After that the chatbot looks patients
up by pseudo_id only, and the phone number, name and date of birth are never put in the prompt.

Setup (from the backend folder, after importing medical_patients_demo.sql):
    python patient_db.py link <pseudo_id> +16135550101     # connect a test account to a demo patient
    python patient_db.py show <pseudo_id>                   # see exactly what the chatbot would receive
"""
import os
import sqlite3
import sys
from pathlib import Path
from typing import Optional, Tuple

try:
    from dotenv import load_dotenv
    # override=True: the .env file wins over a stale MYSQL_PASSWORD variable left in the terminal or Windows settings
    load_dotenv(Path(__file__).resolve().parent / ".env", override=True)
except ImportError:
    pass

RAG_DB_PATH = Path(__file__).resolve().parent / "rag_data.db"


def _mysql_config() -> dict:
    return {
        "host": os.environ.get("MYSQL_HOST", "localhost"),
        "user": os.environ.get("MYSQL_USER", "root"),
        "password": os.environ.get("MYSQL_PASSWORD", ""),
        "database": os.environ.get("PATIENT_DB_NAME", "medical_patients_demo"),
    }


def _connect():
    cfg = _mysql_config()
    # mysql-connector-python is what the team's DDInter lookup uses, and it handles MySQL 8 logins reliably.
    try:
        import mysql.connector
        return mysql.connector.connect(connection_timeout=3, **cfg)
    except ImportError:
        import pymysql
        return pymysql.connect(connect_timeout=3, **cfg)


def _query(sql: str, params: tuple = ()) -> list:
    con = _connect()
    try:
        cur = con.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall()
        cur.close()
        return list(rows)
    finally:
        con.close()


# pseudo_id <-> phone link (kept in rag_data.db)
def _link_table(con):
    con.execute("CREATE TABLE IF NOT EXISTS patient_link (pseudo_id TEXT PRIMARY KEY, phone_number TEXT NOT NULL)")


def link_patient(pseudo_id: str, phone_number: str) -> bool:
    """Call at login after the user entered their phone number. False if no such patient."""
    phone = (phone_number or "").strip()
    if not pseudo_id or not _query("SELECT 1 FROM patients WHERE phone_number = %s", (phone,)):
        return False
    con = sqlite3.connect(RAG_DB_PATH)
    try:
        _link_table(con)
        con.execute("INSERT OR REPLACE INTO patient_link VALUES (?, ?)", (pseudo_id, phone))
        con.commit()
    finally:
        con.close()
    return True


def _phone_for(pseudo_id: str) -> Optional[str]:
    if not pseudo_id or not RAG_DB_PATH.exists():
        return None
    con = sqlite3.connect(RAG_DB_PATH)
    try:
        _link_table(con)
        row = con.execute("SELECT phone_number FROM patient_link WHERE pseudo_id = ?", (pseudo_id,)).fetchone()
        return row[0] if row else None
    finally:
        con.close()


# the record the chatbot sees
def _s(v) -> str:
    return "" if v is None else str(v).strip()


def build_patient_text(phone: str, query=_query) -> Tuple[Optional[str], str]:
    """(bullet text for the prompt, current medications as text). Minimal data: no name, phone or birth date."""
    p = query("SELECT TIMESTAMPDIFF(YEAR, date_of_birth, CURDATE()), gender, pregnant, bmi "
              "FROM patients WHERE phone_number = %s", (phone,))
    if not p:
        return None, ""
    age, gender, pregnant, bmi = p[0]
    conditions = query("SELECT condition_name, status FROM chronic_conditions "
                       "WHERE phone_number = %s AND status <> 'Resolved'", (phone,))
    meds = query("SELECT generic_name, dose, frequency FROM medications "
                 "WHERE phone_number = %s AND is_active", (phone,))
    allergies = query("SELECT allergen, reaction, severity FROM allergies "
                      "WHERE phone_number = %s AND allergen <> 'No known allergies'", (phone,))
    labs = query("SELECT egfr, hba1c_pct, systolic_bp, diastolic_bp FROM clinical_measurements "
                 "WHERE phone_number = %s", (phone,))
    life = query("SELECT smoking_status, alcohol_drinks_per_week FROM lifestyle WHERE phone_number = %s", (phone,))

    lines = [f"- Age: {age}", f"- Sex: {gender}"]
    if pregnant:
        lines.append("- Pregnant: yes")
    if bmi is not None:
        lines.append(f"- BMI: {bmi}")
    if allergies:
        lines.append("- Known Allergies: " + "; ".join(
            f"{_s(a)} ({_s(r)}, {_s(sv)})" if r else f"{_s(a)} ({_s(sv)})" for a, r, sv in allergies))
    if conditions:
        lines.append("- Chronic Conditions: " + "; ".join(f"{_s(c)} ({_s(st).lower()})" for c, st in conditions))
    if meds:
        lines.append("- Current Medications: " + "; ".join(f"{_s(g)} {_s(d)} {_s(f).lower()}" for g, d, f in meds))
    if labs:
        egfr, a1c, sys_bp, dia_bp = labs[0]
        parts = []
        if egfr is not None:
            parts.append(f"eGFR {egfr} (kidney function)")
        if a1c is not None:
            parts.append(f"HbA1c {a1c}%")
        if sys_bp is not None and dia_bp is not None:
            parts.append(f"BP {sys_bp}/{dia_bp}")
        if parts:
            lines.append("- Latest measurements: " + ", ".join(parts))
    if life:
        smoking, alcohol = life[0]
        lines.append(f"- Smoking: {_s(smoking)}; alcohol: {alcohol} drinks/week")

    current_meds = "; ".join(f"{_s(g)} {_s(d)}" for g, d, _ in meds)
    return "\n".join(lines), current_meds


def get_patient_context_mysql(pseudo_id: str) -> Tuple[Optional[str], str]:
    """Same return shape as rag_service.get_patient_context. (None, "") if not linked or MySQL is down."""
    try:
        phone = _phone_for(pseudo_id)
        if not phone:
            return None, ""
        return build_patient_text(phone)
    except Exception as e:  # fail safe: the chat still answers, just without the record
        print(f"[RAG] patient database unavailable: {type(e).__name__}: {e}")
        return None, ""


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "link":
        print("linked" if link_patient(sys.argv[2], sys.argv[3]) else "no patient with that phone number")
    elif len(sys.argv) >= 3 and sys.argv[1] == "show":
        text, meds = get_patient_context_mysql(sys.argv[2])
        print(text or "(nothing: not linked, or MySQL not reachable)")
        print("\nmedications for drug matching:", meds)
    else:
        print(__doc__)