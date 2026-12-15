# Proof Learning Agents

A local tutor for **proof-based mathematics learning**. Work on one problem at a time, submit a proof for review, request a hint when you need one, and return later to try a different problem.

The goal is to help learners reconstruct arguments independently. A correct first attempt, completion after help, and an unassisted response a week later are different kinds of evidence.

**v0.1 is a local, single-user prototype with an English learning interface.** The default offline demo saves submitted proofs with a “Needs verification” result. Live proof review requires a configured OpenAI Responses API model. Live reviewer accuracy and learning outcomes have yet to be measured.

An opt-in v0.2 integration pilot adds durable submission receipts, reviewed practice revisions and two synthetic learning sequences. Use a dedicated pilot database and sample answers. [Run the synthetic pilot](docs/V02_PILOT.md).

## Run locally

Requires Python 3.11 or newer. Open the directory containing `pyproject.toml`.

Windows PowerShell:

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m proof_learning
```

macOS / Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m proof_learning
```

Open **http://127.0.0.1:8000**. Select the topics you report having studied, then start. The default divisibility scope contains one practice problem and two unseen review problems. Selecting a broader studied scope makes additional topics available; self-report does not establish mastery.

Demo mode supports the workflow: write an answer, submit it for a needs-verification record, request hints or a solution, start another study session, attempt an unseen review, and export the record. It does not grade proofs as correct or create model-pass evidence.

Committed learning records are stored in `data/learning.db` under the working directory and survive refreshes and restarts. The browser retains the current record reference and unsubmitted drafts; drafts are not server evidence. In the v0.1 workbench, submission is committed **after** review returns, so a process exit during review can lose an uncommitted answer. Export saves JSON. If browser storage is cleared, the exported `record.id` can be used through the API to recover a record still present in the database. This version has no import feature.

## Configure a live model

The default mode remains `demo` even when an API key is already present. Set `PROOF_MODE=live`, `OPENAI_API_KEY`, and `OPENAI_MODEL`, then restart the server. The “Live mode configured” badge reports the selected configuration. A successful API call verifies connectivity.

Windows PowerShell (replace the placeholders with your local configuration; never commit a key):

```powershell
$env:PROOF_MODE = "live"
$env:OPENAI_API_KEY = "YOUR_API_KEY"
$env:OPENAI_MODEL = "YOUR_STRUCTURED_OUTPUT_CAPABLE_MODEL"
.venv\Scripts\python.exe -m proof_learning
```

macOS / Linux:

```bash
export PROOF_MODE=live
export OPENAI_API_KEY="YOUR_API_KEY"
export OPENAI_MODEL="YOUR_STRUCTURED_OUTPUT_CAPABLE_MODEL"
.venv/bin/python -m proof_learning
```

Select an account-accessible model supporting strict JSON Schema output through the Responses API. The project does not prescribe a ChatGPT subscription or model name; API usage is billed separately. `.env.example` is a configuration template only: the application **does not automatically load `.env`**.

In live mode, the problem, proof, or evidence required by the current role is sent to the model service. The entire local database is not uploaded. Requests use `store: false`; this is not a guarantee about every aspect of the provider's retention policies. Model names and input/output token counts are recorded in the dispatch trace. The application does not invent dollar-cost estimates.

| Setting | Default | Meaning |
| --- | --- | --- |
| `PROOF_MODE` | `demo` | `demo` or `live` |
| `PROOF_DB` | `data/learning.db` | Local SQLite file |
| `PROOF_REVIEW_DAYS` | `7` | Delay from the first topic submission/help event, at least one day |
| `PROOF_PORT` | `8000` | Local listening port |
| `OPENAI_MODEL` | None | Explicitly chosen by the operator |

## How the four roles work

| Role | Implemented responsibility | Model-call trigger |
| --- | --- | --- |
| Main tutor | Presents problems, explains concepts on request, and displays review results | Concept-explanation requests; review results use fixed templates to avoid rewriting the mathematical judgment |
| Teaching designer | Chooses one in-scope practice problem from the curated pool | Starting a record or requesting a new problem |
| Proof reviewer | Checks the supplied problem, submitted proof, and conventions; accepts any route permitted by the problem | Submission or rechecking an existing answer |
| Assessment agent | Chooses an unseen review problem | Starting an eligible review; date scheduling is deterministic |

These roles have separate input/output contracts and contexts and may share one base model. Calls run on demand, sequentially; four continuously running processes are unnecessary. The teaching controller is ordinary Python code. It limits which problems can be selected, switches learning modes, validates outputs, and saves the resulting state.

See [Design](docs/DESIGN.md) for the architecture and tradeoffs.

## Implemented rules

