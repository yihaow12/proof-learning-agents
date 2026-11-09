# Design: collaboration around learning evidence

The system uses a deterministic teaching controller, four bounded roles, and a shared evidence record. A system-generated correct proof does not establish that a learner can prove the result independently. The architecture records those facts separately.

## Comparison with multi-agent tuning

| Dimension | Multi-agent tuning / AutoML | Mathematics learning | Consequence for this project |
| --- | --- | --- | --- |
| Optimization target | Model configuration, training process, or workflow | Learner understanding and independent performance | Adapt teaching activities before considering model-weight training |
| State | Configurations, data splits, and logs are largely observable | Understanding is inferred indirectly from responses | Preserve concrete evidence and uncertainty; avoid uncalibrated mastery scores |
| Resetting experiments | Often possible from a common checkpoint | Seeing a hint changes the learner's knowledge | Separate original answers, help exposure, and repeated items |
| Feedback timing | Metrics are available after an experiment | Immediate correctness may depend on help; retention appears later | Observe first unassisted attempts and later unseen-item responses |
| Success measures | Validation performance, training cost, and similar metrics | Understanding, proof construction, transfer, and retention | Do not optimize teaching solely for immediate correctness |
| Collaboration | Proposals, execution, and evaluation can run in batches | Progress requires an actual learner response | Pause for the learner; agents cannot simulate a student to award progress |

A proposal/execution/feedback/record cycle is useful, but the meaning of feedback and the comparability of experiments differ. POMDP is a way to describe hidden understanding and limited observations. Version 0.1 does not train a POMDP or reinforcement-learning policy.

## Structure

```mermaid
flowchart TD
    U["Learner"] --> C["Teaching controller"]
    C --> D["Practice selection"]
    C --> V["Proof review"]
    C --> A["Assessment selection"]
    D --> C
    V --> C
    A --> C
    C --> T["Tutor interface"]
    T --> U
    C --> S["SQLite evidence"]
    S --> C
    K["Curated items and prerequisites"] --> C
```

Roles return structured proposals or results. The controller limits candidates, validates results, and owns state commits. Each SQLite record contains the current task, archived tasks, submitted answers, judgment history, help messages, and review queue. Commands also have an event log that the API cannot rewrite.

Append-only through the API does not mean tamper-proof against a database administrator. This is a personal learning prototype, not a proctoring system.

## Role visibility

| Role | Input | Output and restrictions |
| --- | --- | --- |
| Teaching designer | Controller-filtered candidates and recent evidence summaries | One existing item ID; invalid choices or failures fall back to the first allowed item |
| Main tutor | A concept request and curated concept reference | A short explanation; the current exercise and its solution are not supplied |
| Proof reviewer | Problem, submitted proof, conventions, allowed evidence dimensions, and self-reported scope | `pass / gap / uncertain`, first essential gap, and demonstrated methods; no tutor judgment or reference solution is supplied |
| Assessment agent | Due-review kind, eligible unseen candidates, and recent evidence summaries | One unseen item ID; timing and novelty are enforced by the controller |

The reviewer evaluates the argument, not independence. Independence eligibility is captured from assistance, prior attempts, and repeated exposure at submission. The tutor renders review feedback with a fixed template so a second generation does not change its mathematical meaning.

Roles may share a model. Each role task uses a separate request. The MVP has no autonomous tool execution, arbitrary code execution, or open-ended agent debate.

## State and interaction

```mermaid
stateDiagram-v2
    [*] --> Practice
    Practice: Tutored practice
    Assessment: Unassisted assessment
    Pending: Needs verification
    Checked: Reviewed
    Practice --> Checked: Submit proof
    Assessment --> Checked: Submit proof
    Assessment --> Practice: Request help
    Practice --> Pending: Uncertain or failed review
    Assessment --> Pending: Uncertain or failed review
    Pending --> Checked: Recheck
    Pending --> Practice: Request explanation
    Checked --> Practice: Repair or new practice
    Checked --> Assessment: Start eligible unseen review
```

`mode` and `status` are separate fields. Mode describes the interaction; status distinguishes awaiting an answer, needing repair, unresolved review, and a pass. A resolved recheck exits unresolved mode. The existing `pending` status means an uncertain completed review, not a durable queued job.

Learners may request a complete solution immediately. The system records help without blocking an explicit request to switch learning approach. Concept explanations conservatively raise `hint_level` to at least H2. This maximum level does not imply that individual H1 and H2 hints were displayed; the next hint is H3. Hint levels are not calibrated for difficulty.

## Preserving first attempts

Each attempt stores submitted text, time, help level, whether the dedicated solution action was used, repeated-item exposure, independence eligibility, and every judgment. The attempt's answer is stripped of surrounding whitespace at initial submission; the command event preserves the original untrimmed input.

