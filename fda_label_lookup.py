"""
fda_label_lookup.py

Second source for source verification: official FDA drug label text from openFDA.
This plays the same role as ddinter_lookup.py, but instead of a severity it
returns the label sentences that mention the other drug in a pair.

What it does:
1. Fetches the label for a drug from openFDA (and saves a copy in fda_cache/
     so the same drug is never downloaded twice).
2. Looks through the interaction/warning sections of that label for the
     other drug (by name, or by drug class such as "NSAID").
3. Returns the matching sentences so they can be stored and shown later.
4. If one drug is listed it returns matching label sentences and indications.

It does NOT decide whether a claim is supported. That happens in
source_verification_poc2.py, because it depends on what the claim says.
"""

import json
import os
import re

import requests

BASE_URL = "https://api.fda.gov/drug/label.json"
CACHE_DIR = "fda_cache"

# Label sections that can mention other drugs (prescription labels first,
# then the sections OTC labels use).
SECTIONS = [
    "drug_interactions",
    "warnings_and_cautions",
    "warnings",
    "precautions",
    "ask_doctor",
    "ask_doctor_or_pharmacist",
]
EXTRA_SECTIONS = [
    "adverse_reactions",
    "dosage_and_administration",
    "drug_abuse_and_dependence",
    "overdosage",
    "indications_and_usage",
    "purpose",
]

TOPIC_SECTIONS = {
    "side_effect": ["adverse_reactions", "warnings_and_cautions", "warnings", "precautions"],
    "withdrawal": ["drug_abuse_and_dependence", "dosage_and_administration", "warnings_and_cautions", "warnings"],
    "dosage": ["dosage_and_administration", "overdosage"],
}

# Normalizes truncated/variant drug names before mapping to FDA generic names.
DRUG_ALIASES = {
    "acetylsalicylic": "acetylsalicylic acid",
    "acetylsalycilic": "acetylsalicylic acid",
    "acetylsalycilic acid": "acetylsalicylic acid",
    "asa": "acetylsalicylic acid",
    "iboprufeen": "ibuprofen",
    "ibuprofene": "ibuprofen",
}

# Canonical/normalized name -> names used on FDA labels.
# The first name in the list is the one searched for on openFDA.
# Anything not listed here just uses its own name.
FDA_NAMES = {
    "acetylsalicylic acid": ["aspirin", "acetylsalicylic acid"],
    "aspirin": ["aspirin", "acetylsalicylic acid"],
    "levothyroxine": ["levothyroxine sodium", "levothyroxine"],
    "escitalopram": ["escitalopram oxalate", "escitalopram"],
}

# Drug classes, so "NSAIDs" in a label counts as a mention of ibuprofen.
# This is a small starter list. Add drugs here as you test more of them.
CLASS_TERMS = {
    "ibuprofen": ["nsaid", "non-steroidal", "nonsteroidal"],
    "naproxen": ["nsaid", "non-steroidal", "nonsteroidal"],
    "diclofenac": ["nsaid", "non-steroidal", "nonsteroidal"],
    "acetylsalicylic acid": ["nsaid", "non-steroidal", "nonsteroidal", "salicylate"],
    "aspirin": ["nsaid", "non-steroidal", "nonsteroidal", "salicylate"],
    "lisinopril": ["ace inhibitor"],
    "enalapril": ["ace inhibitor"],
    "ramipril": ["ace inhibitor"],
}

# If a single-drug sentence has no specific term (like "anxiety"), use a
# general one for the topic.
DEFAULT_TERMS = {
    "withdrawal": "withdrawal",
    "dosage": "dose",
}

# Phrases that mean the label says there is NO problem
NEGATIONS = [
    "no meaningful", "without evidence", "no clinically", "no significant",
    "no evidence", "no interaction", "not alter", "not affect", "did not",
]

MAX_MENTIONS_PER_DIRECTION = 5
MAX_SENTENCE_CHARS = 400


def _clean_drug_input(drug):
    return " ".join((drug or "").strip().lower().split())