- One active problem at a time, with practice, unassisted assessment, and unresolved-review modes distinguished.
- H1/H2/H3 hints appear only on request. A complete solution may be requested before any attempt.
- Concept explanations count as help. Requesting help during assessment switches the task to tutoring; subsequent completion cannot become that item's first independent pass.
- First answers, first judgments, later repairs, and rechecks remain separate. Revising a judgment does not erase prior judgments.
- Evidence counters include only attempts whose latest review passes. They track definitions, tool selection, proof construction, pretagged transfer tasks, and independent delayed-review passes.
- The first submission or help request for a topic schedules two reviews with unseen items. Both require a later study session. The delayed review also requires the configured interval to elapse (seven days by default). Later help leaves the due date in place.
- Reusing an item in another record within the same local database counts as repeated exposure. The application cannot detect exposure elsewhere.
- Request IDs support idempotent retries. Versions and SQLite transactions prevent conflicting state overwrites. Concurrent requests can still both invoke the model before only one state change commits; inference or billing is not exactly once.
- Unrequested curated solutions and hints are excluded from initial API responses, rendered pages, and exports. Requested help remains in the record. Some H3 hints disclose substantial or complete answers; `solution_seen` records the dedicated solution action, not all semantic answer exposure.

The pool contains **12 project-authored supplemental problems** covering divisibility, gcd, Bézout's identity, and Euclid's lemma: one practice item and two review items per topic. This is a finite workflow pilot, not a complete course. No person's existing learning progress has been imported. Problems, hints, and reference solutions are in server-side `curriculum.py`. A user with local source access can deliberately read those answers.

## Compatibility of the English content update

The update preserves database tables, API fields, stable topic/item IDs, status enums, browser-storage keys, command fingerprints, and the `proof-learning-evidence-v1` export format. It does not migrate or translate stored learner answers, historical help, judgments, traces, or cached command results. New project copy and fresh display labels are English; historical records and exact cached retries may retain their original language. Delayed-review counts use task/attempt structure, not display-label wording. See [Design](docs/DESIGN.md) for the remaining evidence boundaries.

## Verification

Use the interpreter from the virtual environment created above.

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

**macOS / Linux**

```bash
.venv/bin/python -m unittest discover -v
```

Backend tests require no key. They cover evidence separation, hidden curated-content exclusion, failure fallback, scope limits, repeated items across records, concurrency, idempotency, persistence, review dates, and API shapes. Finite integer enumeration looks for small counterexamples; **it is not a formal proof**.

See the [validation ledger](docs/VALIDATION.md) for dated results, environments, and unrun checks. The repository also includes `scripts/browser_smoke.py` and 16 handcrafted cases for live reviewer evaluation.

To run the optional live evaluation after configuring a key and model, use `.\.venv\Scripts\python.exe scripts/evaluate_reviewer.py --live` in PowerShell or `.venv/bin/python scripts/evaluate_reviewer.py --live` on macOS or Linux.

This incurs API usage and does not modify the learning database. Results go to `data/reviewer-evaluation.json`, reporting matched verdicts, false passes, and abstentions. The small authored case set is not an independent academic benchmark, does not score semantic feedback leakage automatically, and cannot establish a learning benefit from multiple roles.

## License and hosting

The source is available under the [MIT License](LICENSE). The Python application runs on your own machine and listens on `127.0.0.1` by default. GitHub hosts the source and runs the automated checks. The prototype has no multi-user authentication. Git ignores the local `.env` file, SQLite databases, and the default `data/` output directory. The browser keeps unsubmitted drafts in local storage.

## Layout

```text
src/proof_learning/
  controller.py       Teaching transitions and evidence rules
  agents.py           Four bounded roles and their contracts
  provider.py         Responses API and strict output validation
  store.py            SQLite, versions, and command events
  curriculum.py       Twelve problems, solutions, and prerequisites
  app.py              FastAPI routes and local-access constraints
  static/             Browser interface
tests/                Automated checks requiring no API key
evals/                Handcrafted reviewer cases
scripts/              Browser checks and reviewer evaluation
docs/                 Design, API, validation, and references
```

## Development status

Work on v0.2 is tracked in [the integration pull request](https://github.com/yihaow12/proof-learning-agents/pull/6). Its synthetic pilot exercises saving a proof before review, resuming interrupted reviews, and limiting extra practice to approved item revisions. These changes are under development. The v0.1 prototype selects exercises from the curated pool.

Handwriting recognition, textbook retrieval, formal proof checking, record import, and multi-user deployment remain future work. Measuring proof-review accuracy requires live evaluation. Measuring learning requires evidence from learners, including how they perform on later unassisted problems.
