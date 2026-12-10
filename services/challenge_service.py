"""Firestore layer for Buzzpoint Board challenges and runs.

Thin orchestration over the pure state machine in ``core/challenge.py`` and grading in
``core/grading.py``, written to mirror ``services/auth_service.py`` (same firebase-admin
client, same code-allocation retry, same error mapping). The board is server-authoritative:
this module — not the browser — grades answers and is the only writer of run documents, so
a modified client cannot forge a result or spend a second attempt.

Storage layout:
  challenges/{code}          readable metadata (ownerUid, title, counts, rules)
  challenge_banks/{code}     the packet INCLUDING answers — server-only, never served
  challenges/{code}/runs/{uid}   one run per member; written only here

Members are served one question at a time with its answer stripped (``next_question``),
so the answer key is never present in a member's browser.
"""

import time

from firebase_admin import firestore
from google.api_core.exceptions import Aborted

from core.config import CHALLENGE_RETENTION_DAYS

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
from core.words import tokenize_words
from core.validation import validate_question_bank
from services.auth_service import (
    _firebase_app,
    _is_room_code_taken,
    generate_room_code,
)

# Answers live only in the server-only bank collection, never in the readable challenge.
CHALLENGES = "challenges"
BANKS = "challenge_banks"
RUNS = "runs"

RULES_SNAPSHOT = {
    "tossupWindowSeconds": 5.0,
    "bonusWindowSeconds": 20.0,
    "attemptLimit": 1,
    "scoring": "buzz-word only, no points",
}


def _client():
    return firestore.client(_firebase_app())


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _validate_title(title):
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120:
        raise ValueError("Challenge title must be 1 to 120 characters")
    if any(ord(char) < 32 for char in title):
        raise ValueError("Challenge title cannot contain control characters")
    return title.strip()


def _validate_display_name(name):
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64:
        raise ValueError("Display name must be 1 to 64 characters")
    if any(ord(char) < 32 for char in name):
        raise ValueError("Display name cannot contain control characters")
    return name.strip()


DISPLAY_MODES = ("hybrid", "audio-only")


def _validate_settings(read_bonuses, display_mode):
    """Validate the two settings a captain picks when creating a challenge.

    ``read_bonuses`` off means no bonus is served or scored: a correct toss-up advances
    straight to the next toss-up. ``display_mode`` is how the member sees the read \u2014
    "hybrid" reveals the words as they are spoken, "audio-only" leaves only the progress
    bar (and a status line) while the question is read aloud.
    """
    if read_bonuses is None:
        read_bonuses = True
    if not isinstance(read_bonuses, bool):
        raise ValueError("readBonuses must be true or false")
    if display_mode is None:
        display_mode = "hybrid"
    if not isinstance(display_mode, str) or display_mode not in DISPLAY_MODES:
        raise ValueError("displayMode must be 'hybrid' or 'audio-only'")
    return read_bonuses, display_mode


def _packet_summary(bank):
    counts = {}
    for question in bank:
        subject = question.get("category") or "GENERAL"
        counts[subject] = counts.get(subject, 0) + 1
    return {"subjects": counts, "count": len(bank)}


# --------------------------------------------------------------------------- create

def create_challenge(owner_uid, title, bank, *, read_bonuses=True, display_mode="hybrid"):
    """Store a packet server-only and open a challenge under a fresh code."""
    if not isinstance(owner_uid, str) or not owner_uid:
        raise ValueError("Challenge owner must be a signed-in user")
    title = _validate_title(title)
    bank = validate_question_bank(bank)
    read_bonuses, display_mode = _validate_settings(read_bonuses, display_mode)

    client = _client()
    last_error = None
    for _ in range(5):
        code = generate_room_code()
        challenge_ref = client.collection(CHALLENGES).document(code)
        bank_ref = client.collection(BANKS).document(code)
        now = time.time()
        expires_at = now + CHALLENGE_RETENTION_DAYS * 86400
        try:
            # The readable challenge and the answer-bearing bank must become visible
            # together. Two independent writes left a permanent dead code whenever the
            # second one failed.
            batch = client.batch()
            batch.create(challenge_ref, {
                "ownerUid": owner_uid,
                "title": title,
                "createdAt": now,
                "expiresAt": expires_at,
                "questionCount": len(bank),
                "packetSummary": _packet_summary(bank),
                "readBonuses": read_bonuses,
                "displayMode": display_mode,
                "rulesSnapshot": RULES_SNAPSHOT,
            })
            # The bank holds the answers, so it lives where clients cannot read it.
            batch.set(bank_ref, {"bank": bank, "createdAt": now, "expiresAt": expires_at})
            batch.commit()
        except Exception as exc:  # noqa: BLE001 - collision vs service failure
            if _is_room_code_taken(exc):
                last_error = exc
                continue
            raise RuntimeError("Challenge service is unavailable") from exc
        return {
            "code": code, "title": title, "questionCount": len(bank),
            "readBonuses": read_bonuses, "displayMode": display_mode,
        }
    raise RuntimeError("Could not allocate a free challenge code — try again") from last_error


