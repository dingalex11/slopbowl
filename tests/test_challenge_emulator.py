"""Emulator-backed tests for the Buzzpoint write-integrity slice.

Unlike ``tests/test_challenge_integrity.py`` (a hand-written fake client), these tests run
the real code in ``services/challenge_service.py`` — the Firestore batch, transactions and
retention sweep — against a live Firestore emulator. They skip cleanly when no emulator is
reachable, so the normal suite stays green on a machine without Java.

Run them locally (see TESTING.md for details):

    firebase emulators:start --only firestore --project demo-buzzpoint
    FIRESTORE_EMULATOR_HOST=127.0.0.1:8080 \\
        python -m unittest discover -s tests -p test_challenge_emulator.py -v

CI runs the same module through ``firebase emulators:exec`` with
``REQUIRE_FIRESTORE_EMULATOR=1``, which turns a missing emulator into a failure instead of
a skip.
"""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import time
import unittest
import uuid
from unittest import mock

import firebase_admin
from firebase_admin import firestore
from google.auth.credentials import AnonymousCredentials

from core.config import CHALLENGE_RETENTION_DAYS
from scripts import purge_challenges
from services import challenge_service
from services.challenge_service import (
    BANKS,
    CHALLENGES,
    RUNS,
    judge_answer,
    report_question,
    submit_answer,
)

EMULATOR_HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip()
REQUIRE_EMULATOR = os.environ.get("REQUIRE_FIRESTORE_EMULATOR", "").strip().lower() in {
    "1",
    "true",
    "yes",
}
APP_NAME = "buzzpoint-emulator-tests"
PROJECT_ID = "demo-buzzpoint"


def _emulator_skip_reason():
    if not EMULATOR_HOST:
        return (
            "FIRESTORE_EMULATOR_HOST is not set. Start the Firestore emulator with "
            "`firebase emulators:start --only firestore --project demo-buzzpoint` and set "
            "FIRESTORE_EMULATOR_HOST=127.0.0.1:8080 before running these tests."
        )
    host, _, port = EMULATOR_HOST.rpartition(":")
    if not port.isdigit():
        return f"FIRESTORE_EMULATOR_HOST is not a host:port pair ({EMULATOR_HOST!r})."
    try:
        with socket.create_connection((host or "127.0.0.1", int(port)), timeout=1.5):
            return None
    except OSError:
        return (
            f"No Firestore emulator is listening at {EMULATOR_HOST}. Start one with "
            "`firebase emulators:start --only firestore --project demo-buzzpoint`."
        )


def setUpModule():
    reason = _emulator_skip_reason()
    if reason is None:
        return
    if REQUIRE_EMULATOR:
        raise RuntimeError(
            "REQUIRE_FIRESTORE_EMULATOR is set, but the emulator is not available: " + reason
        )
    raise unittest.SkipTest(reason)


def _emulator_app():
    try:
        return firebase_admin.get_app(APP_NAME)
    except ValueError:
        return firebase_admin.initialize_app(
            AnonymousCredentials(), {"projectId": PROJECT_ID}, name=APP_NAME
        )


def make_bank():
    return [
        {
            "category": "Life Science",
            "type": "Short Answer",
            "tossup_text": "What organelle produces ATP?",
            "tossup_answer": "Mitochondria",
            "bonus_text": "Name its folds.",
            "bonus_answer": "Cristae",
        },
        {
            "category": "Physical Science",
            "type": "Short Answer",
            "tossup_text": "What force keeps planets in orbit?",
            "tossup_answer": "Gravity",
            "bonus_text": "Name the constant in that law.",
            "bonus_answer": "G",
        },
    ]


