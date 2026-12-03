# Revision analysis source code

Run all commands from the project root. The [public analysis guide](https://github.com/lauzhenyi/journal-as-infrastructure/tree/main/07_revision) gives the dependency order for the released analysis programs. In this checkout set `code=source_code/07_revision` when following its commands. Item numbers below follow the 32 rows of the Analysis table in the revision response. Stage numbers 07_04 and 07_23 were retired during the revision; the remaining stages were not renumbered, so the gaps are intentional. The results report is `revision/revision_results.pdf`; numerical outputs remain in `revision/analysis/`.

| Script | Response item |
| --- | --- |
| `07_01_build_journal_analysis_data.py` | Shared data |
| `07_02_build_journal_follow_on_metadata.py` | Shared metadata |
| `07_03_build_fine_text_taxonomies.py` | Shared text projection and permutation assignment |
| `07_05_estimate_taxonomy_comparisons.R` | 1, 29 |
| `07_06_run_taxonomy_model_batches.py` | 1, 26, 29 |
| `07_07_build_journal_sensitivity_panels.py` | 3, 7, 11, 13, 27 |
| `07_08_estimate_journal_sensitivities.R` | 3, 7, 11, 12, 13, 27 |
| `07_09_build_core_publication_panel.py` | 4 |
| `07_10_fetch_pubmed_publication_types.py` | 5 |
| `07_11_estimate_publication_type_samples.R` | 4, 5 |
| `07_12_summarize_journal_sample_diagnostics.py` | 2, 5, 27 |
| `07_13_estimate_journal_pair_structure.R` | 6, 15, 16, 17, 18, 19, 22, 23 |
| `07_14_audit_preprint_metadata.py` | 9, audit of the original OpenAlex extract |
| `07_15_estimate_journal_timing.R` | 10, 14, 25 |
| `07_16_build_fine_cluster_permutations.py` | 20, 21 |
| `07_17_estimate_fine_cluster_permutations.R` | 20 |
| `07_18_estimate_dyadic_inference.R` | Superseded for 23; its output (`dyadic_inference_results.csv`, 260,027 observations) is not the source of the reported numbers |
| `07_19_estimate_later_uptake_taxonomies.R` | 26 |
| `07_20_estimate_journal_prestige_gradients.R` | 31 |
| `07_21_render_journal_analysis_figures.py` | Figures |
| `07_22_validate_journal_analysis.py` | Output and source validation |
| `07_25_assemble_manuscript_revision_figures.py` | Assemble taxonomy figures and append the existing family-size plot as Figure S8 panel d |
| `07_26_estimate_text_taxonomy_field_composition.R` | Field-specific and leave-one-field-out models for Figure S2b |
| `07_27_build_within_field_taxonomies.py` | Fit clusters separately in each field at the OpenAlex topic count and twice that count |
| `07_28_estimate_within_field_taxonomies.py` | Build matched panels and estimate the taxonomy comparisons |
| `07_29_estimate_clustering_seed_sensitivity.py` | Fit both models across 30 clustering seeds on fixed samples in Full OpenAlex |
| `07_30_estimate_journal_pair_sjr_sensitivity.R` | 6, directed SJR differences with the original direct-pair baseline |
| `arxiv/` | 9, harvest metadata, parse version histories, and match journal articles by DOI |
| `07_32_build_arxiv_preprint_samples.py` | 9, join arXiv to the Physics citation opportunities |
| `07_33_estimate_arxiv_preprint_sensitivity.R` | 9, adjusted relative and absolute citation-rate comparisons |
| `source_code/07_revision/07_16_build_fine_cluster_permutations.py` | 21, original focal-family LPM under fine-cluster shuffles |
| `source_code/07_revision/claim_audit/estimate_common_sample_models.R` | 24, citing-author comparison |
| `source_code/07_revision/claim_audit/estimate_pair_similarity_interactions.R` | 16, interactions of all three similarity controls in the original paper-pair model |
| `source_code/07_revision/claim_audit/estimate_similarity_selection_translation.R` | 17, 18, within-topic selection and the original-model similarity gradient |
| `source_code/07_revision/claim_audit/estimate_main_permutation_reference.R` | 20, the main PPML specification for the slope statistic |
| `source_code/07_revision/claim_audit/calculate_fine_cluster_permutation_statistics.py` | 20, 21, wrapper that runs stage 16 to write `fine_cluster_permutation_statistics.csv` |
| `source_code/07_revision/claim_audit/estimate_fine_permutation_level.R` | 21, wrapper that runs `estimate_fine_permutation_level.py --observed-only` and writes `fine_permutation_level_reference.csv` |
| `source_code/07_revision/claim_audit/estimate_fine_permutation_level.py --observed-only` | 21, original focal-family LPM coefficient and confidence interval |
| `source_code/07_revision/claim_audit/estimate_pair_inference_and_strata.R inference UNIVERSE` | 23, direct-pair topic-only and topic plus shared-article (dyadic) intervals in `pair_inference_UNIVERSE.csv`; the `four_way` row is not reported (see the comment in the script) |
| `source_code/07_revision/claim_audit/estimate_main_dyadic_covariance.py` (via `export_topic_year_scores.R` and `build_main_pair_sensitivities.py --scores`) | 23, topic and shared-article covariance for the main topic-year slope in `main_dyadic_inference_UNIVERSE.csv` |
| `source_code/07_revision/claim_audit/estimate_matched_rate_components.R` | Archived separate OLS rate regressions; these do not decompose the main CJR coefficient |
| `source_code/07_revision/render_revision_mechanisms.py` | Matplotlib renderer for items 16-18, 20 and 21. The manuscript's Figures S15 (item 17), S26 (item 21) and S27 (item 20) are its outputs; stage 34 renders the other current Analysis figures |
| `07_34_render_analysis_figures.R` | Reproduce the current plotted estimates and numeric interval labels from retained CSV results; preserve the dense 30-seed figure |
| `07_35_estimate_citation_rate_components.R` | 28, estimate changes in both citation rates with the same models under both classifications |
| `source_code/07_revision/claim_audit/estimate_pair_similarity_interactions.R --controls-only` | 15, compare the main specification with and without the original paper-pair controls |
| `source_code/07_revision/claim_audit/estimate_pair_conditional_logit.R` | 30, exact conditional logit and focal-topic clustered intervals |
| `source_code/07_revision/build_revision_results.py` | Assemble the results PDF |

## Execution

The response-item column maps the numbered files to the requested tasks. Run the following sequence to satisfy shared-data dependencies.

```bash
python3 source_code/07_revision/07_01_build_journal_analysis_data.py
python3 source_code/07_revision/07_02_build_journal_follow_on_metadata.py
python3 source_code/07_revision/07_03_build_fine_text_taxonomies.py
python3 source_code/07_revision/07_27_build_within_field_taxonomies.py
python3 source_code/07_revision/07_06_run_taxonomy_model_batches.py connection
python3 source_code/07_revision/07_07_build_journal_sensitivity_panels.py
Rscript source_code/07_revision/07_08_estimate_journal_sensitivities.R
python3 source_code/07_revision/07_09_build_core_publication_panel.py
python3 source_code/07_revision/07_10_fetch_pubmed_publication_types.py
Rscript source_code/07_revision/07_11_estimate_publication_type_samples.R core
Rscript source_code/07_revision/07_11_estimate_publication_type_samples.R medicine
Rscript source_code/07_revision/07_13_estimate_journal_pair_structure.R
python3 source_code/07_revision/07_14_audit_preprint_metadata.py
Rscript source_code/07_revision/07_15_estimate_journal_timing.R
python3 source_code/07_revision/claim_audit/calculate_fine_cluster_permutation_statistics.py
Rscript source_code/07_revision/07_17_estimate_fine_cluster_permutations.R
Rscript source_code/07_revision/claim_audit/estimate_main_permutation_reference.R
Rscript source_code/07_revision/claim_audit/estimate_fine_permutation_level.R
python3 source_code/07_revision/claim_audit/estimate_fine_permutation_level.py
Rscript source_code/07_revision/claim_audit/estimate_pair_inference_and_strata.R inference full
Rscript source_code/07_revision/claim_audit/estimate_pair_inference_and_strata.R inference scimago
python3 source_code/07_revision/07_06_run_taxonomy_model_batches.py uptake
Rscript source_code/07_revision/07_20_estimate_journal_prestige_gradients.R
Rscript source_code/07_revision/07_30_estimate_journal_pair_sjr_sensitivity.R
Rscript source_code/07_revision/claim_audit/estimate_pair_similarity_interactions.R
Rscript source_code/07_revision/claim_audit/estimate_similarity_selection_translation.R
Rscript source_code/07_revision/claim_audit/estimate_pair_conditional_logit.R
python3 source_code/07_revision/arxiv/match_arxiv_openalex_doi.py
python3 source_code/07_revision/07_32_build_arxiv_preprint_samples.py
Rscript source_code/07_revision/07_33_estimate_arxiv_preprint_sensitivity.R
python3 source_code/07_revision/07_12_summarize_journal_sample_diagnostics.py
python3 source_code/07_revision/07_21_render_journal_analysis_figures.py
Rscript source_code/07_revision/07_26_estimate_text_taxonomy_field_composition.R
python3 source_code/07_revision/07_25_assemble_manuscript_revision_figures.py
python3 source_code/07_revision/07_22_validate_journal_analysis.py
```

Figure S23 compares the main subfield-year specification with and without the original paper-pair controls on the same opportunities. The estimator uses the full prepared pair data and the main subfield-year panel. It writes `pair_aligned_controls.csv` in `revision/analysis/claim_audit/`.

```bash
Rscript source_code/07_revision/claim_audit/estimate_pair_similarity_interactions.R --controls-only
Rscript source_code/07_revision/07_34_render_analysis_figures.R --items=15
python3 source_code/07_revision/07_25_assemble_manuscript_revision_figures.py --cjr-comparisons-only
```

Figure S7 reads the retained Full OpenAlex results in `seed_sensitivity_results.csv`. To regenerate
it, run the following after building the shared text projection and
the within-field taxonomies with stages 03 and 27. The author model
also uses the initial k=1,302 assignments to define its common sample.

```bash
seed_results=revision/analysis/within_field_taxonomy/seed_sensitivity_results.csv
python3 source_code/07_revision/07_29_estimate_clustering_seed_sensitivity.py topic > "$seed_results"
python3 source_code/07_revision/07_29_estimate_clustering_seed_sensitivity.py author | tail -n +2 >> "$seed_results"
Rscript source_code/07_revision/07_34_render_analysis_figures.R --items=01
```

Figure S30 uses the main subfield-year panel from stage 03 and the matched
OpenAlex and text topic-year panels at 1,302 clusters, seed 17, from stage 28.
Run these commands to estimate the two citation rates, render the figure, and
copy it into the manuscript:

```bash
Rscript source_code/07_revision/07_35_estimate_citation_rate_components.R
Rscript source_code/07_revision/07_34_render_analysis_figures.R --items=28
python3 source_code/07_revision/07_25_assemble_manuscript_revision_figures.py --citation-rate-components-only
```

The first command writes `revision/analysis/citation_rate_components.csv`.
It refits the CJR model and the model for total citations in each of 999
bootstrap draws by topic. The figure shows the estimates with and without
separate subfield trends in the model for total citations.

### Item 23: dyadic and multiway inference

The reported item-23 intervals come from the claim-audit scripts, not from
stage 18. For the direct-pair model run
`claim_audit/estimate_pair_inference_and_strata.R inference full` (and
`scimago`); it writes `revision/analysis/claim_audit/pair_inference_UNIVERSE.csv`.
The reported rows are `topic` (focal-topic clustering) and `topic_and_dyadic`
(focal topic plus shared-article dependence, computed in the script). The
`four_way` row uses fixest's `vcov(~focal_topic_id + focal_work_id + dyad +
later_work_id)`, which with this variable order effectively drops the topic
dimension; it is not reported. For the main topic-year slope run
`claim_audit/export_topic_year_scores.R UNIVERSE SCORE_PATH` and then
`claim_audit/build_main_pair_sensitivities.py UNIVERSE --scores SCORE_PATH`,
which calls `estimate_main_dyadic_covariance.py` and writes
`main_dyadic_inference_UNIVERSE.csv`. Stage 18 is retained for provenance only.

## Inputs and outputs

The original prepared DuckDB is read-only at `/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb`. The foundation builder accepts `JOURNAL_STRUCTURE_DATABASE`. Other builders retain the volume paths shown in their source. OpenAlex Parquet inputs and annual SCImago files must be available at the paths used by stages 01-06.

Derived DuckDB and Parquet data, text classifications, and PubMed metadata are in `revision/analysis/data/`. Numerical CSV files are in `revision/analysis/`, execution logs in `logs/`, and two static figures in `figures/`. `validation.json` contains reconciliation and convergence checks. `provenance.json` retains the original estimation provenance.

### arXiv preprint availability (item 9)

The three scripts in `arxiv/` are adapted from `core_peripheral/arxiv_attempt_stage`.
The analysis uses the September 20, 2026 `physics:hep-th` OAI-PMH harvest on
`/Volumes/Extreme SSD/arxiv_attempt_stage_20260920`. Its 143 `arXivRaw` XML batches
contain 185,723 records. The pipeline uses those metadata and the February 3,
2026 OpenAlex extract. It does not require the v1 sources or PDFs.

To retrieve and parse a fresh copy, choose a new writable directory and pass it to
both commands. To reproduce the reported numbers, use the archived `raw/` and
`processed/` directories from the September harvest. The DOI script defaults to
the archived SSD root and reads `processed/physics_hep-th/batch_*.parquet`.

```bash
python3 source_code/07_revision/arxiv/harvest_arxiv_oai.py --data-root /path/to/arxiv
python3 source_code/07_revision/arxiv/parse_arxiv_raw.py --data-root /path/to/arxiv
python3 source_code/07_revision/arxiv/match_arxiv_openalex_doi.py --data-root /path/to/arxiv
python3 source_code/07_revision/07_32_build_arxiv_preprint_samples.py
Rscript source_code/07_revision/07_33_estimate_arxiv_preprint_sensitivity.R
```

The harvester requests `ListRecords` with `metadataPrefix=arXivRaw`, follows
resumption tokens, and stores raw responses and SHA-256 hashes. The parser uses
the first version timestamp to check record chronology. The match stage uses
the entire archived `hep-th` harvest, including postings outside the 2015–2019
v1 cohort used in `core_peripheral`. It matches non-arXiv DOIs to published
journal works in `analytic_work/`. `--openalex-root` can override that input.

Stage 32 drops ambiguous links in either direction and records whose IDs and v1
dates imply incompatible announcement months. The first four digits of the
arXiv ID give the announcement year and month, including pre-2007 IDs after
the slash. A posting is classified as available if its announcement month
precedes the later article's publication month. Same-month matches are left
out of the comparison. The reference group includes later announcements and
papers without a verified `hep-th` match, which may have preprints elsewhere.
Stage 32 rebuilds the Full OpenAlex Physics opportunities from the family
members and citation links, reconciles them with the original topic-year panel,
and joins the same exposure to the existing direct-pair sample (stage 05_08).

Stage 33 fits the preprint-by-same-journal interaction using the revised pair
controls and fixed effects from stages 07_08 and 07_13. It clusters standard
errors by focal topic and both paper IDs. PPML estimates the relative
difference in CJR. A linear model on the same estimation sample gives the
difference in the same-journal advantage in percentage points. The script
also checks SCImago, the original controls, an aligned publication period,
and earlier cutoffs when the later article also has a verified posting.
The two output tables are `arxiv_preprint_rates.csv` and
`arxiv_preprint_models.csv` in `revision/analysis/`.

Stage 25 updates Figures S1, S6, and S7 and records their sources in
`revision/manuscript_figures/figure_manifest.csv`. Figure S6 compares
OpenAlex topics with text clusters in Full OpenAlex. The field-specific
and leave-one-field-out estimates use seed 17 at the OpenAlex topic count.
Figure S7 reports 30 seeds at 1,302 clusters for both Full OpenAlex models.
The matched taxonomies in Figure S6 and the bootstrap in Figure S8 use
Full OpenAlex. The separate journal-source comparison in Figure S1 uses
the text classification at 1,302 clusters and seed 17.
The current manuscript source is `revision/manuscript_revision/main.tex`.

Stage 27 sets each field's cluster count to its distinct OpenAlex topic
count in the Full OpenAlex main panel and doubles that count for the
second comparison. The six field counts sum to 1,302 and 2,604. Both
configurations use seeds 17, 29 and 43. Stages 27-28 write their outputs to
`revision/analysis/within_field_taxonomy/`. Both taxonomies use a common
source-article population for exposure, a common focal-family sample for
citation outcomes, and field-year-by-boundary fixed effects.

To rebuild the PDF from the retained estimates and the SJR figure, run
`python3 source_code/07_revision/build_revision_results.py` with pandas, NumPy, Matplotlib,
ReportLab and pypdf installed. The report includes the data and code for the
permutation statistics in items 20 and 21 as PDF attachments. To recompute
them after stage 16, run
`python3 source_code/07_revision/07_16_build_fine_cluster_permutations.py`.
The older PDF update scripts were written for the previous report layout.

Stage 21 accepts `--taxonomy-only` to render just the taxonomy comparison. The k=2,500
assignment from stage 03 supports the separate permutation analysis in
stages 16-17. Run stage 03 with `--permutation-only` and extend the labels with `build_full_pair_text_assignments.py` before stage 16.

The main researcher-level comparison groups focal papers by corresponding author and institution. The separate citing-author comparison is in the claim audit. The optional sparse-field extension was not estimated. The original uncorrected logit source remains in `05_robustness_checks/05_11_estimate_pair_odds_models.R`; no such estimates enter this revision report.

The code uses Python (DuckDB, NumPy, pandas, PyArrow, scikit-learn, SciPy, Matplotlib) and R (arrow, data.table, fixest, splines, dplyr). PubMed retrieval requires network access. The analysis programs and their helper code are contained in this directory.

## Current Analysis figures

Run from the project root:

```bash
Rscript source_code/07_revision/07_34_render_analysis_figures.R
```

The default command updates only figures 10–14, 26, and 29, which needed
numeric labels. It writes the existing `revision/figures/item_XX.pdf` and
`item_XX.png` paths. It does not alter item 01 or the manuscript's dense
30-seed figure. Point estimates and interval limits are read from retained
CSV tables, rather than entered as numeric literals in the drawing code.
Comment 13 shows the mean correlation and range across ten splits; the
other numeric labels show point estimates and 95% confidence intervals.

To update the figures whose sample labels and model descriptions were
corrected, use `--items=08,12,15,16,17,18,19,21,22,23`. Figures displaying only
the full sample omit the redundant universe label. Comments 22 and 23
describe the two regressions by their observations and outcomes. Comment
23 holds each regression and its sample fixed and changes only the
standard errors, so its point estimates repeat while the intervals vary.

To regenerate all plotted numerical comparisons used in the current
Analysis, including the original comparisons and the permutation histogram:

```bash
Rscript source_code/07_revision/07_34_render_analysis_figures.R --all
```

Use `--output-dir=/path/to/directory` for a separate verification run and
`--audit=/path/to/values.csv` to inspect every plotted number and its source
table. These options do not create additional outputs unless requested.
The renderer requires R with Cairo graphics support and uses base R and
its standard `grid` package. It does not fit or introduce additional models.

There is no figure for comments 9, 20, 24, or 30 in this renderer. Comment 28
uses the plot of the two citation rates in Figure S30.


## Second-round revision analyses (2026-12-03)

Run each script from the project root. Paths to the archived DuckDB and the OpenAlex snapshot are set at the top of each script, and intermediate tables go to a scratch DuckDB. The build scripts (`build_*`, `count_*`) must run before the matching `estimate_*` script. `estimate_pair_within_subfield.R` takes the specification name as its argument and loads all 88 million pairs, so it needs a machine with about 90 GB of memory.

| Script | Purpose |
|---|---|
| `source_code/07_revision/claim_audit/main_model_helpers.R` | shared helpers for the second-round revision scripts |
| `source_code/07_revision/claim_audit/build_unbiased_effj.py` | R1 C13, unbiased concentration estimator of EffJ |
| `source_code/07_revision/claim_audit/estimate_unbiased_effj.R` | R1 C13, main subfield-year model with corrected EffJ (Appendix F) |
| `source_code/07_revision/claim_audit/estimate_pair_within_subfield.R` | R1 C15, paper-pair model within subfields and decomposition from the main specification (Appendix H, Table S10) |
| `source_code/07_revision/claim_audit/build_later_uptake_lineages.py` | R1 C24, rebuild of the later-uptake lineage panel |
| `source_code/07_revision/claim_audit/estimate_later_uptake_without_author_effects.R` | R1 C24, later uptake with and without corresponding-author FE (Appendix J) |
| `source_code/07_revision/claim_audit/classify_large_lineage_anchors.py` | R1 C27, anchor types of lineages with more than 47 follow-ons (Appendix I) |
| `source_code/07_revision/claim_audit/build_megajournal_exclusion_panel.py` | R1 C33, panel excluding 16 OA mega-journals (MDPI pipeline) |
| `source_code/07_revision/claim_audit/estimate_megajournal_exclusion.R` | R1 C33, main model without mega-journals (Appendix E) |
| `source_code/07_revision/claim_audit/check_similarity_shift_translation.py` | Appendix E similarity-gap translation check |
| `source_code/07_revision/claim_audit/export_main_model_kept_cells.R` | Table S1, cells kept by the main model |
| `source_code/07_revision/claim_audit/count_main_population.py` | Table S1, 2016-2023 citation-exchange population counts |

Other `claim_audit` scripts behind numbers reported in the manuscript:

| Script | Purpose |
|---|---|
| `source_code/07_revision/claim_audit/estimate_same_date_sensitivity.R` | same-date pairs kept as undirected opportunities (Results, robustness: -8.55%) |
| `source_code/07_revision/claim_audit/estimate_unresolved_contrasts.R` | EffJ measured at y+1 and after the early window (Results, timing: -3.60%) |
| `source_code/07_revision/claim_audit/estimate_horizon_trends.R` | one- to three-year estimates with subfield trends (Results, timing: -6.26%) |
| `source_code/07_revision/claim_audit/estimate_timing_sensitivity.R` | cohort, trend, and exposure-timing comparisons on common samples |
| `source_code/07_revision/claim_audit/estimate_follow_on_leaveout.R` | EffJ excluding each lineage's own follow-ons |
| `source_code/07_revision/claim_audit/estimate_family_size_sensitivity.R` | lineage-size limit and largest-1% exclusion |
| `source_code/07_revision/claim_audit/estimate_main_pair_sensitivities.R` | main model on reconstructed citation opportunities |
| `source_code/07_revision/claim_audit/estimate_pair_aggregates.R` | aggregate CJR model on the full panel and on direct-pair opportunities |
| `source_code/07_revision/claim_audit/estimate_pair_sjr_levels.R` | Eq. 33 with annual SJR for both journals |
| `source_code/07_revision/claim_audit/summarize_journal_pair_retention.py` | opportunities retained by journal-pair fixed effects (Appendix E, needs about 28 GB) |
