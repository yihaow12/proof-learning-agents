# Proof Learning Agents

A multi-agent prototype for **proof-based mathematics learning**: one problem at a time, independent proof review, help on request, preserved first attempts, and delayed reviews using unseen problems.

The goal is to help learners reconstruct arguments independently. A correct first attempt, completion after help, and an unassisted response a week later are different kinds of evidence.

**Status: v0.1 local, single-user MVP.** The default is an explicitly labeled offline demo. A configured OpenAI Responses API provider enables live model calls. Without a model, submitted proofs receive a needs-verification result, never a fabricated pass. Live reviewer accuracy and actual learning effects have not been measured.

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

The default mode remains `demo` even when an API key is already present. Set all of `PROOF_MODE=live`, `OPENAI_API_KEY`, and `OPENAI_MODEL`, then restart the server.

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

These roles have separate input/output contracts and contexts and may share one base model. Calls run on demand, sequentially; four continuously running processes are unnecessary. **The teaching controller is a program, not a fifth model**: it constrains candidates, controls mode changes, validates outputs, and commits state.

See [Design](docs/DESIGN.md) for the architecture and tradeoffs.

## Implemented rules

- One active problem at a time, with practice, unassisted assessment, and unresolved-review modes distinguished.
- H1/H2/H3 hints appear only on request. A complete solution may be requested before any attempt.
- Concept explanations count as help. Requesting help during assessment switches the task to tutoring; subsequent completion cannot become that item's first independent pass.
- First answers, first judgments, later repairs, and rechecks remain separate. Revising a judgment does not erase prior judgments.
- Evidence counters cover definitions, tool selection, proof construction, pretagged transfer tasks, and delayed reviews. They are not calibrated mastery probabilities or proof of general transfer or retention.
- Next-session and delayed reviews use unseen items. Repeatedly starting a new session does not advance the due date. Later help on the same topic does not reset that date.
- Reusing an item in another record within the same local database counts as repeated exposure. The application cannot detect exposure elsewhere.
- Request IDs support idempotent retries. Versions and SQLite transactions prevent conflicting state overwrites. Concurrent requests can still both invoke the model before only one state change commits; inference or billing is not exactly once.
- Unrequested curated solutions and hints are excluded from initial API responses, rendered pages, and exports. Requested help remains in the record. Some H3 hints disclose substantial or complete answers; `solution_seen` records the dedicated solution action, not all semantic answer exposure.

The pool contains **12 project-authored supplemental problems** covering divisibility, gcd, Bézout's identity, and Euclid's lemma: one practice item and two review items per topic. This is a finite workflow pilot, not a complete course. No person's existing learning progress has been imported. Problems, hints, and reference solutions are in server-side `curriculum.py`. A user with local source access can deliberately read those answers.

## Compatibility of the English content update

The update preserves database tables, API fields, stable topic/item IDs, status enums, browser-storage keys, command fingerprints, and the `proof-learning-evidence-v1` export format. It does not migrate or translate stored learner answers, historical help, judgments, traces, or cached command results. New project copy and fresh display labels are English; historical records and exact cached retries may retain their original language. Delayed-review counts use task/attempt structure, not display-label wording. See [Design](docs/DESIGN.md) for the remaining evidence boundaries.

## Verification

```bash
python -m unittest discover -v
```

Backend tests require no key. They cover evidence separation, hidden curated-content exclusion, failure fallback, scope limits, repeated items across records, concurrency, idempotency, persistence, review dates, and API shapes. Finite integer enumeration looks for small counterexamples; **it is not a formal proof**.

See the [validation ledger](docs/VALIDATION.md) for dated results, environments, and unrun checks. The repository also includes `scripts/browser_smoke.py` and 16 handcrafted cases for live reviewer evaluation.

After configuring a key and model, explicitly run reviewer evaluation with:

```bash
python scripts/evaluate_reviewer.py --live
```

This incurs API usage and does not modify the learning database. Results go to `data/reviewer-evaluation.json`, reporting matched verdicts, false passes, and abstentions. The small authored case set is not an independent academic benchmark, does not score semantic feedback leakage automatically, and cannot establish a learning benefit from multiple roles.

## GitHub hosting

The existing repository is [yihaow12/proof-learning-agents](https://github.com/yihaow12/proof-learning-agents), hosted privately. Baseline commit `4765cba0d63a045b3c5371e9c5526b604a4fb88f` has a successful [historical CI run](https://github.com/yihaow12/proof-learning-agents/actions/runs/42504248727). See the validation ledger for its coverage. Continue this repository rather than creating a duplicate. Project content prepared for GitHub must be English; authentic learner evidence must remain unchanged, with any translation explicitly labeled and linked to its source.

The project includes an MIT license, run instructions, and a GitHub Actions workflow. Keys, local databases, drafts, and evaluation outputs are excluded by default. GitHub hosts the source; FastAPI, SQLite, and model calls still require a local machine or another server. GitHub Pages does not run this Python backend. The MVP binds to `127.0.0.1` by default and has no multi-user authentication, so it is not ready for public multi-user deployment.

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

## Deferred work

Handwriting recognition, textbook retrieval, generated and independently checked problems, formal proof checking, complete mock examinations, BKT/POMDP policy learning, record import, multi-user deployment, and real learning-effect studies are not implemented. Durable server-side submission before review is also a separate proposed change. Live reviewer evaluation and real learning sessions require their own configuration, evidence, and acceptance; they are not established by software-test success.
