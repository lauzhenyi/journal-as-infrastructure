# Analyses added during revision

Run the programs from the project root. The code for these analyses is in this directory, including the R functions and C++ routines called by individual estimators. The programs read the prepared data and model outputs from stages 01–06. They write revision results under `revision/analysis/`. Start with a working copy of the prepared data because the complete pair builder replaces the earlier pair panel.

## Inputs and software

Use the February 3, 2026 OpenAlex snapshot, the prepared six-field DuckDB database, annual SCImago journal ranks, and the original SPECTER2 vectors. The earlier stages produce the panels in `results/direct_outcome_gap/` and `results/cumulative_handoff/`. The original storage paths for the database, OpenAlex Parquet files, and SCImago files appear in the Python data builders. Set those paths to the local copies before running the builders. The PubMed and arXiv harvesters require network access. Reproducing the historical arXiv sample requires the archived September 20, 2026 hep-th harvest.

The programs use Python with DuckDB, NumPy, pandas, PyArrow, SciPy, scikit-learn, joblib, threadpoolctl and Numba. Completing SPECTER2 coverage uses PyTorch with MPS and locally cached Hugging Face models, Transformers and Adapters. R estimation uses arrow, data.table, fixest, dplyr, jsonlite, survival, splines and Rcpp. The exact conditional logit requires a C++ toolchain. Several pair models use tens of millions of observations.

## Build the shared inputs

In the commands below, set `code` to the directory containing this file. Use `code=07_revision` in a checkout of this repository. Numeric prefixes identify the original programs and do not always represent dependency order.

```sh
code=07_revision
mkdir -p revision/analysis/claim_audit
python3 "$code/07_01_build_journal_analysis_data.py"
python3 "$code/07_03_build_fine_text_taxonomies.py" --permutation-only
python3 "$code/build_full_pair_text_assignments.py"
python3 "$code/build_missing_pair_embeddings.py"
python3 "$code/build_pair_level_boundary_audit.py"
python3 "$code/07_02_build_journal_follow_on_metadata.py"
python3 "$code/07_07_build_journal_sensitivity_panels.py"
```

Stage 01 constructs the focal families and opportunities. Stage 03 fits the text projection and the 2,500 clusters used for the permutation tests. The next two builders extend text labels and vectors to eligible follow-ons. The pair builder constructs ordered pairs and joins their covariates. Stages 02 and 07 then use those pairs to construct metadata, later outcomes and sensitivity panels. The separate `build_text_taxonomy_circularity_audit.py` contains the full-source implementation of the earlier 256-cluster classification.

## Analysis by manuscript section

| Section | Programs and order |
| --- | --- |
| Appendices A–B. Coverage and publication types | Run 07_09, then 07_10. Run `07_11_estimate_publication_type_samples.R core` and `medicine` as separate calls. `build_pubmed_main_panels.py` rebuilds the main subfield-year and author–institution panels and calls the pooled PubMed estimator. Stage 12 summarizes publication types, large families and agreement among classifications after the PubMed and within-field taxonomy files are available. |
| Appendices C–D. Text classifications and field heterogeneity | Run 07_27, then `07_06_run_taxonomy_model_batches.py connection`. These fit within-field clusters and estimate matched models through stages 28 and 05. Stage 05 computes the wild-score intervals. Run 07_26 for field composition and leave-one-field-out estimates. Run 07_29 separately with `topic` and `author` for the seed sensitivity. `claim_audit/estimate_field_heterogeneity.R` tests equality of the six field slopes. |
| Appendices D–E. Selection, similarity and journal prestige | Stage 08 estimates source, publisher, field and timing sensitivities. The three `run_*.R` files estimate direct-pair PPML, shared-author exclusions and selection by similarity. Stage 13 fits the journal-pair specifications. Stages 20 and 30 estimate status contrasts. For Table S8a, use the separate Eq. 33 program below. |
| Appendix E. Prior posting on arXiv | Run `arxiv/harvest_arxiv_oai.py`, `arxiv/parse_arxiv_raw.py` and `arxiv/match_arxiv_openalex_doi.py` in order, with the same `--data-root`. With the archived parsed harvest, start at the DOI match. Run 07_32 and 07_33 for the absolute gap and relative rate comparison. |
| Appendices F–G. Exposure timing and within-subfield changes | Stage 15 estimates timing and common-sample comparisons. In `claim_audit/`, run `build_follow_on_leaveout.py` and `build_follow_on_focal_topic.py` before `estimate_follow_on_leaveout.R`. `estimate_timing_sensitivity.R`, `estimate_horizon_trends.R` and `estimate_unresolved_contrasts.R` produce the cohort, horizon and lead comparisons. |
| Appendix H. Model specification and inference | In `claim_audit/`, the common-sample estimator takes `pairs primary`, `pairs similarity`, `pairs author`, `pairs dyad`, or `publishers`. The main dyad analysis uses `export_topic_year_scores.R UNIVERSE SCORE_PATH`, then `build_main_pair_sensitivities.py UNIVERSE --scores SCORE_PATH`, then `estimate_main_pair_sensitivities.R UNIVERSE`. Use `full` or `scimago` where supported. Stage 18 and `estimate_pair_inference_and_strata.R inference UNIVERSE` estimate alternative covariance matrices. The exact conditional model uses `estimate_pair_conditional_logit.R --compact-exact` and its accompanying C++ source. |
| Appendices I–J. Family size, timing and later uptake | Use `claim_audit/estimate_family_size_sensitivity.R`. For the same-date analysis, run `build_same_date_counts.py` before `estimate_same_date_sensitivity.R`. For families whose early and late papers share no journal, run `build_later_uptake_context.py` before `estimate_later_uptake_sensitivity.R`. Both pairs of scripts are in `claim_audit/`. Run stage 06 with `uptake` for the matched taxonomy estimates from stage 19. |
| Appendix K. Joint models | Stage 04 of the repository provides the three models and their 300 bootstrap estimates. Run `summarize_joint_uptake_per_doubling.R` to apply the doubling transformation to each pooled coefficient and each bootstrap draw for Table S13. |
| Appendix M. Separate citation rates | Run 07_35 after the matched panels from stage 28. It estimates changes in within- and across-journal rates and resamples subfields 999 times. |

### Journal prestige and the permutation tests

```sh
Rscript "$code/claim_audit/estimate_pair_similarity_interactions.R" --controls-only
Rscript "$code/claim_audit/estimate_pair_sjr_levels.R"
python3 "$code/07_16_build_fine_cluster_permutations.py"
Rscript "$code/07_17_estimate_fine_cluster_permutations.R"
Rscript "$code/claim_audit/estimate_main_permutation_reference.R"
python3 "$code/claim_audit/estimate_fine_permutation_level.py"
```

The Table S8a program fits Eq. 33 twice to the same Full OpenAlex opportunities with annual SJR available for both journals. The second fit adds the two journal-specific log SJR values. Stage 16 shuffles journal labels within text clusters and publication years and calculates the absolute gap for Fig. 4d and Fig. S26. Stage 17 fits the main PPML model to the counts from each shuffle for Fig. S27.

### Later uptake

The existing `04_later_citations/04_01_build_later_citation_panels.py` identifies distinct later papers within each focal family and journal category. Its `cumulative_handoff_late_citer_status_six` table counts those eligible to cite an early paper and those that actually do so. The subfield-year panel sums those counts separately within and across journals. Stages 04_02–04_04 use these outcomes, the eligible later-paper count as the exposure for the boundary-specific models, and eligible pairs per later paper as a covariate. For the joint-model conversion, run:

```sh
Rscript "$code/summarize_joint_uptake_per_doubling.R"
```
