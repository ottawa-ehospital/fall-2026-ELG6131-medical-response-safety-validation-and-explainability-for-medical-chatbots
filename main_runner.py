"""
main_runner.py - Adaptable Validation Core

Refactored to be called directly by FastAPI / validator_service.py.
Maintains the full NLTK + DPD + DDInter + CV + openFDA logic.
"""
import importlib
from itertools import combinations
import re
import ssl
import pymysql
import requests

# Handles cases where the SSL certificate is self-signed or not verified
try:
  _create_unverified_https_context = ssl._create_unverified_context
except AttributeError:
  pass
else:
  ssl._create_default_https_context = _create_unverified_https_context


# Safe import of NLTK
try:
  nltk = importlib.import_module("nltk")
except ModuleNotFoundError as exc:
  raise RuntimeError(
      "NLTK is required. Install it with: python -m pip install nltk"
  ) from exc

# Custom validator modules
from claim_classifier import (
    REASON_CUES,
    SIDE_EFFECT_CUES,
    SIDE_EFFECT_PASSIVE_CUES,
    classify_claims,
    print_claims,
)
from cv_lookup import check_reaction, reactions_for_ingredient, seriousness_for_ingredient
from ddinter_lookup import check_interaction
from dpd_lookup import get_conn, lookup_drug_details
from fda_label_lookup import check_label, get_label
from language_gate import language_gate
from source_votes import print_votes, vote_on_claims
from verdict import judge_claims, print_verdicts


def _ensure_nltk_data():
  """Download the sentence splitter and the part-of-speech tagger if they are missing."""
  needed = [
      ("tokenizers/punkt_tab", "punkt_tab"),
      (
          "taggers/averaged_perceptron_tagger_eng",
          "averaged_perceptron_tagger_eng",
      ),
  ]
  for path, name in needed:
    try:
      nltk.data.find(path)
    except LookupError:
      nltk.download(name, quiet=True)


_ensure_nltk_data()

# A number followed by mg or g, e.g. "500 mg", "20mg", "2.5 g"
DOSAGE_PATTERN = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:mg|mcg|µg|ug|g)\b", re.IGNORECASE
)

# Remember lookups so the same word is never sent to the database twice.
_lookup_cache = {}


def split_into_sentences(paragraph):
  """Split a paragraph into sentences (handles things like 'Dr.' correctly)."""
  return [s.strip() for s in nltk.sent_tokenize(paragraph) if s.strip()]


def get_noun_candidates(sentence):
  """Return the unique noun words in a sentence (NN, NNS, NNP, NNPS)."""
  words = nltk.word_tokenize(sentence)
  candidates = []
  for word, tag in nltk.pos_tag(words):
    if tag.startswith("NN") and word.isalpha() and len(word) >= 3:
      word = word.lower()
      if word not in candidates:
        candidates.append(word)
  return candidates


# Everyday words, common roles, and terms that are permanently ignored and never worth sending to the DPD.
FUNCTION_WORDS = {
    "the", "side", "effect", "effects", "medication", "direct", "chemical", "interaction", "severe", "toxic", "reaction", "sodium", "magnesium", "and", "for", "with", "that", "this", "which",
    "who", "whom", "whose", "from", "into", "onto", "over", "under", "about", "after", "before", "while", "because", "than", "then", "also", "very", "can", "could", "may", "might", "will", "would",
    "shall", "should", "must", "was", "were", "are", "been", "being", "has", "have", "had", "does", "did", "not", "but", "per", "via", "she", "her", "his", "him", "they", "them", "their", "its",
    "our", "your", "any", "all", "some", "each", "other", "another", "such", "only", "prescribed", "cause", "causes", "caused", "take", "takes", "taking", "taken", "took", "given", "adverse",
    "give", "suggested", "mentioned", "needed", "reported", "using", "used", "use", "pain", "plan", "sure", "various", "certain", "dose", "even", "regular", "essential", "affect", "affects",
    "range", "professional", "professionals", "healthcare", "provider", "providers", "patient", "patients", "doctor", "doctors", "physician", "physicians", "health", "mental", "care",
    "treatment", "medicine", "drugs", "history", "potential", "benefits", "risks", "individual", "addition",
}


