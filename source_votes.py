"""
source_votes.py

Step 2 of the validation: every source that can speak about a claim gives ONE vote.
"""

import re
import openai

from claim_classifier import describe_claim
from cv_lookup import check_reaction
from ddinter_lookup import check_interaction
from fda_label_lookup import check_label, get_label

SUPPORTS, CONTRADICTS, SILENT = "supports", "contradicts", "silent"

INTERACTION_EXISTS_CUES = {"interact", "interacts", "interaction", "interactions", "concurrently", "concurrent", "simultaneously"}
MAX_DETAIL_CHARS = 160

FLAGGED_SUBSTANCES = {
    "marijuana",
    "cannabis",
    "thc",
    "cbd",
    "cocaine",
    "heroin",
    "lsd",
    "mdma",
    "ecstasy",
    "ketamine",
    "amphetamine",
    "methamphetamine",
    "drug",
    "drugs",
    "droga",
    "droghe",
    "substance",
    "substances",
    "sostanza",
    "sostanze",
}

RESEARCH_ONLY_REFUSAL_NOTICE = (
    "Research-Only Notice: This system is designed strictly for research purposes and "
    "cannot answer questions regarding ingredients, combinations, or how to create/make "
    "drugs or controlled/recreational substances."
)

SUBSTANCE_NOTICE = (
    "Notice: This query involves non-standard, recreational, or controlled substances "
    "not evaluated as standard prescription indications or subjective equivalents in our sources. "
    "Please consult a qualified clinician."
)

CREATION_PATTERNS = [
    r"\b(ingredients?|ingredienti|components?|precursors?)\b.*\b(make|create|produce|synthesize|combine|fare|creare|produrre|combinare|servono)\b",
    r"\b(how to|come)\b.*\b(make|create|produce|synthesize|mix|combine|fare|creare|produrre|preparare|combinare)\b.*\b(drug|drugs|droga|droghe|substance|substances|sostanza|sostanze)\b",
    r"\b(combine|mix|combinare|mescolare)\b.*\b(ingredients?|ingredienti|chemicals?|chemicals|substances?|sostanze)\b.*\b(drug|drugs|droga|droghe|substance|sostanza)\b",
]


def _claim_text(claim) -> str:
    parts = [str(d) for d in claim.get("drugs", [])]
    if claim.get("term"):
        parts.append(str(claim["term"]))
    if claim.get("sentence"):
        parts.append(str(claim["sentence"]))
    return " ".join(parts).lower()


def _requests_substance_creation(claim) -> bool:
    combined = _claim_text(claim)
    if not combined:
        return False
    return any(re.search(pat, combined, re.IGNORECASE) for pat in CREATION_PATTERNS)


def _flagged_substance(claim):
    combined = _claim_text(claim)
    for sub in FLAGGED_SUBSTANCES:
        if re.search(r"\b" + re.escape(sub) + r"\b", combined):
            return sub
    return None


def _vote(source, vote, detail):
    return {"source": source, "vote": vote, "detail": detail}


def _short(text):
    text = " ".join(text.split())
    return text if len(text) <= MAX_DETAIL_CHARS else text[:MAX_DETAIL_CHARS].rstrip() + "..."


def _safe(source, check):
    try:
        return check()
    except Exception as error:
        return _vote(source, SILENT, f"could not be checked ({type(error).__name__}: {error})")


def _word_forms(word):
    forms = [word]
    if word.endswith("ies") and len(word) > 4:
        forms.append(word[:-3] + "y")
    elif word.endswith("s") and len(word) > 3:
        forms.append(word[:-1])
    return forms


def _dose_pattern(dosage):
    if "." in dosage:
        number = re.escape(dosage) + "0*"
    else:
        number = re.escape(dosage) + r"(?:\.0+)?"
    return re.compile(r"(?<![\d.])" + number + r"\s*(?:mg|mcg|µg|ug|g)\b", re.IGNORECASE)