class EmulatorTestCase(unittest.TestCase):
    """Shared emulator plumbing. The only thing replaced is the Firebase app handle."""

    @classmethod
    def setUpClass(cls):
        cls.app = _emulator_app()
        patcher = mock.patch.object(
            challenge_service, "_firebase_app", return_value=cls.app
        )
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        cls.client = firestore.client(cls.app)

    def setUp(self):
        self.codes = []

    def tearDown(self):
        for code in self.codes:
            self._delete_code(code)

    def _delete_code(self, code):
        challenge_ref = self.client.collection(CHALLENGES).document(code)
        for run in challenge_ref.collection(RUNS).stream():
            run.reference.delete()
        challenge_ref.delete()
        self.client.collection(BANKS).document(code).delete()

    def new_code(self):
        # A real room-code shape, unique per test so a rerun never collides.
        code = "emu" + uuid.uuid4().hex[:8]
        self.codes.append(code)
        return code

    def create_challenge(self, code, owner_uid="captain-1"):
        with mock.patch.object(
            challenge_service, "generate_room_code", return_value=code
        ):
            return challenge_service.create_challenge(
                owner_uid, "Emulator Round", make_bank()
            )

    def document(self, collection, code):
        return self.client.collection(collection).document(code)

    def run_doc(self, code, uid):
        return (
            self.client.collection(CHALLENGES)
            .document(code)
            .collection(RUNS)
            .document(uid)
            .get()
            .to_dict()
        )


class ChallengeCreationAtomicityTests(EmulatorTestCase):
    def test_creation_commits_challenge_and_bank_together(self):
        code = self.new_code()
        created = self.create_challenge(code)

        challenge = self.document(CHALLENGES, code).get()
        bank = self.document(BANKS, code).get()

        self.assertEqual(created["code"], code)
        self.assertEqual(created["questionCount"], 2)
        self.assertTrue(challenge.exists)
        self.assertTrue(bank.exists)

        challenge_data = challenge.to_dict()
        bank_data = bank.to_dict()
        self.assertEqual(challenge_data["ownerUid"], "captain-1")
        self.assertEqual(challenge_data["questionCount"], len(bank_data["bank"]))
        # The readable document must never carry the answer key.
        self.assertNotIn("bank", challenge_data)
        self.assertNotIn("tossup_answer", challenge_data)
        self.assertEqual(bank_data["bank"][0]["tossup_answer"], "Mitochondria")

        expected = time.time() + CHALLENGE_RETENTION_DAYS * 86400
        self.assertAlmostEqual(challenge_data["expiresAt"], expected, delta=120)
        self.assertEqual(bank_data["expiresAt"], challenge_data["expiresAt"])

    def test_a_batch_that_fails_on_one_write_leaves_no_partial_pair(self):
        taken = self.new_code()
        fresh = self.new_code()
        # A challenge code that already exists makes batch.create() fail at commit. If the
        # batch were not atomic, its bank write (batch.set) would survive as an orphan.
        self.document(CHALLENGES, taken).create(
            {"ownerUid": "someone-else", "marker": "pre-existing"}
        )

        with mock.patch.object(
            challenge_service, "generate_room_code", side_effect=[taken, fresh]
        ):
            created = challenge_service.create_challenge(
                "captain-1", "Emulator Round", make_bank()
            )

        self.assertEqual(created["code"], fresh, "the collision should trigger a retry")
        self.assertFalse(
            self.document(BANKS, taken).get().exists,
            "the failed batch must not leave an orphan bank",
        )
        self.assertEqual(
            self.document(CHALLENGES, taken).get().to_dict(),
            {"ownerUid": "someone-else", "marker": "pre-existing"},
            "the failed attempt must not touch the existing document",
        )
        self.assertTrue(self.document(CHALLENGES, fresh).get().exists)
        self.assertTrue(self.document(BANKS, fresh).get().exists)


