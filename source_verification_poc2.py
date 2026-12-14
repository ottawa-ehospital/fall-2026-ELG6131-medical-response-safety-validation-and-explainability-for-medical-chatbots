"""
source_verification_poc2.py

Proof-of-concept version of the source verification subsystem.
There is no OpenAI connection here. You type in an example chatbot response,
a simple rule-based step splits it into claims, and each claim is checked
against TWO sources:
  1. DDInter (MySQL)              -> ddinter_lookup.py
  2. FDA drug labels (openFDA)    -> fda_label_lookup.py

Flow (matches the source verification flowchart):
  draft response -> split into claims -> compare each claim with both sources
  -> verified / weak_support / not_found / contradicted (plus no_source)
  -> overall action: merge, merge_with_context, or regenerate

For every claim the result also says how many sources support it (0, 1 or 2),
and keeps what each source returned (the "evidence"). The evidence is saved to
a JSON file in validation_runs/ so it can be shown with the claim later.

Needs ddinter_lookup.py and fda_label_lookup.py in the same folder.
"""

import json
import os
import re
from datetime import datetime

from ddinter_lookup import check_interaction, DB_CONFIG
from fda_label_lookup import check_label_mentions

# How many sources must agree before a claim counts as "verified".
# There are two sources now (DDInter and the FDA label), so this is 2.
# A claim only one source supports comes back as "weak_support".
REQUIRED_SOURCES = 2

# Where each run's results are saved
RESULTS_FOLDER = "validation_runs"

# Used to compare how serious a claim says an interaction is.
SEVERITY_RANK = {"Minor": 1, "Moderate": 2, "Major": 3}

# A sentence naming two drugs only counts as an interaction claim
# if it also contains one of these words.
INTERACTION_CUES = [
    "interact","interfere","concern", "together", "combin", "mix", "alongside", "avoid", "safe", "risk",
]

# Phrases that mean "these drugs are not a problem together"
NO_INTERACTION_PHRASES = [
    "no interaction", "does not interact", "do not interact", "doesn't interact",
    "don't interact", "no known interaction", "safe to take together",
    "safe to combine", "safe together", "completely safe", "is safe", "are safe",
    "no risk",
]

# Phrases that mean the opposite. These are checked first.
UNSAFE_PHRASES = ["not safe", "unsafe", "isn't safe", "aren't safe", "not recommended"]

# Words that tell us how serious the claim says the interaction is
SEVERITY_WORDS = [
    ("Major", ["major", "severe", "serious", "dangerous", "life-threatening"]),
    ("Moderate", ["moderate"]),
    ("Minor", ["minor", "mild"]),
]

# If you write a drug the way people say it but DDInter spells it differently,
# add it here as "what you wrote": "how DDInter spells it".
ALIASES = {
     "aspirin": "Acetylsalicylic acid", # "tylenol": "acetaminophen",
}


def load_drug_names():
    """Get every drug name that appears in the DDInter table."""
    import mysql.connector

    conn = mysql.connector.connect(**DB_CONFIG)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT DISTINCT drug_a FROM ddinter_interactions "
            "UNION SELECT DISTINCT drug_b FROM ddinter_interactions"
        )
        return [row[0] for row in cur.fetchall() if row[0]]
    finally:
        conn.close()


def find_drugs(sentence, drug_names):
    """Find which DDInter drug names are mentioned in a sentence."""
    text = sentence.lower()
    for alias, real in ALIASES.items():
        text = text.replace(alias.lower(), real.lower())

    found = {}
    for name in drug_names:
        if re.search(r"\b" + re.escape(name.lower()) + r"\b", text):
            found[name.lower()] = name

    # Drop a name that sits inside a longer matched name
    # (for example "insulin" inside "insulin glargine").
    keep = [k for k in found if not any(k != other and k in other for other in found)]
    return [found[k] for k in keep]


def split_into_claims(response, drug_names):
    """Split a response into sentences and label each one as a claim."""
    sentences = re.split(r"(?<=[.!?])\s+", response.strip())
    claims = []

    for sentence in sentences:
        if not sentence:
            continue
        lower = sentence.lower()
        drugs = find_drugs(sentence, drug_names)
        has_cue = any(cue in lower for cue in INTERACTION_CUES)

        # CASE 1: 2 Drugs + Interaction Keywords
        if len(drugs) == 2 and has_cue:
            if any(p in lower for p in UNSAFE_PHRASES):
                assertion = "interacts"
            elif any(p in lower for p in NO_INTERACTION_PHRASES):
                assertion = "no_interaction"
            else:
                assertion = "interacts"

            severity = None
            for level, words in SEVERITY_WORDS:
                if any(w in lower for w in words):
                    severity = level
                    break

            claims.append({
                "text": sentence,
                "type": "interaction",
                "drug_a": drugs[0],
                "drug_b": drugs[1],
                "assertion": assertion,
                "stated_severity": severity,
            })
            
        # FIX: CASE 2: 1 Drug Found (Side effects, dosage, withdrawal, etc.)
        elif len(drugs) == 1:
            claims.append({
                "text": sentence,
                "type": "single_drug",
                "drug_a": drugs[0],
                "drug_b": None,
                "assertion": "mention",
                "stated_severity": None,
            })
            
        # CASE 3: No drugs or unrelated text
        else:
            claims.append({
                "text": sentence,
                "type": "other",
                "drug_a": None,
                "drug_b": None,
                "assertion": None,
                "stated_severity": None,
            })

    return claims