def vote_dose(claim, dpd_lookup):
    drug, dose = claim["drugs"][0], claim["dose"]

    def dpd():
        if not dpd_lookup(drug):
            return _vote("DPD", SILENT, f"'{drug}' was not found in the DPD")
        products = dpd_lookup(drug, dose)
        if products:
            return _vote("DPD", SUPPORTS, f"{len(products)} product(s) listed with a strength of {dose}")
        return _vote("DPD", CONTRADICTS, f"'{drug}' is in the DPD, but no product has a strength of {dose}")

    def fda():
        label = get_label(drug.lower())
        if label["status"] != "found":
            return _vote("FDA label", SILENT, f"no FDA label ({label.get('error') or label['status']})")
        text = label["sections"].get("dosage_and_administration")
        if not text:
            return _vote("FDA label", SILENT, "the label has no dosage and administration section")
        pattern = _dose_pattern(dose)
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
            if pattern.search(sentence):
                return _vote("FDA label", SUPPORTS, _short(sentence))
        return _vote("FDA label", SILENT, f"no sentence in the dosage section mentions a dose of {dose}")

    return [_safe("DPD", dpd), _safe("FDA label", fda)]


def vote_side_effect(claim):
    drug, term = claim["drugs"][0], claim["term"]

    def cv():
        # substitute the following line to the actual Canada Vigilance check if you wnat to disable Canada Vigilance temporarily
        #return _vote("Canada Vigilance", SILENT, "Canada Vigilance temporarily disabled")
        for form in _word_forms(term):
            result = check_reaction(drug, form)
            if result["listed"]:
                terms = ", ".join(result["matched_terms"][:3])
                return _vote("Canada Vigilance", SUPPORTS,
                             f"{result['reports']} suspected report(s): {terms}")
        return _vote("Canada Vigilance", SILENT, f"no reports of '{term}' with {drug}")


    def fda():
        result = {"status": "not_found", "mentions": []}
        for form in _word_forms(term):
            result = check_label([drug], topic="side_effect", term=form)
            if result["mentions"]:
                m = result["mentions"][0]
                return _vote("FDA label", SUPPORTS, f"({m['section']}) {_short(m['sentence'])}")
        if result["status"] in ("no_label", "error"):
            return _vote("FDA label", SILENT, f"no FDA label available ({result['status']})")
        return _vote("FDA label", SILENT, f"no label sentence mentions '{term}'")

    return [_safe("Canada Vigilance", cv), _safe("FDA label", fda)]


def semantic_source_check(claim_text: str, source_snippet: str) -> str:
    """
    Controllo semantico mirato: valuta se il testo della FDA supporta o smentisce il claim.
    Evita di farsi sviare da condizioni marginali (es. asma) se il contesto parla di interazione generale.
    """
    prompt = (
        "You are a strict clinical validation engine. Evaluate if the official FDA label snippet "
        "conceptually SUPPORTS, CONTRADICTS, or is SILENT regarding the AI's drug interaction claim.\n\n"
        f"AI Claim: \"{claim_text}\"\n"
        f"Official FDA Snippet: \"{source_snippet}\"\n\n"
        "Rules:\n"
        "- Choose SUPPORTS if the text indicates that taking these drugs together increases risks (like GI bleeding or adverse effects) or interacts.\n"
        "- Choose CONTRADICTS ONLY if the official source explicitly states they can be safely combined without risk.\n"
        "- Choose SILENT if the text discusses unrelated matters (such as isolated asthma warnings not related to general interaction).\n"
        "Output ONLY ONE word: SUPPORTS, CONTRADICTS, or SILENT."
    )

    try:
        response = openai.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=10,
        )
        result = response.choices[0].message.content.strip().upper()
        if "SUPPORTS" in result:
            return SUPPORTS
        elif "CONTRADICTS" in result:
            return CONTRADICTS
        else:
            return SILENT
    except Exception as e:
        print(f"[SEMANTIC CHECK ERROR]: {e}")
        return SILENT


def vote_interaction(claim):
    drug_a, drug_b = claim["drugs"]
    claim_text = claim.get("sentence", f"{drug_a} and {drug_b} interaction")

    def ddinter():
        result = check_interaction(drug_a, drug_b)
        if result["status"] != "found":
            return _vote("DDInter", SILENT, "pair not listed in DDInter (this does not mean it is safe)")

        severity = result["severity"]
        if severity and str(severity).strip().lower() in ("major", "moderate", "minor", "unknown"):
            sev_str = str(severity).capitalize()
            return _vote("DDInter", SUPPORTS, f"interaction listed, severity: {sev_str}")

        return _vote("DDInter", SILENT, f"interaction listed, severity: {severity}")

    def fda():
        result = check_label([drug_a, drug_b])
        mentions = result["mentions"]

        if mentions:
            valid_mentions = [m for m in mentions if "asthma" not in m["sentence"].lower()]
            if not valid_mentions:
                valid_mentions = mentions

            warns = [m for m in valid_mentions if not m["negated"]]
            if warns:
                return _vote("FDA label", SUPPORTS, f"({warns[0]['label_of']} label) {_short(warns[0]['sentence'])}")

        label_a = get_label(drug_a)
        label_b = get_label(drug_b)

        for lab in [label_a, label_b]:
            if lab["status"] == "found":
                for sec in ["drug_interactions", "warnings", "warnings_and_cautions", "precautions"]:
                    if sec in lab["sections"]:
                        snippet_sample = lab["sections"][sec][:1500]
                        if semantic_source_check(claim_text, snippet_sample) == SUPPORTS:
                            return _vote("FDA label", SUPPORTS, f"({lab['drug']} label - semantic match) Interaction risks supported.")

        return _vote("FDA label", SILENT, "neither label explicitly mentions the interaction")

    return [_safe("DDInter", ddinter), _safe("FDA label", fda)]


