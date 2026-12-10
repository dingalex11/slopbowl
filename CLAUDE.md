# CLAUDE.md

## Project Overview & Directory Map

Slopbowl is an academic-competition moderation engine: an async FastAPI server plus a
no-framework browser client that runs buzzer matches (in-person, AI-read in-person,
online rooms, solo drill) and async Buzzpoint Board challenges. A match is a state
machine over TOSSUP -> buzz -> judge -> BONUS, worth +4/-4/+10.

- `main.py` - `ScienceBowlModerator`: the per-room game loop and admin event handler. Largest file; read only the region you need.
- `core/` - pure logic, stdlib only: event contract (`events.py`), client payload gate (`validation.py`), `GameState`, read timing, challenge rules, server-side answer grading.
- `services/` - FastAPI app + adapters: routes and `/ws/{room_id}` (`ui_service.py`), sockets/authz/buzz arbitration (`room_manager.py`), Firebase identity + Firestore (`auth_service.py`, `challenge_service.py`), Groq judge/STT (`judge_service.py`), camera (`camera_service.py`), offline rooms (`local_rooms.py`).
- `static/js/` - 17 scripts loaded in order by `index.html`, which is the whole UI (hash router). `questions/` holds the sample packet and the PDF-to-JSON converter. `tests/` is unittest; `tests/e2e/` is Playwright.
- Config: `requirements.txt` (unpinned), `package.json` + `bun.lock` (Tailwind 3, Playwright), `tailwind.config.js`, `firebase.json` + `firestore.rules`, `.github/workflows/tests.yml`, `playwright.config.js`. `.env` is local only.

## Verified Commands

This machine has no `python` on PATH; use the venv. Every command below was run in Git
Bash from the project root, except the one-time browser install (already satisfied here).
CI runs Python 3.12 with `python` on PATH; the local venv is 3.14, so keep syntax valid
on 3.12.

```bash
PY=.venv/Scripts/python.exe                 # setup: install with "$PY" -m pip install -r requirements.txt ; bun install
$PY -m unittest tests.test_validation -v                          # single test file
$PY -m unittest tests.test_validation.ValidationTests.test_valid_room_id -v   # single test
$PY -m unittest discover -s tests                                 # full suite
$PY -m compileall -q core services main.py dev_server.py           # only static check available
bun run build:css                                                 # Tailwind -> static/css/tailwind.css
bun run test:e2e                                                  # Playwright, all specs
bun run test:e2e -- tests/e2e/manual.spec.js                      # Playwright, one spec
bun x playwright install chromium                                 # one-time e2e browser install (`bunx` is absent here)
PORT=8099 $PY dev_server.py                                       # fake-auth harness: /dev/owner, /dev/player
$PY main.py                                                       # real server on :8080
```

