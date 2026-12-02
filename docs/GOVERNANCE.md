# Governance

Phase 1 adds the verbatim MEPS data use agreement text; Phase 6 adds the rest.

Rules already in force (see PLAN.md §3 and §8):
- No person-level linkage of MEPS to any external data; no re-identification attempts.
- `data/` is gitignored; raw data is downloaded by scripts.
- Only aggregated outputs leave `data/`: ≥ 11 unweighted persons per cell; AHRQ reliability rules (n ≥ 100, RSE ≤ 30%) for published weighted estimates.
- Models support *who to offer help to first*. They are never used to deny or restrict access to support.