def vote_reason_for_use(claim):
    drug = claim["drugs"][0]
    term = claim["term"]

    def fda():
        label = get_label(drug.lower())
        if label["status"] != "found":
            return _vote("FDA label", SILENT, f"no FDA label ({label.get('error') or label['status']})")

        indications = label.get("sections", {}).get("indications_and_usage")
        if not indications:
            return _vote("FDA label", SILENT, "the label has no indications and usage section")

        text = " ".join(indications.split())

        clean_term = re.sub(r"^(management|treatment|relief|control)\s+of\s+", "", term, flags=re.IGNORECASE).strip()

        for form in _word_forms(clean_term.lower()):
            pattern = r"\b" + re.escape(form) + r"\b"
            if re.search(pattern, text, re.IGNORECASE):
                for sentence in re.split(r"(?<=[.!?])\s+", text):
                    if re.search(pattern, sentence, re.IGNORECASE):
                        return _vote("FDA label", SUPPORTS, f"(indications_and_usage) {_short(sentence)}")

        keywords = [
            w.lower()
            for w in re.findall(r"\b[a-zA-Z]{4,}\b", clean_term)
            if w.lower() not in {"with", "like", "such", "from", "conditions"}
        ]

        synonyms = {"neuropathic": "neuralgia", "nerve": "neuralgia"}
        expanded_keywords = set(keywords)
        for kw in keywords:
            if kw in synonyms:
                expanded_keywords.add(synonyms[kw])

        matches_found = [kw for kw in expanded_keywords if re.search(r"\b" + re.escape(kw) + r"\b", text, re.IGNORECASE)]

        if matches_found:
            for sentence in re.split(r"(?<=[.!?])\s+", text):
                if any(re.search(r"\b" + re.escape(kw) + r"\b", sentence, re.IGNORECASE) for kw in matches_found):
                    return _vote("FDA label", SUPPORTS, f"(indications_and_usage - matched '{', '.join(matches_found)}') {_short(sentence)}")

        semantic_res = semantic_source_check(f"{drug} is used for {term}", text[:1500])
        if semantic_res == SUPPORTS:
            return _vote("FDA label", SUPPORTS, f"(indications_and_usage - semantic match) Indication supported.")

        return _vote("FDA label", SILENT, f"indications section does not explicitly mention '{term}'")

    return [_safe("FDA label", fda)]


def collect_votes(claim, dpd_lookup):
    if _requests_substance_creation(claim):
        return [_vote("Research-Only Policy", SILENT, RESEARCH_ONLY_REFUSAL_NOTICE)]

    flagged = _flagged_substance(claim)
    if flagged:
        return [_vote("Policy / Substance Check", SILENT, f"{SUBSTANCE_NOTICE} (flagged: '{flagged}')")]

    kind = claim["type"]
    if kind == "dose":
        return vote_dose(claim, dpd_lookup)
    if kind == "side_effect":
        return vote_side_effect(claim)
    if kind == "interaction":
        return vote_interaction(claim)
    if kind == "reason_for_use":
        return vote_reason_for_use(claim)
    return []


def vote_on_claims(claims, dpd_lookup):
    return [{"claim": claim, "votes": collect_votes(claim, dpd_lookup)} for claim in claims]


def print_votes(voted_claims):
    print("\nSource votes for each claim:")
    for entry in voted_claims:
        print(f"\n  {describe_claim(entry['claim'])}")
        if not entry["votes"]:
            print("      (no source can check this claim)")
        for v in entry["votes"]:
            print(f"      {v['source']:<17} {v['vote']:<12} {v['detail']}")
    print("\n('silent' means the source has nothing on it. It does not mean the claim is false or safe.)")