def list_challenges(owner_uid):
    """Every challenge this account created, newest first. Metadata only — never answers.

    The ownerUid is already on each challenge document, so the profile is a filtered read of
    the one authoritative collection rather than a second copy that can drift. Sorting here
    avoids a Firestore composite index for the equality-filtered query.
    """
    if not isinstance(owner_uid, str) or not owner_uid:
        raise ValueError("Challenge owner must be a signed-in user")
    try:
        snapshots = _client().collection(CHALLENGES).where("ownerUid", "==", owner_uid).stream()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Challenge service is unavailable") from exc
    challenges = []
    for snapshot in snapshots:
        data = snapshot.to_dict() or {}
        created = data.get("createdAt", 0)
        if not isinstance(created, (int, float)):
            created = 0
        challenges.append({
            "code": snapshot.id,
            "title": data.get("title", ""),
            "createdAt": created,
            "questionCount": data.get("questionCount", 0),
            "packetSummary": data.get("packetSummary", {}),
            "readBonuses": bool(data.get("readBonuses", True)),
            "displayMode": data.get("displayMode", "hybrid"),
        })
    challenges.sort(key=lambda item: item["createdAt"], reverse=True)
    return {"challenges": challenges}


def get_challenge_meta(code):
    """Readable challenge metadata (no bank, no answers)."""
    try:
        snapshot = _client().collection(CHALLENGES).document(code).get(timeout=5)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Challenge service is unavailable") from exc
    if not snapshot.exists:
        raise PermissionError("That challenge code does not exist")
    data = snapshot.to_dict() or {}
    return {
        "code": code,
        "title": data.get("title", ""),
        "ownerUid": data.get("ownerUid", ""),
        "questionCount": data.get("questionCount", 0),
        "packetSummary": data.get("packetSummary", {}),
        "readBonuses": bool(data.get("readBonuses", True)),
        "displayMode": data.get("displayMode", "hybrid"),
        "rulesSnapshot": data.get("rulesSnapshot", RULES_SNAPSHOT),
    }


def _get_bank(code):
    try:
        snapshot = _client().collection(BANKS).document(code).get(timeout=5)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Challenge service is unavailable") from exc
    if not snapshot.exists:
        raise PermissionError("That challenge packet is missing")
    bank = (snapshot.to_dict() or {}).get("bank")
    if not isinstance(bank, list) or not bank:
        raise PermissionError("That challenge packet is empty")
    return bank


def _run_ref(code, uid):
    return _client().collection(CHALLENGES).document(code).collection(RUNS).document(uid)


def _get_run(code, uid):
    try:
        snapshot = _run_ref(code, uid).get(timeout=5)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Challenge service is unavailable") from exc
    return snapshot.to_dict() if snapshot.exists else None


# ----------------------------------------------------------------------------- join

def join_challenge(code, uid, display_name):
    """Claim the member's single attempt, or resume the one already in progress.

    The run document id is the member's uid and is created with ``create()``, so a second
    run for the same member cannot exist. A finished attempt refuses a re-join: that is
    the server-side lock the board depends on.
    """
    display_name = _validate_display_name(display_name)
    meta = get_challenge_meta(code)  # 404-ish if the code is unknown
    existing = _get_run(code, uid)
    action, run = join_outcome(existing)
    if action == "refuse":
        raise PermissionError("You have already used your attempt on this challenge")
    if action == "resume":
        return {"status": "resumed", "run": run}
    run = create_run_doc(
        code, uid, display_name, meta["questionCount"], _now_iso(),
        read_bonuses=meta["readBonuses"], display_mode=meta["displayMode"],
    )
    run["expiresAt"] = time.time() + CHALLENGE_RETENTION_DAYS * 86400

    try:
        _run_ref(code, uid).create(run)
    except Exception as exc:  # noqa: BLE001 - lost a race; treat as already claimed
        if _is_room_code_taken(exc):
            raise PermissionError("You have already used your attempt on this challenge") from exc
        raise RuntimeError("Challenge service is unavailable") from exc
    return {"status": "started", "run": run}


# ------------------------------------------------------------------------ gameplay

def next_question(code, uid):
    """Serve the member's current question with its answer stripped."""
    bank = _get_bank(code)
    run = _get_run(code, uid)
    if not run:
        raise PermissionError("Join this challenge before playing")
    return next_question_payload(bank, run)