- **No linter, formatter or typechecker is configured** (no ruff/flake8/eslint/tsconfig). Do not add one or reformat files.
- Python suites need no Firebase, emulator or network. The emulator module (`tests/test_challenge_emulator.py`) skips unless `FIRESTORE_EMULATOR_HOST` is set; CI sets `REQUIRE_FIRESTORE_EMULATOR=1` so it cannot silently stop running. The full command is in `TESTING.md`; `firebase` CLI and Java are not installed here.
- Env: `.env` is gitignored and there is no `.env.example`. Vars read in code: `APP_ENV`, `PORT`, `FIREBASE_PROJECT_ID`, `FIREBASE_API_KEY`, `FIREBASE_AUTH_DOMAIN`, `FIREBASE_STORAGE_BUCKET`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_APP_ID`, `MAX_ROOMS`, `ROOM_IDLE_TTL_SECONDS`, `ROOM_REAP_INTERVAL_SECONDS`, `INBOUND_QUEUE_SIZE`, `OUTBOUND_QUEUE_SIZE`, `LOCAL_MODE_ENABLED`, `LOCAL_MODE_ALLOW_LAN`, `AUTH_VERIFY_TIMEOUT_SECONDS`, `CHALLENGE_RETENTION_DAYS`. Firebase Admin uses Application Default Credentials; the AI key is sent at runtime by the moderator, not read from env.
- Quirks: `main.py` runs uvicorn at import of `__main__`, so its `--set/--no-audio/--use-camera` flags are unreachable - do not rely on them or "fix" it unasked. `dev_server.py` swaps Firebase for fixed dev tokens and in-memory rooms and refuses `APP_ENV=production`. `data/` holds recovery snapshots and the local-room registry (gitignored).

## DeepSeek V4.1 Efficiency Rules

- Be terse: output only necessary diffs, commands and brief explanations. Never re-print a whole file over 150 lines.
- Read the target file and its tests before editing. Never guess a path, function signature, event name or DOM id.
- Keep changes strictly scoped to the task. Do not refactor, rename or reformat unrelated code.
- Respond strictly in English.

## Anti-Loop Testing Circuit Breaker (CRITICAL)

- Always run the targeted single-file test first. Run the full suite only after targeted tests pass.
- **2-Strike Rule:** if a test or build fails twice after fix attempts, STOP editing immediately. Do not weaken assertions, add skips, or try a third blind fix. Output a short `<diagnosis>` (what failed, why the first two fixes missed, 2 options) and wait for the user.
- If the failure is environmental (missing dependency, port already in use, emulator/Firestore/auth unavailable, no network), stop and report it instead of editing source code.
- Known flake: the timing tests in `tests/test_manual_reader.py` can error when the machine is busy (they pass alone and pass on a quiet full run). Confirm with `$PY -m unittest tests.test_manual_reader -v` before treating them as a regression.

## Multi-File Planning

For a change that touches 3+ files or a public interface (websocket event names, REST
shapes, `GameState`, packet schema), output a 3-5 bullet `<plan>` and wait for
confirmation before editing.

## Project-Specific Conventions

- **New client event = two edits.** Add the name to `EVENT_TYPES` in `core/events.py` and a branch to `validate_client_event` in `core/validation.py`; unknown event names are rejected. Each branch validates its own fields - `BUZZ`, `READING_*`, `AUTH_INIT`, `SET_CAMERA_BUZZ` and the no-field events also reject undeclared keys, while `ADJUST_SCORE` and `SAVE_ROSTER` currently ignore extras.
- **Authorization lives in sets.** Owner-only actions go in `OWNER_ONLY_EVENTS` (enforced by the websocket gate in `services/ui_service.py`); owner-only server messages in `OWNER_ONLY_OUTPUTS` (filtered per connection in `services/room_manager.py`); player-sendable types in `ONLINE_PLAYER_EVENTS`; anything a player must see in `ONLINE_PUBLIC_OUTPUTS`. Add to the set, not to an ad-hoc role check.
- **Route error mapping is uniform:** `ValueError -> 400`, `PermissionError -> 403` (a join to a missing or unauthorized room is also 403; challenge metadata is 404), `RuntimeError -> 503`; wrap Firebase failures as `RuntimeError("... unavailable")` inside `services/`. Auth is the injected `authenticated_user(request)` dependency - do not import auth into the router module and create a cycle.
- **Layering:** `core/` never imports `services/`, Firebase or FastAPI. Firestore batch/transaction writes stay in `services/*_service.py`. Per-match state lives on `ScienceBowlModerator`, so a new durable field needs `snapshot()` and `restore_snapshot()` together. `recovery_payload()` is deliberately answer-free - never add answer-bearing fields to it.
- **Frontend:** no bundler. Most scripts are classic globals loaded in order by `index.html`; `static/js/auth.js` is the one ES module (`<script type="module">`) and imports vendored Firebase from `/static/vendor/firebase/`. Register a new script in `index.html` in dependency order; render server or imported data with `textContent` (never `innerHTML` with data); re-run `bun run build:css` after changing Tailwind classes.
- **Tests:** stdlib `unittest`; async loop tests use `IsolatedAsyncioTestCase`. Use fake Firestore clients or `patch`, never real credentials. Some tests assert exact source text, ids and constants (e.g. `tests/test_frontend_security.py`, `tests/test_screen_routes.py`), so a rename must update its test in the same change.
