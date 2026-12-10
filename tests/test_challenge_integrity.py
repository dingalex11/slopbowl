import copy
import unittest
from unittest.mock import patch

from services import challenge_service


class Snapshot:
    def __init__(self, data=None):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return copy.deepcopy(self._data) if self.exists else None


class FakeDocument:
    def __init__(self, store, path):
        self.store = store
        self.path = path

    # Deliberately no "transaction" argument: the real DocumentReference.get/set do not
    # accept one. Keeping the fake strict is what makes it able to catch that misuse.
    def get(self, timeout=None):
        return Snapshot(self.store.get(self.path))

    def set(self, data):
        self.store[self.path] = copy.deepcopy(data)

    def create(self, data):
        if self.path in self.store:
            raise RuntimeError("already exists")
        self.store[self.path] = copy.deepcopy(data)

    def collection(self, name):
        return FakeCollection(self.store, self.path + (name,))


class FakeCollection:
    def __init__(self, store, path):
        self.store = store
        self.path = path

    def document(self, name):
        return FakeDocument(self.store, self.path + (name,))


class FakeBatch:
    def __init__(self, store, fail_on=None):
        self.store = store
        self.ops = []
        self.fail_on = fail_on

    def create(self, reference, data):
        self.ops.append(("set", reference.path, copy.deepcopy(data)))

    def set(self, reference, data):
        if self.fail_on == "set":
            raise RuntimeError("bank write failed")
        self.ops.append(("set", reference.path, copy.deepcopy(data)))

    def commit(self):
        for _, path, data in self.ops:
            self.store[path] = data


class FakeTransaction:
    _read_only = False
    _max_attempts = 1
    _id = b"fake-transaction"

    # Mirrors the real Transaction API used by challenge_service._run_transaction.
    def get(self, reference):
        return iter([reference.get()])

    def set(self, reference, data):
        reference.set(data)

    def _clean_up(self):
        pass

    def _begin(self, retry_id=None):
        pass

    def _commit(self):
        pass

    def _rollback(self):
        pass


class FakeClient:
    def __init__(self, store, fail_on=None):
        self.store = store
        self.fail_on = fail_on

    def collection(self, name):
        return FakeCollection(self.store, (name,))

    def batch(self):
        return FakeBatch(self.store, self.fail_on)

    def transaction(self):
        return FakeTransaction()


def make_bank():
    return [{
        "category": "Life Science",
        "type": "Short Answer",
        "tossup_text": "What organelle produces ATP?",
        "tossup_answer": "Mitochondria",
        "bonus_text": "Name its folds.",
        "bonus_answer": "Cristae",
    }]


class ChallengeCreateIntegrityTests(unittest.TestCase):
    def test_create_commits_challenge_and_bank_in_one_batch(self):
        store = {}
        with patch.object(challenge_service, "_client", return_value=FakeClient(store)), patch.object(
            challenge_service, "generate_room_code", return_value="abc123"
        ):
            created = challenge_service.create_challenge("owner", "Round 1", make_bank())
        self.assertEqual(created["code"], "abc123")
        self.assertIn(("challenges", "abc123"), store)
        self.assertIn(("challenge_banks", "abc123"), store)
        self.assertEqual(store[("challenge_banks", "abc123")]["bank"][0]["tossup_answer"], "Mitochondria")
        self.assertIn("expiresAt", store[("challenges", "abc123")])

    def test_a_failed_bank_write_leaves_no_broken_challenge_code(self):
        store = {}
        with patch.object(challenge_service, "_client", return_value=FakeClient(store, fail_on="set")), patch.object(
            challenge_service, "generate_room_code", return_value="dead123"
        ):
            with self.assertRaises(RuntimeError):
                challenge_service.create_challenge("owner", "Round 1", make_bank())
        self.assertEqual(store, {})


class ChallengeRunIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.store = {}
        self.run = {
            "challengeCode": "abc123", "uid": "member", "displayName": "Ada",
            "startedAt": "now", "finishedAt": None, "questionCount": 1,
            "cursor": 0, "phase": "tossup", "status": "in_progress",
            "readBonuses": True, "displayMode": "hybrid", "questions": [],
        }
        self.store[("challenge_banks", "abc123")] = {"bank": make_bank()}
        self.store[("challenges", "abc123", "runs", "member")] = copy.deepcopy(self.run)
        self.patch = patch.object(challenge_service, "_client", return_value=FakeClient(self.store))
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_submit_answer_is_transactional_and_persists_the_run(self):
        result = challenge_service.submit_answer(
            "abc123", "member", 0, "tossup", "Mitochondria",
            submission_id="sub-1",
        )
        self.assertTrue(result["correct"])
        run = self.store[("challenges", "abc123", "runs", "member")]
        self.assertEqual(len(run["questions"]), 1)
        self.assertEqual(run["phase"], "bonus")
        self.assertEqual(run["lastSubmission"]["id"], "sub-1")

    def test_replaying_a_submission_id_returns_the_same_verdict_without_advancing(self):
        first = challenge_service.submit_answer(
            "abc123", "member", 0, "tossup", "Mitochondria", submission_id="sub-1",
        )
        second = challenge_service.submit_answer(
            "abc123", "member", 0, "tossup", "Mitochondria", submission_id="sub-1",
        )
        self.assertEqual(first, second)
        run = self.store[("challenges", "abc123", "runs", "member")]
        self.assertEqual(run["phase"], "bonus")
        self.assertEqual(len(run["questions"]), 1)

    def test_a_new_submission_id_cannot_answer_the_same_question_twice(self):
        challenge_service.submit_answer(
            "abc123", "member", 0, "tossup", "Mitochondria", submission_id="sub-1",
        )
        with self.assertRaises(ValueError):
            challenge_service.submit_answer(
                "abc123", "member", 0, "tossup", "Mitochondria", submission_id="sub-2",
            )


class ChallengeTransactionAbortTests(unittest.TestCase):
    def test_exhausted_transaction_retries_surface_as_service_unavailable(self):
        """A transient commit conflict becomes a retryable 503, not a 400."""
        from google.api_core.exceptions import Aborted

        def transactional(func):
            def wrapped(transaction):
                raise ValueError(
                    "Failed to commit transaction in 5 attempts."
                ) from Aborted("Transaction lock timeout.")

            return wrapped

        with patch.object(challenge_service.firestore, "transactional", transactional), patch.object(
            challenge_service, "_client", return_value=FakeClient({})
        ):
            with self.assertRaises(RuntimeError):
                challenge_service._run_transaction("abc123", "member", lambda run: run)


class ChallengeRetentionTests(unittest.TestCase):
    def test_purge_reports_a_cutoff_and_scans_only_expired_challenges(self):
        class Query:
            def where(self, *args, **kwargs):
                return self

            def limit(self, *args, **kwargs):
                return self

            def stream(self):
                return []

        class Client:
            def collection(self, name):
                return Query()

        with patch.object(challenge_service, "_client", return_value=Client()):
            report = challenge_service.purge_expired_challenges(limit=10)
        self.assertEqual(report["deleted"], 0)
        self.assertEqual(report["scanned"], 0)
        self.assertIn("cutoff", report)


if __name__ == "__main__":
    unittest.main()