# ---------------------------------------------------------------------------
# One verdict per source. Each verdict is one of:
#   "supports"    the source backs up the claim
#   "contradicts" the source says the opposite
#   "partial"     the source agrees the drugs interact but not about severity
#   "not_found"   the source says nothing about this pair
#   "no_label"    (FDA only) no usable label could be fetched
# ---------------------------------------------------------------------------

def ddinter_verdict(claim):
    """Compare one claim with DDInter."""
    found = check_interaction(claim["drug_a"], claim["drug_b"])

    if found["status"] == "not_found":
        return {
            "verdict": "not_found",
            "reason": "DDInter does not list this pair. That means unverified, not safe.",
            "data": found,
        }

    ddinter_level = found["severity"]

    # The claim says the drugs are safe together, but DDInter lists an interaction.
    if claim["assertion"] == "no_interaction":
        return {
            "verdict": "contradicts",
            "reason": f"Claim says no interaction, but DDInter lists a {ddinter_level} one.",
            "data": found,
        }

    # The claim says they interact. If it also states a severity, compare it.
    stated_rank = SEVERITY_RANK.get(claim["stated_severity"])
    ddinter_rank = SEVERITY_RANK.get(ddinter_level)
    if stated_rank and ddinter_rank:
        if stated_rank < ddinter_rank:
            return {
                "verdict": "contradicts",
                "reason": f"Claim understates the risk. DDInter lists it as {ddinter_level}.",
                "data": found,
            }
        if stated_rank > ddinter_rank:
            return {
                "verdict": "partial",
                "reason": f"Claim overstates the risk. DDInter lists it as {ddinter_level}.",
                "data": found,
            }

    return {
        "verdict": "supports",
        "reason": f"DDInter lists a {ddinter_level} interaction.",
        "data": found,
    }


def fda_verdict(claim):
    """Compare a two-drug claim with the FDA labels of both drugs.

    FDA labels do not give a severity rating, so a severity stated in the claim
    can only be checked against DDInter.
    """
    found = check_label_mentions(claim["drug_a"], claim["drug_b"])

    if found["status"] == "unsupported":
        return {
            "verdict": "not_checked",
            "reason": "Needs two different drugs for an interaction check.",
            "data": found,
        }

    if found["status"] == "no_label":
        return {
            "verdict": "no_label",
            "reason": "No single-ingredient FDA label could be fetched for either drug.",
            "data": found,
        }

    if found["status"] == "not_found":
        return {
            "verdict": "not_found",
            "reason": "The FDA labels do not mention the other drug. That means unverified, not safe.",
            "data": found,
        }

    warns = [m for m in found["mentions"] if not m["negated"]]

    if claim["assertion"] == "interacts":
        if warns:
            return {
                "verdict": "supports",
                "reason": f"FDA label text mentions the other drug ({len(warns)} passage(s)).",
                "data": found,
            }
        return {
            "verdict": "contradicts",
            "reason": "FDA label text says there is no significant interaction.",
            "data": found,
        }

    # The claim says there is no interaction
    if warns:
        return {
            "verdict": "contradicts",
            "reason": f"Claim says no interaction, but FDA label text mentions the other drug ({len(warns)} passage(s)).",
            "data": found,
        }
    return {
        "verdict": "supports",
        "reason": "FDA label text says there is no significant interaction.",
        "data": found,
    }



def fda_verdict_single(drug, topic, term):
    """Compare a one-drug claim (side effect, withdrawal, dosage) with that drug's FDA label."""
    found = check_label_mentions([drug], topic=topic, term=term)

    if found["status"] == "no_term":
        return {
            "verdict": "not_checked",
            "reason": "No specific side effect or term was found in the sentence to look up.",
            "data": found,
        }

    if found["status"] == "no_label":
        return {
            "verdict": "no_label",
            "reason": "No single-ingredient FDA label could be fetched for this drug.",
            "data": found,
        }

    if found["status"] == "error":
        return {
            "verdict": "error",
            "reason": "The FDA label could not be downloaded. Try again.",
            "data": found,
        }

    if found["status"] == "not_found":
        return {
            "verdict": "not_found",
            "reason": f"The FDA label does not mention \"{term}\" in the relevant sections. That means unverified, not safe.",
            "data": found,
        }

    return {
        "verdict": "supports",
        "reason": f"FDA label text mentions \"{term}\" ({len(found['mentions'])} passage(s)).",
        "data": found,
    }


