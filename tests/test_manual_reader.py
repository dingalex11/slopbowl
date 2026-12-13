"""In-person manual-reader mode.

A human reads the packet. The moderator clicks the named player who buzzed,
marks the word where the buzz happened, then judges the answer. The server no
longer waits on speech, a microphone or an AI judge in this mode, and camera
buzz stays off until the moderator explicitly enables it.

What these tests protect:

* manual mode creates no vision, speech or judge path until camera buzz is opted in
* a word inside the question is a NEG (−4); Full read / after end is 0
* Dead ends a no-buzz toss-up; End marks a live buzz as Full read
* the named seat, not just the legacy Manual-A/B buttons, identifies the team
* in-person tossups are untimed; the 20-second bonus confer clock is the only timer
* a bossup replays the bonus as a tossup for both teams and replaces the bonus
* the active page and script order carry the manual HUD and the optional camera panel
"""

import asyncio
import csv
import io
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main
import services.ui_service as ui_service
from core.events import Event
from core.validation import validate_client_event
from main import ScienceBowlModerator

ROOT = Path(__file__).resolve().parents[1]
INDEX_SOURCE = (ROOT / "index.html").read_text(encoding="utf-8")
MANUAL_SOURCE = (ROOT / "static/js/manual_reader.js").read_text(encoding="utf-8")
STYLE_SOURCE = (ROOT / "static/css/style.css").read_text(encoding="utf-8")
SOCKET_SOURCE = (ROOT / "static/js/websocket.js").read_text(encoding="utf-8")
UI_SOURCE = (ROOT / "static/js/ui.js").read_text(encoding="utf-8")
CAMERA_SOURCE = (ROOT / "static/js/camera.js").read_text(encoding="utf-8")

TOSSUP = {
    "tossup_text": "What is the capital of France?",
    "tossup_answer": "Paris",
    "tossup_options": ["Paris", "Lyon"],
    "category": "GEOGRAPHY",
}
BONUS = {
    "bonus_text": "Name the river that flows through Paris.",
    "bonus_answer": "The Seine",
    "bonus_options": ["The Seine", "The Loire"],
    "category": "GEOGRAPHY",
}
TOSSUP_WITH_BONUS = {**TOSSUP, **BONUS}


async def next_message(moderator, wanted_type, timeout=2.0):
    """Read outbound messages until the requested type arrives."""
    while True:
        message = await asyncio.wait_for(moderator.outbound_queue.get(), timeout)
        if message.get("type") == wanted_type:
            return message


class ManualReaderValidationTests(unittest.TestCase):
    def test_manual_read_done_is_a_client_event(self):
        from core.validation import EVENT_TYPES

        self.assertIn("MANUAL_READ_DONE", EVENT_TYPES)
        self.assertIn("MANUAL_READ_DONE", ui_service.OWNER_ONLY_EVENTS)

    def test_dead_and_camera_controls_are_owner_only_client_events(self):
        from core.validation import EVENT_TYPES

        for event_type in ("DEAD_TOSSUP", "SET_CAMERA_BUZZ"):
            self.assertIn(event_type, EVENT_TYPES)
            self.assertIn(event_type, ui_service.OWNER_ONLY_EVENTS)
        self.assertIn("CAMERA_BUZZ_STATE", ui_service.OWNER_ONLY_OUTPUTS)
        self.assertEqual(validate_client_event("DEAD_TOSSUP", {}), {})
        with self.assertRaises(ValueError):
            validate_client_event("DEAD_TOSSUP", {"force": True})
        self.assertEqual(validate_client_event("SET_CAMERA_BUZZ", {"enabled": True}), {"enabled": True})
        for bad in ({"enabled": "yes"}, {}, {"enabled": True, "zones": 1}):
            with self.assertRaises(ValueError):
                validate_client_event("SET_CAMERA_BUZZ", bad)

    def test_override_and_close_are_owner_only(self):
        self.assertIn("OVERRIDE_LAST_QUESTION", ui_service.OWNER_ONLY_EVENTS)
        self.assertIn("CLOSE_MATCH", ui_service.OWNER_ONLY_EVENTS)

    def test_buzzpoint_accepts_the_after_read_flag(self):
        self.assertEqual(
            validate_client_event("LOG_BUZZPOINT", {"buzzpoint": "capital", "after_read": False}),
            {"buzzpoint": "capital", "after_read": False},
        )
        with self.assertRaises(ValueError):
            validate_client_event("LOG_BUZZPOINT", {"buzzpoint": "capital", "after_read": "yes"})


class ManualReaderServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_manual_mode_keeps_camera_speech_and_judge_off_until_opt_in(self):
        moderator = ScienceBowlModerator(use_audio=True, use_camera=True, manual_reader=True)
        self.assertTrue(moderator.manual_reader)
        self.assertIsNone(moderator.vision)
        self.assertFalse(moderator.camera_buzz_enabled)
        self.assertIsNone(moderator.judge)

        await moderator._set_camera_buzz(True)
        state = await next_message(moderator, "CAMERA_BUZZ_STATE")
        self.assertTrue(state["payload"]["enabled"])
        self.assertIsNotNone(moderator.vision)

    async def test_word_inside_the_question_is_a_neg(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        task = asyncio.create_task(moderator._handle_manual_tossup_attempt(TOSSUP))

        question = await next_message(moderator, "UPDATE_QUESTION")
        self.assertTrue(question["payload"]["manual"])
        self.assertEqual(question["payload"]["raw_text"], TOSSUP["tossup_text"])
        reading = await next_message(moderator, "MANUAL_PHASE")
        self.assertEqual(reading["payload"]["phase"], "READING")

        moderator.inbound_queue.put_nowait(Event(type="BUZZ", payload={"team": "Team A", "player": "A-C"}, role="owner"))
        buzz = await next_message(moderator, "BUZZ")
        self.assertEqual(buzz["payload"]["player"], "A-C")
        answering = await next_message(moderator, "MANUAL_PHASE")
        self.assertEqual(answering["payload"]["phase"], "ANSWERING")
        self.assertIsNone(answering["payload"]["seconds"])

        moderator.inbound_queue.put_nowait(
            Event(type="LOG_BUZZPOINT", payload={"buzzpoint": "capital", "after_read": False}, role="owner")
        )
        marked = await next_message(moderator, "BUZZPOINT_SET")
        self.assertEqual(marked["payload"]["buzzpoint"], "capital")
        self.assertEqual(marked["payload"]["points_if_wrong"], -4)

        moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": False}, role="owner"))
        payload, correct, interrupted, action, _buzz_time, buzz_text = await asyncio.wait_for(task, 2)

        self.assertEqual(payload["team"], "Team A")
        self.assertFalse(correct)
        self.assertTrue(interrupted)
        self.assertFalse(action)
        self.assertEqual(buzz_text, "capital")
        self.assertTrue(moderator.state.is_interrupted)
        self.assertEqual(moderator.state.apply_tossup_points(False)["penalty_points"], -4)

    async def test_buzz_rows_save_the_roster_name_not_the_seat(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        moderator.custom_teams = {"Team A": "Ravens", "Team B": "Wolves"}
        moderator.custom_roster = {"A-1": "Ada", "A-C": "Grace", "B-1": "Bea"}
        task = asyncio.create_task(moderator._handle_manual_tossup_attempt(TOSSUP))

        await next_message(moderator, "UPDATE_QUESTION")
        await next_message(moderator, "MANUAL_PHASE")

        moderator.inbound_queue.put_nowait(
            Event(type="BUZZ", payload={"team": "Team A", "player": "A-1"}, role="owner")
        )
        buzz = await next_message(moderator, "BUZZ")
        self.assertEqual(buzz["payload"]["player"], "Ada")

        moderator.inbound_queue.put_nowait(
            Event(type="LOG_BUZZPOINT", payload={"buzzpoint": "capital", "after_read": False}, role="owner")
        )
        await next_message(moderator, "BUZZPOINT_SET")
        moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": True}, role="owner"))
        payload, correct, _interrupted, _action, _buzz_time, _buzz_text = await asyncio.wait_for(task, 2)

        self.assertTrue(correct)
        self.assertEqual(payload["player"], "Ada")
        # The team key stays canonical: score recalculation and overrides match on it.
        self.assertEqual(payload["team"], "Team A")

        await moderator.log_event("TOSSUP", payload["team"], payload["player"], True, 4, "capital", 1.0)
        rows = list(csv.DictReader(io.StringIO(moderator.generate_csv())))
        self.assertEqual(rows[-1]["Player"], "Ada")
        self.assertEqual(rows[-1]["Team"], "Team A")
        self.assertNotIn("A-1", rows[-1].values())

        # A bonus row uses the entered captain name, with the old label as fallback.
        self.assertEqual(moderator._bonus_player_name("Team A"), "Grace")
        moderator.custom_roster = {}
        self.assertEqual(moderator._bonus_player_name("Team A"), "Captain")

    async def test_end_after_a_buzz_is_full_read_zero_not_a_neg(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        task = asyncio.create_task(moderator._handle_manual_tossup_attempt(TOSSUP))

        await next_message(moderator, "UPDATE_QUESTION")
        await next_message(moderator, "MANUAL_PHASE")

        moderator.inbound_queue.put_nowait(Event(type="BUZZ", payload={"team": "Team B", "player": "B-1"}, role="owner"))
        buzz = await next_message(moderator, "BUZZ")
        self.assertEqual(buzz["payload"]["source"], "manual")
        self.assertFalse(buzz["payload"]["after_read"])
        await next_message(moderator, "MANUAL_PHASE")

        moderator.inbound_queue.put_nowait(
            Event(type="LOG_BUZZPOINT", payload={"buzzpoint": "Full Read", "after_read": True}, role="owner")
        )
        marked = await next_message(moderator, "BUZZPOINT_SET")
        self.assertEqual(marked["payload"]["buzzpoint"], "Full Read")
        self.assertEqual(marked["payload"]["points_if_wrong"], 0)

        moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": False}, role="owner"))
        _payload, correct, interrupted, _action, _buzz_time, buzz_text = await asyncio.wait_for(task, 2)

        self.assertFalse(correct)
        self.assertFalse(interrupted)
        self.assertEqual(buzz_text, "Full Read")
        self.assertFalse(moderator.state.is_interrupted)
        self.assertEqual(moderator.state.apply_tossup_points(False)["penalty_points"], 0)

    async def test_a_normal_tossup_never_enters_a_buzz_window(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        task = asyncio.create_task(moderator._handle_manual_tossup_attempt(TOSSUP))

        await next_message(moderator, "UPDATE_QUESTION")
        reading = await next_message(moderator, "MANUAL_PHASE")
        self.assertEqual(reading["payload"]["phase"], "READING")
        await asyncio.sleep(0.4)

        seen = []
        while not moderator.outbound_queue.empty():
            seen.append(moderator.outbound_queue.get_nowait())
        phases = [m["payload"]["phase"] for m in seen if m.get("type") == "MANUAL_PHASE"]
        self.assertNotIn("BUZZ_WINDOW", phases)

        moderator.inbound_queue.put_nowait(Event(type="DEAD_TOSSUP", payload={}, role="owner"))
        await asyncio.wait_for(task, 2)

    async def test_dead_ends_a_no_buzz_tossup(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        task = asyncio.create_task(moderator._handle_manual_tossup_attempt(TOSSUP))

        await next_message(moderator, "UPDATE_QUESTION")
        reading = await next_message(moderator, "MANUAL_PHASE")
        self.assertEqual(reading["payload"]["phase"], "READING")

        moderator.inbound_queue.put_nowait(Event(type="DEAD_TOSSUP", payload={}, role="owner"))
        result = await asyncio.wait_for(task, 2)
        self.assertEqual(result, (None, False, False, False, 0.0, ""))
        idle = await next_message(moderator, "MANUAL_PHASE")
        self.assertEqual(idle["payload"]["phase"], "IDLE")

    async def test_camera_detection_arms_only_while_the_tossup_is_read(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        await moderator._set_camera_buzz(True)
        await next_message(moderator, "CAMERA_BUZZ_STATE")
        vision = moderator.vision
        self.assertIsNotNone(vision)

        await moderator._set_manual_phase("READING")
        self.assertTrue(vision.armed)
        await moderator._set_manual_phase("ANSWERING")
        self.assertFalse(vision.armed)
        await moderator._set_manual_phase("BONUS_READ")
        self.assertFalse(vision.armed)
        await moderator._set_manual_phase("BONUS_CONFER", 20.0)
        self.assertFalse(vision.armed)
        await moderator._set_manual_phase("IDLE")
        self.assertFalse(vision.armed)

    async def test_camera_frames_only_emit_while_armed(self):
        import numpy as np

        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        await moderator._set_camera_buzz(True)
        await next_message(moderator, "CAMERA_BUZZ_STATE")
        vision = moderator.vision
        vision.update_rois({"A-1": [0.0, 0.0, 1.0, 1.0]})

        dark = np.zeros((360, 640, 3), dtype=np.uint8)
        bright = np.full_like(dark, 255)
        vision.set_armed(False)
        await vision.process_frame(dark, 1.0)
        await vision.process_frame(bright, 1.1)
        self.assertTrue(moderator.inbound_queue.empty())

        vision.set_armed(True)
        await vision.process_frame(dark, 2.0)
        self.assertTrue(moderator.inbound_queue.empty())
        await vision.process_frame(bright, 2.1)
        event = await asyncio.wait_for(moderator.inbound_queue.get(), 1)
        self.assertEqual(event.type, "BUZZ")
        self.assertEqual(event.payload["source"], "camera")

    async def test_full_read_marker_flips_a_word_mark_to_zero(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        task = asyncio.create_task(moderator._handle_manual_tossup_attempt(TOSSUP))

        await next_message(moderator, "UPDATE_QUESTION")
        await next_message(moderator, "MANUAL_PHASE")
        moderator.inbound_queue.put_nowait(Event(type="BUZZ", payload={"team": "Team A", "player": "A-1"}, role="owner"))
        await next_message(moderator, "BUZZ")
        await next_message(moderator, "MANUAL_PHASE")

        moderator.inbound_queue.put_nowait(
            Event(type="LOG_BUZZPOINT", payload={"buzzpoint": "capital", "after_read": False}, role="owner")
        )
        first = await next_message(moderator, "BUZZPOINT_SET")
        self.assertEqual(first["payload"]["points_if_wrong"], -4)

        moderator.inbound_queue.put_nowait(
            Event(type="LOG_BUZZPOINT", payload={"buzzpoint": "Full Read", "after_read": True}, role="owner")
        )
        second = await next_message(moderator, "BUZZPOINT_SET")
        self.assertEqual(second["payload"]["buzzpoint"], "Full Read")
        self.assertEqual(second["payload"]["points_if_wrong"], 0)

        moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": False}, role="owner"))
        _payload, _correct, interrupted, _action, _buzz_time, buzz_text = await asyncio.wait_for(task, 2)
        self.assertFalse(interrupted)
        self.assertEqual(buzz_text, "Full Read")

    async def test_editing_a_bossup_row_recomputes_its_tossup_score(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        moderator.match_log = [
            {"Q_Num": 1, "Team": "Team A", "Player": "A-1", "Event_Type": "TOSSUP", "Points": 4, "Correct": True},
            {"Q_Num": 1, "Team": "Team B", "Player": "B-1", "Event_Type": "BOSSUP", "Points": 4, "Correct": True},
        ]

        # A roster name may contain spaces; the score is the last token.
        await moderator.process_admin_event(Event(
            type="EDIT_LOG_ENTRY",
            payload={"q_num": 1, "team": "Team A", "column": "TOSSUP", "new_val": "Player 1 +4"},
        ))
        self.assertEqual(moderator.match_log[0]["Player"], "Player 1")
        self.assertEqual(moderator.match_log[0]["Points"], 4)

        await moderator.process_admin_event(Event(
            type="EDIT_LOG_ENTRY",
            payload={"q_num": 1, "team": "Team B", "column": "BONUS", "new_val": "Player 2 -4"},
        ))

        bossup = moderator.match_log[1]
        self.assertEqual(bossup["Player"], "Player 2")
        self.assertEqual(bossup["Points"], -4)
        self.assertFalse(bossup["Correct"])
        self.assertTrue(bossup["Edited"])
        self.assertEqual(moderator.state.team_a_score, 4)
        self.assertEqual(moderator.state.team_b_score, -4)

    async def test_bonus_read_starts_the_twenty_second_confer_clock(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        task = asyncio.create_task(moderator._handle_manual_bonus(BONUS, "Team A"))

        question = await next_message(moderator, "UPDATE_QUESTION")
        self.assertEqual(question["payload"]["phase"], "BONUS")
        read = await next_message(moderator, "MANUAL_PHASE")
        self.assertEqual(read["payload"]["phase"], "BONUS_READ")

        moderator.inbound_queue.put_nowait(Event(type="MANUAL_READ_DONE", payload={}, role="owner"))
        confer = await next_message(moderator, "MANUAL_PHASE")
        self.assertEqual(confer["payload"]["phase"], "BONUS_CONFER")
        self.assertEqual(confer["payload"]["seconds"], 20.0)

        moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": True}, role="owner"))
        correct, action = await asyncio.wait_for(task, 2)
        self.assertTrue(correct)
        self.assertFalse(action)

    async def test_loading_a_packet_rearms_the_manual_start_control(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True)
        moderator.state.transition_to(main.GameState.IDLE)

        await moderator.process_admin_event(Event(type="LOAD_BANK", payload={"bank": [TOSSUP]}))

        while True:
            message = await asyncio.wait_for(moderator.outbound_queue.get(), 2)
            if message["type"] == "UI_STATE":
                break
        self.assertEqual(message["payload"]["show"], "TOSSUP")

    async def test_the_staged_question_is_preview_only_until_start_tossup(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True, initial_bank=[TOSSUP])
        task = asyncio.create_task(moderator.run_game_loop())
        try:
            preload = None
            while preload is None:
                message = await asyncio.wait_for(moderator.outbound_queue.get(), 4)
                if message["type"] == "UPDATE_QUESTION":
                    preload = message
            self.assertTrue(preload["payload"]["preview"])
            self.assertEqual(preload["payload"]["raw_text"], TOSSUP["tossup_text"])
        finally:
            task.cancel()
            await task


class ManualReaderTimingAndBossupFlowTests(unittest.IsolatedAsyncioTestCase):
    """Rules through the real game loop: no rebound, no tossup timer, bossup."""

    def _moderator(self):
        return ScienceBowlModerator(
            use_audio=False, manual_reader=True, initial_bank=[TOSSUP_WITH_BONUS, TOSSUP_WITH_BONUS]
        )

    async def _until(self, moderator, predicate, timeout=5.0):
        seen = []
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                self.fail("Timed out waiting for the game loop")
            message = await asyncio.wait_for(moderator.outbound_queue.get(), remaining)
            seen.append(message)
            if predicate(message):
                return seen

    async def _ui(self, moderator, show, timeout=5.0):
        return await self._until(
            moderator,
            lambda message: message.get("type") == "UI_STATE" and message.get("payload", {}).get("show") == show,
            timeout,
        )

    async def _phase(self, moderator, phase, timeout=5.0):
        return await self._until(
            moderator,
            lambda message: message.get("type") == "MANUAL_PHASE" and message.get("payload", {}).get("phase") == phase,
            timeout,
        )

    async def _buzz_and_judge(self, moderator, team, seat, word, correct):
        moderator.inbound_queue.put_nowait(Event(type="BUZZ", payload={"team": team, "player": seat}))
        await self._until(moderator, lambda message: message.get("type") == "BUZZ")
        await self._phase(moderator, "ANSWERING")
        moderator.inbound_queue.put_nowait(
            Event(type="LOG_BUZZPOINT", payload={"buzzpoint": word, "after_read": False})
        )
        await self._until(moderator, lambda message: message.get("type") == "BUZZPOINT_SET")
        moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": correct}))

    async def _play_wrong_bossup(self, word, after_read, rebound_wrong=False):
        moderator = self._moderator()
        task = asyncio.create_task(moderator.run_game_loop())
        try:
            await self._ui(moderator, "TOSSUP")
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_TOSSUP", payload={}))
            await self._phase(moderator, "READING")
            await self._buzz_and_judge(moderator, "Team A", "A-1", "capital", True)
            await self._ui(moderator, "BONUS")

            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_BOSSUP", payload={}))
            await self._until(
                moderator,
                lambda message: message.get("type") == "UPDATE_QUESTION"
                and message.get("payload", {}).get("raw_text") == BONUS["bonus_text"],
            )
            await self._phase(moderator, "READING")
            moderator.inbound_queue.put_nowait(Event(type="BUZZ", payload={"team": "Team B", "player": "B-1"}))
            await self._until(moderator, lambda message: message.get("type") == "BUZZ")
            await self._phase(moderator, "ANSWERING")
            moderator.inbound_queue.put_nowait(
                Event(type="LOG_BUZZPOINT", payload={"buzzpoint": word, "after_read": after_read})
            )
            await self._until(moderator, lambda message: message.get("type") == "BUZZPOINT_SET")
            moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": False}))
            # The bossup stays live for the other team, with no clock. Wait for that
            # rebound to open, then mark it dead so the question can advance.
            await self._until(
                moderator,
                lambda message: message.get("type") == "UPDATE_QUESTION"
                and message.get("payload", {}).get("allowed_team") == "Team A",
            )
            if rebound_wrong:
                # The full read carries into the rebound: a wrong answer is 0, not -4.
                moderator.inbound_queue.put_nowait(Event(type="BUZZ", payload={"team": "Team A", "player": "A-1"}))
                await self._until(moderator, lambda message: message.get("type") == "BUZZ")
                moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": False}))
            else:
                moderator.inbound_queue.put_nowait(Event(type="DEAD_TOSSUP", payload={}))
            await self._ui(moderator, "TOSSUP")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return moderator

    async def test_a_wrong_bossup_interrupt_is_a_four_point_neg(self):
        moderator = await self._play_wrong_bossup("river", False)
        self.assertEqual(moderator.state.team_a_score, 4)
        self.assertEqual(moderator.state.team_b_score, -4)
        bossup = next(entry for entry in moderator.match_log if entry["Event_Type"] == "BOSSUP")
        self.assertEqual(bossup["Points"], -4)

    async def test_a_full_read_wrong_bossup_is_zero(self):
        moderator = await self._play_wrong_bossup("Full Read", True)
        self.assertEqual(moderator.state.team_a_score, 4)
        self.assertEqual(moderator.state.team_b_score, 0)
        bossup = next(entry for entry in moderator.match_log if entry["Event_Type"] == "BOSSUP")
        self.assertEqual(bossup["Points"], 0)

    async def test_a_full_read_wrong_bossup_rebound_is_zero(self):
        """The other team gets the bossup chance without losing the full-read state."""
        moderator = await self._play_wrong_bossup("Full Read", True, rebound_wrong=True)
        self.assertEqual(moderator.state.team_a_score, 4)
        self.assertEqual(moderator.state.team_b_score, 0)
        bossup_points = [entry["Points"] for entry in moderator.match_log if entry["Event_Type"] == "BOSSUP"]
        self.assertEqual(bossup_points, [0, 0])
        self.assertFalse(any(entry["Points"] == -4 for entry in moderator.match_log))

    async def test_a_wrong_answer_keeps_the_other_team_live_without_a_clock(self):
        moderator = self._moderator()
        task = asyncio.create_task(moderator.run_game_loop())
        try:
            await self._ui(moderator, "TOSSUP")
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_TOSSUP", payload={}))
            await self._phase(moderator, "READING")
            await self._buzz_and_judge(moderator, "Team A", "A-1", "capital", False)
            await self._until(
                moderator,
                lambda message: message.get("type") == "UPDATE_QUESTION"
                and message.get("payload", {}).get("allowed_team") == "Team B",
            )
            moderator.inbound_queue.put_nowait(Event(type="DEAD_TOSSUP", payload={}))
            seen = await self._ui(moderator, "TOSSUP")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.assertFalse(any(
            message.get("type") == "UI_STATE" and message.get("payload", {}).get("show") == "REREAD"
            for message in seen
        ))
        self.assertFalse(any(
            message.get("type") == "MANUAL_PHASE" and message.get("payload", {}).get("phase") == "BUZZ_WINDOW"
            for message in seen
        ))
        self.assertEqual(moderator.state.team_a_score, -4)
        tossups = [entry for entry in moderator.match_log if entry["Event_Type"] == "TOSSUP"]
        self.assertEqual(len(tossups), 1)
        self.assertEqual(tossups[0]["Points"], -4)

    async def test_a_full_read_wrong_answer_is_zero_and_stays_live_until_dead(self):
        moderator = self._moderator()
        task = asyncio.create_task(moderator.run_game_loop())
        try:
            await self._ui(moderator, "TOSSUP")
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_TOSSUP", payload={}))
            await self._phase(moderator, "READING")
            moderator.inbound_queue.put_nowait(Event(type="BUZZ", payload={"team": "Team A", "player": "A-1"}))
            await self._until(moderator, lambda message: message.get("type") == "BUZZ")
            await self._phase(moderator, "ANSWERING")
            moderator.inbound_queue.put_nowait(
                Event(type="LOG_BUZZPOINT", payload={"buzzpoint": "Full Read", "after_read": True})
            )
            await self._until(moderator, lambda message: message.get("type") == "BUZZPOINT_SET")
            moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": False}))
            await self._until(
                moderator,
                lambda message: message.get("type") == "UPDATE_QUESTION"
                and message.get("payload", {}).get("allowed_team") == "Team B",
            )
            moderator.inbound_queue.put_nowait(Event(type="DEAD_TOSSUP", payload={}))
            seen = await self._ui(moderator, "TOSSUP")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.assertFalse(any(
            message.get("type") == "UI_STATE" and message.get("payload", {}).get("show") == "REREAD"
            for message in seen
        ))
        self.assertFalse(any(
            message.get("type") == "MANUAL_PHASE" and message.get("payload", {}).get("phase") == "BUZZ_WINDOW"
            for message in seen
        ))
        self.assertEqual(moderator.state.team_a_score, 0)
        tossups = [entry for entry in moderator.match_log if entry["Event_Type"] == "TOSSUP"]
        self.assertEqual(len(tossups), 1)
        self.assertEqual(tossups[0]["Points"], 0)

    async def test_a_tossup_without_bonus_text_offers_no_bossup(self):
        moderator = ScienceBowlModerator(use_audio=False, manual_reader=True, initial_bank=[TOSSUP, TOSSUP])
        task = asyncio.create_task(moderator.run_game_loop())
        try:
            await self._ui(moderator, "TOSSUP")
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_TOSSUP", payload={}))
            await self._phase(moderator, "READING")
            await self._buzz_and_judge(moderator, "Team A", "A-1", "capital", True)

            bonus_seen = await self._ui(moderator, "BONUS")
            bonus_state = [message for message in bonus_seen if message.get("type") == "UI_STATE"][-1]
            self.assertFalse(bonus_state["payload"].get("bossup"))

            # A forged/duplicate bossup must not start anything.
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_BOSSUP", payload={}))
            await self._until(
                moderator,
                lambda message: message.get("type") == "UPDATE_STATUS"
                and "no bonus text" in message.get("payload", {}).get("text", ""),
            )
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.assertEqual(moderator.current_q_idx, 0)
        self.assertNotIn("BOSSUP", [entry["Event_Type"] for entry in moderator.match_log])

    async def test_a_bossup_plays_the_bonus_as_a_tossup_and_no_bonus_follows(self):
        moderator = self._moderator()
        moderator.custom_roster = {"A-1": "Ada", "A-C": "Grace", "B-1": "Bea"}
        task = asyncio.create_task(moderator.run_game_loop())
        try:
            await self._ui(moderator, "TOSSUP")
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_TOSSUP", payload={}))
            await self._phase(moderator, "READING")
            await self._buzz_and_judge(moderator, "Team A", "A-1", "capital", True)

            bonus_seen = await self._ui(moderator, "BONUS")
            bonus_state = [message for message in bonus_seen if message.get("type") == "UI_STATE"][-1]
            self.assertTrue(bonus_state["payload"].get("bossup"))
            self.assertEqual(moderator.manual_question.get("phase"), "BONUS")
            self.assertEqual(moderator.manual_question.get("raw_text"), BONUS["bonus_text"])
            self.assertEqual(moderator.manual_phase.get("phase"), "BONUS_READY")
            self.assertEqual(moderator.snapshot()["question"]["phase"], "BONUS")

            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_BOSSUP", payload={}))
            question_seen = await self._until(
                moderator,
                lambda message: message.get("type") == "UPDATE_QUESTION"
                and message.get("payload", {}).get("raw_text") == BONUS["bonus_text"],
            )
            bossup_question = [message for message in question_seen if message.get("type") == "UPDATE_QUESTION"][-1]
            self.assertEqual(bossup_question["payload"]["phase"], "TOSSUP")
            self.assertTrue(bossup_question["payload"]["manual"])

            await self._phase(moderator, "READING")
            await self._buzz_and_judge(moderator, "Team B", "B-1", "river", True)
            await self._ui(moderator, "TOSSUP")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.assertEqual(moderator.state.team_a_score, 4)
        self.assertEqual(moderator.state.team_b_score, 4)
        event_types = [entry["Event_Type"] for entry in moderator.match_log]
        self.assertIn("TOSSUP", event_types)
        self.assertIn("BOSSUP", event_types)
        self.assertNotIn("BONUS", event_types)
        tossup = next(entry for entry in moderator.match_log if entry["Event_Type"] == "TOSSUP")
        self.assertEqual(tossup["Player"], "Ada")
        bossup = next(entry for entry in moderator.match_log if entry["Event_Type"] == "BOSSUP")
        self.assertEqual(bossup["Team"], "Team B")
        self.assertEqual(bossup["Player"], "Bea")
        self.assertEqual(bossup["Points"], 4)

    async def test_the_bonus_row_saves_the_entered_captain_name(self):
        moderator = self._moderator()
        moderator.custom_roster = {"A-1": "Ada", "A-C": "Grace"}
        task = asyncio.create_task(moderator.run_game_loop())
        try:
            await self._ui(moderator, "TOSSUP")
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_TOSSUP", payload={}))
            await self._phase(moderator, "READING")
            await self._buzz_and_judge(moderator, "Team A", "A-1", "capital", True)
            await self._ui(moderator, "BONUS")

            moderator.inbound_queue.put_nowait(Event(type="MANUAL_START_BONUS", payload={}))
            await self._phase(moderator, "BONUS_READ")
            moderator.inbound_queue.put_nowait(Event(type="MANUAL_READ_DONE", payload={}))
            await self._phase(moderator, "BONUS_CONFER")
            moderator.inbound_queue.put_nowait(Event(type="FORCE_JUDGMENT", payload={"correct": True}))
            await self._ui(moderator, "TOSSUP")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        tossup = next(entry for entry in moderator.match_log if entry["Event_Type"] == "TOSSUP")
        bonus = next(entry for entry in moderator.match_log if entry["Event_Type"] == "BONUS")
        self.assertEqual(tossup["Player"], "Ada")
        self.assertEqual(bonus["Player"], "Grace")
        self.assertEqual(bonus["Points"], 10)


class ManualReaderSeatTests(unittest.TestCase):
    class FakeModerator:
        def __init__(self):
            self.inbound_queue = asyncio.Queue()
            self.manual_phase = {"phase": "ANSWERING", "seconds": None, "started_at": 0}

    class FakeConnection:
        def __init__(self):
            self.role = "owner"
            self.user_id = "owner"
            self.team = None
            self.player_name = None
            self.captain = False

        def allow_message(self, event_type):
            return True

    def test_named_seat_buzz_is_accepted_for_the_matching_team(self):
        moderator = self.FakeModerator()
        connection = self.FakeConnection()

        async def fake_connect(websocket, room_id, user_id, role, seat=None, **kwargs):
            await websocket.send_json({
                "type": "CONNECTED",
                "payload": {"role": role, "mode": "in_person", "manual_reader": True, "manual_phase": moderator.manual_phase},
            })
            return moderator, connection

        with patch.object(ui_service, "verify_id_token", return_value=type("U", (), {"uid": "owner"})()), patch.object(
            ui_service, "get_room_info", return_value={"owner_uid": "owner", "mode": "in_person"}
        ), patch.object(ui_service.manager, "connect", side_effect=fake_connect), patch.object(
            ui_service.manager, "disconnect", new=AsyncMock()
        ):
            client = TestClient(ui_service.app)
            with client.websocket_connect("/ws/manual-seats", headers={"origin": "http://testserver"}) as websocket:
                websocket.send_json({"type": "AUTH_INIT", "payload": {"id_token": "signed-token"}})
                connected = websocket.receive_json()
                self.assertEqual(connected["type"], "CONNECTED")
                self.assertTrue(connected["payload"]["manual_reader"])
                websocket.send_json({"type": "BUZZ", "payload": {"team": "Team A", "player": "A-C"}})

        event = moderator.inbound_queue.get_nowait()
        self.assertEqual(event.type, "BUZZ")
        self.assertEqual(event.payload, {"team": "Team A", "player": "A-C"})


class ManualReaderPageTests(unittest.TestCase):
    def test_manual_reader_loads_after_ui_and_before_the_socket(self):
        manual_at = INDEX_SOURCE.index("static/js/manual_reader.js")
        self.assertLess(INDEX_SOURCE.index("static/js/ui.js"), manual_at)
        self.assertLess(manual_at, INDEX_SOURCE.index("static/js/websocket.js"))

    def test_the_camera_setup_is_opt_in_and_loads_after_the_socket(self):
        self.assertIn("static/js/camera.js", INDEX_SOURCE)
        self.assertLess(
            INDEX_SOURCE.index("static/js/websocket.js"),
            INDEX_SOURCE.index("static/js/camera.js"),
        )
        for element in ('id="video-stream"', 'id="calib-canvas"', 'id="camera-select"', 'id="camera-panel-body"'):
            self.assertIn(element, INDEX_SOURCE)
        self.assertIn("Enable camera buzz", INDEX_SOURCE)
        self.assertNotIn("match-video-stream", INDEX_SOURCE)
        self.assertNotIn("Vision Detection Engine", INDEX_SOURCE)
        # Opt-in only: no load-time camera probe, prompt or stream.
        self.assertNotIn("window.addEventListener('load'", CAMERA_SOURCE)
        self.assertNotIn("loadCameras", CAMERA_SOURCE)
        self.assertIn("window.CameraBuzz = {", CAMERA_SOURCE)
        self.assertIn("startForMatch: startForMatch", CAMERA_SOURCE)
        self.assertIn("window.CameraBuzz.startForMatch()", UI_SOURCE)

    def test_the_hud_carries_the_manual_controls(self):
        for element in (
            'id="manual-reader-panel"',
            'id="reader-question-text"',
            'id="reader-options"',
            'id="reader-answer-key"',
            'id="manual-team-a-buzzers"',
            'id="manual-team-b-buzzers"',
            'id="btn-end-buzzpoint"',
            'id="btn-dead-tossup"',
            'id="btn-hud-camera"',
            'id="buzz-source-badge"',
            'id="manual-clock-wrap"',
            'id="action-timer-label"',
            'id="action-timer-box"',
            'id="action-timer-display"',
            'id="action-timer-bar"',
            'id="action-timer-warning"',
            'id="btn-manual-correct"',
            'id="btn-manual-incorrect"',
            'id="btn-manual-bonus-read"',
            'id="btn-start-tossup"',
            'id="btn-start-bonus"',
            'id="btn-start-bossup"',
            'id="btn-override-last-question"',
            'id="btn-end-match"',
        ):
            self.assertIn(element, INDEX_SOURCE)
        self.assertNotIn('id="manual-buzzpoint-panel"', INDEX_SOURCE)
        self.assertNotIn('id="btn-full-read"', INDEX_SOURCE)
        self.assertIn("ManualReader.markEndBuzzpoint()", INDEX_SOURCE)
        self.assertIn("ManualReader.deadTossup()", INDEX_SOURCE)
        self.assertIn("markEndBuzzpoint: markFullRead", MANUAL_SOURCE)
        self.assertIn("deadTossup: deadTossup", MANUAL_SOURCE)
        self.assertIn("sendEvent('DEAD_TOSSUP', {})", MANUAL_SOURCE)
        self.assertNotIn('id="btn-manual-question-read"', INDEX_SOURCE)
        self.assertNotIn('id="btn-pause-match"', INDEX_SOURCE)
        self.assertNotIn('id="btn-export-csv"', INDEX_SOURCE)

    def test_dead_and_end_live_under_the_question_and_clock_above_the_scoresheet(self):
        options_at = INDEX_SOURCE.index('id="reader-options"')
        end_at = INDEX_SOURCE.index('id="btn-end-buzzpoint"')
        answer_at = INDEX_SOURCE.index('class="match-answer-strip"')
        self.assertLess(options_at, end_at)
        self.assertLess(end_at, answer_at)
        dead_at = INDEX_SOURCE.index('id="btn-dead-tossup"')
        self.assertLess(options_at, dead_at)
        self.assertLess(dead_at, answer_at)

        banner = INDEX_SOURCE[
            INDEX_SOURCE.index('<div class="match-buzz-banner">')
            :INDEX_SOURCE.index('<div class="match-verdict-actions">')
        ]
        self.assertNotIn('btn-end-buzzpoint', banner)
        self.assertNotIn('btn-dead-tossup', banner)

        clock_at = INDEX_SOURCE.index('id="manual-clock-wrap"')
        self.assertLess(INDEX_SOURCE.index('id="match-layout"'), clock_at)
        self.assertLess(clock_at, INDEX_SOURCE.index('class="match-scoreboard"'))

    def test_in_person_tossups_are_untimed_and_a_bossup_replaces_the_bonus(self):
        self.assertNotIn("BUZZ_WINDOW", MANUAL_SOURCE)
        self.assertNotIn("startAnswerTimer", MANUAL_SOURCE)
        self.assertNotIn("setBuzzWindowTimer", MANUAL_SOURCE)
        self.assertIn("phase === 'BONUS_CONFER'", MANUAL_SOURCE)
        self.assertNotIn("manual-read-clock", INDEX_SOURCE)
        self.assertNotIn("startReadClock", MANUAL_SOURCE)
        self.assertNotIn("readClockInterval", MANUAL_SOURCE)
        self.assertIn('id="btn-start-bossup"', INDEX_SOURCE)
        self.assertIn("sendEvent('MANUAL_START_BOSSUP')", INDEX_SOURCE)
        self.assertIn("if (payload.show === 'BONUS' && payload.bossup)", UI_SOURCE)
        self.assertIn("No tossup timer", INDEX_SOURCE)
        self.assertNotIn("Read stopwatch", INDEX_SOURCE)
        self.assertIn("Read aloud", INDEX_SOURCE)
        self.assertIn("Bossup", INDEX_SOURCE)
        self.assertIn("BOSSUP", SOCKET_SOURCE)

    def test_packet_words_are_text_not_markup(self):
        self.assertIn("document.createElement('button')", MANUAL_SOURCE)
        self.assertIn("token.textContent = part;", MANUAL_SOURCE)
        self.assertNotIn("innerHTML", MANUAL_SOURCE)
        self.assertIn("sendEvent('LOG_BUZZPOINT', {", MANUAL_SOURCE)
        self.assertIn("char_index: Number.isFinite(charIndex) ? Math.trunc(charIndex) : null,", MANUAL_SOURCE)
        self.assertIn("sendEvent('LOG_BUZZPOINT', { buzzpoint: 'Full Read', after_read: true });", MANUAL_SOURCE)

    def test_answer_choices_are_word_level_clickable_text(self):
        """A buzz inside a choice marks the exact word, not the whole choice."""
        self.assertIn("appendWordTokens(line, text, 'reader-option-word', start);", MANUAL_SOURCE)
        self.assertIn("line.className = 'reader-option-line';", MANUAL_SOURCE)
        self.assertNotIn("reader-option-letter", MANUAL_SOURCE)
        self.assertIn("token.dataset.word = part;", MANUAL_SOURCE)
        self.assertIn("token.dataset.char = String(offset);", MANUAL_SOURCE)
        self.assertIn("char_index: Number.isFinite(charIndex) ? Math.trunc(charIndex) : null,", MANUAL_SOURCE)
        self.assertNotIn("reader-option bg-panel", MANUAL_SOURCE)
        self.assertNotIn("markOption", MANUAL_SOURCE)
        self.assertNotIn("selectedOption", MANUAL_SOURCE)
        self.assertIn(".reader-option-line", STYLE_SOURCE)
        self.assertIn(".reader-option-word", STYLE_SOURCE)
        self.assertNotIn(".reader-option.is-selected", STYLE_SOURCE)

    def test_the_staged_question_is_hidden_until_start_tossup(self):
        self.assertIn("if (data && data.preview) {", MANUAL_SOURCE)
        self.assertIn("renderQuestionPreview(data);", MANUAL_SOURCE)
        self.assertIn("Question loaded. Click Start Tossup to reveal it.", MANUAL_SOURCE)
        main_source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('"preview": True,', main_source)

    def test_scoresheet_rebuilds_from_the_authoritative_log(self):
        self.assertIn("function renderScoresheetFromLog(log)", SOCKET_SOURCE)
        self.assertIn("currentMatchLog = Array.isArray(payload.log) ? payload.log : [];", SOCKET_SOURCE)
        self.assertIn("renderScoresheetFromLog(currentMatchLog);", SOCKET_SOURCE)
        self.assertIn("resetMatchHud();", SOCKET_SOURCE)

    def test_end_match_and_override_use_the_owner_controls(self):
        self.assertIn("onclick=\"requestEndMatch()\"", INDEX_SOURCE)
        self.assertIn("onclick=\"requestOverrideLastQuestion()\"", INDEX_SOURCE)
        self.assertIn("function requestEndMatch()", UI_SOURCE)
        self.assertIn("function requestOverrideLastQuestion()", UI_SOURCE)
        self.assertIn("sendEvent('OVERRIDE_LAST_QUESTION')", UI_SOURCE)
        self.assertIn("sendEvent('CLOSE_MATCH');", UI_SOURCE)

    def test_the_final_screen_confirms_before_deleting_the_room(self):
        self.assertIn('id="match-close-confirm"', INDEX_SOURCE)
        self.assertIn('id="btn-confirm-close-match"', INDEX_SOURCE)
        self.assertIn("function requestMatchRoomClose()", UI_SOURCE)
        self.assertIn("function resetMatchAfterRoomClose()", UI_SOURCE)
        self.assertIn("Close this room and start over?", UI_SOURCE)
        self.assertIn("currentMatchTeardown", SOCKET_SOURCE)
        self.assertIn("4411: 'MATCH ENDED - ROOM CLOSED'", SOCKET_SOURCE)

    def test_repeated_word_marks_only_the_clicked_occurrence(self):
        """Selecting the second "the" must not light up every "the" in the question."""
        self.assertIn("let selectedToken = null;", MANUAL_SOURCE)
        self.assertIn("selectedToken = element;", MANUAL_SOURCE)
        self.assertIn("token.classList.toggle('is-selected', token === selectedToken);", MANUAL_SOURCE)
        self.assertNotIn("token === element || token.dataset.word === word", MANUAL_SOURCE)
        self.assertNotIn("token.dataset.word === selectedBuzzpoint", MANUAL_SOURCE)

    def test_the_socket_dispatches_manual_phase_buzzpoint_and_camera_state(self):
        self.assertIn("MANUAL_PHASE(payload) {", SOCKET_SOURCE)
        self.assertIn("BUZZPOINT_SET(payload) {", SOCKET_SOURCE)
        self.assertIn("CAMERA_BUZZ_STATE(payload) {", SOCKET_SOURCE)
        self.assertIn("window.CameraBuzz.applyState(payload)", SOCKET_SOURCE)
        self.assertIn("window.ManualReader.beginBuzz(payload);", SOCKET_SOURCE)
        self.assertIn("window.ManualReader.onConnected(payload);", SOCKET_SOURCE)
        self.assertIn("DOWNLOAD_CSV(payload) {", SOCKET_SOURCE)
        self.assertIn("link.download = 'slopbowl_match_log.csv';", SOCKET_SOURCE)

    def test_bonus_verdicts_do_not_need_a_buzzpoint(self):
        self.assertIn("function isBonusPhase()", MANUAL_SOURCE)
        self.assertIn("if (!isBonusPhase() && (!buzzActive || !selectedBuzzpoint)) return;", MANUAL_SOURCE)
        self.assertIn("setVerdictEnabled(!verdictSent);", MANUAL_SOURCE)
        self.assertIn("setVerdictLabels(true);", MANUAL_SOURCE)

    def test_start_match_creates_a_server_room_and_sends_the_staged_packet(self):
        self.assertIn("async function startInPersonMatch()", UI_SOURCE)
        self.assertIn("const createRoomApi = aiMode ? window.createInPersonAiRoomApi : window.createInPersonRoomApi;", UI_SOURCE)
        self.assertIn("const room = await createRoomApi();", UI_SOURCE)
        self.assertNotIn("ensureRoomOwnership(roomId", UI_SOURCE)
        self.assertIn("connectWebSocket(roomId", UI_SOURCE)
        self.assertIn("sendEvent('LOAD_BANK', { bank: window.pendingBank });", UI_SOURCE)
        self.assertIn("sendEvent('SAVE_ROSTER', rosterData);", UI_SOURCE)
        self.assertIn("window.CameraBuzz.startForMatch()", UI_SOURCE)


class ManualReaderLogTests(unittest.TestCase):
    """The log keeps the buzzpoint marker and carries the question metadata."""

    def test_the_log_stores_the_word_or_full_read(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("self.manual_buzzpoint = \"Full Read\"", source)
        self.assertIn("buzz_text", source)

    def test_the_csv_carries_the_choices_and_the_exact_buzz_character(self):
        moderator = ScienceBowlModerator(use_audio=False)
        moderator._set_question_csv_metadata({
            "tossup_text": "Stem?",
            "tossup_options": ["W. One.", "X. Two."],
            "tossup_answer": "Two",
            "bonus_text": "Bonus?",
            "bonus_options": ["Y. Three."],
            "bonus_answer": "Three",
        })
        # The exported text is the text that was read: stem, then each choice on its own line.
        self.assertEqual(moderator.current_question_text, "Stem?\n\nW. One.\nX. Two.")
        self.assertEqual(moderator.current_question_bonus_text, "Bonus?\n\nY. Three.")
        asyncio.run(moderator.log_event("TOSSUP", "Team A", "Alice", True, 4, "One", 1.0, buzz_char=9))
        row = list(csv.DictReader(io.StringIO(moderator.generate_csv())))[-1]
        self.assertEqual(row["BuzzCharIndex"], "9")
        # A full read has no word, so it must not keep the previous attempt's mark.
        asyncio.run(moderator.log_event("TOSSUP", "Team A", "Alice", False, 0, "Full Read", 0.0, buzz_char=9))
        row = list(csv.DictReader(io.StringIO(moderator.generate_csv())))[-1]
        self.assertEqual(row["BuzzCharIndex"], "")

    def test_the_csv_carries_the_question_category_type_text_and_answers(self):
        moderator = ScienceBowlModerator(use_audio=False)
        moderator.current_question_category = "Life Science"
        moderator.current_question_type = "Short Answer"
        moderator.current_question_text = "What organelle isolates the chromosomes?"
        moderator.current_question_answer = "Nucleus"
        moderator.current_question_bonus_text = "What protein carries oxygen?"
        moderator.current_question_bonus_answer = "Hemoglobin"
        asyncio.run(moderator.log_event("TOSSUP", "Team A", "Alice", True, 4, "Full Read", 0.0))
        csv_text = moderator.generate_csv()
        header = csv_text.splitlines()[0]
        for column in ("Category", "Type", "QuestionText", "Answer", "BonusText", "BonusAnswer"):
            self.assertIn(column, header)
        self.assertIn("Life Science,Short Answer", csv_text)
        self.assertIn("What organelle isolates the chromosomes?", csv_text)
        self.assertIn("Nucleus", csv_text)
        self.assertIn("What protein carries oxygen?", csv_text)
        self.assertIn("Hemoglobin", csv_text)

    def test_csv_guard_keeps_empty_cells_empty_and_still_guards_formulas(self):
        self.assertEqual(ScienceBowlModerator._safe_csv_value(""), "")
        self.assertEqual(ScienceBowlModerator._safe_csv_value("Nucleus"), "Nucleus")
        self.assertEqual(ScienceBowlModerator._safe_csv_value("=SUM(A1)"), "'=SUM(A1)")

    def test_the_loop_sets_the_question_metadata_before_logging(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn('self._set_question_csv_metadata(q_data)', source)
        self.assertIn('self.current_question_category = str(question.get("category", "GENERAL") or "GENERAL").strip()', source)
        self.assertIn('self.current_question_type = str(question.get("type", "") or "").strip()', source)
        self.assertIn('self.current_question_text = self._read_text_with_choices(', source)
        self.assertIn('question.get("tossup_text", ""), question.get("tossup_options", [])', source)
        self.assertIn('self.current_question_answer = str(question.get("tossup_answer", "") or "").strip()', source)


if __name__ == "__main__":
    unittest.main()
