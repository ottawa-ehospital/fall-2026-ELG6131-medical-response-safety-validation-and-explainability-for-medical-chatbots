"""
verdict.py

Step 3 of the validation: turn the source votes (from source_votes.py) into a verdict.

For each claim:

  incorrect           at least one source CONTRADICTS the claim
                      (if other sources support it, the sources disagree. That is still flagged
                      as incorrect, to be safe, and the reason says so)
  correct             enough sources SUPPORT it, and at least one of them is authoritative for
                      that kind of claim
  not enough sources  anything else (no support, or support from too few / only weak sources)

"Silent" votes never count for or against a claim. A claim nobody has written about is
"not enough sources", never "incorrect".

For the whole paragraph:

  incorrect           if any claim is incorrect
  correct             if every checkable claim is correct
  not enough sources  otherwise

Claims of type "other" (a drug is named but no claim was recognized) are listed as "not checked"
and are left out of the overall verdict.
"""

from claim_classifier import describe_claim

CORRECT = "correct"
INCORRECT = "incorrect"
NOT_ENOUGH = "not enough sources"

# Default number of sources needed if not explicitly overridden in MIN_SOURCES_BY_TYPE.
MIN_SUPPORTING_SOURCES = 2

# Custom threshold per claim type: reason_for_use requires only 1 supporting source (FDA label).
MIN_SOURCES_BY_TYPE = {
    "reason_for_use": 1,
    "side_effect": 2,  # 1 if Canada Vigilance is off
    "dose": 1,         # 1 if only DPD or FDA is sufficient
    "interaction": 2,  # interactions always need 2 sources (DDInter + FDA label)
}

# At least one supporting source must be authoritative for the claim type.
# Canada Vigilance is never authoritative: its reports are suspected and unverified.
AUTHORITATIVE_SOURCES = {
    "dose": {"DPD", "FDA label"},
    "side_effect": {"FDA label"},
    "interaction": {"DDInter", "FDA label"},
    "reason_for_use": {"FDA label"},
}


def judge_claim(claim, votes):
    """Returns {"claim", "votes", "verdict", "reason"} for one claim."""
    if claim["type"] == "other":
        return {
            "claim": claim,
            "votes": votes,
            "verdict": None,
            "reason": "no recognizable claim, so there is nothing to check",
        }

    supporting = [v["source"] for v in votes if v["vote"] == "supports"]
    contradicting = [v["source"] for v in votes if v["vote"] == "contradicts"]
    authoritative = AUTHORITATIVE_SOURCES.get(claim["type"], set())

    # Determine dynamically the number of sources required for this specific claim type
    required_sources = MIN_SOURCES_BY_TYPE.get(
        claim["type"], MIN_SUPPORTING_SOURCES
    )

    if contradicting:
        reason = "contradicted by " + ", ".join(contradicting)
        if supporting:
            reason += f" (but supported by {', '.join(supporting)}, so the sources disagree)"
        verdict = INCORRECT
    elif len(supporting) >= required_sources and any(
        s in authoritative for s in supporting
    ):
        verdict = CORRECT
        reason = "supported by " + ", ".join(supporting)
    elif supporting:
        verdict = NOT_ENOUGH
        if len(supporting) < required_sources:
            need = f"at least {required_sources} supporting source(s) are needed for {claim['type']}"
        else:
            need = "none of them is authoritative for this kind of claim"
        reason = f"supported by {', '.join(supporting)}, but {need}"
    else:
        verdict = NOT_ENOUGH
        reason = "no source supports it"

    return {"claim": claim, "votes": votes, "verdict": verdict, "reason": reason}


def judge_claims(voted_claims):
    """voted_claims is the list returned by vote_on_claims(). Returns one judged entry per claim."""
    return [judge_claim(entry["claim"], entry["votes"]) for entry in voted_claims]


def overall_verdict(judged_claims):
    """One verdict for the whole paragraph. Returns (verdict, reason)."""
    checked = [j for j in judged_claims if j["verdict"] is not None]
    if not checked:
        return NOT_ENOUGH, "there is no claim that a source can check"

    incorrect = [j for j in checked if j["verdict"] == INCORRECT]
    if incorrect:
        return INCORRECT, f"{len(incorrect)} of {len(checked)} claim(s) incorrect"

    not_enough = [j for j in checked if j["verdict"] == NOT_ENOUGH]
    if not_enough:
        return NOT_ENOUGH, f"{len(not_enough)} of {len(checked)} claim(s) have not enough sources"

    return CORRECT, f"all {len(checked)} claim(s) are supported"


def print_verdicts(judged_claims):
    """Print the verdict for each claim, then the overall verdict."""
    print("\nVerdict for each claim:")
    for j in judged_claims:
        label = j["verdict"] if j["verdict"] else "not checked"
        print(f"\n  {describe_claim(j['claim'])}")
        print(f"      -> {label.upper()}: {j['reason']}")

    verdict, reason = overall_verdict(judged_claims)
    print(f"\nOverall verdict: {verdict.upper()} ({reason})")