# Testing

## Python suite

The default suite is self-contained; it needs no Firebase credentials, emulator, or
network access.

```bash
python -m unittest discover -s tests
```

## Firestore-emulator tests (Buzzpoint write integrity)

`tests/test_challenge_emulator.py` runs the real batch/transaction/retention code from
`services/challenge_service.py` against a live Firestore emulator. It covers atomic
challenge creation, transactional and idempotent run updates, captain judgements that
race a member's progress, and the `expiresAt` purge.

The module **skips cleanly** when no emulator is reachable, so the normal suite stays
green without Java.

One limit worth knowing: the emulator's admin client bypasses `firestore.rules`, so a
failing *bank* write cannot be induced through the real client. The emulator atomicity
test instead forces the other half of the batch to fail and proves neither document
lands, while `tests/test_challenge_integrity.py` covers a failing bank write directly.

### Prerequisites

- Java 25 or newer (current `firebase-tools` requires it)
- [Firebase CLI](https://firebase.google.com/docs/cli): `npm install -g firebase-tools`

`firebase.json` pins the emulator to `127.0.0.1:8080`.

### One command (starts and stops the emulator)

```bash
firebase emulators:exec --only firestore --project demo-buzzpoint \
  "python -m unittest discover -s tests -p test_challenge_emulator.py -v"
```

### Emulator already running in another terminal

```bash
firebase emulators:start --only firestore --project demo-buzzpoint
```

```bash
# macOS / Linux / Git Bash
FIRESTORE_EMULATOR_HOST=127.0.0.1:8080 \
  python -m unittest discover -s tests -p test_challenge_emulator.py -v
```

```powershell
# PowerShell
$env:FIRESTORE_EMULATOR_HOST = "127.0.0.1:8080"
python -m unittest discover -s tests -p test_challenge_emulator.py -v
```

Set `REQUIRE_FIRESTORE_EMULATOR=1` to turn a missing emulator into a hard failure instead
of a skip. CI sets it so these tests cannot silently stop running.

## Browser smoke tests (Playwright)

The smoke tests start `dev_server.py` themselves if it is not already running, so no
separate server is required.

```bash
bun install
bunx playwright install chromium
bun run test:e2e
```

They cover the live flows and the match stats table:

- `tests/e2e/manual.spec.js` — start room → load packet → read → buzz → judge → CSV
- `tests/e2e/buzzpoint.spec.js` — create challenge → join/resume → answer → report →
  captain judge → board
- `tests/e2e/analytics.spec.js` — upload a match CSV → PPB per bonus and team PPTUH

CI (`.github/workflows/tests.yml`) runs the Python suite, these emulator tests, and the
Playwright smoke tests.
