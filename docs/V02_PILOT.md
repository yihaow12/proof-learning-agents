# Synthetic v0.2 integration pilot

Window 03 implementation for PLA-03-20261122-01. The development base is `60db9dc90ddd4182c8ffadc2025c53c60ccc950f`. The pilot uses protocol and schema version 2, contract `0.2.0-rc1` and the Window 00 timing amendment of 2026-11-27. The versioned timing delta from Window 02 is pending. The package still includes the v0.1 workbench. [Development decision](https://github.com/yihaow12/proof-learning-agents/issues/4#issuecomment-7233193408) · [Timing amendment](https://github.com/yihaow12/proof-learning-agents/issues/3#issuecomment-7233191307)

## Run the local pilot

From the repository root on Linux or macOS, use Python 3.11+ and the dependencies from `python -m pip install -e .`. Start with disposable records.

```bash
export PILOT_RUN="$(mktemp -d)"
export PROOF_MODE=demo PROOF_V2_FIXTURES=1
export PROOF_DB="$PILOT_RUN/legacy.db" PROOF_V2_DB="$PILOT_RUN/synthetic.db"
PYTHONPATH=src python -m proof_learning
```

Open **http://127.0.0.1:8000/pilot** and use sample answers. Keep the same database paths when restarting. The separate pilot file holds the fixture catalog, approvals, original answers and review jobs. The installer rejects an existing legacy database. With the pilot disabled, the original workbench and its routes run independently. This increment does not migrate prior learning records or enable production sequence bindings.

The synthetic bank is `preflight-fixtures-0.1`. Each released fixture sequence pins an initial practice revision, two supplemental practice revisions and distinct immediate and delayed assessment revisions. Each binding carries the exact revision hashes. Review decisions identify a synthetic test double. No Window 04 item decision or real learner evidence is present.

| Sequence | Initial fixture binding | Manifest SHA-256 |
| --- | --- | --- |
| Common divisors and integer linear combinations | `SYN-LC-sequence-r1` | `a67942669a78dfe5cd6f564e6f9222b461b618a6c0fc3104875ddaceca6fb2c6` |
| Coprimality and divisibility | `SYN-CD-sequence-r1` | `906d8f76b7b70e7e87b8b813ec8852498a9613b38cd5eff14cb2f7fca5cc32eb` |

## Follow a learning episode

1. Start a sequence, submit a sample proof, then inspect the saved original while its review is pending. The offline dispatcher records a demo result with `proof_validity=not_reviewed`. The HTTP integration tests inject canned gap and valid judgments to exercise repairs and interpretation.
2. Request a hint or solution explicitly. Each release records its text and exposure annotations. Submit a repair to create another attempt. A retry for a failed review keeps the same original and attempt ID.
3. Request extra practice during the initial phase. The selector rechecks the bound revision, hash, approval, purpose and prior exposure under the assignment lock. Once the approved pool is spent, it returns `no_eligible_practice`. The student button runs from local records.
4. Close the initial phase, then request immediate transfer in the same session. Explicitly close the episode after immediate feedback, repair, or an explicit skip/incomplete outcome. Episode closure starts the delayed clock. Day 5 and day 9 are inclusive, and day 7 is the target. Later related help is recorded separately. Tests advance a server-side fixture clock. The student API accepts no clock override.
5. Export the learner record to inspect the displayed revisions, original answers, assistance, saved receipts and public judgments. Unassigned assessments, unreleased hints, grader inputs and authoring traces have no learner export path.

## Reproduce authoring and review

Use a maintainer shell and a disposable pilot file. The deterministic offline drafting template records the source revision, sanitized input hash, output hash and template revision. Its generator and review decisions are synthetic. The CLI cannot grant real curriculum approval.

```bash
export PYTHONPATH=src
python -m proof_learning.v2_authoring --db "$PROOF_V2_DB" seed
python -m proof_learning.v2_authoring --db "$PROOF_V2_DB" draft \
  --request-id sample-authoring-01 --sequence common-divisors-linear-combinations \
  --source SYN-LC-INITIAL-r1 --difficulty missing-linear-combination
python -m proof_learning.v2_authoring --help
```

Use the returned revision with `blind`, save the first solution with `solve`, open `packet`, and use `decide` with its exact revision, hash and approval version. Decisions and earlier revisions remain traceable. The reviewer can reject or withdraw a revision. A positive decision alone cannot change an existing episode's immutable bindings.

To add an approved supplemental revision to a future synthetic episode, set `RID` and `HASH` from the reviewed packet and run the following command. An existing record retains its original sequence revision.

```bash
python -m proof_learning.v2_authoring --db "$PROOF_V2_DB" bind-extra \
  --sequence common-divisors-linear-combinations --base-revision SYN-LC-sequence-r1 \
  --revision "$RID" --hash "$HASH"
```

## Reproduce integration checks

```bash
PYTHONPATH=src python -m unittest discover -v
PYTHONPATH=src python -m unittest -v tests.test_v2_integration
PYTHONPATH=src python -m unittest -v tests.test_v2_crash
```

The first command includes the focused suites, which can also be run individually. The HTTP journeys assert first answers, distinct repairs, each exact assigned revision, exhausted pools, separate clocks, related help and historical export for both families. The evidence cutoff is the local synthetic database. Canned reviews exercise state transitions and give no estimate of mathematical accuracy.

## API and recovery

Create a record with `POST /api/v2/sessions` and a sequence ID from `GET /api/v2/config`. Every subsequent command goes to `POST /api/v2/sessions/{id}/commands` with `protocol_version=2`, a unique request ID and the observed record version. Submit also needs the displayed task ID, revision ID and exact answer. A committed submission returns HTTP 202, the original receipt and a status URL. On uncertain delivery, replay the identical body or read `/api/v2/sessions/{id}/receipts/{request_id}`. A conflicting body or stale version returns HTTP 409.

The worker claims a job in SQLite, releases the write lock, grades the saved snapshot and commits the result with a fencing token. Unclaimed jobs can resume after startup. A running job whose lease expires needs explicit retry because its execution outcome is unknown. The receipt remains available across retries. GET and export are available while work is pending. A withdrawn revision stays attached to its historical display, with a measurement exclusion.

## Acceptance scope

This branch is for independent review. Production content requires a Window 01 revision manifest with exact purposes and hashes and attributable Window 04 approval decisions. Live grading, the held-out reviewer evaluation, production migration, deployment and learner outcomes require separate evidence.

## Window 03 verification on the candidate tree

The local run used Linux, Python 3.12.14, SQLite 3.53.1, FastAPI 0.141.1, temporary files and synthetic data. All **78** discovered tests passed (46 inherited and 32 pilot tests). Starlette printed a TestClient deprecation warning. No model service was contacted.

| Preflight scope | Executed checks |
| --- | --- |
| C01–C03 | Both HTTP journeys ran initial gap, hint-assisted repair, two supplemental assignments, explicit exhaustion, immediate transfer and delayed retest. Draft, rejected, withdrawn and unapproved corrected revisions were excluded. |
| C04–C05 | Tests inspected the actual drafting input and transitive lineage. The CLI completed draft, blind solution, private packet, decision and binding to a new immutable sequence revision. Historical display and original answer survived withdrawal. |
| C06–C08 | Tests sent concurrent HTTP requests and competing worker claims. Four subprocess cases used SIGKILL before/after the receipt commit, inside the claimed review and after the result commit. An expired run stayed pending explicit retry, one attempt held the final review, and late results were fenced. |
| C09–C11 | Tests separated H3 disclosure, prompt-prescribed methods, proof validity and related help. Separate closures fell on different dates. Cases covered missing anchors, both inclusive boundaries and an answer submitted outside the window. Learner views, grader inputs and exports were checked for hidden fixture text. |
| C12 | The original 16-case evaluation file matched the base. Live and held-out evaluation were unrun. Error and abstention rates have no measured denominator on this candidate. |

A real local Uvicorn process returned HTTP 202, processed the receipt with the demo worker and exported the exact original answer. Browser assertions ran in Qt WebEngine 5.15.2 (Chromium 83) at viewport widths of 1200 and 390 CSS pixels. They covered loss of the submit response after commit, reload, exact replay, one recorded answer, practice exhaustion, transfer, episode closure, record switching and the export response. The native OS download dialog and visual acceptance remain untested. On a machine with Playwright and its Chromium binary, run `PYTHONPATH=src python scripts/pilot_browser_smoke.py` for the same page assertions. The native Playwright launcher was unavailable in the local run.

Evidence-linked notes, optional self-ratings and the bounded selector comparison are subsequent increments in Issue #4. This core candidate keeps a separate fixed SHA for independent review.
