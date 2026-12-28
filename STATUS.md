# ClarifyGuard Status Report

## All 16 tests pass (9 unit + 7 AppTest)

### Items 1-7 (Core UI Fixes): DONE
- **Item 1**: Radio buttons start unselected (index=None), no pre-marking. Fix applied at app.py anchor marking section.
- **Item 2**: Draft policy uses structured DraftField/DraftFields from LLM; rules built deterministically in Python with `outside_company` only. Correct deny-outside + allow-anywhere logic.
- **Item 3**: Rules shown as plain English sentences ("Block share on pdf by employee, contractor outside the company"). Dropdowns for Effect/Who/Action + Where (outside/inside).
- **Item 4**: Approval blocked on disagreements; draft vs user marks compared with warning messages.
- **Item 5**: Access checker uses dropdowns (Role, Action, File, Location).
- **Item 6**: No code text on screen — test_no_code_text_on_screen passes (no I0000, True/False, JSON).
- **Item 7**: Title card and dark theme retained.

### Item 8 (Dataset Selection): DONE
- dataset_selection.json created with 30 varied sentences from LitroACP collected_acp.jsonl.
- Source line IDs captured. Expected answers NOT provided.
- batch_draft.py ran all 30 sentences through Ollama draft(): 30 succeeded, 0 failed.
- Results saved to batch_results.csv (source_id, text, success, draft_json, failure_reason). No unrepresentable sentences — every sentence produced a valid draft.

### Item 9 (AppTest): DONE
- tests/test_app_apptest.py created with 7 AppTest tests covering input/drafting/clarify screens.
- All 7 pass.

### Item 10 (Final Report): DONE

### New Requirements from Latest Paste:
1. **Remove hardcoded contractor question**: DONE — extract.py no longer has contractor-specific ambiguity or outside_company special-case logic. Removed from app.py too.
2. **Model generates unclear points**: DONE — extract.py rewritten; LLM generates ambiguities, code validates each via set_field and drops those that don't change the policy.
3. **Test requests outside the rule**: DONE — app.py adds extra vocabulary entries (guest/intern/visitor roles, delete/upload/execute actions, txt/csv/image resources) when probes < 10, so probes include cases outside any rule ("only managers", "interns cannot").
4. **Report unrepresentable sentences**: DONE — batch_draft.py executed; all 30 sentences succeeded, 0 failed. batch_results.csv reports each sentence's status.
5. **Batch draft script**: DONE — scripts/batch_draft.py created and executed against real Ollama; saves draft_json and failure_reason to batch_results.csv. Does NOT write expected answers.

### Code Cleanliness
- No `inside_company` references remain in app.py or extract.py (only a comment in extract.py explaining it's not used).
- data/impact_probes/R999.json cleaned of inside_company attrs.
- evaluator.py unchanged (per constraint).
