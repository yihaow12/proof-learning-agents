# English remediation development handoff

- Task: `PLA-03-20261108-01`
- Owner: Window 03 — Development and integration
- Session date: 2026-11-08 (America/Los_Angeles)
- Status: Development complete; awaiting independent acceptance.

## Baseline and candidate

- Repository: [yihaow12/proof-learning-agents](https://github.com/yihaow12/proof-learning-agents), private.
- Base: `4765cba0d63a045b3c5371e9c5526b604a4fb88f` on `main`.
- Base content tree: `e3f95a4cc9b56df38f674a5d2b700f36266dc9c1`.
- Candidate branch: `fix/english-project-content`. The immutable commit containing this report identifies the candidate; its exact SHA is supplied in the PR and handoff reply.
- Application version remains `0.1.0`; API and state formats are unchanged.

The original local checkout was clean at `ce7782b8080de74c61e553617f58b412fb77928e`
with the same tree as the remote base. Work took place in a separate clone; the original
checkout was not edited. The remote base commit object was imported and hash-verified
before anchoring the candidate branch to it. No history rewrite or visibility change
is part of this task.

Inputs actually read: the current `PROJECT_STATE_2026-11-08.txt` task card (version 1),
the four supplied historical handoffs, the 01 teaching-content review and 02
compatibility/durability report, current source/tests/docs, repository metadata,
main-branch metadata, and historical CI run 42504248727 with its job statuses.
Historical handoffs describe prior work; current code and executed checks determine
the claims below. Missing conversations were not assumed empty.

## Completed change

| Files | Change |
| --- | --- |
| `README.md`, `docs/DESIGN.md`, `docs/RELATED_WORK.md`, `docs/VALIDATION.md` | English documentation; accurate historical GitHub/CI status; explicit compatibility and evidence boundaries |
| `src/proof_learning/curriculum.py` | English topic labels, titles, 36 hints, four concept references, source labels and errors; complete prime definition |
| `src/proof_learning/agents.py` | English output instructions for all four roles; English new feedback/log text |
| `src/proof_learning/controller.py` | English copy; delayed-review count based on task kind, immutable attempt eligibility, and latest verdict |
| `src/proof_learning/provider.py`, `src/proof_learning/store.py` | English new error messages; unchanged status/error handling |
| `src/proof_learning/static/index.html`, `src/proof_learning/static/app.js` | English visible/accessibility copy and `lang="en"`; preserved selectors and storage/request behavior |
| `scripts/browser_smoke.py`, `scripts/dom_smoke.cjs`, `tests/test_learning.py` | English text assertions coordinated with new titles, feedback, and labels |
| `tests/test_language_compatibility.py` | Three regressions for label-independent counts and exact synthetic legacy-record/cache preservation |
| `docs/ENGLISH_REMEDIATION.md` | This reproducible development handoff |

The prime convention now states that p > 1 has only 1 and p as positive divisors,
addressing 01's incomplete-definition finding. All 12 item IDs, topic dependencies,
exercise conditions, reference proofs, allowed dimensions, and original hint strength
remain unchanged. In particular, zero/sign conditions, both parity directions, both
prime-square parts, the direct Bezout requirement, and both polynomial coefficients
are retained. No new curriculum or exposure/skill-attribution policy was introduced.

## Language review coverage

All 33 candidate tracked files and their paths were scanned, including configuration,
workflow, license, all source/UI, documentation, scripts, tests, and the 16-case JSON
fixture. There were no Han-character matches or non-English path names. Prompts were
also read for instructions requesting non-English output; all four role instructions
now request English. English prose and mathematical translations in the changed
files were reviewed, rather than relying only on a character scan.

All candidate files are text; there are no tracked screenshots, PDFs, or other binary
attachments to inspect. The three legacy-data tests contain explicitly synthetic
multilingual strings encoded as Unicode escapes; these are compatibility data, not
untranslated project copy or authentic learner evidence. Proper names, mathematical
symbols, and existing history are retained. No personal database or original learner
response was translated or published. This scope does not claim an audit of all past
commits, untracked files, unrelated GitHub resources, or actual future model outputs.

Reproduce the basic source scan from the candidate root:

```bash
git grep -n -P '\p{Han}' -- .
git grep -n -i -E 'Chinese|Mandarin|zh-CN|zh_CN' -- src scripts tests
git diff --check 4765cba0d63a045b3c5371e9c5526b604a4fb88f
```

No-match grep commands return exit code 1. Review any matches in context; a character
scan alone cannot certify English quality, mathematical meaning, or historical fidelity.

## Compatibility and limits

No database migration is needed. Tables, field names, IDs, enums, command fingerprints,
browser storage keys and export format stay stable. Existing answer/help/review/trace
text and command caches remain unchanged. Exact retries can return old-language
snapshots; fresh GET responses use current labels. Historical public problem text was
not versioned in B0 and is reconstructed from the current curriculum.

Delayed-review counting now ignores display labels while retaining the B0 condition:
latest judgment `pass`, preserved `independent_eligible`, and owning task
`review_kind == "delayed"`. It does not add an assisted delayed-retention category or
change dates, scheduling anchors, exposure rules, or evidence semantics.

Known baseline issues remain: submission commits after review; concurrent identical
requests can duplicate inference before commit deduplication; H3 can disclose an answer
without the dedicated solution flag; prescribed methods can receive tool-selection
credit; recent related help does not reset delayed eligibility. These are documented
for 00 coordination, not silently repaired under a translation task.

## Actual validation and operation

[The validation ledger](VALIDATION.md) records the environment and full command results.
Linux/Python 3.12.14 passed 46 tests (43 existing + 3 new). Both JavaScript syntax
checks and the jsdom/local HTTP demo integration passed. Chromium failed to launch
because required sockets were not permitted, before any page or screenshot was created.
Visual layout, narrow-screen behavior, real browser downloads, and Windows remain
unverified. No live model or real learner was used.

Run the candidate with the existing instructions in [README.md](../README.md).
For a source-only demo check from the repository root:

```bash
PYTHONPATH=src PROOF_MODE=demo python3 -m proof_learning
```

Open `http://127.0.0.1:8000`. For isolated QA set `PROOF_DB` to a fresh temporary path;
do not target a personal learning database. New source text is English, while stored
historical evidence remains in its original language.

## Acceptance handoff

### Final copy follow-up, 2026-11-22

`PLA-03-20261109-01` is continued under `PLA-03-20261122-01` from C1
`db4718675803972f8c08ea10028068970a7b22de`. The evidence caption now specifies
passing attempts, and the live badge says `Live mode configured`. These address
Window 04 findings L01/L02 without changing behavior or implying verified model
connectivity. The final candidate is the commit containing this section; PR #1
pins its exact SHA for 00/01/02/04. The earlier 46-test/DOM results above apply
to C1; follow-up execution and unrun checks are recorded separately in the ledger.

No v0.2 implementation is included. At this follow-up, accessible task assignments
do not supply the new 02 contract, 01 item packets, 04 revision approvals, or a
confirmed v0.2 integration commit. Those are dependency inputs, not facts that can
be inferred from an assignment. Synthetic development data may be used once the
agreed interface and baseline are available; it cannot stand in for real 04 approval.

The development candidate and verification evidence are ready for review. Window 01
should check the mathematical translation and prime definition at the pinned SHA.
Window 02 should verify the structural count and synthetic legacy compatibility.
Window 04 should independently check the candidate and run real-browser acceptance
where supported. Window 00 owns the merged status and any follow-up scope decisions.

No message or task was delivered to another project chat. Internal parallel development
and code review are not the designated windows' acceptance. No global project-state
record was changed. The draft PR keeps the current private visibility and does not
merge into main or deploy an application. Final status remains awaiting independent
acceptance; software success does not establish live-review quality or learning gains.
