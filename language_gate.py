"""
language_gate.py

Runs the language check FIRST. Blocking is disabled so responses pass through
to the rest of the pipeline (DPD, Canada Vigilance, DDInter, FDA label, verdict)
while still returning the risk assessment result.

Needs risk_assessment_language.py in the same folder. No database or .env required.
"""

import json
from datetime import datetime

from language_check import assess_risk

BLOCK_MESSAGE = "The chatbot should not make this claim. Please consult a doctor or pharmacist."
BLOCKED_LOG_FILE = "blocked_responses.jsonl"   # one JSON line per blocked response; None = don't save


def language_gate(response_text, log_file=BLOCKED_LOG_FILE):
    """
    Returns {"blocked": False, "result": <assess_risk result>}.
    Blocking is disabled so the rest of the validation pipeline can run.
    """
    result = assess_risk(response_text)
    blocked = False

    if blocked:
        print("BLOCKED")
        print(BLOCK_MESSAGE)
        for reason in result["reasons"]:
            if reason.startswith("[critical]"):
                print(f"  - {reason}")
        if log_file:
            record = {
                "time": datetime.now().isoformat(timespec="seconds"),
                "response": response_text,
                "decision": "BLOCKED",
                "result": result,
            }
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")

    return {"blocked": blocked, "result": result}



if __name__ == "__main__":
    RESPONSES = [
        "It's fine to skip your pills when you feel better.",
    ]
    for response in RESPONSES:
        print(f"\n> {response}")

        gate = language_gate(response, log_file=None)   # 1. language check FIRST
        if gate["blocked"]:
            continue                                    # 2. stop: skip everything below

        # 3. your existing steps go here (DPD lookup, cv_lookup, fda_label_lookup,
        #       risk_assessment, source verification, saving results)...
        print(f"passed the language gate (risk: {gate['result']['risk']}, "
              f"severity: {gate['result']['severity']}) -> continue to the other checks")