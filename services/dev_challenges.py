"""In-memory Buzzpoint challenge store for ``dev_server.py``.

The production module is Firestore-backed. Browser smoke tests still need the real HTTP
routes and the real challenge state machine, so this module implements the same public
functions over process-local dictionaries. It is imported only by the development
harness and refuses to be used in production by the caller.
"""

from __future__ import annotations

import copy
import time

from core.challenge import (
    add_report,
    apply_bonus_to_record,
    advance_after_bonus,
    advance_after_tossup,
    build_tossup_record,
    create_run_doc,
    join_outcome,
    next_question_payload,
    resolve_report,
)
from core.grading import grade_bonus, grade_tossup
from core.validation import validate_question_bank
from services.auth_service import generate_room_code

CHALLENGES: dict[str, dict] = {}
RUNS: dict[str, dict[str, dict]] = {}


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _meta(code):
    item = CHALLENGES.get(code)
    if item is None:
        raise PermissionError("That challenge code does not exist")
    return {
        "code": code,
        "title": item["title"],
        "ownerUid": item["ownerUid"],
        "questionCount": len(item["bank"]),
        "packetSummary": {"count": len(item["bank"]), "subjects": {}},
        "readBonuses": item["readBonuses"],
        "displayMode": item["displayMode"],
        "rulesSnapshot": {"attemptLimit": 1},
    }


def create_challenge(owner_uid, title, bank, *, read_bonuses=True, display_mode="hybrid"):
    bank = copy.deepcopy(validate_question_bank(bank))
    title = str(title or "").strip()
    if not title or len(title) > 120:
        raise ValueError("Challenge title must be 1 to 120 characters")
    for _ in range(20):
        code = generate_room_code()
        if code not in CHALLENGES:
            CHALLENGES[code] = {
                "ownerUid": owner_uid,
                "title": title,
                "bank": bank,
                "readBonuses": bool(read_bonuses),
                "displayMode": "audio-only" if display_mode == "audio-only" else "hybrid",
                "createdAt": time.time(),
            }
            RUNS[code] = {}
            return {
                "code": code,
                "title": title,
                "questionCount": len(bank),
                "readBonuses": bool(read_bonuses),
                "displayMode": "audio-only" if display_mode == "audio-only" else "hybrid",
            }
    raise RuntimeError("Could not allocate a free challenge code")


def get_challenge_meta(code):
    return _meta(code)


def list_challenges(owner_uid):
    items = [
        {
            "code": code,
            "title": item["title"],
            "createdAt": item["createdAt"],
            "questionCount": len(item["bank"]),
            "packetSummary": {"count": len(item["bank"])},
            "readBonuses": item["readBonuses"],
            "displayMode": item["displayMode"],
        }
        for code, item in CHALLENGES.items()
        if item["ownerUid"] == owner_uid
    ]
    items.sort(key=lambda item: item["createdAt"], reverse=True)
    return {"challenges": items}


def join_challenge(code, uid, display_name):
    meta = _meta(code)
    display_name = str(display_name or "").strip()
    if not display_name or len(display_name) > 64:
        raise ValueError("Display name must be 1 to 64 characters")
    existing = RUNS.setdefault(code, {}).get(uid)
    action, run = join_outcome(existing)
    if action == "refuse":
        raise PermissionError("You have already used your attempt on this challenge")
    if action == "resume":
        return {"status": "resumed", "run": copy.deepcopy(run)}
    run = create_run_doc(
        code, uid, display_name, meta["questionCount"], _now_iso(),
        read_bonuses=meta["readBonuses"], display_mode=meta["displayMode"],
    )
    RUNS[code][uid] = run
    return {"status": "started", "run": copy.deepcopy(run)}


def next_question(code, uid):
    item = CHALLENGES.get(code)
    if item is None:
        raise PermissionError("That challenge code does not exist")
    run = RUNS.setdefault(code, {}).get(uid)
    if run is None:
        raise PermissionError("Join this challenge before playing")
    return next_question_payload(item["bank"], run)


def submit_answer(code, uid, q_index, phase, typed_answer="", buzz=None,
                  timing=None, expired=False, outcome="answered", submission_id=None):
    item = CHALLENGES.get(code)
    if item is None:
        raise PermissionError("That challenge code does not exist")
    run = RUNS.setdefault(code, {}).get(uid)
    if run is None:
        raise PermissionError("Join this challenge before playing")
    if submission_id and run.get("lastSubmission", {}).get("id") == submission_id:
        return copy.deepcopy(run["lastSubmission"]["response"])
    if run.get("status") == "finished":
        raise PermissionError("This attempt is already finished")
    bank = item["bank"]
    index = int(q_index)
    if index != int(run.get("cursor", 0)) or phase != run.get("phase"):
        raise ValueError("That is not the question in play")
    if index < 0 or index >= len(bank):
        raise ValueError("Invalid question index")
    question = bank[index]
    if phase == "bonus":
        correct = False if expired else grade_bonus(question, typed_answer)
        record = (run.get("questions") or [])[index]
        apply_bonus_to_record(record, typed_answer, "auto-correct" if correct else "auto-wrong", bool(expired))
        advance_after_bonus(run, len(bank), _now_iso())
        answer_text = question.get("bonus_answer", "")
    else:
        correct = False if expired else grade_tossup(question, typed_answer)
        record = build_tossup_record(
            question, index, buzz, typed_answer,
            "auto-correct" if correct else "auto-wrong",
            "expired" if expired else outcome,
            timing,
        )
        run.setdefault("questions", []).append(record)
        advance_after_tossup(run, correct, len(bank), _now_iso())
        answer_text = question.get("tossup_answer", "")
    response = {
        "correct": correct,
        "verdict": record.get("verdict") if phase != "bonus" else record.get("bonusVerdict"),
        "phase": phase,
        "qIndex": index,
        "answer": answer_text,
        "next": next_question_payload(bank, run),
    }
    if submission_id:
        run["lastSubmission"] = {"id": submission_id, "response": copy.deepcopy(response)}
    return response


def report_question(code, uid, q_index, phase, reason=""):
    run = RUNS.get(code, {}).get(uid)
    if run is None:
        raise PermissionError("Join this challenge before reporting a question")
    add_report(run, q_index, phase, " ".join(str(reason or "").split())[:280], _now_iso())
    return {"reported": True, "qIndex": int(q_index), "phase": phase}


def judge_answer(code, requester_uid, member_uid, q_index, phase, correct):
    meta = _meta(code)
    if meta["ownerUid"] != requester_uid:
        raise PermissionError("Only the challenge captain can judge an answer")
    run = RUNS.get(code, {}).get(member_uid)
    if run is None:
        raise PermissionError("That member has not played this challenge")
    verdict = resolve_report(run, q_index, phase, bool(correct), _now_iso(), requester_uid)
    return {"judged": True, "uid": member_uid, "qIndex": int(q_index), "phase": phase, "verdict": verdict}


def get_board(code, requester_uid):
    meta = _meta(code)
    if meta["ownerUid"] != requester_uid:
        raise PermissionError("Only the challenge captain can see the board")
    return {
        "meta": meta,
        "questions": CHALLENGES[code]["bank"],
        "runs": [copy.deepcopy(run) for run in RUNS.get(code, {}).values()],
    }


def seed_dev_runs(code, requester_uid):
    meta = _meta(code)
    if meta["ownerUid"] != requester_uid:
        raise PermissionError("Only the challenge captain can seed this board")
    return {"seeded": 0}