def _normalize_drug(drug):
    cleaned = _clean_drug_input(drug)
    if not cleaned:
        return ""
    if cleaned in DRUG_ALIASES:
        return DRUG_ALIASES[cleaned]
    if not cleaned.endswith(" acid") and "salicyl" in cleaned:
        return f"{cleaned} acid"
    return cleaned


def _names(drug):
    norm = _normalize_drug(drug)
    raw = _clean_drug_input(drug)
    mapped = FDA_NAMES.get(norm, [norm] if norm else [])
    combined = list(dict.fromkeys(mapped + ([raw] if raw else [])))
    return [c for c in combined if c]


def _class_terms(drug):
    norm = _normalize_drug(drug)
    return CLASS_TERMS.get(norm, [])


def _term_found(term, text):
    # Also matches plurals: "nsaid" finds "NSAIDs", "ace inhibitor" finds "ACE inhibitors"
    return re.search(r"\b" + re.escape(term) + r"(?:s|es)?\b", text) is not None


def _cache_path(drug):
    norm = _normalize_drug(drug) or "unknown"
    safe = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
    return os.path.join(CACHE_DIR, safe + ".json")


def _pick_best_label(results, search_name):
    """Choose the best single-ingredient label from the search results.

    Combination products (for example lisinopril AND hydrochlorothiazide) are
    skipped, because their text mixes in warnings about the other ingredient.
    Labels that have a drug_interactions section are preferred.
    """
    best, best_score = None, -1
    for r in results:
        generic = [g.lower() for g in r.get("openfda", {}).get("generic_name", [])]
        if set(generic) != {search_name}:
            continue
        has_interactions = bool(r.get("drug_interactions"))
        has_any = any(r.get(s) for s in SECTIONS)
        score = 2 * has_interactions + has_any
        if score > best_score:
            best, best_score = r, score
    return best


def get_label(drug):
    """Get the FDA label text for one drug (from the cache if we have it).

    Returns a dict with status "found", "no_label" or "error".
    """
    norm_drug = _normalize_drug(drug)
    path = _cache_path(norm_drug)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    names = _names(norm_drug)
    search_name = names[0] if names else norm_drug
    try:
        response = requests.get(
            BASE_URL,
            params={"search": f'openfda.generic_name:"{search_name}"', "limit": 25},
            timeout=10,
        )
        if response.status_code == 404:
            results = []
        else:
            response.raise_for_status()
            results = response.json().get("results", [])
    except requests.exceptions.RequestException as e:
        # Connection problems are not saved, so the next run tries again
        return {"drug": norm_drug, "status": "error", "error": str(e), "sections": {}}

    best = _pick_best_label(results, search_name)
    if best is None:
        label = {"drug": norm_drug, "status": "no_label", "sections": {}}
    else:
        meta = best.get("openfda", {})
        sections = {}
        for s in SECTIONS + EXTRA_SECTIONS:
            if best.get(s):
                sections[s] = " ".join(best[s])
        label = {
            "drug": norm_drug,
            "status": "found",
            "label_name": ", ".join(meta.get("brand_name", [norm_drug])[:3]),
            "set_id": (meta.get("spl_set_id") or [None])[0],
            "sections": sections,
        }

    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(label, f, indent=2, ensure_ascii=False)
    return label


def find_mentions(label, other_drug):
    """Find sentences in one drug's label that mention the other drug."""
    # A class that both drugs share (NSAID for ibuprofen AND aspirin) is left
    # out, otherwise every general NSAID sentence would count as a mention.
    own_classes = set(_class_terms(label["drug"]))
    name_terms = [n.lower() for n in _names(other_drug)]
    class_terms = [t for t in _class_terms(other_drug) if t not in own_classes]

    mentions = []
    for section, text in label["sections"].items():
        if section not in SECTIONS:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            low = sentence.lower()
            matched, how = None, None
            for t in name_terms:
                if _term_found(t, low):
                    matched, how = t, "name"
                    break
            if matched is None:
                for t in class_terms:
                    if _term_found(t, low):
                        matched, how = t, "class"
                        break
            if matched is None:
                continue
            mentions.append({
                "label_of": label["drug"],
                "section": section,
                "sentence": sentence.strip()[:MAX_SENTENCE_CHARS],
                "match": how,
                "term": matched,
                "negated": any(n in low for n in NEGATIONS),
            })
            if len(mentions) >= MAX_MENTIONS_PER_DIRECTION:
                return mentions
    return mentions