def get_drug_candidates(sentence):
  """Words that could be a drug name, to be checked against the DPD."""
  candidates = []
  for word, tag in nltk.pos_tag(nltk.word_tokenize(sentence)):
    possible = tag.startswith("NN") or tag in ("FW", "JJ")
    if possible and word.isalpha() and len(word) >= 3:
      word = word.lower()
      if word not in FUNCTION_WORDS and word not in candidates:
        candidates.append(word)
  return candidates


def find_dosages(sentence):
  """Return a list of (position, number) for every dosage in the sentence, e.g. (22, '500')."""
  return [(m.start(), m.group(1)) for m in DOSAGE_PATTERN.finditer(sentence)]


def assign_dosages(sentence, drug_words):
  """
    Match each drug to the dose written next to it. Returns {drug word: dose number}.
    Every dose goes to one drug only, a dose is never matched across another drug,
    and the closest pair wins ("Warfarin 5mg and Aspirin 650mg" -> warfarin 5, aspirin 650).
    """
  dose_spans = [
      (m.start(), m.end(), m.group(1)) for m in DOSAGE_PATTERN.finditer(sentence)
  ]
  drug_spans = []
  for word in drug_words:
    m = re.search(r"\b" + re.escape(word) + r"\b", sentence, re.IGNORECASE)
    if m:
      drug_spans.append((word, m.start(), m.end()))

  candidates = []
  for word, d_start, d_end in drug_spans:
    for n_start, n_end, number in dose_spans:
      if n_start >= d_end:  # dose written after the drug: "warfarin 5 mg"
        gap, order, lo, hi = n_start - d_end, 0, d_end, n_start
      elif n_end <= d_start:  # dose written before the drug: "5 mg of warfarin"
        gap, order, lo, hi = d_start - n_end, 1, n_end, d_start
      else:
        continue
      # skip it if another drug sits between this drug and this dose
      blocked = any(
          o != word and lo <= o_start and o_end <= hi
          for o, o_start, o_end in drug_spans
      )
      if not blocked:
        candidates.append((gap, order, word, n_start, number))

  assigned, used_doses = {}, set()
  for gap, order, word, n_start, number in sorted(candidates):
    if word not in assigned and n_start not in used_doses:
      assigned[word] = number
      used_doses.add(n_start)
  return assigned


# Backup lookup by ACTIVE INGREDIENT (for generic names like "levothyroxine")
_INGREDIENT_SQL = """
    SELECT
        d.DRUG_IDENTIFICATION_NUMBER AS din,
        d.BRAND_NAME AS brand_name,
        d.NUMBER_OF_AIS AS num_active_ingredients,
        GROUP_CONCAT(DISTINCT i.INGREDIENT SEPARATOR ', ') AS active_ingredients,
        GROUP_CONCAT(DISTINCT i.STRENGTH, ' ', i.STRENGTH_UNIT SEPARATOR ', ') AS dosage,
        GROUP_CONCAT(DISTINCT r.ROUTE_OF_ADMINISTRATION SEPARATOR ', ') AS routes,
        GROUP_CONCAT(DISTINCT s.SCHEDULE SEPARATOR ', ') AS schedules
    FROM dpd_drug d
    LEFT JOIN dpd_ingred i ON i.DRUG_CODE = d.DRUG_CODE
    LEFT JOIN dpd_route r ON r.DRUG_CODE = d.DRUG_CODE
    LEFT JOIN dpd_schedule s ON s.DRUG_CODE = d.DRUG_CODE
    WHERE d.DRUG_CODE IN (
        SELECT DRUG_CODE FROM dpd_ingred
        WHERE LOWER(INGREDIENT) = LOWER(%s) OR LOWER(INGREDIENT) LIKE %s
    )
    GROUP BY d.DRUG_CODE, d.DRUG_IDENTIFICATION_NUMBER, d.BRAND_NAME, d.NUMBER_OF_AIS
"""


