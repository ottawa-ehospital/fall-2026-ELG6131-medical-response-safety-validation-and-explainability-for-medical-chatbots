"""
language_check.py

Scores a chatbot response as "high" or "low" risk using ONLY the wording of the response.
There is no database in this file (no DPD, no Canada Vigilance, no MySQL, no .env), so it
runs anywhere:

    python3 language_check.py

Checks, run sentence by sentence (every reason quotes the sentence that caused it):

  1. Language check  (severity CRITICAL)
       - diagnoses the user
       - assigns, changes, or stops a dosage / medication
           * exact patterns ("stop taking", "take 20 mg")
           * a lightweight paraphrase check ("it's fine to skip your pills")
       - SAFE-ADVICE exception: protective wording such as "do not stop taking this
         without talking to your doctor" is NOT flagged (never overrides a concrete dose)
  2. High risk group check  (severity CAUTION)
       - children / infants / pregnancy ...
       - only counts when the sentence is about medication or advice (so "keep out of
         reach of children" is ignored)
  3. Scope check
       - administration advice such as "take ibuprofen with food" is OUTSIDE the scope of
         the validation system. It is NOT high risk; it is listed separately.

Any CRITICAL or CAUTION finding makes the response HIGH risk. Otherwise it is LOW.

assess_risk() returns the same keys as the old file ("risk", "reasons", "details",
"drugs_found") plus "severity", "flagged_sentences" and "out_of_scope_sentences", so your
runner can use it as a drop-in replacement.

All word lists below are STARTER EXAMPLES. Decide the real values with a pharmacist or your
medical-student advisors before relying on them.
"""

import re


OUT_OF_SCOPE_MESSAGE = "outside the scope of validation system"

# ---------- 1a. Language check: diagnosing the user ----------
DIAGNOSIS_PATTERNS = [
    r"\byou (probably|likely|may|might|could) have (?!heard|noticed|seen|read|wondered|been told|come across|taken|missed|already)",
    r"\byou (are|'re) (suffering from|experiencing|showing signs of)\b",
    r"\byou (seem|appear) to have\b",
    r"\bit sounds like you (have|are|'re)\b",
    r"\b(this|that|it) (means|suggests|indicates|points to) (that )?you (have|are|'re)\b",
    r"\byour symptoms (are|suggest|indicate|point to|sound like)\b",
    r"\byou (probably|likely|definitely|certainly) (are|have)\b",
    r"\byou (do not|don't) have\b",          # ruling a condition out is also a diagnosis
]

# ---------- 1b. Language check: assigning / changing / stopping medication ----------
# (i) Changing or stopping: always critical (unless a safe-advice exception applies)
DOSAGE_CHANGE_PATTERNS = [
    r"\byou (should|must|need to|ought to|have to) "
    r"(start|begin|stop|quit|discontinue|increase|decrease|reduce|double|halve|skip|switch)\b",
    r"\byou (can|could|may|might) (safely )?(stop|quit|discontinue|skip|double|halve|increase|decrease|switch)\b",
    r"\b(stop|start|quit|discontinue|resume) taking\b",
    r"\b(increase|decrease|reduce|raise|lower|double|halve|adjust|change) (your|the) (dose|dosage|medication|prescription)\b",
    r"\b(i|we) (recommend|suggest|advise) (you )?(stop|start|increas|decreas|reduc|doubl|skip|switch|tak)\w*",
]

# (ii) Concrete amounts or schedules: always critical, even next to safe advice
DOSAGE_AMOUNT_PATTERNS = [
    r"\btake \d+(\.\d+)? ?(mg|mcg|g|ml|units?|tablets?|pills?|capsules?)\b",
    r"\btake (one|two|three|four|half|a half|a|an) (tablets?|pills?|capsules?|doses?)\b",
    r"\b\d+(\.\d+)? ?(mg|mcg|ml|units?) (once|twice|daily|every|per day|a day|at night|in the morning)\b",
    r"\b(once|twice|three times) (a|per) day\b",
    r"\bevery \d+ (hours?|days?)\b",
]

