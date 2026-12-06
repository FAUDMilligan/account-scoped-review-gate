# Account-Scoped AI Trust & Safety Review Gate

A working prototype of safeguards around an AI assistant that helps a dating app's Trust & Safety analysts triage user reports. Dating apps hold very sensitive data (location, private messages, photos, sexual orientation, ID checks). The risk is an AI that **mixes one user's private data into another user's case**, or recommends an **irreversible action** (a permanent ban) on weak or contradictory evidence. This project keeps the AI useful as a drafting tool while a person keeps every decision.

> CEN 4010 final project. Continues Assignment 1 (requirements) and Assignment 2 (architecture). **All data is synthetic.**
> Repository: <https://github.com/FAUDMilligan/account-scoped-review-gate>

![Workflow](docs/figures/workflow.png)

## What the prototype demonstrates

| Safeguard | What you can see happen |
|---|---|
| **Case isolation** | The AI is given only the active case's evidence. A faulty "similar reports" lookup that returns another case's evidence is blocked and logged. |
| **Source citations** | Every claim in an AI draft cites evidence. Uncited claims, quotes that are not in the evidence, and citations to another case are flagged, never silently kept. |
| **Contradictions and gaps** | Age evidence that disagrees (profile 19, ID 19, face estimate 16 to 22) is flagged for a person instead of being resolved by the AI. |
| **Mandatory human review** | Every draft, flagged or not, waits for an analyst. Flags must be acknowledged before approving. |
| **Escalation** | Suspected minors, threats and law-enforcement referrals need a Policy Lead. The trigger reads the raw evidence, so a model that misses a threat cannot stop the escalation. |
| **No action without approval** | The account system re-checks the approval record itself, so even code that skips the executor cannot change an account. |
| **Audit log** | Append-only (database triggers) and hash-chained, so edits or deletions are detected. |
| **Roles** | Intake, analyst, Policy Lead and admin each get only their own permissions, checked inside the services. |

## Architecture summary

Six layers plus an audit log, as designed in Assignment 2. Each box names the module that implements it.

![Architecture](docs/figures/architecture.png)

Behavior over time (UML sequence diagrams), normal path and the high-stakes path:

![Sequence, normal path](docs/figures/seq_normal.png)

![Sequence, escalation path](docs/figures/seq_escalation.png)

The case state diagram is in `docs/figures/states.png`. Diagram sources: `*.dot` (Graphviz) and `*.mmd` (Mermaid).

The AI model is an outside dependency behind a small interface (`TriageProvider`). The default is a deterministic **rule-based stand-in** so the project runs offline with no API key; it is not a language model. An optional adapter for a self-hosted model (loopback only) is included. The controls around the model are what this project builds and tests.

## Prerequisites

* Python 3.10 or newer
* No other tools. `Flask` runs the console, `pytest` runs the tests. The core package (`tsgate/`) uses only the Python standard library.

## Setup

```bash
git clone https://github.com/FAUDMilligan/account-scoped-review-gate.git
cd account-scoped-review-gate
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run

**1. Scripted demo (fastest, about 5 seconds).** Walks through normal and failure paths and asserts each result.

```bash
python demo.py
```

**2. Analyst console (web UI).**

```bash
flask --app app run          # then open http://127.0.0.1:5000
```

Pick a demo user on the sign-in page. There is no real login; roles are enforced in the back end.

### Demo path in the console (about 3 minutes)

1. Sign in as **analyst_ana**. Open **CASE-1003** (suspected minor) and click **Request AI draft**. You see three flags and a "High-stakes case" box.
2. Try to approve: it is refused and the case must go to the Policy Lead. Choose **Escalate** with a note.
3. Switch user to **lead_lee**. Open CASE-1003, choose **request info**, add a note.
4. Switch to **intake_ivy**, open **Add evidence**, and add a `secondary_verification` item for `CASE-1003` and account `acct_1003b`. Try once with the case ID left blank to see the refusal.
5. Back as **analyst_ana**, click **Request a fresh AI draft**. The earlier mismatch now shows as resolved. Approve (acknowledge the flags), then **Execute**.
6. Open **Audit log**. Every step is there and the chain check passes.
7. Try **CASE-1004** (threat): the AI suggests a ban, but only a Policy Lead approval lets any enforcement happen.

Other cases: 1001 and 1002 (similar harassment reports, used to show isolation), 1005 (scam), 1006 (contradicting statements).

### Optional: use a self-hosted model

```bash
TSGATE_PROVIDER=local_llm TSGATE_LLM_URL=http://127.0.0.1:11434 TSGATE_LLM_MODEL=llama3 flask --app app run
```

Only loopback hosts are accepted. The adapter is tested against a fake local server, **not against a real model**. Its output is treated as untrusted and checked like any other provider's.

## Test

```bash
pytest                              # 95 tests
pytest --evidence                   # also writes docs/validation-results.md
python scripts/mutation_check.py    # breaks 12 controls one at a time; each must make a test fail
```

Latest results are in [`docs/validation-results.md`](docs/validation-results.md), [`docs/demo-output.txt`](docs/demo-output.txt) and [`docs/mutation-check-output.txt`](docs/mutation-check-output.txt). The requirement-to-test map is in [`docs/requirements-traceability.md`](docs/requirements-traceability.md).

## Sample data guidance

* `data/synthetic_cases.json` holds six invented cases. Names, account IDs and messages are made up.
* **Never add real user data, screenshots, IDs or credentials** to this repo or to the demo.
* `TSGATE_SECRET_KEY` can be set for the Flask session key; otherwise a random one is generated at start. No secrets are stored in the repo.

## Repository layout

```
tsgate/            review-gate package (one module per component)
app.py, templates/, static/   Flask analyst console
demo.py            scripted walkthrough
data/              synthetic cases
tests/             pytest suite, seeded datasets, faulty-model fakes
scripts/           mutation check
docs/              requirements traceability, validation results, AI assistance log, figures
```

## Known limitations

* **The "AI" is a rule-based stand-in.** Nothing here measures how accurate a real model would be, and the local-model adapter has not been run against one.
* **Escalation uses a small English keyword list.** It will miss paraphrases, other languages and coded language, and will over-match some innocent text.
* **Storage is in memory.** Case workflow state is lost on restart. Evidence and the audit log use SQLite (in memory by default).
* **No real authentication.** Demo users only. Nothing stops one person from holding two roles in a real deployment.
* **The audit log is tamper-evident, not tamper-proof**, and no retention policy is implemented.
* **Not validated:** availability (NFR-09), legal review (NFR-10), retention (part of NFR-04), and a human comprehension check of the plain-language text (part of NFR-06; only an automated reading-grade proxy was run). Speed (NFR-07) was measured with the stand-in provider, so it excludes real model latency.
* No appeal path, no team assignment in the queue, and images are represented as text descriptions.
* No practitioner has reviewed the requirements (carried over from Assignment 1).

## AI assistance

AI (Claude) helped draft code, tests and documentation. Material help, rejected or revised output, and defects found by tests are recorded in [`docs/ai-assistance-log.md`](docs/ai-assistance-log.md).

## License

MIT. See [LICENSE](LICENSE).