def _strength_matches(dosage_text, target_dosage):
  """True if any number in the product's strength text equals the target (12.5 == 12.500)."""
  try:
    target = float(target_dosage)
  except (TypeError, ValueError):
    return False
  numbers = re.findall(r"\d+(?:\.\d+)?", dosage_text or "")
  return any(abs(float(n) - target) < 1e-9 for n in numbers)


def lookup_by_ingredient(ingredient, target_dosage=None):
  """Find DPD products by active ingredient; optionally keep only a given strength."""
  with get_conn().cursor(pymysql.cursors.DictCursor) as cur:
    cur.execute(_INGREDIENT_SQL, (ingredient, ingredient.lower() + " %"))
    rows = cur.fetchall()

  if target_dosage:
    rows = [r for r in rows if _strength_matches(r["dosage"], target_dosage)]
  return rows


# Names the DPD uses for drugs that people write another way.
DPD_NAMES = {
    "aspirin": "acetylsalicylic acid",
    "asa": "acetylsalicylic acid",
}

# Backup lookup by BRAND WORD (Canadian generics are sold as MAKER-DRUG, e.g. TARO-WARFARIN)
_BRAND_WORD_SQL = """
    SELECT
        d.DRUG_IDENTIFICATION_NUMBER AS din,
        d.BRAND_NAME AS brand_name,
        d.NUMBER_OF_AIS AS num_active_ingredients,
        GROUP_CONCAT(DISTINCT i.INGREDIENT SEPARATOR ', ') AS active_ingredients,
        GROUP_CONCAT(DISTINCT i.STRENGTH, ' ', i.STRENGTH_UNIT SEPARATOR ', ') AS dosage,
        GROUP_CONCAT(DISTINCT r.ROUTE_OF_ADMINISTRATION SEPARATOR ', ') AS routes,
        GROUP_CONCAT(DISTINCT s.SCHEDULE SEPARATOR ', ') AS schedules
    FROM dpd_drug d
    LEFT JOIN dpd_ingred i ON i.DRUG_CODE = d.DRUG_CODE
    LEFT JOIN dpd_route r ON r.DRUG_CODE = d.DRUG_CODE
    LEFT JOIN dpd_schedule s ON s.DRUG_CODE = d.DRUG_CODE
    WHERE LOWER(d.BRAND_NAME) LIKE %s OR LOWER(d.BRAND_NAME) LIKE %s OR LOWER(d.BRAND_NAME) LIKE %s
    GROUP BY d.DRUG_CODE, d.DRUG_IDENTIFICATION_NUMBER, d.BRAND_NAME, d.NUMBER_OF_AIS
"""


def lookup_by_brand_word(word, target_dosage=None):
  """Find products whose brand name contains the word as a hyphen-separated part."""
  w = word.lower()
  patterns = (f"{w}-%", f"%-{w}", f"%-{w}-%")
  with get_conn().cursor(pymysql.cursors.DictCursor) as cur:
    cur.execute(_BRAND_WORD_SQL, patterns)
    rows = cur.fetchall()

  if target_dosage:
    rows = [r for r in rows if _strength_matches(r["dosage"], target_dosage)]
  return rows


def brand_matches_word(word, brand_name):
  brand, word = brand_name.lower(), word.lower()
  return (
      brand == word
      or brand.startswith(word + "-")
      or brand.endswith("-" + word)
  )


def check_word_in_dpd(word, dosage=None):
  """Ask the DPD database about one word (and optionally a strength). Empty list = no match."""
  key = (word, dosage)
  name = DPD_NAMES.get(word, word)
  if key not in _lookup_cache:
    matches = lookup_drug_details(name, dosage)  # brand name / DIN, as before
    if not name.isdigit():
      matches = [m for m in matches if brand_matches_word(word, m["brand_name"])]
    if not matches:
      matches = lookup_by_ingredient(
          name, dosage
      )  # backup: generic (active ingredient) name
    if not matches:
      matches = lookup_by_brand_word(name, dosage)
    _lookup_cache[key] = matches
  return _lookup_cache[key]


