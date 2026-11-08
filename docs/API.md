# Local API

The server binds to `127.0.0.1`. This is a single-user local API, not an authenticated public service. Frontend assets are served under `/static`. OpenAPI schema is available at `/openapi.json`; hosted Swagger assets are deliberately unnecessary.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/config` | Mode, selectable scope, review interval |
| POST | `/api/sessions` | Create a separate learning record from declared scope |
| GET | `/api/sessions/{id}` | Restore current public state |
| POST | `/api/sessions/{id}/commands` | Perform a versioned, idempotent action |
| GET | `/api/sessions/{id}/export` | Export state and command events as JSON |

Create body:

```json
{"scope": ["divisibility", "gcd"]}
```

Scopes are `divisibility`, `gcd`, `bezout`, `euclid` with cumulative prerequisites. Declared scope is not evidence of mastery and is immutable within a record in v0.1.

Command example:

```json
{
  "request_id": "a-unique-request-001",
  "version": 0,
  "action": "submit",
  "answer": "The original student proof."
}
```

`request_id` is 8–80 letters, digits, underscores or hyphens. Reuse the **same entire body** to retry an uncertain delivery. Reusing an id with different content returns 409. Supply the latest returned record version for a new command.

| Action | Additional input | Behavior |
| --- | --- | --- |
| `submit` | `answer`, 1–16000 characters after trimming | Preserve an original attempt, request review |
| `recheck` | None | Append a new judgment of the most recent original attempt |
| `hint` | None | Reveal the next curated hint, record assistance |
| `solution` | None | Reveal full answer immediately, record exposure |
| `explain` | None | Explain the current concept, record assistance |
| `next` | None | Archive current task, select an unused practice item |
| `review` | None | Select an unseen item for an eligible review |
| `new_session` | None | Increment study-session number, preserve task; does not advance time |
| `resume` | `task_id` from an archived task | Restore that task, including its original attempts and help |

Only the controller computes independence and results. Unknown request fields such as `verdict`, `hint_level`, or `independent_eligible` are rejected.

Typical errors: 400 for invalid teaching actions or exhausted candidates; 403 for foreign-origin writes; 404 for a missing record; 409 for a version or idempotency conflict; 422 for a malformed request. An unsuccessful model review normally returns a successfully stored record with an `uncertain` judgment, so the student answer is not lost.

Public problem objects contain statement, topic, source label and conventions. Solutions and hints are attached as messages only after explicit requests. Completed records intentionally retain help already shown. Server-side Python files and SQLite are not mounted as static assets.

`dimensions` contains independent, assisted and repeated **counts of passed attempts**, not probabilities. A model judgment does not establish formal correctness. `first_verdict`, `latest_verdict` and review counts in the evidence list make rechecks visible.

No API updates historical original answer text or deletes a review. Database owners can still alter SQLite directly; there is no tamper-evident audit system.
