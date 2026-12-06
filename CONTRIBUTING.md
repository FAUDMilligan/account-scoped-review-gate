# Contributing

This is a course prototype, but it follows normal project hygiene.

## Ground rules
1. **Synthetic data only.** Never add real messages, photos, IDs, names, emails or credentials to the repo, tests or screenshots.
2. **A person decides.** No change may create a path that executes an enforcement action or external disclosure without a recorded human approval (FR-05, FR-09). Add a test that tries to bypass it.
3. **Every control needs a test that can fail.** Mark tests with `@pytest.mark.req("FR-xx")`, then run `python scripts/mutation_check.py` to confirm the test would catch the control being removed.
4. **Review AI-generated code like any other candidate.** Read it, run it, and record material AI help and rejected suggestions in `docs/ai-assistance-log.md`.

## Workflow
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest                      # must pass
python demo.py              # must finish with "Demo finished"
python scripts/mutation_check.py   # every mutation must be CAUGHT
```
Use small commits with messages like `fix: ...`, `feat: ...`, `test: ...`, `docs: ...`.

## Reporting a security problem
Open a private issue or contact the maintainer. Do not post exploit details or any personal data publicly.