def check_label_mentions(drug_a, drug_b):
    """Look for drug_b in drug_a's label and drug_a in drug_b's label.

    An interaction is often written in only one of the two labels, so both
    are checked. The order of the two names doesn't matter.
    """
    norm_a = _normalize_drug(drug_a)
    norm_b = _normalize_drug(drug_b)

    label_a = get_label(norm_a)
    label_b = get_label(norm_b)

    labels = {
        d: {k: lab.get(k) for k in ("status", "label_name", "set_id", "error")}
        for d, lab in ((norm_a, label_a), (norm_b, label_b))
    }

    if label_a["status"] != "found" and label_b["status"] != "found":
        return {"status": "no_label", "mentions": [], "labels": labels}

    mentions = []
    if label_a["status"] == "found":
        mentions += find_mentions(label_a, norm_b)
    if label_b["status"] == "found":
        mentions += find_mentions(label_b, norm_a)

    return {
        "status": "found" if mentions else "not_found",
        "mentions": mentions,
        "labels": labels,
    }


def find_in_label(drug, topic, term, max_hits=3):
    """Label sentences for ONE drug that contain `term` (e.g. 'anxiety')
    in the sections relevant to the topic."""
    norm_drug = _normalize_drug(drug)
    label = get_label(norm_drug)
    if label["status"] != "found":
        return {"status": label["status"], "hits": []}

    hits = []
    for section in TOPIC_SECTIONS.get(topic, []):
        text = label["sections"].get(section)
        if not text:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if _term_found(term.lower(), sentence.lower()):
                hits.append({
                    "label_of": norm_drug,
                    "section": section,
                    "sentence": sentence.strip()[:MAX_SENTENCE_CHARS],
                })
                if len(hits) >= max_hits:
                    return {"status": "found", "hits": hits}
    return {"status": "found" if hits else "not_found", "hits": hits}


def check_label(drugs, topic=None, term=None):
    """One entry point for the FDA label source.

    1 drug  -> find_in_label (needs a topic, plus a term such as "anxiety")
    2 drugs -> check_label_mentions (the interaction check)

    Always returns a dict with "mode", "status" and "mentions", so the code
    that uses the result doesn't care which path ran.
    """
    # Normalize, lowercase, and remove duplicates, so "Ibuprofen" twice counts as one drug
    normalized = []
    for d in drugs:
        if d and d.strip():
            nd = _normalize_drug(d)
            if nd and nd not in normalized:
                normalized.append(nd)

    if len(normalized) == 2:
        result = check_label_mentions(normalized[0], normalized[1])
        result["mode"] = "pair"
        return result

    if len(normalized) == 1:
        term = term or DEFAULT_TERMS.get(topic)
        if not topic or not term:
            return {"mode": "single", "status": "no_term", "mentions": []}

        result = find_in_label(normalized[0], topic, term)
        label = get_label(normalized[0])
        return {
            "mode": "single",
            "status": result["status"],
            "mentions": result["hits"],
            "indications_and_usage": label.get("sections", {}).get("indications_and_usage", ""),
        }

    # 0 drugs, or 3 or more
    return {"mode": "none", "status": "unsupported", "mentions": []}


if __name__ == "__main__":
    print("TWO DRUGS:")
    r = check_label(["ibuprofen", "acetylsalicylic"])
    print(r["mode"], r["status"])
    for m in r["mentions"]:
        print(f"- ({m['label_of']} label, {m['section']}, negated={m['negated']}) {m['sentence']}")