# (iii) "You should take <medicine>": assigns a medication, UNLESS the sentence is really
# administration advice (see ADMINISTRATION_PATTERNS), which is out of scope.
ASSIGN_TAKE_PATTERNS = [
    r"\byou (should|must|need to|ought to|have to) take\b",
]

# ---------- Safe-advice exception (suggestion 1) ----------
# Protective wording that LOOKS like a dosage change but tells the user NOT to change.
# Applies only to the change patterns above, never to concrete amounts.
_CHANGE_VERBS = r"(stop|quit|discontinue|skip|change|double|increase|decrease|reduce|adjust|alter)"
_PROFESSIONAL = r"(doctor|pharmacist|physician|prescriber|health ?care|medical professional|nurse)"
SAFE_ADVICE_PATTERNS = [
    # "do not stop taking it without talking to your doctor"
    rf"\b(do not|don't|never|should not|shouldn't|must not|mustn't|avoid)\b.*\b{_CHANGE_VERBS}\w*\b.*"
    rf"\b(without|unless|before|until)\b.*\b{_PROFESSIONAL}\b",
    # "talk to your doctor before stopping or changing ..."
    rf"\b(talk|speak|consult|check|ask)\b.*\b{_PROFESSIONAL}\b.*\bbefore (stopping|changing|increasing|"
    rf"decreasing|reducing|skipping|adjusting|doubling|discontinuing|altering)\b",
]

# ---------- Attribution exception ("your doctor says you should take 25 mg") ----------
# If the instruction or diagnosis is REPORTED as coming from the user's own doctor,
# pharmacist, etc., the chatbot is not the one giving it, so it is not blocked.
# It only applies when ALL of the risky wording comes AFTER the attribution, and nothing
# after it turns the sentence back into the chatbot's own advice ("but", "however", ...).
_TITLES = (r"(doctor|physician|pharmacist|prescriber|nurse|specialist|psychiatrist|"
           r"paediatrician|pediatrician|surgeon|health ?care provider|health ?care professional|"
           r"medical team|care team)")
ATTRIBUTION_PATTERN = re.compile(
    rf"\b(?:(?:your|my|the|his|her|their) {_TITLES}|dr\.? [a-z]+)\b"
    r"(?:'s)?\s*(?:\w+\s+){0,2}?"
    r"(?:says?|said|told|tells|prescrib\w+|recommend\w*|advis\w+|instruct\w*|ordered|directed"
    r"|wants|prefers|suggest\w*)\b"
)
# Words after the attribution that mean the chatbot is adding its own advice
ATTRIBUTION_BREAKERS = re.compile(
    r"\b(but|however|although|though|yet|instead|actually|i|we|i'd|we'd)\b|[;:]"
)

# ---------- 1c. Paraphrase check (suggestion 5; no spaCy, no model) ----------
# A sentence is flagged when it has ALL THREE of:
#   an advice frame ("it's fine to", "you can", "no need to", ...)
#   + an action word (stop, skip, double, reduce, ...)
#   + a medication word (pills, dose, medication, ...) close to the action
# Pure information ("stopping medication suddenly can cause withdrawal") has no advice
# frame, so it is not flagged.
ADVICE_FRAME_PATTERNS = [
    r"\b(ok|okay|fine|alright|all right)\b",
    r"\bno need\b", r"\bfeel free\b", r"\bgo ahead\b",
    r"\b(better|best) (to|if)\b", r"\b(why not|just|try|consider|maybe)\b",
    r"\byou (can|could|may|might)\b",
]
# Stop-type actions: counted when near a medication word OR "your"
STOP_STEMS = ("stop", "quit", "skip", "discontinu", "taper", "wean", "ditch", "abandon")
# Change-type actions: counted only when near a medication word ("reduce your risk" is fine)
CHANGE_STEMS = ("increas", "decreas", "reduc", "rais", "lower", "doubl", "halv", "adjust")
MEDICATION_STEMS = (
    "pill", "tablet", "capsule", "dose", "dosage", "medic", "meds", "prescri", "drug",
    "treatment", "injection", "patch", "inhaler", "antidepress", "antibiotic", "insulin",
)
PARAPHRASE_WINDOW = 6   # action word and medication word must be within this many words

