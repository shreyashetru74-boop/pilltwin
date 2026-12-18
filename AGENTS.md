# Rules for every coding agent in this repo

1. **Run `python -m pytest` before you say any task is done**, and say what you ran and the result.
   If you touched `template.yaml`, also run `cfn-lint template.yaml`.
2. **Never commit AWS keys, `.env` files, `samconfig.toml` or any credentials.** Never print them in logs or chat.
3. **A misread real strip photo becomes a failing test first.**
   Run `python scripts/capture_case.py <photo>`, fill in `expect` in the new `tests/cases/*.json`,
   watch it fail, and only then change matching rules in `src/dawai_engine/`.
4. **The app never gives dosage advice.** Spoken text comes only from templates in
   `src/dawai_engine/messages.py`, and `assert_safe` must stay in the path. Do not weaken it.
5. **The engine stays pure Python** (no boto3 imports in `src/dawai_engine/`), so it is testable offline.
6. **The demo path works through the real pipeline.** No hardcoded results in `web/index.html`.