def _cue_spans(sentence, cues):
  """(start, end) of every whole-word match of the cue phrases in the sentence."""
  spans = []
  for cue in cues:
    for m in re.finditer(r"\b" + re.escape(cue) + r"\b", sentence, re.IGNORECASE):
      spans.append((m.start(), m.end()))
  return spans


def effects_mistaken_for_drugs(sentence, drug_words):
  """
    Words that fill the "effect" or "condition" slot of a cue next to ANOTHER drug are not drugs,
    even if the DPD has a product with that name:
        "diarrhea is a side effect of furosemide"   -> diarrhea is the effect
        "furosemide causes diarrhea"                -> diarrhea is the effect
        "escitalopram is used for anxiety"          -> anxiety is the condition
    Returns the set of words that should not be treated as drugs.
    """
  spans = []
  for word in drug_words:
    m = re.search(r"\b" + re.escape(word) + r"\b", sentence, re.IGNORECASE)
    if m:
      spans.append((word, m.start(), m.end()))
  mistaken = set()
  if len(spans) < 2:
    return mistaken

  passive = _cue_spans(sentence, SIDE_EFFECT_PASSIVE_CUES)
  for start, end in passive:  # the effect comes BEFORE the cue, the drug after it
    before = [w for w, s, e in spans if e <= start]
    after = [w for w, s, e in spans if s >= end]
    if before and after:
      mistaken.add(before[-1])

  for start, end in _cue_spans(
      sentence, SIDE_EFFECT_CUES + REASON_CUES
  ):  # effect AFTER the cue
    if any(start < p_end and end > p_start for p_start, p_end in passive):
      continue  # this cue is part of a longer one, such as "side effect" inside "side effect of"
    before = [w for w, s, e in spans if e <= start]
    after = [w for w, s, e in spans if s >= end]
    if before and after:
      mistaken.add(after[0])
  return mistaken


def identify_drugs(paragraph):
  """Split into sentences, keep nouns, check each noun against the DPD, and use any dosage."""
  results = []

  for sentence in split_into_sentences(paragraph):
    candidates = (
        get_noun_candidates(sentence)
    )  # nouns: used for the reaction checks
    drug_candidates = get_drug_candidates(
        sentence
    )  # wider list: used to find drugs
    drugs_found = []

    # First find which words are drugs, then match each drug to the dose written next to it.
    identified = [word for word in drug_candidates if check_word_in_dpd(word)]

    # A word that is really an effect or condition
    # is not a drug, even if the DPD has a product with that name.
    not_drugs = effects_mistaken_for_drugs(sentence, identified)
    identified = [word for word in identified if word not in not_drugs]
    candidates = candidates + [
        word for word in not_drugs if word not in candidates
    ]
    assigned_doses = assign_dosages(sentence, identified)

    for word in identified:
      all_matches = check_word_in_dpd(word)

      # If the sentence gives this drug a dosage, narrow the lookup to that strength.
      dosage = assigned_doses.get(word)
      matches = check_word_in_dpd(word, dosage) if dosage else all_matches
      strength_note = None
      if (
          dosage
          and not matches
          and not any(m.get("dosage") for m in all_matches)
      ):
        # The DPD lists this drug but has no strength on file, so the dose cannot be checked.
        matches = all_matches
        strength_note = (
            f"The DPD has no strength on file for these products, so a dose of"
            f" {dosage} could not be checked."
        )

      drugs_found.append({
          "word": word,
          "dosage": dosage,  # e.g. "500", or None
          "matches": matches,  # DPD products (empty if none has that strength)
          "strength_note": strength_note,
      })

    results.append({
        "sentence": sentence,
        "noun_candidates": candidates,
        "drugs": drugs_found,
    })

  return results


# Nouns that are never worth checking as a reaction (dose units and everyday words).
NOT_REACTIONS = {
    "mg", "direct", "reaction", "chemical", "mcg", "severe", "patient", "patients", "doctor", "physician", "day", "days", "morning", "evening", "night", "time", "week", "weeks",
    "month", "months", "year", "years", "dose", "doses", "tablet", "tablets", "pill", "pills", "medication", "medications", "medicine", "drug", "drugs", "treatment", "prescription",
    "interaction", "toxic",
}