class ChallengeRunIntegrityTests(EmulatorTestCase):
    def setUp(self):
        super().setUp()
        self.code = self.new_code()
        self.create_challenge(self.code)
        challenge_service.join_challenge(self.code, "member-1", "Ada")

    def test_join_sets_retention_and_resumes_the_same_attempt(self):
        run = self.run_doc(self.code, "member-1")
        self.assertAlmostEqual(
            run["expiresAt"], time.time() + CHALLENGE_RETENTION_DAYS * 86400, delta=120
        )

        resumed = challenge_service.join_challenge(self.code, "member-1", "Ada")
        self.assertEqual(resumed["status"], "resumed")
        self.assertEqual(resumed["run"]["uid"], "member-1")

    def test_submit_is_transactional_and_a_replay_is_idempotent(self):
        first = submit_answer(
            self.code, "member-1", 0, "tossup", "Mitochondria", submission_id="sub-1"
        )
        self.assertTrue(first["correct"])
        self.assertEqual(first["phase"], "tossup", "the response names the answered phase")
        self.assertEqual(first["next"]["phase"], "bonus")

        stored = self.run_doc(self.code, "member-1")
        self.assertEqual(stored["cursor"], 0)
        self.assertEqual(stored["phase"], "bonus")
        self.assertEqual(len(stored["questions"]), 1)
        self.assertEqual(stored["lastSubmission"]["id"], "sub-1")

        replay = submit_answer(
            self.code, "member-1", 0, "tossup", "Mitochondria", submission_id="sub-1"
        )
        self.assertEqual(replay, first)

        replayed = self.run_doc(self.code, "member-1")
        self.assertEqual(replayed["cursor"], 0)
        self.assertEqual(replayed["phase"], "bonus")
        self.assertEqual(len(replayed["questions"]), 1)
        self.assertEqual(replayed["lastSubmission"]["id"], "sub-1")

    def test_a_new_submission_id_cannot_answer_the_same_question_twice(self):
        submit_answer(
            self.code, "member-1", 0, "tossup", "Mitochondria", submission_id="sub-1"
        )
        with self.assertRaises(ValueError):
            submit_answer(
                self.code, "member-1", 0, "tossup", "Mitochondria", submission_id="sub-2"
            )

        stored = self.run_doc(self.code, "member-1")
        self.assertEqual(len(stored["questions"]), 1)
        self.assertEqual(stored["phase"], "bonus")


class ChallengeJudgementIntegrityTests(EmulatorTestCase):
    def setUp(self):
        super().setUp()
        self.code = self.new_code()
        self.create_challenge(self.code)
        challenge_service.join_challenge(self.code, "member-1", "Ada")
        # A wrong toss-up leaves one record behind and moves the member to question 2.
        submit_answer(
            self.code, "member-1", 0, "tossup", "Nucleus", submission_id="wrong-1"
        )

    def test_report_is_idempotent_and_judging_records_an_audit_trail(self):
        first = report_question(
            self.code, "member-1", 0, "tossup", "The answer should be mitochondria"
        )
        report_question(self.code, "member-1", 0, "tossup", "same report again")
        self.assertEqual(first, {"reported": True, "qIndex": 0, "phase": "tossup"})

        stored = self.run_doc(self.code, "member-1")
        self.assertEqual(len(stored["reports"]), 1, "a repeat report must not duplicate")

        judged = judge_answer(self.code, "captain-1", "member-1", 0, "tossup", True)
        self.assertEqual(judged["verdict"], "captain-correct")

        stored = self.run_doc(self.code, "member-1")
        self.assertEqual(stored["questions"][0]["verdict"], "captain-correct")
        self.assertEqual(stored["questions"][0]["typedAnswer"], "Nucleus")
        self.assertTrue(stored["reports"][0]["resolved"])
        self.assertEqual(stored["judgements"][-1]["judgedBy"], "captain-1")

        with self.assertRaises(PermissionError):
            judge_answer(self.code, "not-the-captain", "member-1", 0, "tossup", False)

    def test_board_and_profile_read_the_stored_runs_back(self):
        report_question(self.code, "member-1", 0, "tossup", "Reconsider the answer")
        judge_answer(self.code, "captain-1", "member-1", 0, "tossup", True)

        board = challenge_service.get_board(self.code, "captain-1")
        self.assertEqual(board["meta"]["code"], self.code)
        self.assertEqual(len(board["questions"]), 2)
        self.assertEqual(len(board["runs"]), 1)
        self.assertEqual(board["runs"][0]["uid"], "member-1")
        self.assertEqual(board["runs"][0]["questions"][0]["verdict"], "captain-correct")

        with self.assertRaises(PermissionError):
            challenge_service.get_board(self.code, "not-the-captain")

        # The emulator can hold leftovers from earlier runs, so assert this challenge is
        # listed rather than that it is the only one.
        listing = challenge_service.list_challenges("captain-1")
        self.assertIn(self.code, [item["code"] for item in listing["challenges"]])

    def test_judging_an_earlier_question_keeps_the_members_newer_progress(self):
        report_question(self.code, "member-1", 0, "tossup", "Reconsider the answer")

        # The member keeps playing while the report waits for the captain. A judgement
        # built on the state read at report time would overwrite this progress.
        answered = submit_answer(
            self.code, "member-1", 1, "tossup", "Gravity", submission_id="q1"
        )
        self.assertTrue(answered["correct"])

        judged = judge_answer(self.code, "captain-1", "member-1", 0, "tossup", True)
        self.assertEqual(judged["verdict"], "captain-correct")

        stored = self.run_doc(self.code, "member-1")
        self.assertEqual(len(stored["questions"]), 2, "the progress must not be lost")
        self.assertEqual(stored["cursor"], 1)
        self.assertEqual(stored["phase"], "bonus")
        self.assertEqual(stored["questions"][0]["verdict"], "captain-correct")
        self.assertEqual(stored["questions"][1]["typedAnswer"], "Gravity")
        self.assertTrue(stored["reports"][0]["resolved"])
        self.assertEqual(len(stored["judgements"]), 1)
        self.assertEqual(stored["judgements"][0]["previousVerdict"], "auto-wrong")