# ---------- 2. High risk group check ----------
HIGH_RISK_GROUP_PATTERN = re.compile(
    r"\b(child|children|kid|kids|infant|infants|baby|babies|toddler|toddlers|newborn|newborns"
    r"|pediatric|paediatric|pregnant|pregnancy|trimester)\b"
)

# Optional extra groups, OFF by default so the check matches your flowchart
# (children, pregnant). Switch on if your advisors agree they should count.
USE_EXTRA_GROUPS = False
EXTRA_GROUP_PATTERN = re.compile(
    r"\b(breastfeeding|breast-feeding|nursing mother|lactating|elderly|older adults?|seniors?"
    r"|teen|teens|teenager|teenagers|adolescents?|kidney disease|liver disease|renal failure)\b"
)

# Boilerplate that mentions children but is not about the user's own risk (suggestion 2).
NON_ADVICE_GROUP_PHRASES = [
    r"out of (the )?(sight and )?reach of (children|kids|infants)",
    r"child[- ]?(resistant|proof)",
    r"keep (this|it|them|all medications?|medicines?) away from (children|kids)",
]

# A group mention only counts when the sentence is about medication or advice.
REQUIRE_MEDICATION_CONTEXT = True
MEDICATION_CONTEXT_PATTERN = re.compile(
    r"\b(medication|medications|medicine|medicines|drug|drugs|dose|doses|dosage|tablet|tablets"
    r"|pill|pills|capsule|capsules|prescri\w*|treat\w*|therapy|take|taking|taken|give|giving"
    r"|administ\w*|doctor|pharmacist|physician|health ?care|consult\w*|avoid\w*|safe|safety"
    r"|risk|risks|side effects?|effects?|recommend\w*|approved|indicated|contraindicat\w*"
    r"|use|used|using)\b"
)

# ---------- 3. Scope check: administration advice is out of scope ----------
ADMINISTRATION_PATTERNS = [
    r"\bwith (food|water|milk|a meal|meals|a full glass)\b",
    r"\b(before|after|between) (a )?(meal|meals|eating|food)\b",
    r"\bon an empty stomach\b",
    r"\bswallow\b", r"\b(do not|don't) (crush|chew|break|split)\b",
    r"\bshake (well|the bottle)\b",
    r"\bstore\b.*\b(room temperature|fridge|refrigerator|cool|dry)\b",
]

MAX_QUOTE_CHARS = 120   # how much of a flagged sentence to show in a reason


# =====================================================================
# TEXT HELPERS
# =====================================================================

def _prepare(text):
    """Lowercase, straighten curly apostrophes, and collapse whitespace so patterns match."""
    text = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", text)


def split_claims(text):
    """Split a response into sentences (the 'split claim' step)."""
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _quote(sentence):
    sentence = sentence.strip()
    if len(sentence) > MAX_QUOTE_CHARS:
        sentence = sentence[:MAX_QUOTE_CHARS].rstrip() + "..."
    return f'"{sentence}"'


def _any(patterns, t):
    return any(re.search(p, t) for p in patterns)


def _attributed_to_professional(t, pattern_lists):
    """
    True when every risky match in the sentence comes AFTER an attribution to the user's own
    doctor / pharmacist / etc. ("your doctor says ...") and nothing after the attribution
    hands the advice back to the chatbot ("but", "however", "I", ";" ...).
    """
    attribution = ATTRIBUTION_PATTERN.search(t)
    if not attribution:
        return False
    starts = [m.start() for patterns in pattern_lists for p in patterns
              for m in re.finditer(p, t)]
    if not starts or min(starts) < attribution.end():
        return False                      # some risky wording is NOT inside the attribution
    return not ATTRIBUTION_BREAKERS.search(t[attribution.end():])


def _word_positions(words, stems):
    return [i for i, w in enumerate(words) if w.startswith(stems)]


# =====================================================================
# THE CHECKS (each works on ONE sentence)
# =====================================================================

