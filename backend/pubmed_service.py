"""
pubmed_service.py - PubMed evidence for drug pairs (Phase 2 of the RAG pipeline).

Uses the free NCBI E-utilities API (esearch -> efetch). Designed so PubMed can never break the chat:
  * every request has a timeout, and the whole step has a hard time limit
  * any error just means "no PubMed evidence this time"
  * successful results are cached in rag_data.db for 30 days (so repeat questions are instant)

Optional environment variables (put them in .env if you want them):
  NCBI_API_KEY   raises the rate limit from 3 to 10 requests/second
  NCBI_EMAIL     NCBI asks for a contact email in the requests; it is only sent if YOU set it
"""
import asyncio
import json
import os
import sqlite3
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Tuple

import httpx

DB_PATH = Path(__file__).resolve().parent / "rag_data.db"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

MAX_PAIRS = 2                       # drug pairs searched per question
ARTICLES_PER_PAIR = 2               # articles kept per pair
CACHE_TTL_SECONDS = 30 * 24 * 3600
REQUEST_TIMEOUT = 6                 # seconds per HTTP request
TOTAL_TIMEOUT = 10                  # seconds for the whole PubMed step


def _params(extra: dict) -> dict:
    p = {"tool": "ehealth-medbot", **extra}
    if os.getenv("NCBI_API_KEY"):
        p["api_key"] = os.getenv("NCBI_API_KEY")
    if os.getenv("NCBI_EMAIL"):
        p["email"] = os.getenv("NCBI_EMAIL")
    return p


# cache
def _cache_get(key: str):
    try:
        con = sqlite3.connect(DB_PATH)
        try:
            con.execute(
                "CREATE TABLE IF NOT EXISTS pubmed_cache (key TEXT PRIMARY KEY, fetched_at REAL, payload TEXT)"
            )
            row = con.execute("SELECT fetched_at, payload FROM pubmed_cache WHERE key = ?", (key,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error as e:
        print(f"[PUBMED] cache read error: {e}")
        return None
    if row and time.time() - row[0] < CACHE_TTL_SECONDS:
        return json.loads(row[1])
    return None


def _cache_put(key: str, articles: list) -> None:
    try:
        con = sqlite3.connect(DB_PATH)
        try:
            con.execute(
                "CREATE TABLE IF NOT EXISTS pubmed_cache (key TEXT PRIMARY KEY, fetched_at REAL, payload TEXT)"
            )
            con.execute(
                "INSERT OR REPLACE INTO pubmed_cache VALUES (?, ?, ?)",
                (key, time.time(), json.dumps(articles)),
            )
            con.commit()
        finally:
            con.close()
    except sqlite3.Error as e:
        print(f"[PUBMED] cache write error: {e}")


# query + parsing 
def _term(names: List[str], field: str) -> str:
    parts = []
    for n in names:
        clean = n.replace('"', "").strip()
        if clean:
            parts.append(f'"{clean}"[{field}]')
    return "(" + " OR ".join(parts) + ")"


def build_queries(a_names: List[str], b_names: List[str]) -> List[str]:
    """
    Strict first, broader only if the strict query finds nothing:
      1. both drugs in the TITLE and the paper is tagged/titled as a drug interaction
      2. both drugs in title/abstract and 'Drug Interactions' is a MAJOR topic of the paper
    (A paper that merely mentions both drugs in passing, e.g. a drug review, matches neither.)
    """
    strict = (
        f'({_term(a_names, "ti")} AND {_term(b_names, "ti")} '
        f'AND ("drug interactions"[MeSH Terms] OR interaction*[ti]))'
    )
    broad = (
        f'({_term(a_names, "tiab")} AND {_term(b_names, "tiab")} '
        f'AND "drug interactions"[MeSH Major Topic])'
    )
    return [strict, broad]


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split()) if el is not None else ""


def parse_articles(xml_text: str) -> list:
    root = ET.fromstring(xml_text)
    out = []
    for art in root.findall(".//PubmedArticle"):
        pmid = _text(art.find(".//MedlineCitation/PMID"))
        title = _text(art.find(".//ArticleTitle"))
        parts = []
        for ab in art.findall(".//Abstract/AbstractText"):
            t = _text(ab)
            if t:
                label = ab.get("Label")
                parts.append(f"{label}: {t}" if label else t)
        year = _text(art.find(".//JournalIssue/PubDate/Year")) or _text(
            art.find(".//JournalIssue/PubDate/MedlineDate")
        )[:4]
        if pmid and title:
            out.append({
                "pmid": pmid,
                "title": title,
                "abstract": " ".join(parts),
                "journal": _text(art.find(".//Journal/Title")),
                "year": year,
            })
    return out


async def _esearch(client: httpx.AsyncClient, term: str, retmax: int) -> List[str]:
    r = await client.get(
        f"{EUTILS}/esearch.fcgi",
        params=_params({"db": "pubmed", "term": term, "retmax": retmax, "sort": "relevance", "retmode": "json"}),
    )
    r.raise_for_status()
    return r.json()["esearchresult"].get("idlist", [])


async def _efetch(client: httpx.AsyncClient, ids: List[str]) -> list:
    if not ids:
        return []
    r = await client.get(
        f"{EUTILS}/efetch.fcgi",
        params=_params({"db": "pubmed", "id": ",".join(ids), "retmode": "xml"}),
    )
    r.raise_for_status()
    return parse_articles(r.text)


# public API
async def _pair_evidence(client, a_names: List[str], b_names: List[str]) -> list:
    label = f"{a_names[0]} + {b_names[0]}"
    # "v2|" so results cached by the older, looser query are ignored
    key = "v2|" + "|".join(sorted([a_names[0].lower(), b_names[0].lower()]))

    articles = _cache_get(key)
    if articles is None:
        try:
            ids = []
            for query in build_queries(a_names, b_names):
                ids = await _esearch(client, query, ARTICLES_PER_PAIR)
                if ids:
                    break
            articles = await _efetch(client, ids)
        except (httpx.HTTPError, ET.ParseError, KeyError, ValueError) as e:
            print(f"[PUBMED] {label}: {type(e).__name__}: {e}")
            return []                      # errors are not cached
        _cache_put(key, articles)
    return [{**a, "pair": label} for a in articles]


async def get_pubmed_evidence(pairs: List[Tuple[List[str], List[str]]], client=None) -> list:
    """
    pairs: [(names for drug A, names for drug B), ...] where each side lists synonyms
           (first name is the display name), e.g. (["Acetylsalicylic acid", "aspirin"], ["Warfarin"]).
    Returns a list of {"pair", "pmid", "title", "abstract", "journal", "year"}; [] if nothing/unavailable.
    """
    pairs = pairs[:MAX_PAIRS]
    if not pairs:
        return []
    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=REQUEST_TIMEOUT)
    results: list = []

    async def run():
        for a_names, b_names in pairs:
            results.extend(await _pair_evidence(client, a_names, b_names))

    try:
        await asyncio.wait_for(run(), timeout=TOTAL_TIMEOUT)
    except Exception as e:                  # includes timeouts; keep whatever we already got
        print(f"[PUBMED] stopped early: {type(e).__name__}: {e}")
    finally:
        if own_client:
            await client.aclose()
    return results