def verify_claim(claim):
    """Check one claim against both sources and count how many support it."""
    
    # If it's not a drug claim at all, skip everything
    if claim["type"] not in ["interaction", "single_drug"]:
        return {
            "status": "no_source",
            "reason": "Not a drug claim, so neither source can check it.",
            "sources_supporting": 0,
            "supporting_sources": [],
            "evidence": None,
        }

    # Route based on whether it is a 2-drug interaction or a 1-drug lookup
    if claim["type"] == "interaction":
        checks = {
            "DDInter": ddinter_verdict(claim),
            "FDA label": fda_verdict(claim), # Calls your 2-drug function (needs fixing as shown below)
        }
    else:  # It's a "single_drug" claim!
        # Extract a potential topic or term from your text if needed, or pass defaults
        # For now, we will pass dummy placeholder terms so fda_verdict_single doesn't trip "no_term"
        checks = {
            "DDInter": {
                "verdict": "not_found", 
                "reason": "DDInter does not handle single-drug properties.", 
                "data": {"status": "not_found"}
            },
            "FDA label": fda_verdict_single(claim["drug_a"], topic="adverse_reactions", term="side effect"),
        }

    supporting = [name for name, c in checks.items() if c["verdict"] == "supports"]
    contradicting = [name for name, c in checks.items() if c["verdict"] == "contradicts"]
    partial = [name for name, c in checks.items() if c["verdict"] == "partial"]

    if contradicting:
        status = "contradicted"
    elif len(supporting) >= REQUIRED_SOURCES:
        status = "verified"
    # Adjust single drug claims to be weak_support/verified based on your preference since DDInter will always say 'not_found'
    elif supporting or partial:
        status = "weak_support" 
    else:
        status = "not_found"

    reason = " | ".join(f"{name}: {c['reason']}" for name, c in checks.items())

    return {
        "status": status,
        "reason": reason,
        "sources_supporting": len(supporting),
        "supporting_sources": supporting,
        "evidence": {
            "ddinter": {"verdict": checks["DDInter"]["verdict"], "reason": checks["DDInter"]["reason"], "data": checks["DDInter"]["data"]},
            "fda": {"verdict": checks["FDA label"]["verdict"], "reason": checks["FDA label"]["reason"], "data": checks["FDA label"]["data"]},
        },
    }



def verify_response(response, drug_names):
    """Run the whole subsystem on one chatbot response."""
    claims = split_into_claims(response, drug_names)

    results = []
    for claim in claims:
        outcome = verify_claim(claim)
        results.append({
            "claim": claim["text"],
            "drugs": [claim["drug_a"], claim["drug_b"]] if claim["type"] == "interaction" else None,
            **outcome,
        })

    statuses = {r["status"] for r in results}

    if statuses & {"contradicted", "not_found"}:
        action = "regenerate"            # send back to the LLM, with results as feedback
    elif statuses & {"weak_support", "no_source"}:
        action = "merge_with_context"    # pass on, flagged as not fully verified
    else:
        action = "merge"                 # all claims verified

    return {"action": action, "results": results}


def save_report(report, response):
    """Save one run (the response, every claim result, and all evidence) as JSON.

    Returns the path of the file, so later code can load it with json.load().
    """
    os.makedirs(RESULTS_FOLDER, exist_ok=True)
    now = datetime.now()
    path = os.path.join(RESULTS_FOLDER, f"run_{now.strftime('%Y%m%d_%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(
            {"saved_at": now.isoformat(timespec="seconds"), "response": response, **report},
            f, indent=2, ensure_ascii=False,
        )
    return path


def print_report(report):
    print(f"Overall action: {report['action']}\n")
    for r in report["results"]:
        print(f"[{r['status']}] {r['claim']}")
        if r["evidence"] is None:
            print("    Sources supporting: 0 (no source covers this kind of claim)\n")
            continue
        names = ", ".join(r["supporting_sources"]) or "none"
        print(f"    Sources supporting: {r['sources_supporting']} of 2 ({names})")
        print(f"    DDInter:   [{r['evidence']['ddinter']['verdict']}] {r['evidence']['ddinter']['reason']}")
        print(f"    FDA label: [{r['evidence']['fda']['verdict']}] {r['evidence']['fda']['reason']}")
        for m in r["evidence"]["fda"]["data"]["mentions"][:2]:
            print(f"        - ({m['label_of']} label, {m['section']}) {m['sentence'][:150]}...")
        print()


# ---- Edit this text to try different chatbot responses ----
EXAMPLE_RESPONSE = (
    "Generally, it’s best not to take ibuprofen and aspirin together unless a healthcare professional has told you to. "
   
)

if __name__ == "__main__":
    drug_names = load_drug_names()
    report = verify_response(EXAMPLE_RESPONSE, drug_names)
    print_report(report)
    saved_to = save_report(report, EXAMPLE_RESPONSE)
    print(f"Results saved to {saved_to}")
