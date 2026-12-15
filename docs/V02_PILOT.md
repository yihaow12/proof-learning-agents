# Synthetic v0.2 integration pilot

Window 03 · PLA-03-20261122-01 · **Pending Gate 2 round 3 by Window 04. Real binding and activation remain on hold.**

This opt-in pilot implements protocol 2 and the `0.2.0-rc2` timing rules in an isolated synthetic database. The v0.1 workbench remains the default. This revision addresses [R1–R5 from round 2](https://github.com/yihaow12/proof-learning-agents/issues/5#issuecomment-7647032847) on [decb84b](https://github.com/yihaow12/proof-learning-agents/tree/decb84b22370d320241a59326692a3e99e346e4b). The original development base is [60db9dc](https://github.com/yihaow12/proof-learning-agents/tree/60db9dc90ddd4182c8ffadc2025c53c60ccc950f). See [integration scope](https://github.com/yihaow12/proof-learning-agents/issues/4#issuecomment-7233193408) and [the timing contract](https://github.com/yihaow12/proof-learning-agents/issues/3#issuecomment-7269998474).

## Run the local pilot

From the repository root on Linux or macOS, use Python 3.11+ and the dependencies from `python -m pip install -e .`. Start with disposable records.

```bash
export PILOT_RUN="$(mktemp -d)"
export PROOF_MODE=demo PROOF_V2_FIXTURES=1
export PROOF_DB="$PILOT_RUN/legacy.db" PROOF_V2_DB="$PILOT_RUN/synthetic.db"
PYTHONPATH=src python -m proof_learning
```

Open **http://127.0.0.1:8000/pilot** and use sample answers. Keep the same database paths when restarting. The separate pilot file holds the fixture catalog, approvals, original answers and review jobs. The installer rejects an existing legacy database. With the pilot disabled, the original workbench and its routes run independently. This increment does not migrate prior learning records or enable production sequence bindings.

The synthetic bank is `preflight-fixtures-0.2`. Each released fixture sequence pins an initial practice revision, two supplemental practice revisions and distinct immediate and delayed assessment revisions. Each binding carries the exact revision hashes. Review decisions identify a synthetic test double. No Window 04 item decision or real learner evidence is present.

| Sequence | Initial fixture binding | Manifest SHA-256 |
| --- | --- | --- |
| Common divisors and integer linear combinations | `SYN-LC-rc2-r1` | `9bb55923c53f54c34dc2e00661f2827f24bb3f7dea8cef4969e2481417b2e554` |
| Coprimality and divisibility | `SYN-CD-rc2-r1` | `f4020e6630756d00dd2c00fbecfd083c0ae686ea70c0fa41c87884ea215b9683` |

These hashes apply to a fresh seed. On an existing `preflight-fixtures-0.1` database, a valid predecessor receives a new, numbered rc2 successor with the same item pins. A predecessor containing a withdrawn pin stays historical. Old manifest bytes, attempts and receipt snapshots stay in place. Historical records retain their recorded timing policy for display and export. They receive no inferred closure or rc2 credit. The v1 queue continues under its own stored rules.

Release requires explicit boolean readiness, the registered sequence and family, the supported rubric, the related skill map and the two approved anchor events under `pilot-two-anchors-v2`. The writer checks every slot, immutable content hash and purpose-specific decision before insertion. A failed release leaves the previous revision in place. Assignment rechecks the stored release and exact item pins under the write lock. Withdrawal excludes the affected revision. Exhaustion cannot select a reserved slot.

### Recovering from an inconsistent release history

The catalog checks the sequence from revision 1 through the requested pin. Revisions must be consecutive. When supplied, `supersedes` must name the immediate predecessor. A valid prefix remains readable by explicit pin. A bad link, invalid header or inconsistent row prevents assignment on the broken portion and blocks a new head. Startup rolls back the affected family upgrade to its savepoint and continues with the other family. It never silently selects an older release for a new record.

If a warning names a quarantined family, preserve a copy of the database and inspect the chain against an independently verified snapshot. Test recovery in a separate copy. Restore only verified history with the original learner records and event order intact. If no verifiable history is available, keep that family unavailable. Never fabricate a predecessor, overwrite a release or reset exposure to resume practice.

## Follow a learning episode

1. Start a sequence, submit a sample proof, then inspect the saved original while its review is pending. The offline dispatcher records a demo result with `proof_validity=not_reviewed`. The HTTP integration tests inject canned gap and valid judgments to exercise repairs and interpretation.
2. Request a hint or solution explicitly. Each release records its text and exposure annotations. Submit a repair to create another attempt. A retry for a failed review keeps the same original and attempt ID.
3. Request extra practice during the initial phase. The selector rechecks the bound revision, hash, approval, purpose and prior exposure under the assignment lock. Once the approved pool is spent, it returns `no_eligible_practice`. A different revision or group label cannot erase a prior assignment of the same item. The receipt also checks all local assignments for either identity. A repeat retains its original proof and receives a measurement exclusion.
4. Close the initial phase. The `initial_phase_closed` event opens immediate transfer in that logical study session. Crossing midnight and reloading the record preserve it. Starting a new study session explicitly ends that opportunity. The original immediate receipt captures elapsed seconds from this first event.
5. Close the episode explicitly. Record completion after a submission, a skip or an incomplete stop. The closure records the actor, outcome and referenced events. A pending immediate review allows an explicit incomplete stop. A later callback cannot change the disposition. Until `episode_closed`, the delayed status is `missing_anchor` with null bounds.
6. Request the delayed retest from 432000 through 777600 seconds after episode closure, inclusive. The target is 604800 seconds. Assignment and receipt each use elapsed UTC time. A late answer is retained and excluded from measurement. The tests use a server clock. Learners cannot set the time.
7. Export the learner record to inspect the displayed revisions, original answers, assistance, saved receipts and public judgments. Unassigned assessments, unreleased hints, grader inputs and authoring traces have no learner export path.

Related releases after episode closure through receipt count as intervening help. The committed event ID breaks timestamp ties. A known earlier release still contributes its timestamp and elapsed seconds. Without intervening help the flag is `no` only for complete local coverage and `unknown` for partial or unknown coverage. External help stays separate. Receiving feedback, replaying a command and changing sessions cannot reset the anchors.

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
  --sequence common-divisors-linear-combinations --base-revision SYN-LC-rc2-r1 \
  --revision "$RID" --hash "$HASH"
```

## Check a restricted binding offline

Keep the review packet and any runtime candidate outside the repository. Supply SHA-256 pins obtained independently of the input files. Use the original formal signoff, both registers and all supporting files with their original names. The CLI reads files and emits an aggregate JSON result. It has no application database, publication or activation path.

```bash
PYTHONPATH=src python -m proof_learning.v2_binding_check \
  --evidence-dir "$PRIVATE_DIR" --signoff-sha256 "$TRUSTED_SIGNOFF_SHA256"
```

With only source evidence, expect a blocked result and exit 1 even when all source decisions verify. To check an inactive candidate, append `--manifest "$INACTIVE_BUNDLE" --manifest-sha256 "$INDEPENDENT_MANIFEST_SHA256"`. See [the checker](../src/proof_learning/v2_binding_check.py) and [its entirely synthetic example](../tests/test_v2_binding_check.py) for the separate offline input format. Each sequence specifies exact slot revisions with per-revision rubric and content hash maps. The mixed rubric map is local to the checker and does not change the learner API.

The offline checker accepts the pinned synthetic project fixture or an identified legacy project source at the reviewed baseline. A draft cannot authenticate its own authoring history. The current register supplies no per-item authoring-run attestation, so unsupported sources, including unverified AI drafts, stay blocked. Do not relabel them as project exercises. The offline synthetic generator is a local test template.

Before publication or assignment, the synthetic catalog scans across families for literal reserved prompts, reference proofs, alternatives and hint text in practice displays, help and grading criteria. It checks other protected assessment identities as well. The offline checker uses the same Unicode, whitespace and case normalization. A named reviewer must still verify source authenticity, paraphrases, mathematical equivalence, annotation accuracy and rubric meaning before independently pinning any candidate.

The checker compares review decisions, source sections, display text, item identities, hashes, rubric and hint metadata, declared ancestry and reserved isolation. Exit 0 means an internally consistent **inactive** candidate. The operator still needs independent review of rendered labels, instructional meaning, true lineage, individual exposure and prerequisites. No real bank is available to students.

## Reproduce integration checks

```bash
PYTHONPATH=src python -m unittest discover -v
PYTHONPATH=src python -m unittest -v tests.test_v2_integration
PYTHONPATH=src python -m unittest -v tests.test_v2_crash
```

The first command includes the focused suites, which can also be run individually. The HTTP journeys assert first answers, distinct repairs, each exact assigned revision, exhausted pools, separate clocks, related help and historical export for both families. The evidence cutoff is the local synthetic database. Canned reviews exercise state transitions and give no estimate of mathematical accuracy.

For a separate comparison with the original Window 02 package, set `RC2` to the unpacked directory containing `timing_reference.py`. The comparison checks the reference file digest and uses the original committed event ordering with synthetic study sessions.

```bash
(cd "$RC2" && python3 -m unittest -v validate_contract test_timing)
PYTHONPATH=.:src python3 -B scripts/compare_rc2_timing.py "$RC2/timing_reference.py"
```

For Window 04's original probe, set `CHECKS` to the directory containing `probe.py` and `additional.py` from `PLA-04_PR6_Synthetic_Checks.zip`. Run from the repository root.

```bash
PYTHONPATH=.:src python3 "$CHECKS/additional.py"
```

The original program runs `probe.py` first. It then tries to publish a disabled clone without catching the rejection. Expect a nonzero exit there on the corrected path. To continue the remaining cases, in a disposable copy of `additional.py` replace only the indented call to `release_fixture_manifest(db,m)` with this check, keeping the surrounding transaction.

```python
    from proof_learning.models import DomainError
    try:
        release_fixture_manifest(db, m)
    except DomainError as exc:
        assert exc.status == 409
        assert not db.execute(
            "SELECT 1 FROM sequence_revisions WHERE sequence_revision_id='test-disabled'"
        ).fetchone()
    else:
        raise AssertionError("Disabled clone released")
```

The unmodified T10 probe compares the full live timing object across seven days. Expect `True False` because the receipt remains frozen while `window` advances. The regression test compares both anchor IDs, timestamps and all window endpoints explicitly. The 12-day controller restart retains the logical session. Use `new_session` to test a real session change.

## API and recovery

Create a record with `POST /api/v2/sessions` and a sequence ID from `GET /api/v2/config`. The browser saves a new `request_id` for that sequence before sending the request. A keyed start commits its initial HTTP 201 result and assignment together. If that response is lost, reload and select **Recover sequence**. Retrying the same body returns the original 201, then the browser fetches the latest record. Reusing the key for another sequence returns HTTP 409 `idempotency_conflict`. The key accepts 8–80 letters, digits, underscores or hyphens. Legacy clients can omit the field but cannot recover a lost start by replay. Recovery depends on the client retaining the key.

Every subsequent command goes to `POST /api/v2/sessions/{id}/commands` with `protocol_version=2`, a unique request ID and the observed record version. Submit also needs the displayed task ID, revision ID and exact answer. A committed submission returns HTTP 202, the original receipt and a status URL. On uncertain delivery, replay the identical body or read `/api/v2/sessions/{id}/receipts/{request_id}`. A conflicting body or stale version returns HTTP 409.

Send `episode_id`, `sequence_revision_id` and `study_session_id` from the current state on `close_initial`, `assign_immediate`, `new_session` and `close_episode`. The close commands also accept the contract's `sequence_revision` spelling. Only that form can omit the study session, which the server obtains from the versioned record. The first closure also accepts `close_initial_phase`. The second requires `immediate_outcome` of `completed`, `skipped` or `incomplete`. Optional immediate evidence IDs must match the server's committed references. An explicit `new_session` rotates the study session within the durable record. A reload alone does not signal that transition. A queued or running review, including a recheck on an archived task, hides the switch and returns HTTP 409 `review_in_progress` for a new switch command. Exact replays, requested help and explicit incomplete closure of an immediate task remain available.

The worker claims a job in SQLite, releases the write lock, grades the saved snapshot and commits the result with a fencing token. Unclaimed jobs can resume after startup. A running job whose lease expires needs explicit retry because its execution outcome is unknown. The receipt remains available across retries. GET and export are available while work is pending. A withdrawn revision stays attached to its historical display, with a measurement exclusion.

## Window 03 verification for the round 3 candidate

Linux, Python 3.12, disposable SQLite databases, offline test doubles and a local demo worker. These are developer reruns of the previous evidence. Window 04 makes the independent decision.

| Check | Developer result |
| --- | --- |
| Repository and contract | 131 repository tests and 33 contract checks passed. All 192 timing snapshots matched the reference. The HTTP test client emitted a deprecation warning. |
| R1 | No repeats assigned in eight identity probes. Receipt regressions cover older records with a matching item or group and no prior attempt on the current task. |
| R2 | Both families passed all 20 timing cases and six extra checks, including pending reviews and archived rechecks. Refusals preserved the study session, events and record version. |
| R3 | A dropped 201 recovered the same task and record. Two dropped 202 replies preserved a single submission. The browser checks parsed 11 downloads and detected no horizontal page overflow in eight states at 390 and 1200 CSS pixels. |
| R4 | The offline matrix rejected 64 ordinary negative controls and all 12 origin and disclosure mutations. Both clean inactive fixtures passed. Two semantic controls require human review. The runtime isolation probe reported zero premature disclosures. |
| R5 | All 62 invalid writes and 68 invalid stored rows were refused. Both families retained valid history through clean upgrades from 703fd2e. The quarantine checks preserved previous rows and allowed healthy sequences to continue. |

For a focused rerun, use the repository root. Set `E` to the extracted directory of `PLA-04_PR6_Gate2_Round2_Evidence.zip` and `OLD` to an isolated checkout of 703fd2e. The evidence archive belongs outside this tree.

```bash
export PYTHONPATH="$PWD:$PWD/src"
python -m unittest -v tests.test_v2_exposure tests.test_v2_creation tests.test_v2_binding_check tests.test_v2_history
python "$E/release/item_identity.py"
python "$E/timing/timing_probe.py"
python "$E/binding_probe.py"
python "$E/isolation_probe.py"
python "$E/release/release_matrix.py"
python "$E/release/withdrawal.py"
python "$E/release/migration.py" "$OLD/src"
python "$E/release/legacy_s1.py" "$OLD/src"
```

Keep the raw outcomes of the last two programs. Both exited 1 with their previous expectations. The migration script expects a disabled predecessor to abort startup and later treats broken chains as assignable. The legacy S1 script attempts to start both sequences after any successful startup. In separate copies, assert that a bad registered sequence cannot start, its rows are preserved, and a healthy sequence can start. A row under an unrelated ID must stay unavailable without disabling valid sequences. These copies passed 26 migration and 10 legacy S1 observations. The repository history tests encode the new behavior.

For browser checks, follow the archive's browser instructions for `check_edges.py` and `check_browser.py`. Confirm `stranded` is false and there is exactly one saved record after the lost start. The local run used Qt WebEngine 5.15.2 / Chromium 83. The updated `scripts/pilot_browser_smoke.py` assertions also ran through that engine's DevTools connection. The native Playwright Chromium executable, physical devices and native download dialogs were unavailable for this run.

## Acceptance scope

Window 04 owns independent acceptance and Window 00 owns release disposition. The synthetic tests cannot establish mathematical accuracy, unseen status for a real learner or a learning effect. Live grading, held-out reviewer scoring, production migration and deployment require separate evidence. Evidence-linked notes, optional self-ratings and the bounded selector comparison remain separate increments in Issue #4.
