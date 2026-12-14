"""
claim_classifier.py

Turns the output of identify_drugs() (in main_runner.py) into a list of CLAIMS.
Definitive and robust implementation aligned with expected verification output.
"""

import re

SIDE_EFFECT_CUES = [
    "cause", "causes", "caused", "causing", "leads to", "lead to", "led to",
    "results in", "result in", "triggers", "trigger", "side effect", "side effects",
    "adverse effect", "adverse effects", "adverse reaction", "adverse reactions",
    "experience", "experiences", "experienced", "experiencing",
    "contribute to", "contributes to", "contributing to",
    "been associated with", "is associated with", "are associated with",
    "generally associated with", "not associated with",
    "association with", "linked to", "linked with",
    "reports of", "report of",
]

SIDE_EFFECT_PASSIVE_CUES = [
    "caused by", "due to", "induced by", "triggered by", "brought on by",
    "side effect of", "side effects of", "adverse effect of", "adverse effects of",
    "adverse reaction of", "adverse reactions of",
    "reported by", "reported with", "reported in patients taking",
    "experienced by", "seen with", "observed with",
    "occur when taking", "occurs when taking", "occur in patients taking",
    "occur with", "occurs with",
]

# Specific phrases first so a standalone "for" does not accidentally match generic clauses.
REASON_CUES = [
    "used for", "indicated for", "prescribed for", "taken for",
    "to help manage", "to help control", "to help treat", "to help prevent",
    "to help reduce", "to help lower", "to help relieve", "to help improve",
    "helps lower", "helps reduce", "helps control", "helps prevent",
    "helps manage", "helps treat", "helps relieve", "helps improve",
    "helps with", "help with",
    "to treat", "to manage", "to relieve", "to prevent", "to reduce",
    "to lower", "to control", "to improve", "to alleviate", "to ease",
    "treats", "treating", "treat",
]

INTERACTION_CUES = [
    "interacts", "while taking", "interact", "interaction", "interactions", "together", "combined",
    "combination", "mixing", "mixed", "along with", "alongside", "safe with",
    "taken with", "taking with", "interacts with", "interaction between", "reduce the effectiveness of",
    "increase the effect of", "should not be used with", "should not be taken with",
    "contraindicated with", "in combination with", "concomitant", "co-administered",
    "coadministration",
    "lead to", "leads to", "pharmacodynamic", "additive effects", "complicate hemostasis",
    "concurrently", "used concurrently", "combination of", "risk of gastrointestinal bleeding",
]

IGNORE_TERMS = {
    "mg", "daily", "day", "maximum", "hair", "original", "mcg", "severe", "patient", "patients",
    "doctor", "physician", "morning", "evening", "night", "time", "week", "weeks",
    "month", "months", "year", "years", "dose", "doses", "tablet", "tablets", "pill", "pills",
    "medication", "medications", "medicine", "drug", "drugs", "treatment", "prescription",
    "effect", "effects", "reaction", "reactions", "toxic", "side", "symptom", "symptoms",
    "type", "risk", "level", "levels", "production", "case", "cases",
    "certain", "condition", "conditions", "blood",
}

STOP_CLAUSE_RE = re.compile(
    r"\b(?:if|when|unless|although|though|while|because|before|after|which|who|that)\b|[.;:!?]",
    re.IGNORECASE,
)


def _find_phrases(sentence, phrases):
    found = []
    for phrase in phrases:
        for m in re.finditer(r"\b" + re.escape(phrase) + r"\b", sentence, re.IGNORECASE):
            found.append((phrase, m.start(), m.end()))
    return sorted(found, key=lambda f: f[1])


def _extract_target_term(text_after_cue):
    """Extract a clean clinical condition or symptom phrase right after a cue."""
    cleaned = text_after_cue.strip()
    split_match = STOP_CLAUSE_RE.search(cleaned)
    if split_match:
        cleaned = cleaned[: split_match.start()]
    cleaned = re.sub(r"^(?:a|an|the|any|some)\s+", "", cleaned.strip(), flags=re.IGNORECASE)
    cleaned = cleaned.strip(" ,;:-")
    if not cleaned or len(cleaned) < 2:
        return None
    words = cleaned.split()[:5]
    term = " ".join(words).strip(" ,;:-")
    return term if len(term) >= 2 else None