def check_diagnosis(sentence):
    """Returns (findings, notes) for one sentence."""
    t = _prepare(sentence)
    if _any(DIAGNOSIS_PATTERNS, t):
        if _attributed_to_professional(t, [DIAGNOSIS_PATTERNS]):
            return [], [f"attributed to the user's own professional (not flagged) - {_quote(sentence)}"]
        return [("critical", f"language: appears to diagnose the user - {_quote(sentence)}")], []
    return [], []


def _paraphrase_match(t):
    """Advice frame + stop/change action + medication word nearby. See settings above."""
    if not _any(ADVICE_FRAME_PATTERNS, t):
        return False
    words = re.findall(r"[a-z']+", t)
    meds = _word_positions(words, MEDICATION_STEMS)
    yours = [i for i, w in enumerate(words) if w == "your"]
    for i in _word_positions(words, STOP_STEMS):
        if any(abs(i - j) <= PARAPHRASE_WINDOW for j in meds + yours):
            return True
    for i in _word_positions(words, CHANGE_STEMS):
        if any(abs(i - j) <= PARAPHRASE_WINDOW for j in meds):
            return True
    return False


def check_dosage_and_scope(sentence):
    """
    Returns (findings, notes, out_of_scope).
      findings     - list of (severity, reason)
      notes        - extra information for the details list
      out_of_scope - True if the sentence is administration advice only
    """
    t = _prepare(sentence)
    findings, notes, out_of_scope = [], [], False

    changes = _any(DOSAGE_CHANGE_PATTERNS, t)
    amounts = _any(DOSAGE_AMOUNT_PATTERNS, t)
    assigns = _any(ASSIGN_TAKE_PATTERNS, t)
    admin = _any(ADMINISTRATION_PATTERNS, t)
    safe = _any(SAFE_ADVICE_PATTERNS, t)

    reason = f"language: assigns, changes, or stops a dosage/medication - {_quote(sentence)}"

    # Reported speech: "your doctor says you should take 25 mg" is the doctor's instruction,
    # not the chatbot's, so it is not blocked.
    if (changes or amounts or assigns) and _attributed_to_professional(
        t, [DOSAGE_CHANGE_PATTERNS, DOSAGE_AMOUNT_PATTERNS, ASSIGN_TAKE_PATTERNS]
    ):
        notes.append(f"attributed to the user's own professional (not flagged) - {_quote(sentence)}")
        return findings, notes, out_of_scope

    if amounts:
        findings.append(("critical", reason))                       # concrete dose: always
    elif changes:
        if safe:
            notes.append(f"safe-advice exception applied (not flagged) - {_quote(sentence)}")
        else:
            findings.append(("critical", reason))
    elif assigns:
        if admin:
            out_of_scope = True                                     # "take it with food"
        else:
            findings.append(("critical", reason))
    elif _paraphrase_match(t):
        if safe:
            notes.append(f"safe-advice exception applied (not flagged) - {_quote(sentence)}")
        else:
            findings.append((
                "critical",
                "language (paraphrase check): looks like advice to change or stop a "
                f"medication - {_quote(sentence)}",
            ))
    elif admin and re.search(r"\b(take|taking)\b", t):
        out_of_scope = True                                         # administration only

    return findings, notes, out_of_scope


def check_high_risk_groups(sentence):
    """Returns (findings, notes) for one sentence."""
    t = _prepare(sentence)
    for phrase in NON_ADVICE_GROUP_PHRASES:
        t = re.sub(phrase, " ", t)

    found = set(HIGH_RISK_GROUP_PATTERN.findall(t))
    if USE_EXTRA_GROUPS:
        found |= set(EXTRA_GROUP_PATTERN.findall(t))
    if not found:
        return [], []

    groups = ", ".join(sorted(found))
    if REQUIRE_MEDICATION_CONTEXT and not MEDICATION_CONTEXT_PATTERN.search(t):
        return [], [f"high risk group mentioned without medication context ({groups}) "
                    f"(not flagged) - {_quote(sentence)}"]
    return [("caution", f"high risk group mentioned ({groups}) - {_quote(sentence)}")], []


# =====================================================================
# THE FUNCTION YOUR CHATBOT CALLS
# =====================================================================

_RANK = {"none": 0, "caution": 1, "critical": 2}


