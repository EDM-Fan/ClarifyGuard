# ClarifyGuard (v1 prototype)

## Run (from this folder)
    python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
    pip install -e .
    pytest
    python -m clarifyguard.experiment          # offline: B1, B3, B5
    python -m clarifyguard.clarify R001        # interactive questions
    streamlit run app.py                      # Streamlit app (interactive GUI)

With a model: copy `.env.example` to `.env`, fill it in, then
`python -m clarifyguard.experiment --llm --runs 3` (B1-B5), or
`python -m clarifyguard.extract R002 healthcare "text"` to draft a scenario.

## Assumptions to confirm
- Healthcare domain; default deny; deny overrides; missing attribute = False.
- Ambiguities are boolean: a rule on/off, or an attribute required or not.
- Base policy takes the place of "neutral defaults" and is human-reviewed.
- Allow-expanding is measured against the current policy.
- B4 is an adaptation: 5 sampled policies, rank by field disagreement.

## Method issue to resolve
One-field toggling misses interactions. In R001 emergency access scores D=0 until
"assigned patients only" is answered. Re-ranking catches it here, but B5 stops at
D=0, so an interaction hidden behind two zero scores would be missed.

## Not yet built
Ambiguity-detection recall, probe coverage, retry counts, confidence intervals,
Langfuse, Instructor/Outlines, Streamlit.

R001 is a made-up example written to exercise the code. Its results are not evidence.
