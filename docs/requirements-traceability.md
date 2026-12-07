# Requirements traceability

Requirement IDs follow Assignment 2 (FR-01 to FR-10, NFR-01 to NFR-10). Results come from `pytest --evidence` ([validation-results.md](validation-results.md)).

## Functional

| ID | Requirement (short) | Component | Control | Evidence | Status |
|---|---|---|---|---|---|
| FR-01 | AI reads only the active case | `context.py` | Query filtered by case ID, then second stray-evidence check | `test_intake_and_isolation.py`: 60 dual-case scenarios, 60 faulty-lookup attempts | Validated |
| FR-02 | Evidence tagged with case + account | `intake.py`, `store.py` | Service validation plus NOT NULL / non-empty CHECK in SQLite | 8 refusal cases, DB-level test | Validated |
| FR-03 | Every claim cites evidence | `checker.py` | Uncited, unresolvable and unsupported-quote flags | 20 drafts, 22/22 claims cited and resolvable; fabricating-model test | Validated |
| FR-04 | Flag contradictions and gaps | `checker.py` | Age, fact and missing-evidence checks | 15/15 contradictions, 15/15 gaps, 0/10 false flags | Validated |
| FR-05 | Every draft needs analyst approval | `workflow.py`, `executor.py` | State machine, flag acknowledgement, sink re-check | Bypass tests on flagged and unflagged cases, forged approval test | Validated |
| FR-06 | Analyst can approve / modify / reject; stored record is the analyst's | `workflow.py`, `models.ApprovalRecord` | Approval record keeps AI original separately | Ban to 7-day suspension test | Validated |
| FR-07 | Escalation to Policy Lead | `escalation.py`, `workflow.py` | Escalation reasons from raw evidence; dual control | Minor, threat, referral, model-misses-threat, end-to-end scenario | Validated |
| FR-08 | Append-only audit log | `audit.py`, `store.py` | DB triggers + hash chain | Trigger test, 4 roles x edit/delete, tamper detection | Validated |
| FR-09 | No action or disclosure without approval | `executor.py` | Executor and sink both verify | Blocked in every non-approved state; disclosure refused | Validated |
| FR-10 | Review-queue view (Could) | `workflow.review_queue`, `queue.html` | Sorted by urgency, filter by flag | 1 test | Partly validated (assignment by analyst not built) |

## Non-functional

| ID | Category | How it was checked | Result | Status |
|---|---|---|---|---|
| NFR-01 | Confidentiality | 60 dual-case scenarios; text-leak tests | 0 cross-case terms | Validated |
| NFR-02 | Privacy | Import scan; whole demo run with sockets disabled; loopback-only model adapter | No network use; non-loopback refused | Validated for the prototype. Vendor/DPA review not applicable |
| NFR-03 | Traceability | 30 executed actions traced to approval + evidence | Slowest 0.0002 s (limit 5 s) | Validated |
| NFR-04 | Auditability | Append-only and hash chain | Tamper detected | Partly validated. **Retention not implemented** |
| NFR-05 | Retained human authority | 30 executed actions each preceded by a human DECISION | 30/30 | Validated |
| NFR-06 | Readability | Reading-grade proxy on 20 texts | Highest grade 8.6 | Partly validated. **No human comprehension check** |
| NFR-07 | Response time | 200 messages + 20 images | Under 0.01 s with stand-in model (limit 30 s) | Validated for the gate only. **Excludes real model latency** |
| NFR-08 | Security | Role matrix, CSRF, web tests | 28/28 unauthorized attempts blocked and logged | Validated (demo users, no real login) |
| NFR-09 | Availability | Not tested | n/a | **Not validated** |
| NFR-10 | Compliance | Not tested | n/a | **Not validated** (needs legal review) |
