import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from services import local_rooms, room_snapshots, ui_service


class LocalRoomRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.registry = Path(self.temp.name) / "local_rooms.json"
        self.patches = [
            patch.object(local_rooms, "LOCAL_ROOM_REGISTRY_PATH", self.registry),
            patch.object(local_rooms, "_ROOMS", {}),
            patch.object(local_rooms, "_REGISTRY_LOADED", False),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()

    def test_create_and_verify_token(self):
        room, token = local_rooms.create_local_room(mode="in_person")
        self.assertTrue(room["room_id"].startswith("local-"))
        self.assertTrue(room["local"])
        self.assertIsNotNone(local_rooms.verify_local_token(room["room_id"], token))
        self.assertIsNone(local_rooms.verify_local_token(room["room_id"], token + "x"))
        self.assertIsNone(local_rooms.get_local_room("local-doesnotexist"))

    def test_registry_survives_a_process_restart_without_storing_the_token(self):
        room, token = local_rooms.create_local_room(mode="in_person")
        raw = self.registry.read_text(encoding="utf-8")
        self.assertNotIn(token, raw)
        # Simulate a process restart: clear memory, then let the registry reload.
        local_rooms._ROOMS.clear()
        local_rooms._REGISTRY_LOADED = False
        restored = local_rooms.get_local_room(room["room_id"])
        self.assertIsNotNone(restored)
        self.assertEqual(restored.mode, "in_person")
        self.assertIsNotNone(local_rooms.verify_local_token(room["room_id"], token))

    def test_delete_removes_the_session_and_registry_entry(self):
        room, token = local_rooms.create_local_room(mode="in_person")
        local_rooms.delete_local_room(room["room_id"])
        self.assertIsNone(local_rooms.verify_local_token(room["room_id"], token))
        self.assertNotIn(room["room_id"], self.registry.read_text(encoding="utf-8"))


class RoomSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patch = patch.object(room_snapshots, "ROOM_SNAPSHOT_DIR", Path(self.temp.name))
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_save_load_and_delete(self):
        payload = {"question": {"raw_text": "Q"}, "scores": {"a": 4, "b": 6}}
        room_snapshots.save("local-abcd1234", payload)
        self.assertEqual(room_snapshots.load("local-abcd1234"), payload)
        room_snapshots.delete("local-abcd1234")
        self.assertIsNone(room_snapshots.load("local-abcd1234"))

    def test_unsafe_room_id_cannot_escape_the_snapshot_directory(self):
        with self.assertRaises(ValueError):
            room_snapshots.save("../outside", {})


class ModeratorSnapshotTests(unittest.TestCase):
    def setUp(self):
        from main import ScienceBowlModerator
        self.moderator = ScienceBowlModerator(
            use_audio=False, use_camera=False, manual_reader=True, initial_bank=[],
        )
        self.moderator.question_bank = [{
            "category": "Life Science",
            "type": "Short Answer",
            "tossup_text": "What organelle produces ATP?",
            "tossup_answer": "Mitochondria",
            "bonus_text": "",
            "bonus_answer": "",
        }]
        self.moderator.current_q_idx = 0
        self.moderator.state.team_a_score = 12
        self.moderator.state.team_b_score = 8
        self.moderator.manual_question = {
            "phase": "TOSSUP", "raw_text": "What organelle produces ATP?",
            "answer": "Mitochondria", "category": "Life Science",
        }
        self.moderator.manual_phase = {"phase": "READING", "seconds": 5, "started_at": 10.0}
        self.moderator.match_log = [{"q_num": 1, "team": "Team A", "points": 4}]

    def test_snapshot_contains_the_durable_match_state(self):
        snapshot = self.moderator.snapshot()
        self.assertEqual(snapshot["scores"], {"a": 12, "b": 8})
        self.assertEqual(snapshot["question"]["answer"], "Mitochondria")
        self.assertEqual(snapshot["match_log"][0]["points"], 4)
        self.assertEqual(snapshot["question_bank"][0]["tossup_text"], "What organelle produces ATP?")

    def test_recovery_payload_omits_the_answer_bearing_bank(self):
        payload = self.moderator.recovery_payload()
        self.assertNotIn("question_bank", payload)
        self.assertEqual(payload["scores"]["a"], 12)
        self.assertEqual(payload["question_count"], 1)

    def test_restore_rebuilds_state_and_reopens_a_stopped_read(self):
        from main import ScienceBowlModerator
        snapshot = self.moderator.snapshot()
        snapshot["phase"] = "READING_TOSSUP"
        restored = ScienceBowlModerator(
            use_audio=False, use_camera=False, manual_reader=True, initial_bank=[],
        )
        restored.restore_snapshot(snapshot)
        self.assertEqual(restored.state.team_a_score, 12)
        self.assertEqual(restored.match_log[0]["points"], 4)
        self.assertEqual(restored.manual_question["answer"], "Mitochondria")
        self.assertEqual(restored.manual_phase["phase"], "IDLE")
        self.assertEqual(restored.state.current_state.name, "IDLE")


class LocalWebSocketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patches = [
            patch.object(local_rooms, "LOCAL_ROOM_REGISTRY_PATH", Path(self.temp.name) / "rooms.json"),
            patch.object(local_rooms, "_ROOMS", {}),
            patch.object(local_rooms, "_REGISTRY_LOADED", False),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()

    def test_local_room_handshake_uses_the_token_and_never_firebase(self):
        async def fake_connect(websocket, room_id, user_id, role, seat=None, **kwargs):
            self.assertTrue(kwargs.get("local"))
            self.assertEqual(kwargs.get("mode"), "in_person")
            await websocket.send_json({"type": "CONNECTED", "payload": {"role": role, "mode": "in_person"}})
            return object(), ui_service.RoomConnection(websocket, user_id, role)

        client = TestClient(ui_service.app)
        created = client.post("/api/rooms/local", json={"mode": "in_person"})
        self.assertEqual(created.status_code, 200)
        room = created.json()
        with patch.object(ui_service, "verify_id_token", side_effect=AssertionError("Firebase must not run")), patch.object(
            ui_service.manager, "connect", side_effect=fake_connect
        ), patch.object(ui_service.manager, "disconnect", new=AsyncMock()):
            with client.websocket_connect(f"/ws/{room['room_id']}", headers={"origin": "http://testserver"}) as websocket:
                websocket.send_json({"type": "AUTH_INIT", "payload": {"local_token": room["local_token"]}})
                self.assertEqual(websocket.receive_json()["type"], "CONNECTED")

    def test_wrong_local_token_is_rejected(self):
        client = TestClient(ui_service.app)
        room = client.post("/api/rooms/local", json={"mode": "in_person"}).json()
        with self.assertRaises(WebSocketDisconnect) as exc:
            with client.websocket_connect(f"/ws/{room['room_id']}", headers={"origin": "http://testserver"}) as websocket:
                websocket.send_json({"type": "AUTH_INIT", "payload": {"local_token": "not-the-token"}})
                websocket.receive_json()
        self.assertEqual(exc.exception.code, 4401)

    def test_in_person_re_read_is_refused_by_the_room_socket(self):
        async def fake_connect(websocket, room_id, user_id, role, seat=None, **kwargs):
            await websocket.send_json({"type": "CONNECTED", "payload": {"role": role, "mode": "in_person"}})
            return object(), ui_service.RoomConnection(websocket, user_id, role)

        client = TestClient(ui_service.app)
        room = client.post("/api/rooms/local", json={"mode": "in_person"}).json()
        with patch.object(ui_service.manager, "connect", side_effect=fake_connect), patch.object(
            ui_service.manager, "disconnect", new=AsyncMock()
        ):
            with client.websocket_connect(f"/ws/{room['room_id']}", headers={"origin": "http://testserver"}) as websocket:
                websocket.send_json({"type": "AUTH_INIT", "payload": {"local_token": room["local_token"]}})
                websocket.receive_json()
                websocket.send_json({"type": "MANUAL_REREAD_TOSSUP", "payload": {}})
                reply = websocket.receive_json()

        self.assertEqual(reply["type"], "ERROR")
        self.assertIn("only available in online rooms", reply["payload"]["message"])

    def test_production_local_route_is_loopback_only(self):
        with patch.object(ui_service, "APP_ENV", "production"):
            response = TestClient(ui_service.app).post("/api/rooms/local", json={"mode": "in_person"})
        self.assertEqual(response.status_code, 404)

    def test_a_slow_firebase_verifier_times_out_without_wedging_the_server(self):
        def slow_verify(token):
            time.sleep(0.25)
            return object()

        with patch.object(ui_service, "verify_id_token", side_effect=slow_verify), patch.object(
            ui_service, "AUTH_VERIFY_TIMEOUT_SECONDS", 0.05
        ):
            client = TestClient(ui_service.app)
            with self.assertRaises(WebSocketDisconnect) as exc:
                with client.websocket_connect("/ws/cloud-room", headers={"origin": "http://testserver"}) as websocket:
                    websocket.send_json({"type": "AUTH_INIT", "payload": {"id_token": "signed-token"}})
                    websocket.receive_json()
        self.assertEqual(exc.exception.code, 4503)

    def test_health_endpoint_answers(self):
        response = TestClient(ui_service.app).get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_websocket_preflight_proves_the_socket_path(self):
        client = TestClient(ui_service.app)
        with client.websocket_connect("/ws/preflight") as websocket:
            self.assertEqual(websocket.receive_json()["type"], "PREFLIGHT_OK")


if __name__ == "__main__":
    unittest.main()