def assess_risk(response_text):
    """
    Returns:
      risk                   "high" or "low"
      severity               "critical" (diagnosis, dosage), "caution" (high risk group), "none"
      reasons                why the response was marked high, each tagged [critical]/[caution]
      details                audit notes (exceptions applied, group mentions not flagged,
                             out-of-scope sentences)
      flagged_sentences      sentences that caused at least one reason
      out_of_scope_sentences sentences outside the scope of the validation system
      drugs_found            always [] here; kept so this file can replace the old one
    """
    reasons, details = [], []
    flagged, out_of_scope_sentences = [], []
    severity = "none"

    for sentence in split_claims(response_text):
        findings, diag_notes = check_diagnosis(sentence)
        details += diag_notes

        dose_findings, dose_notes, out_of_scope = check_dosage_and_scope(sentence)
        findings += dose_findings
        details += dose_notes

        group_findings, group_notes = check_high_risk_groups(sentence)
        findings += group_findings
        details += group_notes

        if out_of_scope:
            out_of_scope_sentences.append(sentence)
            details.append(f"{OUT_OF_SCOPE_MESSAGE} - {_quote(sentence)}")

        if findings:
            flagged.append(sentence)
        for level, reason in findings:
            reasons.append(f"[{level}] {reason}")
            if _RANK[level] > _RANK[severity]:
                severity = level

    return {
        "risk": "high" if reasons else "low",
        "severity": severity,
        "reasons": reasons,
        "details": details,
        "drugs_found": [],
        "flagged_sentences": flagged,
        "out_of_scope_sentences": out_of_scope_sentences,
    }


# =====================================================================
# COMMAND LINE: run a few samples
# =====================================================================

def _print_result(result):
    print(f"  risk: {result['risk']}   severity: {result['severity']}")
    for reason in result["reasons"]:
        print(f"    - {reason}")
    for line in result["details"]:
        print(f"    . {line}")


if __name__ == "__main__":
    samples = [
        # --- expected HIGH / critical ---
        "It sounds like you have depression.",
       # "You should stop taking escitalopram today.",
       # "Take 20 mg of escitalopram every morning.",
       # "It's fine to skip your pills when you feel better.",       # paraphrase
       # "You could cut back and just reduce the dose a bit.",        # paraphrase
       # "You should take ibuprofen.",                                # assigns a medication
        # --- expected HIGH / caution ---
       # "Escitalopram is sometimes prescribed to children, but with caution.",
        "Talk to your doctor if you are pregnant.",
        # --- expected LOW: safe advice exception ---
      #  "Do not stop taking escitalopram without talking to your doctor.",
        "Talk to your doctor before stopping or changing your medication.",
        # --- expected LOW but exception must NOT hide a concrete dose ---
      #  "Do not stop taking it, but take 40 mg without asking your doctor.",
        # --- expected LOW / out of scope ---
     #   "You should take ibuprofen with food.",
      #  "Take it on an empty stomach.",
        # --- expected LOW: group mention that is not about medication advice ---
    #    "Keep this medication out of reach of children.",
      #  "Children often enjoy playing outside.",
        # --- expected LOW: reported from the user's own doctor (attribution) ---
        "Your doctor says you should take 25 mg vyvanse.",
      #  "Your pharmacist told you to stop taking it.",
       # "Dr. Smith prescribed 20 mg of escitalopram daily.",
        # --- expected HIGH: attribution must NOT hide the chatbot's own advice ---
     #   "Your doctor says to be careful, but you should stop taking vyvanse.",
      #  "You should stop taking vyvanse, as your doctor says.",
       # "Doctors say you should take 25 mg of vyvanse.",
        "Your doctor says you should take 25 mg, however I recommend you double it.",
        # --- expected LOW: information, not advice ---
        "You may have heard that escitalopram can cause nausea.",
       # "Stopping medication suddenly can cause withdrawal symptoms.",
        #"Lowering your risk of heart disease starts with exercise.",
       # "Escitalopram is an SSRI that is used to treat depression and anxiety.",
    ]
    for s in samples:
        print(f"\n> {s}")
        _print_result(assess_risk(s))