def _run_transaction(code, uid, mutate):
    """Read, mutate and write one run in a single Firestore transaction."""
    client = _client()
    run_ref = client.collection(CHALLENGES).document(code).collection(RUNS).document(uid)

    @firestore.transactional
    def apply(transaction):
        # A transaction reads and writes through its own methods; a plain
        # DocumentReference.set() has no transaction argument.
        snapshot = next(iter(transaction.get(run_ref)))
        if not snapshot.exists:
            raise PermissionError("Join this challenge before playing")
        run = snapshot.to_dict() or {}
        result = mutate(run)
        transaction.set(run_ref, run)
        return result

    try:
        return apply(client.transaction())
    except PermissionError:
        raise
    except ValueError as exc:
        # Once its retries are exhausted the SDK reports write contention as a
        # ValueError. That is transient, not a bad request: surface it as unavailable so
        # the caller can safely replay with the same submissionId instead of stopping.
        if isinstance(exc.__cause__, Aborted):
            raise RuntimeError("Challenge service is unavailable") from exc
        raise
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Challenge service is unavailable") from exc


def submit_answer(code, uid, q_index, phase, typed_answer="", buzz=None,
                  timing=None, expired=False, outcome="answered", submission_id=None):
    """Grade one typed answer on the server and advance the run.

    ``buzz`` is the client's captured buzz-point (word + position + capture source);
    ``timing`` carries reactionSeconds / firstKeystrokeMs / submitMs. Neither is trusted
    for grading — grading is purely the typed answer against the packet's answer.

    ``submission_id`` makes a retried request idempotent: a lost response can be
    replayed without spending or overwriting the question twice.
    """
    bank = _get_bank(code)
    if not isinstance(submission_id, str) or len(submission_id) > 128:
        submission_id = None

    def mutate(run):
        prior = run.get("lastSubmission")
        if submission_id and isinstance(prior, dict) and prior.get("id") == submission_id:
            return prior.get("response")
        if run.get("status") == "finished":
            raise PermissionError("This attempt is already finished")
        try:
            index = int(q_index)
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid question index") from exc
        if index != int(run.get("cursor", 0)) or phase != run.get("phase"):
            raise ValueError("That is not the question in play")
        if index < 0 or index >= len(bank):
            raise ValueError("Invalid question index")

        question = bank[index]
        is_expired = bool(expired)
        if phase == "bonus":
            correct = False if is_expired else grade_bonus(question, typed_answer)
            record = run["questions"][index] if run.get("questions") else None
            if record is None:
                raise ValueError("No toss-up to attach this bonus to")
            apply_bonus_to_record(record, typed_answer, "auto-correct" if correct else "auto-wrong", is_expired)
            advance_after_bonus(run, len(bank), _now_iso())
            answer_text = question.get("bonus_answer", "")
        else:
            correct = False if is_expired else grade_tossup(question, typed_answer)
            record = build_tossup_record(
                question, index, buzz, typed_answer,
                "auto-correct" if correct else "auto-wrong",
                "expired" if is_expired else outcome,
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
            run["lastSubmission"] = {"id": submission_id, "response": response}
        return response

    return _run_transaction(code, uid, mutate)


# --------------------------------------------------------------------------- reports

def report_question(code, uid, q_index, phase, reason=""):
    """Flag one answered question (or its bonus) for the captain to review.

    A report is written onto the member's own run, so it is also what tells the captain
    which run and which phase the correction applies to. It is allowed after the run
    finishes: the last question can be reported from the summary screen.
    """
    reason = " ".join(str(reason or "").split())[:280]

    def mutate(run):
        add_report(run, q_index, phase, reason, _now_iso())
        return {"reported": True, "qIndex": int(q_index), "phase": phase}

    return _run_transaction(code, uid, mutate)


def judge_answer(code, requester_uid, member_uid, q_index, phase, correct):
    """The captain's manual correction of one attempt's toss-up or bonus verdict."""
    meta = get_challenge_meta(code)
    if meta["ownerUid"] != requester_uid:
        raise PermissionError("Only the challenge captain can judge an answer")
    if not isinstance(member_uid, str) or not member_uid:
        raise ValueError("Choose the member whose answer to judge")

    def mutate(run):
        verdict = resolve_report(
            run, q_index, phase, bool(correct), _now_iso(), requester_uid,
        )
        return {
            "judged": True,
            "uid": member_uid,
            "qIndex": int(q_index),
            "phase": phase,
            "verdict": verdict,
        }

    return _run_transaction(code, member_uid, mutate)


# ----------------------------------------------------------------------------- board

def get_board(code, requester_uid):
    """The captain's compile: every run, plus the packet text for the buzz-line view."""
    meta = get_challenge_meta(code)
    if meta["ownerUid"] != requester_uid:
        raise PermissionError("Only the challenge captain can see the board")
    bank = _get_bank(code)
    try:
        snapshots = _run_ref(code, "__none__").parent.stream()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Challenge service is unavailable") from exc
    runs = []
    for snapshot in snapshots:
        data = snapshot.to_dict() or {}
        runs.append(data)
    runs.sort(key=lambda item: str(item.get("displayName", "")).lower())
    return {
        "meta": meta,
        # The captain uploaded the packet, so they may see its text (and answers).
        "questions": bank,
        "runs": runs,
    }



# -------------------------------------------------------------------------- dev seed

def seed_dev_runs(code, requester_uid):
    """Fabricate two finished runs so the board is verifiable without real accounts.

    Development only: refused outside a non-production environment. Kept out of the
    production path entirely by the route as well.
    """
    meta = get_challenge_meta(code)
    if meta["ownerUid"] != requester_uid:
        raise PermissionError("Only the challenge captain can seed this board")
    bank = _get_bank(code)
    now = _now_iso()

    def _buzz_for(question, depth, source):
        words = tokenize_words(question.get("tossup_text", ""))
        if not words:
            return {"word": None, "wordIndex": None, "charIndex": None,
                    "wordsHeard": 0, "totalWords": 0, "captureSource": source,
                    "lastConfirmedWord": None, "confidence": "no words"}
        index = min(len(words) - 1, max(0, int(depth * len(words))))
        chosen = words[index]
        return {
            "word": chosen["word"],
            "wordIndex": index,
            "charIndex": chosen["start"],
            "wordsHeard": index + 1,
            "totalWords": len(words),
            "captureSource": source,
            "lastConfirmedWord": words[index - 1]["word"] if index > 0 else None,
            "confidence": source,
        }

    profiles = [
        {"uid": "dev-ava", "displayName": "Ava Chen", "depths": [0.12, 0.2, 0.15, 0.35, 0.18],
         "sources": ["boundary", "boundary", "counted", "boundary", "estimated"],
         "wrong": {2}},
        {"uid": "dev-ben", "displayName": "Ben Ortiz", "depths": [0.75, 0.6, 0.8, 0.4, 0.7],
         "sources": ["counted", "boundary", "boundary", "estimated", "counted"],
         "wrong": {0, 4}},
    ]

    for profile in profiles:
        run = create_run_doc(code, profile["uid"], profile["displayName"], len(bank), now)
        for position, question in enumerate(bank):
            depth = profile["depths"][position % len(profile["depths"])]
            source = profile["sources"][position % len(profile["sources"])]
            buzz = _buzz_for(question, depth, source)
            wrong = position in profile["wrong"]
            record = build_tossup_record(
                question, position, buzz,
                "" if wrong else (question.get("tossup_answer", "")).split("\n")[0][:40],
                "auto-wrong" if wrong else "auto-correct",
                "answered",
                {"reactionSeconds": round(depth * 8.0, 2),
                 "firstKeystrokeMs": int(400 + depth * 900),
                 "submitMs": int(1200 + depth * 1800)},
            )
            if not wrong:
                apply_bonus_to_record(record, question.get("bonus_answer", "")[:40],
                                      "auto-correct", False)
            run["questions"].append(record)
            advance_after_tossup(run, not wrong, len(bank), now)
            if not wrong:
                advance_after_bonus(run, len(bank), now)
        run["status"] = "finished"
        run["finishedAt"] = now
        _run_ref(code, profile["uid"]).set(run)
    return {"seeded": len(profiles)}


# -------------------------------------------------------------------------- retention

def purge_expired_challenges(limit=50):
    """Delete expired challenges, their banks, and every run below them.

    Returns a small report so a scheduled job can log progress. Firestore has no
    server-side recursive delete in this client path, so runs are removed in batches.
    """
    cutoff = time.time()
    try:
        expired = list(
            _client().collection(CHALLENGES)
            .where("expiresAt", "<=", cutoff)
            .limit(max(1, min(int(limit), 200)))
            .stream()
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("Challenge service is unavailable") from exc

    deleted = 0
    for challenge in expired:
        code = challenge.id
        try:
            runs = list(challenge.reference.collection(RUNS).stream())
        except Exception:  # noqa: BLE001 - one bad challenge must not stop the sweep
            continue
        try:
            # Firestore accepts at most 500 writes per batch, so a member-heavy
            # challenge would otherwise fail to purge on every sweep. Runs go first, in
            # chunks; the challenge and its bank then go together.
            for offset in range(0, len(runs), 400):
                batch = _client().batch()
                for run in runs[offset:offset + 400]:
                    batch.delete(run.reference)
                batch.commit()
            batch = _client().batch()
            batch.delete(challenge.reference)
            batch.delete(_client().collection(BANKS).document(code))
            batch.commit()
            deleted += 1
        except Exception:  # noqa: BLE001 - one bad challenge must not stop the sweep
            continue
    return {"deleted": deleted, "scanned": len(expired), "cutoff": cutoff}