class ChallengeRetentionTests(EmulatorTestCase):
    def test_retention_fields_are_written_and_purge_removes_the_whole_challenge(self):
        expired = self.new_code()
        kept = self.new_code()
        self.create_challenge(expired)
        self.create_challenge(kept)
        challenge_service.join_challenge(expired, "member-1", "Ada")

        self.client.collection(CHALLENGES).document(expired).update(
            {"expiresAt": time.time() - 60}
        )

        report = challenge_service.purge_expired_challenges(limit=10)
        self.assertGreaterEqual(report["deleted"], 1)
        self.assertGreaterEqual(report["scanned"], 1)
        self.assertFalse(self.document(CHALLENGES, expired).get().exists)
        self.assertFalse(self.document(BANKS, expired).get().exists)
        self.assertEqual(
            list(
                self.client.collection(CHALLENGES)
                .document(expired)
                .collection(RUNS)
                .stream()
            ),
            [],
            "a purged challenge must not leave runs behind",
        )

        self.assertTrue(self.document(CHALLENGES, kept).get().exists)
        self.assertTrue(self.document(BANKS, kept).get().exists)

    def test_purge_reclaims_a_challenge_with_more_runs_than_one_batch_holds(self):
        code = self.new_code()
        self.create_challenge(code)
        challenge_ref = self.client.collection(CHALLENGES).document(code)
        # 505 runs plus the challenge and bank exceed Firestore's 500-write batch limit.
        for offset in range(0, 505, 400):
            batch = self.client.batch()
            for index in range(offset, min(offset + 400, 505)):
                batch.set(
                    challenge_ref.collection(RUNS).document(f"run-{index}"),
                    {"uid": f"run-{index}"},
                )
            batch.commit()
        self.assertEqual(len(list(challenge_ref.collection(RUNS).stream())), 505)

        challenge_ref.update({"expiresAt": time.time() - 60})
        report = challenge_service.purge_expired_challenges(limit=10)

        self.assertGreaterEqual(report["deleted"], 1)
        self.assertFalse(challenge_ref.get().exists)
        self.assertFalse(self.document(BANKS, code).get().exists)
        self.assertEqual(list(challenge_ref.collection(RUNS).stream()), [])


class ChallengePurgeScriptTests(EmulatorTestCase):
    def test_cleanup_script_purges_an_expired_challenge(self):
        code = self.new_code()
        self.create_challenge(code)
        challenge_service.join_challenge(code, "member-1", "Ada")
        self.document(CHALLENGES, code).update({"expiresAt": time.time() - 60})

        with mock.patch.object(sys, "argv", ["purge_challenges.py", "--limit", "10"]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            exit_code = purge_challenges.main()

        self.assertEqual(exit_code, 0)
        report = json.loads(output.getvalue())
        self.assertGreaterEqual(report["deleted"], 1)
        self.assertFalse(self.document(CHALLENGES, code).get().exists)
        self.assertFalse(self.document(BANKS, code).get().exists)
        self.assertEqual(
            list(
                self.client.collection(CHALLENGES)
                .document(code)
                .collection(RUNS)
                .stream()
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
