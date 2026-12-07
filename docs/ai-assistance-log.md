# AI assistance log

Course rule: AI proposes, the developer decides. This log records material AI help, what was rejected or revised, and what tests found.

## Where AI helped
* Drafted the `tsgate` package, Flask console, demo script and tests from the Assignment 2 design.
* Proposed the seeded validation sets, the faulty-model fakes and the mutation-check idea.
* Drafted the README, traceability table and Solution Design Report.

## Rejected or revised
| # | What the AI first proposed or did | What changed and why |
|---|---|---|
| 1 | Use Streamlit for the UI (as in the earlier course repo) | Streamlit could not be installed or run in the build environment, so a UI that could not be tested was not acceptable. Switched to Flask, which was run and tested. |
| 2 | Let the AI provider call a hosted model API | Rejected. It conflicts with NFR-02 (sensitive data must stay in the controlled environment). Default is an offline stand-in; the model adapter accepts loopback hosts only. |
| 3 | Reuse Assignment 1's FR-01 to FR-12 numbering | Docstrings mixed numbering schemes. Revised everything to Assignment 2's FR-01 to FR-10. |
| 4 | Two plain-language texts (a resolved-discrepancy flag and the law-enforcement notice) | The readability test showed grades 9.4 and 11.9, over the 9.0 target. Rewrote both (now 6.0 and 4.6). |
| 5 | Approvals could not be withdrawn once a case was Approved | Found while writing a test: new evidence after approval could leave a stale approval executable. Added a transition so a fresh AI draft withdraws the approval. |
| 6 | Cross-case leakage was tested only through citations | The mutation check showed removing the text-leak scan went unnoticed. Added tests for leaked screen names, account IDs and copied message text. |
| 7 | A mutation for the audit triggers produced invalid SQL, so it was "caught" for the wrong reason | Fixed the mutation so it removes the triggers cleanly. |
| 8 | Demo step approved a case with a remaining low-confidence flag | Demo failed with `AcknowledgementRequired`. The behavior is intended; the demo now acknowledges the flag. |
| 9 | README click path step 5 promised "mismatch shown as resolved", but the intake form could not enter a verified age | Found by recording the demo in a real browser (unit tests had used the Python API). Added a "Verified age" field and a web test that drives the whole CASE-1003 path through the HTML forms. |

## Known weaknesses of the AI-generated work
* The stand-in model's confidence numbers are constants, not measurements.
* The keyword lexicon was written by the AI and has not been reviewed against real reports.
* Tests were written by the same AI that wrote the code, which is why the mutation check exists, but it does not replace independent review.

## Developer review checklist (tick when done)
- [ ] I read `tsgate/context.py`, `checker.py`, `escalation.py`, `workflow.py`, `executor.py` and can explain each rule.
- [ ] I ran `pytest`, `python demo.py` and `python scripts/mutation_check.py` myself.
- [ ] I walked through the console demo path in the README.
- [ ] I checked the report's claims against `docs/validation-results.md`.
