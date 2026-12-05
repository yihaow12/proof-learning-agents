# v0.1 validation ledger

This ledger separates software checks, mathematical content review, live-model evaluation, and actual learning evidence. A pass in one category does not establish another. Dates below use 2026-11-08 for the original implementation and CI evidence; candidate-specific execution results belong in a separately dated entry.

## Historical implementation evidence

The following results were recorded for the original implementation. They are historical results, not claims that the English-content candidate reran these checks.

| Check | Recorded result | Evidence boundary |
| --- | --- | --- |
| `python -m unittest discover -v` | 43/43 passed on Linux / Python 3.12 | Listed state, evidence, interface, and failure expectations |
| `node --check src/proof_learning/static/app.js` | Passed | Frontend JavaScript syntax |
| `scripts/dom_smoke.cjs` | Passed | Actual frontend JavaScript in jsdom connected to a temporary FastAPI service |
| Real Uvicorn subprocess; HTTP requests to `/` and `/api/config` | HTTP 200 | Local startup and HTTP availability |
| `pip install -e . --no-deps --no-build-isolation` | Passed | Editable package builds and installs |
| `pip wheel . --no-deps --no-build-isolation` | Passed | Wheel builds with UI resources and license |
| Reviewer evaluation without `--live` | Refused as expected | No unintended model call or fabricated evaluation score |
| [GitHub Actions run 42504248727](https://github.com/yihaow12/proof-learning-agents/actions/runs/42504248727) | Successful Ubuntu jobs on Python 3.11 and 3.12; 43 tests each | Historical remote execution at `4765cba0d63a045b3c5371e9c5526b604a4fb88f`; not Windows evidence or a new candidate run |

The private repository was pushed and CI ran on 2026-11-08. The earlier ledger statement that GitHub had not been connected or pushed is superseded by that repository and run evidence. Rereading a successful run is not rerunning its tests.

The original 43 tests cover:

- Hidden hints/solutions excluded from initial state and export; complete solutions available on explicit request without a required first attempt.
- Demo mode, timeout, refusal, incomplete output, and invalid JSON never creating fabricated pass evidence.
- Preservation of answers and first judgments across repair; rechecks adding or retracting a pass.
- Correct exit from unresolved mode after a resolved recheck.
- Effects of hints, concept explanation, solutions, first feedback, and repeated items on independence eligibility.
- Prerequisite scope, allowed candidate IDs, unseen-item constraints, and review dates.
- Restart recovery, task resumption, request idempotency, version conflicts, and only one successful conflicting state commit.
- Rejection of client-supplied scores/independence fields, local cross-site writes, and unapproved hosts.
- Finite integer counterexample searches for curriculum statements, including zero and negative inputs. These searches are not formal proofs.

The historical DOM integration check executed actual `app.js` against a temporary service/database. It covered scope selection, record creation, draft reload, HTML-containing answers rendered as text, hints, solutions, new problems/sessions, reviews, idempotent retry after a lost response, task resumption, and export. It did not use fabricated pass scores. jsdom does not verify browser layout, mobile overflow, or real download interactions.

The recorded local environment was Python 3.12, FastAPI 0.141.1, Pydantic 2.13.4, httpx 0.28.1, and Uvicorn 0.52.1. Starlette's TestClient produced an httpx compatibility deprecation warning while tests passed. Those versions describe that execution, not a guaranteed current installation.

## English remediation execution — 2026-11-08

Task: `PLA-03-20261108-01`. Base: `4765cba0d63a045b3c5371e9c5526b604a4fb88f`.
This entry describes the source in the commit containing this entry. The application
remains v0.1.0; the candidate commit, not the application version, identifies this change.

Environment: Linux x86_64, Python 3.12.14, Node.js 24.22.1, jsdom 31.0.0,
FastAPI 0.141.1, Pydantic 2.13.4, httpx 0.28.1, Uvicorn 0.52.1,
Playwright 1.62.0. All records were synthetic and used temporary databases.

| Executed check | Result | Scope |
| --- | --- | --- |
| `PYTHONPATH=src python3 -m unittest discover -v` | 46/46 passed | Original 43 tests plus three language/state compatibility regressions; no live inference |
| `node --check src/proof_learning/static/app.js` | Passed | Frontend syntax |
| `node --check scripts/dom_smoke.cjs` | Passed | DOM harness syntax |
| `NODE_PATH=/tmp/proof-learning-dom-check/node_modules node scripts/dom_smoke.cjs` | Passed | Actual frontend, isolated local HTTP service, demo mode, drafts, escaping, help, review, lost-response retry, resume, export |
| `python3 scripts/browser_smoke.py http://127.0.0.1:8765 ...` against a disposable demo service | Blocked before page creation | Chromium aborted at startup: `socket() failed: Operation not permitted`; no desktop/mobile visual or browser acceptance result |
| `git diff --check` | Passed | Patch whitespace |

The three new tests in `tests/test_language_compatibility.py` check that arbitrary
display-label changes do not alter delayed counts; assisted/repeated delayed passes
remain excluded; post-pass help preserves the submitted snapshot; and a retracted pass
loses its current credit. A synthetic multilingual legacy database also survives a
restarted HTTP GET/export/exact cached retry with identical stored JSON strings,
command fingerprints, event rows, answers, messages, and reviews. Cached replay makes
no provider call. The attempt retains baseline trimming; the command event retains
the exact untrimmed input. Synthetic fixture strings use Unicode escapes in source.

Starlette emitted the existing TestClient/httpx deprecation warning; all tests passed.
An initial browser orchestration attempt stopped before launching the test because its
readiness probe inherited a SOCKS proxy without `socksio`. The local-only readiness
probe was corrected to ignore proxy environment settings, after which Chromium hit
the socket restriction above. No application network policy was changed.

Historical CI run 42504248727 and its two successful jobs were reread during this task.
That remains historical evidence; candidate CI is reported separately in its PR.
No live API call, reviewer-case evaluation, Windows execution, packaging rerun,
durability implementation, or real learner session was performed. Internal development
review found no introduced mathematical or compatibility defect, but does not replace
the designated 01/02 candidate reviews or 04 independent acceptance.

See [the development handoff](ENGLISH_REMEDIATION.md) for language coverage,
changed-file inventory, compatibility limits, and the next acceptance steps.

## Remaining validation boundaries

### Copy-only follow-up — 2026-11-22

Task `PLA-03-20261109-01`, continued under `PLA-03-20261122-01`.
Input candidate: `db4718675803972f8c08ea10028068970a7b22de`.
The final candidate is the commit containing this entry, pinned in PR #1.

Only two product strings changed: the evidence caption now says
`Counts of passing attempts, not probabilities of mastery.` and the configured
live-mode badge says `Live mode configured`. The latter is not a provider
connectivity or grading-success claim. No state, API, math, selection, or storage
logic changed.

| Check executed for this follow-up | Result and boundary |
| --- | --- |
| `node --check src/proof_learning/static/app.js` | Passed on Node.js 24.22.3 |
| Actual `app.js` bootstrap in Node VM with simulated DOM and `/api/config` | Passed for demo, configured live, and unavailable config; only the config endpoint was requested; no provider calls; not a browser or jsdom check |
| Static caption and focused diff inspection; `git diff --check` | Passed |
| Disposable local demo service | `/api/config` returned demo on Python 3.12.14 / FastAPI 0.141.1 |
| Existing `scripts/browser_smoke.py` | Attempted once; Chromium 156.0.8078.79 aborted before page creation with `socket() failed: Operation not permitted`, SIGABRT; no page assertions/screenshots executed |
| Existing jsdom integration | Not run: jsdom unavailable in the current runtime/cache; no dependency installed |
| Backend suite | Not rerun locally: no backend change; the prior pinned 46-test evidence remains historical. New CI, when available, is recorded in the PR. |

The browser attempt used Playwright 1.62.0 and an isolated temporary database,
with a local-only readiness probe using `httpx.Client(trust_env=False)`.
The temporary service was stopped and its data cleaned. No personal record,
Windows system, live model, or real learner was used. Designated 01/02 signoff
and 04 final-SHA browser acceptance remain separate requirements.

| Area | Status and limitation |
| --- | --- |
| Real Chromium end-to-end and visual checks | No historical successful browser result. Chromium startup failed because the execution environment did not permit the required Unix socket. A browser script is available for a suitable environment. |
| Windows execution | Not run. PowerShell instructions and Ubuntu Python 3.11 CI do not establish Windows support in practice. |
| Live API end-to-end | Not run in the recorded implementation evidence. Protocol/error handling used httpx MockTransport; no configured key/model was used. |
| Live proof-review accuracy | Sixteen handcrafted cases exist, but no live scores are recorded. FakeProvider is a fixture, not a mathematical evaluator. |
| Semantic feedback leakage | Not established by schema validation or verdict agreement; inspect generated feedback separately. |
| Learning effects | No real-student controlled study, demonstrated transfer, or authentic delayed-retention result. |
| Durable submission before review | Not implemented. An answer is committed after review returns, so a process exit during review can lose it. Receipt/job recovery is a separate proposal. |
| Independent acceptance of the English candidate | Pending a pinned candidate and review by the designated project windows. Developer checks do not replace that decision. |

## English-content update scope

Task `PLA-03-20261108-01` covers current project-authored text, model output-language instructions, HTML language, corresponding UI/test assertions, language-dependent evidence counting, and correction of this ledger. It preserves the architecture and feature scope.

The update requires no database migration: table names, IDs, field names, enums, browser-storage keys, command fingerprints, and export format remain stable. Existing learner answers, help, feedback, traces, and cached responses must remain unchanged. Historical cached replays can therefore contain their original language. Fresh English labels must not alter counts. Language scanning cannot replace an English semantic review or mathematical review of the translated items.

Candidate verification must record the actual source version, environment, commands, and results. Required checks include the existing suite, relevant JS/DOM checks, a structural delayed-review regression, and synthetic old-record/cache preservation. Use synthetic data rather than a personal learning database. Broader exposure, tool-selection, retention-policy, and durability changes are outside this task.

## Reproduce the DOM check

This is a development dependency, not an application runtime dependency. After installing the project, install jsdom separately:

```bash
npm install --prefix /tmp/proof-learning-dom-check --no-audit --no-fund jsdom
NODE_PATH=/tmp/proof-learning-dom-check/node_modules node scripts/dom_smoke.cjs
```

The script starts and stops a temporary demo service and removes its temporary database. Set `PROOF_PYTHON` to choose the Python executable. It does not call a real model.

## Reproduce the browser check

In a development environment capable of running Chromium, install Playwright:

```bash
python -m pip install playwright
python -m playwright install chromium
```

Start a demo service with a new temporary database in one terminal, for example on macOS / Linux:

```bash
PROOF_MODE=demo PROOF_DB=/tmp/proof-learning-browser-fresh.db PROOF_PORT=8765 python -m proof_learning
```

In another terminal:

```bash
python scripts/browser_smoke.py http://127.0.0.1:8765 /tmp/proof-learning-qa
```

Choose a database path that has never existed. The script creates synthetic learning records and must not target a personal learning database. It checks desktop and narrow widths, drafts and record recovery, help and assessment, HTML escaping, repeated requests, task resumption, and export. Screenshots are QA artifacts.

## Evaluate teaching separately

A configured live evaluation should examine the 16 reviewer cases individually for false passes, rejected valid routes, omitted hypotheses, and answer-revealing feedback. Preserve configuration and every result rather than selecting only the best run. The runner reports verdict agreement, false passes, and abstentions; it does not automatically score semantic leakage.

Real learning sessions should separately record first unassisted performance, actual help, elapsed time, later unseen-item responses, and intervening related-topic activity. The delayed review date is anchored to the first topic submission/help event and is not reset by later help. A due-date-compliant pass alone therefore does not establish uninterrupted retention. Comparing one tutor with multiple roles also requires suitable control of content, learner state, teaching rules, and inference budget. A personal pilot remains subject to order and transfer effects and cannot establish a general learning gain.
