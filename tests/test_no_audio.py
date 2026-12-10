import asyncio
import unittest

from core.state_machine import GameState
from main import ScienceBowlModerator


class NoAudioTests(unittest.IsolatedAsyncioTestCase):
    async def test_silent_tossup_opens_an_untimed_in_person_buzz(self):
        moderator = ScienceBowlModerator(
            use_audio=False,
            initial_bank=[{"tossup_text": "Question", "tossup_answer": "Answer"}],
        )
        moderator.state.transition_to(GameState.READING_TOSSUP)
        task = asyncio.create_task(moderator._handle_tossup_attempt(moderator.question_bank[0]))
        try:
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            messages = [await moderator.outbound_queue.get() for _ in range(4)]
            self.assertEqual(messages[0]["type"], "UPDATE_QUESTION")
            self.assertEqual(messages[1]["payload"]["text"], "🔊 Reading Tossup...")
            self.assertIn("Buzzes are live", messages[2]["payload"]["text"])
            self.assertEqual(messages[3]["type"], "TOSSUP_OPEN")
            self.assertNotIn("5 Seconds", messages[2]["payload"]["text"])
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
