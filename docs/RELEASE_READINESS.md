# Release-readiness report: SCAR v0.1.0

Status as of 2026-11-29, branch `feature/scar-initial-implementation`. **Not released; not merged.**

## Ready
| Area | Evidence |
|---|---|
| Installable package and CLI | `pip install -e .`; fresh-venv install test passes; CLI smoke test runs in CI |
| Offline benchmark | 20 datasets × 5 detectors + ablation, sensitivity and stress, all executed (`results/benchmark/`) |
| Tests | Local: 101 passed / 0 failed / 0 skipped, 90 % coverage. CI: 3 jobs green (run 46283906674) |
| Snowflake mode | setup, load, 7/7 contracts, SQL/Python parity, 6/6 ACCOUNT_USAGE views; 0.0258 actual credits |
| Dashboard | validated render; 11 genuine screenshots with 0 exceptions |
| Documentation | README, docs/*, SECURITY, CONTRIBUTING, CHANGELOG, CITATION.cff |
| Manuscript | `manuscript/SCAR_SoftwareX_manuscript.md` (draft, about 2,260 words in sections 1–5) |

## Required before a public release or submission
1. **IP and licence approval** for Apache-2.0, then fill the copyright line in `LICENSE`; update `NOTICE`.
2. **Author metadata**: names, affiliations, ORCID, support e-mail (CITATION.cff, manuscript C9, CRediT,
   competing interests).
3. **Make the repository public** (owner decision) and archive the release (e.g. a Zenodo DOI) for code
   metadata C2/C3.
4. **Verify the SoftwareX Guide for Authors and template** live. They could not be fetched here
   (HTTP 403). Check word and figure limits, the metadata table version and the AI-disclosure wording.
   Convert to the official LaTeX/Word template.
5. **Verify every reference** (DOIs, pages, URLs). They were written from the authoring tool's knowledge
   and Snowflake documentation search, and have not been checked against publisher records.
6. **Decided for v0.1.0:** Retain the evaluated defaults for CAHD's materiality and cost gates.
   Disabling the materiality gate changed mean hour-level F1 from 0.483 to 0.488 on the primary
   profile and from 0.521 to 0.516 on the alternative profile. The cost-gate ablation showed no
   measurable effect. Retaining the defaults keeps the release configuration aligned with the
   reproduced benchmark. See the CAHD ablation in `docs/RESULTS_AND_DISCUSSION.md`.
7. Consider adding stronger baselines (STL-based, tuned or per-warehouse Isolation Forest, Snowflake
   ML anomaly detection) before making comparative claims.
8. Optional: an evaluation on real, labelled incidents. This is not possible on the research account,
   which used about 1.94 credits in 14 days.
9. Review and merge the pull request (not merged automatically). Tag `v0.1.0`.
10. Optional cleanup: drop `SCAR_RESEARCH_DB` / `SCAR_RESEARCH_WH` with `sql/setup/99_teardown.sql` when
    no longer needed. They are left in place, with the warehouse suspended, for reproducibility.

## Known limitations carried into v0.1.0
See `docs/LIMITATIONS.md`. Most important: synthetic-only evaluation, low incident precision for all
detectors, RCA failures for concurrency spikes and workload growth, and post-hoc design choices on
seed 42.
