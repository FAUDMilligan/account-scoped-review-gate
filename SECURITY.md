# Security policy

This is a course prototype with **synthetic data only**. It has no real authentication and is not meant for production use.

## Reporting a problem
Open a private issue or contact the maintainer (FAUDMilligan on GitHub). Please do not post exploit details or any personal data publicly.

## What counts as a security bug here
* A path that changes an account or discloses data **without** a recorded human approval (FR-05, FR-09).
* Evidence from one case reaching another case's AI context (FR-01).
* Any way to edit or delete an audit-log entry (FR-08).
* A role doing something its permissions do not allow (NFR-08).

## Known, documented limits
See "Known limitations" in the README (demo logins, in-memory storage, tamper-evident not tamper-proof log).