- A learner fills a gap after feedback: retain both attempts; the second is repair after feedback.
- A learner requests help before completing the proof: record assisted completion.
- An unassisted first proof initially receives `uncertain`, then passes a recheck: retain both judgments of the same attempt without inventing another attempt.
- A pass is retracted after a gap is found: current pass evidence is removed, while the earlier judgment remains visible.
- A new record reuses a seen problem: classify it as repeated rather than restoring first-independent eligibility.

The evidence panel counts passing attempts by dimension and by independent, assisted/repaired, and repeated categories. These counts are not grades, correctness rates, mastery probabilities, or suitable rankings between learners. Repeated repairs can produce multiple assisted entries.

`solution_seen` describes the dedicated solution action. Some H3 hints provide substantial or complete answer content while that flag remains false. The exact displayed messages remain evidence of exposure; the flag alone cannot prove that no answer content was shown. Likewise, a prescribed method can still receive a tool-selection dimension under the current rubric. Revising exposure or skill-attribution semantics requires a separate coordinated change.

## Delayed reviews

The first submission or help event on each topic schedules one next-session review and one delayed review, seven days later by default. Seven days is configurable, not a universally optimized interval. Later help or practice on the same topic does not reset the scheduled date.

A review becomes eligible only when its session and clock conditions hold. The assessment role chooses an unseen item in that topic, excluding items seen in other records in the same local database. If the finite pool is exhausted, the application reports that fact rather than calling an old item new.

Help during the review, repair after a first failure, or completion after a solution does not create an unassisted delayed-review pass. Next-session reviews can occur on the same day and are not counted as delayed-review evidence. However, related-topic help immediately before an eligible delayed item is possible. Eligibility therefore establishes compliance with the schedule and item-local assistance rules, not an uninterrupted retention interval or stable mastery. Pretagged transfer items similarly do not establish general transfer by themselves.

Version 0.1 has two review items per topic and a fixed configured interval. Unlimited replacement items and adaptive rescheduling after failures are deferred.

## Consistency and failure

Every command carries `request_id` and the record version. Replaying an identical committed request returns its cached result; reusing its ID with another body is rejected. If two requests modify the same version, SQLite permits only one commit. The other receives a conflict response or, for an exact duplicate, the saved result.

Model calls run outside the database write transaction. Concurrent submissions can therefore both invoke inference before deduplication at commit. State is not duplicated, but already incurred model costs cannot be reversed.

Submission is currently appended in memory, reviewed, and then committed with the command result. An application-process exit during review can lose that uncommitted answer. Browser drafts are not durable server receipts. A proposed receipt/job protocol is separate from the English-content update and is not implemented here. Adding a write before the call alone is insufficient because existing evidence projection assumes each attempt already has a review.

Timeouts, refusals, incomplete output, invalid JSON, and schema failures yield uncertain reviews. Selection and explanation may fall back to curated content; proof correctness is never simulated with keyword rules.

Structured output checks shape, not mathematical truth. Prompts prohibit unrequested solutions, but generated feedback can still reveal one. Semantic leakage needs a separate live evaluation. The deterministic boundary excludes unrequested curated answers from initial API and static-page responses; it does not guarantee every generated message is pedagogically appropriate.

## English-content compatibility

The update changes project-authored copy and future model-language instructions without renaming database tables, API fields, topic/item IDs, status enums, action keys, browser-storage keys, or export format. No data migration is required. Delayed-review counts use the latest pass verdict, the attempt's preserved independence eligibility, and the owning task's delayed-review kind rather than a translated label.

Stored answers, help messages, review strings, traces, command payloads, fingerprints, and cached results remain unchanged. An exact cached retry can return an earlier language; a fresh GET renders current English labels. Public problem text is reconstructed from the current curriculum, so an old task can display the translated problem. The baseline has no immutable curriculum snapshot; this update does not invent one.

The event log records commands, not every model result or historical curriculum version. It is insufficient for exact replay by itself. Complete database backups must retain sessions, commands, and events. Any translation of authentic learner evidence for publication must be labeled and traceable to the original; it must not overwrite that original.

## Why the MVP uses a small architecture

| Choice | Reason | Possible future extension |
| --- | --- | --- |
| Explicit Python state machine | Few actions and directly checkable constraints | Graph orchestration when branching long-running workflows justify it |
| SQLite | Simple local execution and transactional writes | Authentication, tenant isolation, and a service database for multi-user use |
| Small curated pool | Exposes workflow and review errors early | Textbook retrieval and independent content checks for wider scope |
| Rule-based scheduling | Insufficient personal data for a reliable learned policy | Evaluate tracing and scheduling after collecting suitable evidence |
| Model review with uncertainty | Low integration cost and revisable judgments | Another review method or formal checking where justified |

Multiple roles provide separable, replaceable, and comparable responsibilities. Whether they improve learning over an equal-budget single tutor requires a later controlled evaluation.