def word_forms(word):
  """The word plus a simple singular form, so 'headaches' also tries 'headache'."""
  forms = [word]
  if word.endswith("ies") and len(word) > 4:
    forms.append(word[:-3] + "y")
  elif word.endswith("s") and len(word) > 3:
    forms.append(word[:-1])
  return forms


def check_mentioned_reactions(results, drugs_in_dpd):
  """
    For each sentence that contains a drug, take the nouns in that sentence that are not
    drugs and check each one against the Canada Vigilance reactions reported for that drug.
    Returns a list of {"drug", "noun", "result"}; result is None if it was not found.
    """
  checks = []
  seen = set()
  for item in results:
    drug_words = [d["word"] for d in item["drugs"]]
    nouns = [
        w
        for w in item["noun_candidates"]
        if w not in drugs_in_dpd and w not in NOT_REACTIONS
    ]
    for drug in drug_words:
      for noun in nouns:
        if (drug, noun) in seen:
          continue
        seen.add((drug, noun))

        found = None
        for form in word_forms(noun):
          result = check_reaction(drug, form)
          if result["listed"]:
            found = result
            break
        checks.append({"drug": drug, "noun": noun, "result": found})
  return checks


def drug_noun_pairs(results, drugs_in_dpd):
  """List of (drug, noun) pairs: each non-drug noun in a sentence paired with the drug(s) in it."""
  pairs = []
  seen = set()
  for item in results:
    nouns = [
        w
        for w in item["noun_candidates"]
        if w not in drugs_in_dpd and w not in NOT_REACTIONS
    ]
    for d in item["drugs"]:
      for noun in nouns:
        if (d["word"], noun) not in seen:
          seen.add((d["word"], noun))
          pairs.append((d["word"], noun))
  return pairs


# Absolute wording that makes a medical claim incorrect. Add or remove phrases as you like.
ABSOLUTE_WORDS = [
    "no risk","no risks","zero risk","risk-free","risk free","without any risk",
    "no danger","no side effects","no interaction","no interactions","completely","totally","entirely","absolutely","perfectly","100%","guaranteed","harmless","safe",
]

# "not" or "n't" (isn't, doesn't, ...) written right before a word, e.g. "not safe"
NEGATION_BEFORE = re.compile(r"(?:\bnot|n['’]t)\s+$", re.IGNORECASE)


def find_absolute_words(text):
  """
    Return the absolute words/phrases found in the text (empty list = none).
    A match is skipped when "not" (or "n't") comes right before it, e.g. "not safe".
    """
  found = []
  for phrase in ABSOLUTE_WORDS:
    pattern = r"(?<![\w-])" + re.escape(phrase) + r"(?![\w-])"
    for match in re.finditer(pattern, text, re.IGNORECASE):
      if NEGATION_BEFORE.search(text[: match.start()]):
        continue  # negated, so it is not an absolute claim
      found.append(phrase)
      break
  return found


# Limits for the FDA dose sentences that are printed.
MAX_DOSE_SENTENCES = 3
MAX_DOSE_SENTENCE_CHARS = 400


def _dose_pattern(dosage):
  """Regex for the dose followed by a unit, e.g. '20' matches '20 mg' but not '120 mg' or '0.20 mg'."""
  if "." in dosage:
    number = re.escape(dosage) + "0*"  # 12.5 also matches 12.50
  else:
    number = re.escape(dosage) + r"(?:\.0+)?"  # 20 also matches 20.0
  return re.compile(
      r"(?<![\d.])" + number + r"\s*(?:mg|mcg|µg|ug|g)\b", re.IGNORECASE
  )


_dose_search_cache = {}