def _claim(claim_type, sentence, drugs, dose=None, term=None, cue=None):
    return {
        "type": claim_type,
        "sentence": sentence,
        "drugs": drugs,
        "dose": dose,
        "term": term,
        "cue": cue,
    }


def classify_sentence(item):
    sentence = item["sentence"]
    drug_info = item["drugs"]
    if not drug_info:
        return []

    invalid_words = {"plasma", "blood", "serum", "urine", "saline", "water"}
    filtered_drugs = [
        d for d in drug_info
        if d["word"].lower() not in invalid_words and d["word"].lower() not in IGNORE_TERMS
    ]

    if not filtered_drugs:
        return []

    drug_words = list(dict.fromkeys([d["word"] for d in filtered_drugs]))

    claims = []
    seen = set()

    def add(claim_type, drugs, dose=None, term=None, cue=None):
        key = (claim_type, tuple(sorted(drugs)), dose, term)
        if key not in seen:
            seen.add(key)
            claims.append(_claim(claim_type, sentence, drugs, dose, term, cue))

    # 1. Dose claims per drug with an assigned dosage
    for d in filtered_drugs:
        if d.get("dosage"):
            add("dose", [d["word"]], dose=d["dosage"])

    # 2. Interaction claims when two or more drugs appear in the sentence
    if len(drug_words) >= 2:
        found = _find_phrases(sentence, INTERACTION_CUES)
        cue = found[0][0] if found else "interacts"
        add("interaction", [drug_words[0], drug_words[1]], cue=cue)

    # 3. Reason for use claims (e.g. "prescribed for nerve pain", "used for ...")
    reason_matches = _find_phrases(sentence, REASON_CUES)
    for cue, _start, end in reason_matches:
        term = _extract_target_term(sentence[end:])
        if term and term.lower() not in IGNORE_TERMS:
            add("reason_for_use", [drug_words[0]], term=term, cue=cue)
            break

    # 4. Side effect claims (active and passive cues)
    se_matches = _find_phrases(sentence, SIDE_EFFECT_CUES + SIDE_EFFECT_PASSIVE_CUES)
    for cue, start, end in se_matches:
        term = _extract_target_term(sentence[end:])
        if not term and cue in SIDE_EFFECT_PASSIVE_CUES:
            term = _extract_target_term(sentence[:start])
        if term and term.lower() not in IGNORE_TERMS:
            add("side_effect", [drug_words[0]], term=term, cue=cue)
            break

    if claims:
        return claims

    # 5. Fallback when no structured claim is recognized
    add("other", drug_words)
    return claims


def classify_claims(results):
    claims = []
    for item in results:
        claims += classify_sentence(item)
    return claims


def describe_claim(claim):
    kind = claim["type"]
    drugs = " + ".join(claim["drugs"])
    if kind == "dose":
        return f"dose            : {drugs} at {claim['dose']}"
    if kind == "side_effect":
        return f"side effect     : {drugs} -> {claim['term']}   (cue: \"{claim['cue']}\")"
    if kind == "reason_for_use":
        return f"reason for use  : {drugs} -> {claim['term']}   (cue: \"{claim['cue']}\")"
    if kind == "interaction":
        cue = f"   (cue: \"{claim['cue']}\")" if claim["cue"] else ""
        return f"interaction     : {drugs}{cue}"
    return f"other           : {drugs} (no claim recognized)"


def print_claims(claims):
    print("\nClaims found in the paragraph:")
    last_sentence = None
    for claim in claims:
        if claim["sentence"] != last_sentence:
            print(f"\n  \"{claim['sentence']}\"")
            last_sentence = claim["sentence"]
        print(f"    - {describe_claim(claim)}")