# Account-Scoped AI Trust & Safety Review Gate

[![ci](https://github.com/FAUDMilligan/account-scoped-review-gate/actions/workflows/ci.yml/badge.svg)](https://github.com/FAUDMilligan/account-scoped-review-gate/actions/workflows/ci.yml)

**A review gate around an AI assistant that helps dating-app Trust & Safety analysts triage user reports.** The AI drafts; people decide.

> CEN 4010 final project (continues Assignments 1 and 2). **All data is synthetic.**
> Repository: <https://github.com/FAUDMilligan/account-scoped-review-gate>

| | |
|---|---|
| **Problem** | An AI triage assistant can leak one user's private data into another user's case, or push an irreversible ban on weak evidence. |
| **Solution** | Evidence stays in its case, every claim cites a source, problems are flagged, a human decides, high-stakes cases go to a Policy Lead, every step is logged. |
| **Status** | Working prototype. 96 tests pass; 12 of 12 deliberately broken controls are caught. |

## Contents

[Prerequisites](#prerequisites) · [Setup](#setup) · [What it does](#what-it-does) · [Architecture](#architecture) · [Run the demo](#run-the-demo) · [Configuration](#configuration) · [Test](#test) · [Sample data](#sample-data) · [Limitations](#known-limitations) · [Layout](#repository-layout)

## Prerequisites

* Python 3.10 or newer (tested on 3.13)
* `pip` (installs Flask and pytest from `requirements.txt`)
* Optional: Playwright and ffmpeg, only to re-record the demo video

## Setup

```bash
git clone https://github.com/FAUDMilligan/account-scoped-review-gate.git
cd account-scoped-review-gate
python -m venv .venv                      # optional
.venv\Scripts\activate                    # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Quick start

```bash
python demo.py                 # 5-second scripted walkthrough, self-checking
pytest                         # 96 tests
flask --app app run            # analyst console at http://127.0.0.1:5000
```

## What it does

![Workflow](docs/figures/workflow.png)

| Safeguard | What you can see |
|---|---|
| **Case isolation** | AI sees only the active case. A faulty "similar reports" lookup is blocked and logged. |
| **Citations** | Uncited claims, fake quotes and citations to other cases are flagged. |
| **Contradictions and gaps** | Conflicting age evidence is flagged for a person, not resolved by the AI. |
| **Human review** | Every draft waits for an analyst. Flags must be acknowledged. |
| **Escalation** | Suspected minors, threats and referrals need a Policy Lead, detected from raw evidence, not the AI's opinion. |
| **No action without approval** | The account system re-checks the approval itself. |
| **Audit log** | Append-only and hash-chained: edits and deletions are detected. |
| **Roles** | Intake, analyst, Policy Lead, admin: each gets only its own permissions. |

## Architecture

Six layers plus an audit log. The AI model sits behind one interface (`TriageProvider`).

![Architecture](docs/figures/architecture.png)

**How a case moves (normal path, then the high-stakes path):**

![Sequence, normal path](docs/figures/seq_normal.png)

![Sequence, escalation path](docs/figures/seq_escalation.png)

State diagram: `docs/figures/states.png`. Diagram sources: `*.dot` (Graphviz), `*.mmd` (Mermaid).

**About the AI:** the default is an offline, rule-based **stand-in**, not a language model, so the project runs with no API key. A loopback-only adapter for a self-hosted model is included. This project builds and tests the controls around the model.

## Run the demo

**Option 1: scripted** (`python demo.py`). Walks through normal and failure paths and asserts each result.

**Option 2: web console** (`flask --app app run`). Pick a demo user on the sign-in page. Roles are enforced in the back end; there is no real login.

**Recorded demo (about 2 minutes, captioned):** [`docs/demo/console-demo.mp4`](docs/demo/console-demo.mp4), re-create it with `python scripts/record_demo.py` (needs Playwright and ffmpeg).

### 3-minute click path (CASE-1003, suspected minor)

| Step | Sign in as | Do this | Expect |
|---|---|---|---|
| 1 | `analyst_ana` | Open CASE-1003, click **Request AI draft** | Three flags and a "High-stakes case" box |
| 2 | `analyst_ana` | Try to approve, then **Escalate** with a note | Approval refused; case goes to the Policy Lead |
| 3 | `lead_lee` | Open CASE-1003, choose **request info** | Decision recorded |
| 4 | `intake_ivy` | **Add evidence**: `secondary_verification`, `CASE-1003`, account `acct_1003b` | Accepted. Leave the case ID blank once to see a refusal |
| 5 | `analyst_ana` | **Request a fresh AI draft**, approve (acknowledge flags), **Execute** | Mismatch shown as resolved |
| 6 | any | Open **Audit log** | Every step listed; chain check passes |

Also try **CASE-1004** (threat): the AI suggests a ban, but only a Policy Lead approval lets any enforcement happen.
Other cases: 1001 and 1002 (similar harassment, show isolation), 1005 (scam), 1006 (contradicting statements).

### Optional: use a self-hosted model

```bash
TSGATE_PROVIDER=local_llm TSGATE_LLM_URL=http://127.0.0.1:11434 TSGATE_LLM_MODEL=llama3 flask --app app run
```

Only loopback hosts are accepted. The adapter is tested against a fake local server, **not against a real model**. Its output is treated as untrusted and checked like any other provider's.

## Configuration

Everything works with no configuration. Optional environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `TSGATE_PROVIDER` | `rules` | `rules` (offline stand-in) or `local_llm` (self-hosted model, loopback only) |
| `TSGATE_LLM_URL` | `http://127.0.0.1:11434` | Local model server (loopback hosts only) |
| `TSGATE_LLM_MODEL` | `llama3` | Model name sent to the local server |
| `TSGATE_SECRET_KEY` | random per start | Flask session key |

## Test

```bash
pytest                              # 96 tests
pytest --evidence                   # also writes docs/validation-results.md
python scripts/mutation_check.py    # breaks 12 controls one at a time; each must make a test fail
```

**Results:** [`docs/validation-results.md`](docs/validation-results.md), [`docs/demo-output.txt`](docs/demo-output.txt) and [`docs/mutation-check-output.txt`](docs/mutation-check-output.txt). Requirement-to-test map: [`docs/requirements-traceability.md`](docs/requirements-traceability.md).

## Sample data

* `data/synthetic_cases.json`: six invented cases. Names, IDs and messages are made up.
* **Never add real user data, screenshots, IDs or credentials** to this repo.
* Optional: set `TSGATE_SECRET_KEY` for the Flask session key. No secrets are stored in the repo.

## Repository layout

```
tsgate/                       the review gate (one module per component)
app.py, templates/, static/   Flask analyst console
demo.py                       scripted walkthrough
data/                         synthetic cases
tests/                        pytest suite, seeded data, faulty-model fakes
scripts/                      mutation check
docs/                         traceability, validation results, AI log, figures, report
```

## Known limitations

| Kind | Limit |
|---|---|
| **Not real** | The "AI" is a rule-based stand-in; real-model accuracy is unmeasured. Demo users only, no real login. Storage is in memory. Account system and notifications are simulated. |
| **Weak spots** | Escalation uses a small English keyword list (misses paraphrase and other languages). The audit log is tamper-evident, not tamper-proof. |
| **Not validated** | Availability (NFR-09), legal review (NFR-10), retention (part of NFR-04), human readability check (part of NFR-06). Speed (NFR-07) excludes real model latency. |
| **Not built** | Appeal path, team assignment in the queue, real image analysis. No practitioner has reviewed the requirements. |

## AI assistance

AI (Claude) helped draft code, tests and documentation. Material help, rejected or revised output, and defects found by tests are recorded in [`docs/ai-assistance-log.md`](docs/ai-assistance-log.md).

## Project files

[LICENSE](LICENSE) · [CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CODE_OF_CONDUCT](CODE_OF_CONDUCT.md) · [CHANGELOG](CHANGELOG.md) · [CI workflow](.github/workflows/ci.yml)

## License

MIT. See [LICENSE](LICENSE).