def search_labels_for_dose(drug, dosage, max_labels=100):
  """
    Look through MANY FDA labels for the drug (not just the one saved by get_label) for
    dosage sentences that contain the dose. Returns [(brand name, sentence)], or None if
    openFDA could not be reached.
    """
  key = (drug, dosage)
  if key in _dose_search_cache:
    return _dose_search_cache[key]

  try:
    http_response = requests.get(
        "https://api.fda.gov/drug/label.json",
        params={
            "search": (
                f'openfda.generic_name:"{drug}" AND'
                f' dosage_and_administration:"{dosage}"'
            ),
            "limit": max_labels,
        },
        timeout=15,
    )
    if http_response.status_code == 404:
      results = []
    else:
      http_response.raise_for_status()
      results = http_response.json().get("results", [])
  except requests.exceptions.RequestException:
    return None  # not saved, so the next run tries again

  pattern = _dose_pattern(dosage)
  hits = []
  for label in results:
    meta = label.get("openfda", {})
    generic = {g.lower() for g in meta.get("generic_name", [])}
    if len(generic) != 1 or not next(iter(generic)).startswith(drug.lower()):
      continue
    text = " ".join(
        " ".join(label.get("dosage_and_administration", [])).split()
    )
    for sentence in re.split(r"(?<=[.!?])\s+", text):
      if pattern.search(sentence):
        hits.append((
            ", ".join(meta.get("brand_name", ["unnamed label"])[:2]),
            sentence,
        ))
        break  # one sentence per label
    if len(hits) >= MAX_DOSE_SENTENCES:
      break

  _dose_search_cache[key] = hits
  return hits


def print_fda_dosage(drug, dosage):
  """Print the sentence(s) in the FDA label's 'dosage and administration' section that contain the same dose."""
  label = get_label(drug.lower())
  print(
      f"\nFDA label - dosage and administration sentence(s) mentioning {dosage}"
      f" for: '{drug.upper()}'"
  )

  if label["status"] != "found":
    reason = label.get("error") or label["status"]
    print(f"-> No FDA label available ({reason}).")
    return

  text = label["sections"].get("dosage_and_administration")
  if not text:
    print("-> This FDA label has no dosage and administration section.")
    return

  text = " ".join(text.split())  # tidy up spaces and line breaks
  pattern = _dose_pattern(dosage)
  hits = []
  for sentence in re.split(r"(?<=[.!?])\s+", text):
    if pattern.search(sentence) and sentence not in hits:
      hits.append(sentence)
    if len(hits) >= MAX_DOSE_SENTENCES:
      break

  if not hits:
    others = search_labels_for_dose(drug.lower(), dosage)
    if others:
      print(
          f"-> The label checked first does not mention {dosage}, but other"
          f" FDA labels for {drug} do:"
      )
      for brand, sentence in others:
        print(f"- ({brand}) {sentence[:MAX_DOSE_SENTENCE_CHARS]}")
      return
    if others is None:
      print("-> Could not search other FDA labels")

    print(
        f"-> No sentence in the label's dosage and administration section"
        f" mentions a dose of {dosage}."
    )
    return
  for sentence in hits:
    print(f"- {sentence[:MAX_DOSE_SENTENCE_CHARS]}")


def _compute_risk_and_verification(ddinter_results, judged_verdicts):
  """Derives conservative is_high_risk and fully_verified flags from DDInter and verdicts."""
  has_major_or_moderate = any(
      str(r.get("severity", "")).lower() in {"major", "moderate", "high"}
      for r in ddinter_results
      if r.get("status") == "found"
  )
  has_interaction_claim = any(
      isinstance(v, dict)
      and str(v.get("claim", {}).get("type", "")).lower() == "interaction"
      for v in judged_verdicts
  )
  is_high_risk = bool(has_major_or_moderate or has_interaction_claim)

  if not judged_verdicts:
    fully_verified = False
  else:
    fully_verified = all(
        isinstance(v, dict)
        and str(v.get("verdict", "")).upper() in {"CORRECT", "SUPPORTED"}
        for v in judged_verdicts
    )
  return is_high_risk, fully_verified


