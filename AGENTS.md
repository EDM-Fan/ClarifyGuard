# AGENTS.md

## Setup / commands

- Install deps with `pip install -e .` **and** `pip install -r requirements.txt`; `streamlit` is only in `requirements.txt`, not `pyproject.toml`.
- Run tests with `python -m pytest` from the repo root. Bare `pytest` breaks `from app import ...` in `tests/test_app.py` because the repo root is not on `sys.path`.
- Fast core-only check (no Streamlit/LLM): `python -m pytest tests/test_core.py`.
- Full suite includes slow Streamlit `AppTest` tests (`tests/test_app_apptest.py`). Model calls must stay mocked for the whole test (including button reruns); unmocked `chat_json` calls fail loudly.
- Offline experiment: `python -m clarifyguard.experiment` (writes `results/offline.csv`).
- LLM experiment: `python -m clarifyguard.experiment --llm --runs 3` (writes `results/llm.csv`; needs env vars, see below).
- Draft a scenario: `python -m clarifyguard.extract R002 healthcare "text"`. It refuses to overwrite an existing `data/scenarios/<rid>.json`.
- Interactive CLI: `python -m clarifyguard.clarify R001 [K]`; GUI: `streamlit run app.py`.
- `README.md` and `STATUS.md` are partly stale (Streamlit is implemented; test counts changed; `R002` doesn't exist). Trust code and command docs above.

## Layout / architecture

- Core package: `src/clarifyguard/` (installed editable).
  - `schemas.py`: strict Pydantic models (`Strict` forbids extras; all fields required unless defaulted).
  - `evaluator.py`: policy semantics — default Deny, any enabled deny overrides allow, missing `attrs` count as `False`, only truthy `require` entries are checked. Role lists are literal (`*` is not a wildcard in evaluation).
  - `impact.py`: `set_field`, `generate_probes`, `check_policy`, `score`. Ambiguity `policy_path` must match `$.rules[i].enabled` or `$.rules[i].require.<attr>`; extend `PATH` + `set_field` together for new shapes.
  - `clarify.py`: ranking/strategies (B3 fixed, B4 order, B5 impact).
  - `extract.py`: `draft()` asks the LLM for `DraftScenario`, builds rules deterministically in Python, and drops ambiguities whose `policy_path` is invalid or doesn't change probe outcomes. Unsupported inputs return a `Scenario` with `unsupported_reason` and empty rules.
  - `llm_client.py`: env-driven OpenAI-compatible client (`LLM_API_KEY`, `LLM_MODEL`, optional `LLM_BASE_URL`; for Ollama use `http://localhost:11434/v1`). `.env` is gitignored.
- Root `app.py` is the Streamlit UI; root `title_card.py` is its splash-screen module. Do not import from `old_ui/` (legacy prototype with its own logic and `ollama` dependency).
- UI conventions enforced by tests: plain-English rules/requests with no IDs/JSON/`True`/`False` shown, anchor radios start unselected (`index=None`), approval requires ≥3 marks including ≥1 Allow and ≥1 Deny, and disagreements between marks and the draft policy block approval.

## Data / experiments

- `experiment.load(rid)` requires `data/scenarios/<rid>.json` to have `reviewed: true`. It auto-writes `data/impact_probes/<rid>.json` from the vocabulary if missing (then meant to be reviewed), and reads `data/anchor_probes/<rid>.json` and `data/held_out/<rid>.json`.
- Held-out metrics are computed only after the policy is fixed; don't leak held-out data into draft/clarify steps.
- `scripts/batch_draft.py` reads `dataset_selection.json` (present locally but gitignored) and overwrites `batch_results.csv` using a real LLM call. `batch_results.csv` is committed; don't commit expected answers for the dataset.
- `R001` is a synthetic example, not evidence.
