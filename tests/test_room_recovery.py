"""A mid-question server restart must rebuild the match from the room snapshot.

``RoomManager.connect`` is the seam that stands between an in-memory room and a real
one: after a process restart the room dictionary is empty, so the only source of the
match is the snapshot written after each adjudication.
"""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from main import ScienceBowlModerator
from services import room_snapshots
from services.room_manager import RoomManager

ROOM_ID = "local-abc12345"


class FakeWebSocket:
    def __init__(self):
        self.messages = []
        self.closed = False

    async def send_json(self, message):
        self.messages.append(message)

    async def close(self, code=1000, reason=""):
        self.closed = True

    def message_types(self):
        return [message["type"] for message in self.messages]

    def payload_for(self, kind):
        return next(message["payload"] for message in self.messages if message["type"] == kind)


def build_moderator():
    moderator = ScienceBowlModerator(
        use_audio=False, use_camera=False, manual_reader=True, initial_bank=[],
    )
    moderator.question_bank = [{
        "category": "Life Science",
        "type": "Short Answer",
        "tossup_text": "What organelle produces ATP?",
        "tossup_answer": "Mitochondria",
        "bonus_text": "",
        "bonus_answer": "",
    }]
    moderator.current_q_idx = 0
    moderator.state.team_a_score = 12
    moderator.state.team_b_score = 8
    moderator.manual_question = {
        "phase": "TOSSUP",
        "raw_text": "What organelle produces ATP?",
        "answer": "Mitochondria",
        "category": "Life Science",
    }
    moderator.manual_phase = {"phase": "READING", "seconds": 5, "started_at": 10.0}
    moderator.match_log = [{"q_num": 1, "team": "Team A", "points": 4}]
    moderator.custom_teams = {"a": "Alpha", "b": "Beta"}
    moderator.custom_roster = {"a": ["Ada"], "b": ["Grace"]}
    return moderator


class RoomRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patches = [
            patch.object(room_snapshots, "ROOM_SNAPSHOT_DIR", Path(self.temp.name)),
            # The room's background coroutines are not what this test is about; keep
            # them inert while ``connect`` still awaits its own handshake messages.
            patch.object(ScienceBowlModerator, "run_game_loop", new=AsyncMock(return_value=None)),
            patch.object(RoomManager, "listen_for_outbound", new=AsyncMock(return_value=None)),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.manager = RoomManager()

    async def asyncTearDown(self):
        for tasks in self.manager.room_tasks.values():
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def test_connect_after_restart_rebuilds_scores_question_and_log(self):
        snapshot = build_moderator().snapshot()
        snapshot["phase"] = "READING_TOSSUP"  # a read that cannot survive a restart
        room_snapshots.save(ROOM_ID, snapshot)

        websocket = FakeWebSocket()
        # A fresh manager has no room in memory: this is the state after a restart.
        self.assertNotIn(ROOM_ID, self.manager.rooms)
        moderator, _connection = await self.manager.connect(
            websocket, ROOM_ID, "local-owner", "owner", mode="in_person", local=True,
        )

        self.assertEqual(self.manager.rooms[ROOM_ID], moderator)
        self.assertEqual(moderator.state.team_a_score, 12)
        self.assertEqual(moderator.state.team_b_score, 8)
        self.assertEqual(moderator.manual_question["answer"], "Mitochondria")
        self.assertEqual(moderator.match_log[0]["points"], 4)
        # A stopped read comes back as a startable toss-up rather than a dead clock.
        self.assertEqual(moderator.state.current_state.name, "IDLE")
        self.assertEqual(moderator.manual_phase["phase"], "IDLE")

        self.assertEqual(websocket.message_types()[:3], ["CONNECTED", "UI_STATE", "ROOM_SNAPSHOT"])
        payload = websocket.payload_for("ROOM_SNAPSHOT")
        self.assertEqual(payload["scores"], {"a": 12, "b": 8})
        self.assertEqual(payload["question"]["answer"], "Mitochondria")
        self.assertEqual(payload["log"][0]["points"], 4)
        self.assertEqual(payload["roster"], {"teams": {"a": "Alpha", "b": "Beta"}, "players": {"a": ["Ada"], "b": ["Grace"]}})
        # The recovery payload must never hand the answer-bearing packet to the browser.
        self.assertNotIn("question_bank", payload)
        self.assertEqual(payload["question_count"], 1)

    async def test_a_new_room_still_sends_a_snapshot_for_the_hud(self):
        websocket = FakeWebSocket()
        await self.manager.connect(
            websocket, ROOM_ID, "local-owner", "owner", mode="in_person", local=True,
        )

        payload = websocket.payload_for("ROOM_SNAPSHOT")
        self.assertEqual(payload["log"], [])
        self.assertEqual(payload["scores"], {"a": 0, "b": 0})
        self.assertEqual(payload["phase"], "IDLE")


if __name__ == "__main__":
    unittest.main()