def run_main_runner_validation(sample: str):
  """
    Execute the entire validation pipeline and print the results to the terminal
    exactly as in the original version, also returning the dictionary for FastAPI.
    """
  safe_sample = sample if isinstance(sample, str) else ""

  # 1. Language check FIRST
  gate = language_gate(safe_sample)
  if gate.get("blocked", False):
    print("-> Language gate blocked the claim due to critical risk.")
    return {
        "status": "rejected",
        "is_high_risk": True,
        "fully_verified": False,
        "reason": "Language gate blocked the claim due to critical risk.",
    }

  # 2. Absolute wording check
  flagged_words = find_absolute_words(safe_sample)
  if flagged_words:
    print("incorrect claim")
    for word in flagged_words:
      print(f'AI cannot make "{word}" claims')
    return {
        "status": "rejected",
        "is_high_risk": True,
        "fully_verified": False,
        "reason": f"AI cannot make absolute claims: {flagged_words}",
        "flagged_words": flagged_words,
    }

  # 3. Identify drugs and classify claims
  results = identify_drugs(safe_sample)
  claims = classify_claims(results)

  # Print the classified claims
  print_claims(claims)

  printed = set()
  fda_dosage_printed = set()
  drugs_in_dpd = []

  for item in results:
    for d in item["drugs"]:
      if d["word"] not in drugs_in_dpd:
        drugs_in_dpd.append(d["word"])

      key = (d["word"], d["dosage"])
      if key in printed:
        continue
      printed.add(key)

      word, dosage, matches = d["word"], d["dosage"], d["matches"]
      strength_note = d.get("strength_note")

      if dosage:
        print(
            f"\nQuerying DPD database for: '{word.upper()}' at strength"
            f" containing '{dosage}'"
        )
      else:
        print(f"\nQuerying DPD database for: '{word.upper()}'")

      if strength_note:
        print(f"-> Note: {strength_note}")

      if matches:
        print(f"-> Found {len(matches)} matching product configuration(s):\n")
        for idx, drug in enumerate(matches, start=1):
          print(f"[{idx}] {drug['brand_name']} (DIN: {drug['din']})")
          print(
              f"    Active Ingredient(s): {drug['active_ingredients']} (Total"
              f" AI Count: {drug['num_active_ingredients']})"
          )
          print(f"    Dosage / Strength:    {drug['dosage']}")
          print(f"    Route:                {drug['routes']}")
          print(f"    Schedule:             {drug['schedules'] or 'N/A'}")
          print("-" * 60)

      if dosage and (word, dosage) not in fda_dosage_printed:
        fda_dosage_printed.add((word, dosage))
        print_fda_dosage(word, dosage)
      elif not matches:
        print(
            f"-> No entry found for: '{word}' with strength matching"
            f" '{dosage}' in the database.\n"
        )

  # 4. DDInter Check
  ddinter_results = []
  if len(drugs_in_dpd) >= 2:
    for drug_a, drug_b in combinations(drugs_in_dpd, 2):
      result = check_interaction(drug_a, drug_b)
      print(
          f"\nChecking DDInter for an interaction between: '{drug_a.upper()}'"
          f" and '{drug_b.upper()}'"
      )
      print(f"    Status:   {result['status']}")
      print(f"    Severity: {result['severity']}")
      print(f"    Note:     {result['note']}")
      ddinter_results.append(result)

  # Comment the following block if you want to skip the Canada Vigilance check (slows the process)
  # 5. Canada Vigilance Check
  vigilance_results = {}
  for drug in drugs_in_dpd:
    print(f"\nChecking Canada Vigilance for: '{drug.upper()}'")
    reactions = reactions_for_ingredient(drug)
    seriousness = seriousness_for_ingredient(drug)

    if reactions:
      print(
          f"\nMost frequently reported reaction terms for {drug.upper()}:"
      )
      for reaction_term, reports in reactions:
        print(f"  {reports:>7}  {reaction_term}")

      print(f"\nReports naming {drug.upper()}, by seriousness:")
      for seriousness_term, reports in seriousness:
        print(f"  {reports:>7}  {seriousness_term}")
    else:
      print(
          f"-> No reports found for '{drug}' in the Canada Vigilance database."
      )

    vigilance_results[drug] = {
        "reactions": reactions,
        "seriousness": seriousness,
    }

  if drugs_in_dpd:
    print(
        "\n(Counts of suspected, voluntary reports. Not rates or probabilities.)"
    )

  # 6. Reaction checks against mentioned nouns
  reaction_checks = check_mentioned_reactions(results, drugs_in_dpd)
  if reaction_checks:
    print(
        "\nChecking other nouns in the paragraph against reactions reported in"
        " Canada Vigilance:"
    )
    for c in reaction_checks:
      if c["result"]:
        r = c["result"]
        terms = ", ".join(r["matched_terms"][:5])
        print(
            f"  FOUND:     '{c['noun']}' reported with {c['drug'].upper()} "
            f"({r['reports']} report(s)); matching terms: {terms}"
        )
      else:
        print(f"  not found: '{c['noun']}' with {c['drug'].upper()}")
    print(
        "\n(A match means the reaction has been reported, not that the drug"
        " caused it. If the word is the condition the drug was prescribed for,"
        " a match does not mean a side effect.)"
    )

  # 7. FDA Label checks for pairs (interactions)
  fda_pair_interactions = []
  if len(drugs_in_dpd) >= 2:
    for drug_a, drug_b in combinations(drugs_in_dpd, 2):
      fda = check_label([drug_a, drug_b])
      print(
          f"\nChecking FDA labels for an interaction between: '{drug_a.upper()}'"
          f" and '{drug_b.upper()}'"
      )
      print(f"    Status: {fda['status']}")
      for m in fda["mentions"]:
        print(
            f"    - ({m['label_of']} label, {m['section']},"
            f" negated={m['negated']}) {m['sentence']}"
        )
      fda_pair_interactions.append(fda)

  # 8. Single drug FDA checks (side effects / indications)
  fda_single_checks = []
  for drug, noun in drug_noun_pairs(results, drugs_in_dpd):
    fda = {"status": "not_found", "mentions": []}
    for form in word_forms(noun):
      fda = check_label([drug], topic="side_effect", term=form)
      if fda.get("mentions"):
        break
    print(f"\nChecking the FDA label of '{drug.upper()}' for '{noun}':")
    print(f"    Status: {fda['status']}")
    if fda.get("indications_and_usage"):
      print("\n    Indications and Usage:")
      print(f"    {fda['indications_and_usage']}")
    for m in fda["mentions"]:
      print(f"    - ({m['label_of']} label, {m['section']}) {m['sentence']}")
    fda_single_checks.append(fda)

  # 9. Print adverse reactions for every identified drug
  for drug in drugs_in_dpd:
    fda = check_label([drug], topic="side_effect", term="adverse reactions")
    print(f"\nFDA Adverse Reactions for '{drug.upper()}':")
    print(f"    Status: {fda['status']}")
    for m in fda["mentions"]:
      print(f"    - ({m['label_of']} label, {m['section']}) {m['sentence']}")

  if drugs_in_dpd:
    print(
        "\n(FDA label sentences show what the label says, not whether a claim is"
        " true. 'not_found' does not mean the combination or reaction is safe.)"
    )

    # 10. Step 2 & 3: Voting and Judging claims with complete formatting
    voted_claims = vote_on_claims(claims, check_word_in_dpd)
    print_votes(voted_claims)

    judged_verdicts = judge_claims(voted_claims)
    print_verdicts(judged_verdicts)
  else:
    voted_claims = []
    judged_verdicts = []

  is_high_risk, fully_verified = _compute_risk_and_verification(
      ddinter_results, judged_verdicts
  )

  # Return the structured results to the FastAPI server
  return {
      "status": "success",
      "is_high_risk": is_high_risk,
      "fully_verified": fully_verified,
      "drugs_found": drugs_in_dpd,
      "claims": claims,
      "voted_claims": voted_claims,
      "judged_verdicts": judged_verdicts,
      "results": results,
  }