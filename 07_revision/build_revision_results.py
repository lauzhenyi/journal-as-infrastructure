#!/usr/bin/env python3
"""Build the results PDF in the order of the revision response's 32 Analysis rows."""

import argparse
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import Fit
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table, TableStyle

ROOT = Path.cwd()  # Run from the project root, as for the other stage 07 scripts.
REVISION = ROOT / "revision"
ANALYSIS = REVISION / "analysis"
TAXONOMY = ANALYSIS / "within_field_taxonomy"
WIDTH, HEIGHT = A4
MARGIN = 36
BODY_WIDTH = WIDTH - 2 * MARGIN
INK = colors.HexColor("#15191c")
GRAY = colors.HexColor("#45515a")
STYLES = {
    "title": ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=17.5, leading=21, textColor=INK),
    "heading": ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=11.3, leading=14, textColor=INK),
    "body": ParagraphStyle("body", fontName="Helvetica", fontSize=10.1, leading=13.6, textColor=INK),
    "source": ParagraphStyle("source", fontName="Helvetica", fontSize=8.1, leading=10.3, textColor=GRAY),
    "table": ParagraphStyle("table", fontName="Helvetica-Bold", fontSize=8.1, leading=9.5, alignment=TA_CENTER),
}


class Report:
    def __init__(self, writer, figures, sjr_figure):
        self.writer = writer
        self.figures = figures
        self.sjr_figure = sjr_figure
        self.items = []
        self.page = 0
        self.outlines = []

    def start_page(self):
        self.page += 1
        self.buffer = BytesIO()
        self.canvas = Canvas(self.buffer, pagesize=A4)
        self.placements = []
        self.top = MARGIN
        if self.page == 1:
            self.paragraph("JASIST revision analysis results", "title", after=6)
            self.paragraph(
                "The items follow the numbering in the Analysis table in the revision response. "
                "EffJ is the effective number of journals. The cross-journal connection ratio (CJR) "
                "is the across-journal citation rate divided by the within-journal rate. "
                "For the dispersion analyses, CJR estimates give the percent change when EffJ doubles. Brackets give 95% confidence "
                "intervals unless labeled otherwise. Data paths are relative to revision/analysis/.",
                after=10,
            )

    def paragraph(self, text, style="body", after=4):
        paragraph = Paragraph(escape(text), STYLES[style])
        _, height = paragraph.wrap(BODY_WIDTH, HEIGHT)
        self.top += height
        paragraph.drawOn(self.canvas, MARGIN, HEIGHT - self.top)
        self.top += after

    def item(self, number, title, *paragraphs):
        self.items.append(number)
        self.outlines.append((f"{number:02d} {title}", self.page - 1, HEIGHT - self.top))
        self.paragraph(f"{number:02d}  {title}", "heading", after=3)
        for paragraph in paragraphs:
            self.paragraph(paragraph)

    def sources(self, code=None, data=None):
        if code:
            self.paragraph(f"Code  {code}", "source", after=2)
        if data:
            self.paragraph(f"Data  {data}", "source", after=0)
        self.top += 9

    def table(self, headings, rows, widths):
        values = [[Paragraph(escape(label), STYLES["table"]) for label in headings], *rows]
        table = Table(values, colWidths=[BODY_WIDTH * w for w in widths], hAlign="LEFT")
        table.setStyle(TableStyle([
            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 8.25),
            ("ALIGN", (1, 1), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf0f4")),
            ("TOPPADDING", (0, 0), (-1, -1), 3.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#cfd7dd")),
        ]))
        _, height = table.wrap(BODY_WIDTH, HEIGHT)
        self.top += height
        table.drawOn(self.canvas, MARGIN, HEIGHT - self.top)
        self.top += 6

    def figure(self, filename, width=BODY_WIDTH):
        figure = PdfReader(self.figures / filename).pages[0]
        self.place_figure(figure, width)

    def place_figure(self, figure, width):
        scale = width / float(figure.mediabox.width)
        self.top += float(figure.mediabox.height) * scale
        placement = Transformation().scale(scale).translate((WIDTH - width) / 2, HEIGHT - self.top)
        self.placements.append((figure, placement))
        self.top += 6

    def finish_page(self):
        if self.top > HEIGHT - 38:
            raise ValueError(f"Page {self.page} overflows after item {self.items[-1]} at {self.top:.1f} pt.")
        self.canvas.setFont("Helvetica", 8.5)
        self.canvas.setFillColor(GRAY)
        self.canvas.drawRightString(WIDTH - MARGIN, 20, str(self.page))
        self.canvas.save()
        page = PdfReader(self.buffer).pages[0]
        for figure, placement in self.placements:
            page.merge_transformed_page(figure, placement)
        self.writer.add_page(page)


def interval(estimate, low, high):
    return f"{estimate:+.2f}% [{low:+.2f}, {high:+.2f}]"


def pair_results(name):
    return pd.read_csv(ANALYSIS / name)


def cjr_interval(row, column="effect_percent"):
    return f"{row[column]:+.2f}% [{row.confidence_low:+.2f}, {row.confidence_high:+.2f}]"


def write_taxonomy_page(report):
    report.start_page()
    report.item(
        1, "Independent topic classification",
        "We grouped articles by title and abstract within each of the six broad fields. We matched the OpenAlex "
        "topic count in each field (1,302 clusters in total) and also doubled it (2,604 clusters). "
        "Both classifications used the same eligible articles, focal-paper families, controls, and offset for "
        "citation opportunities. Fixed effects for topic or cluster and for broad field and year were separate "
        "for within- and across-journal pairs.",
        "In the matched Full OpenAlex comparison with 1,302 clusters (seed 17), CJR changed by -3.84% with text "
        "clusters and -8.50% with OpenAlex topics in the topic-year model. For families led by the same author "
        "at the same institution, the corresponding changes were -2.24% and -5.48%. The estimates also "
        "remained negative with 2,604 clusters.",
        "For the 30 seeds (101-130) at 1,302 clusters, the training articles and analysis sample were fixed "
        "within each Full OpenAlex model. The mean gives each seed equal weight. The 95% confidence "
        "interval uses the mean standard error as an upper bound because the fits reuse the same observations.",
    )
    seed_results = pd.read_csv(TAXONOMY / "seed_sensitivity_results.csv")
    seed_rows = []
    for design, label in [("topic", "Topic-year"), ("author", "Same author at the same institution")]:
        results = seed_results.query("design == @design")
        assert sorted(results.seed) == list(range(101, 131))
        mean = results.effect_percent.mean()
        log_half_width = (np.log1p(results.confidence_high / 100) -
                          np.log1p(results.confidence_low / 100)) / 2
        half_width = ((100 + results.effect_percent) * log_half_width).mean()
        seed_rows.append([
            label, interval(mean, mean - half_width, mean + half_width),
            f"{results.effect_percent.min():+.2f}% to {results.effect_percent.max():+.2f}%",
            f"{results.effect_percent.lt(0).sum()}/30", f"{results.confidence_high.lt(0).sum()}/30",
        ])
    report.table(["Model", "Mean [95% CI]", "Range across seeds", "Negative estimates", "95% CIs below zero"],
                 seed_rows, [.415, .19, .16, .105, .13])
    report.paragraph("The fixed samples in Full OpenAlex contained 4,092,551 focal-paper families in the "
                     "topic-year model and 693,453 groups in the model comparing families led by the "
                     "same author at the same institution.")
    report.sources("07_27 to 07_29", "within_field_taxonomy/matched_taxonomy_results.csv and seed_sensitivity_results.csv")
    report.figure("item_01.pdf", width=396)
    report.finish_page()


def write_report(report):
    write_taxonomy_page(report)

    report.start_page()
    report.item(
        2, "Text-cluster sizes and agreement with OpenAlex topics",
        "Cluster sizes use all 9,637,466 assigned articles. We measured agreement on the 240,000 articles used to fit "
        "the clusters. The normalized mutual information (NMI) values show that the classifications share some "
        "information about topics. The adjusted Rand index (ARI) shows limited agreement on which articles group together.",
    )
    agreement = pd.read_csv(TAXONOMY / "text_taxonomy_agreement.csv")
    size_columns = ["size_min", "size_p25", "size_median", "size_p75", "size_max"]
    agreement_rows = [
        [f"{int(row.k):,}", str(int(row.seed)), *[f"{row[c]:,.0f}" for c in size_columns],
         f"{row.normalized_mutual_information:.3f}", f"{row.adjusted_rand_index:.3f}"]
        for _, row in agreement.iterrows()
    ]
    report.table(["Clusters", "Seed", "Minimum", "25th percentile", "Median", "75th percentile", "Maximum", "NMI", "ARI"],
                 agreement_rows, [.11, .08, .11, .13, .11, .13, .13, .10, .10])
    report.sources("07_12 and 07_27", "within_field_taxonomy/text_taxonomy_agreement.csv and granularity_by_field.csv")
    report.item(
        3, "OpenAlex core sources",
        "We restricted focal and follow-on papers to OpenAlex core sources, rebuilt the citation opportunities, and "
        "recalculated EffJ. In the subfield-year model (20,002 rows), the estimate was -9.02% [-12.35, -5.56], "
        "close to the original -8.51%.",
    )
    report.figure("item_03.pdf")
    report.sources("07_07 and 07_08", "sensitivity_results.csv")
    report.item(
        4, "Core publications",
        "We also required English-language articles with recorded authors, at least one affiliation, and at least one "
        "reference. After rebuilding the citation opportunities and recalculating EffJ, the estimate was "
        "-9.11% [-12.55, -5.53] across 19,960 subfield-year model rows.",
    )
    report.figure("item_04.pdf")
    report.sources("07_09 and 07_11", "core_publication_results.csv")
    report.finish_page()

    report.start_page()
    report.item(
        5, "PubMed publication types",
        "We re-estimated both models in Figure 2b, applying the PubMed restrictions to Medicine. We first required "
        "a publication type for both follow-on papers and then excluded pairs containing a non-research publication.",
        "Both estimates pooled across the six fields stayed negative with confidence intervals below zero. Excluding "
        "non-research publications barely changed either estimate among pairs with both types recorded. In Medicine, "
        "requiring both types retained 1.00% of the original citation opportunities in the subfield-year model and "
        "0.31% in the comparison of families led by the same author at the same institution. Both Medicine intervals "
        "included zero once the sample was restricted.",
    )
    report.figure("item_05.pdf")
    report.sources("scripts/build_pubmed_main_panels.py and scripts/estimate_pooled_pubmed_publication_types.R",
                   "pubmed_pooled_type_results.csv")
    report.finish_page()

    report.start_page()
    pair_structure = pair_results("pair_structure_results.csv")
    full_structure = pair_structure.query("universe == 'full'").set_index("specification")
    sjr_pairs = pair_results("journal_pair_sjr_sensitivity.csv")
    sjr_publication = sjr_pairs.query("sjr_timing == 'Publication years'").set_index("specification")
    report.item(
        6, "Journal-pair fixed effects",
        "Ordered pairs distinguish the citing journal from the cited journal. The ordered specification "
        "retains 47,951,372 of 67,169,368 baseline observations (71.4%). Among cross-journal pairs, "
        "the citation rate is 11.47% for 42,794,402 retained observations and 0.84% for 19,181,305 "
        "excluded observations. The respective medians of EffJ are 61.9 and 95.5.",
        "Error bars show 95% confidence intervals clustered by the focal paper's OpenAlex topic.",
    )
    report.place_figure(PdfReader(REVISION / "figures" / "item_06.pdf").pages[0], width=380)
    report.paragraph(
        "We compared pairs with a SCImago Journal Rank for both journals in the follow-on papers' "
        f"publication years ({int(sjr_publication.iloc[0].observations):,} opportunities). The three "
        "estimates below use the same eligible pairs."
    )
    report.place_figure(PdfReader(report.sjr_figure).pages[0], width=485)
    report.sources("07_13 and 07_30", "journal_pair_sjr_sensitivity.csv")
    report.finish_page()

    report.start_page()
    mdpi = pair_results("sensitivity_results.csv").query("universe == 'full' and specification == 'exclude_mdpi'")
    assert len(mdpi) == 1
    report.item(
        7, "Excluding MDPI",
        f"The estimate was {cjr_interval(mdpi.iloc[0])} after excluding MDPI.",
    )
    report.figure("item_07.pdf")
    report.sources("07_07 and 07_08", "sensitivity_results.csv")
    report.item(
        8, "Whether the earlier follow-on paper shares the focal paper’s journal",
        "In the main subfield-year model on subfield-years represented in both groups, an EffJ doubling was "
        "associated with a 9.03% decline in CJR when the earlier follow-on appeared elsewhere and a 5.60% "
        "decline when it appeared in the focal journal.",
        "Excluding pairs with either follow-on in the focal journal gave a decline of 8.85% [5.32, 12.25] in "
        "Full OpenAlex and 10.21% [6.48, 13.80] in SCImago.",
    )
    report.sources("claim_audit/estimate_main_pair_sensitivities.R", "claim_audit/main_pair_sensitivities_full.csv and main_pair_sensitivities_scimago.csv")
    preprint_rates = pd.read_csv(ANALYSIS / "arxiv_preprint_rates.csv")
    physics_rates = preprint_rates.query("sample == 'Main Physics panel'")
    early = physics_rates.query("comparison == 'Earlier month'").set_index("same_journal")
    comparison = physics_rates[physics_rates.comparison.isin(["Later month", "No linked hep-th posting"])]
    comparison = comparison.groupby("same_journal")[["citations", "opportunities"]].sum()
    comparison_rate = comparison.citations / comparison.opportunities
    arxiv_models = pd.read_csv(ANALYSIS / "arxiv_preprint_models.csv")
    full_arxiv = arxiv_models.query("universe == 'full' and specification == 'Journal cutoff'").set_index("scale")
    relative = full_arxiv.loc["Percent difference in CJR"]
    absolute = full_arxiv.loc["Change in same-journal advantage (percentage points)"]
    report.item(
        9, "Preprint availability and same-journal citations",
        "If readers find related work by following journals, the same-journal citation gap should narrow "
        "when the earlier paper is already on arXiv. We matched journal articles by DOI to arXiv preprints in "
        "high-energy physics theory and checked whether they were public before the citing article’s publication month.",
    )
    report.table(
        ["Earlier paper", "Citation opportunities", "Same-journal rate", "Cross-journal rate", "CJR", "Gap (pp)"],
        [[label, f"{int(n):,}", f"{rates[1]:.1%}", f"{rates[0]:.1%}",
          f"{rates[0] / rates[1]:.3f}", f"{100 * (rates[1] - rates[0]):.1f}"]
         for label, n, rates in [
             ("Preprint already public", early.opportunities.sum(), early.rate),
             ("No earlier preprint verified", comparison.opportunities.sum(), comparison_rate),
         ]],
        [.28, .16, .17, .17, .10, .12],
    )
    report.paragraph(
        f"The models used {int(relative.observations):,} pairs. We accounted for the focal paper both articles "
        "cited, the later article’s publication year, text similarity, time between publication dates, and shared "
        "authors, institutions, and countries. We let the same-journal advantage vary by focal topic, year, "
        "and journal dispersion."
    )
    report.paragraph(
        "In this high-energy physics sample, we found no evidence that arXiv availability changed the gap "
        "between same-journal and cross-journal citation rates. "
        f"The estimated difference in the gap was {absolute.estimate:+.1f} percentage points "
        f"[{absolute.confidence_low:+.1f}, {absolute.confidence_high:+.1f}]. CJR was estimated to be {relative.estimate:.1f}% higher "
        f"[{relative.confidence_low:+.1f}, {relative.confidence_high:+.1f}]."
    )
    report.paragraph(
        "The comparison group can include articles with preprints outside the collection or without a DOI match.",
        "source", after=3,
    )
    report.sources("07_32, 07_33, and 07_revision/arxiv/", "arxiv_preprint_rates.csv and arxiv_preprint_models.csv")
    report.finish_page()

    report.start_page()
    report.item(
        10, "EffJ after the follow-on publication window",
        "For focal papers published in year t, CJR uses citations from later to earlier follow-on papers "
        "published in t through t+2. We fit the Poisson regression of citation counts summed by subfield and year with EffJ at t and at one "
        "later year, using the log number of eligible pairs as the offset. Across-journal status interacted "
        "with log EffJ and the focal-year log article count, largest-journal share, open-access share, mean log "
        "authors, and mean log SJR.",
        "For a doubling of later EffJ with focal-year EffJ held fixed, the Full OpenAlex estimates were -2.37% "
        "[-4.89, +0.23] at t+3, -2.35% [-5.41, +0.80] at t+4, and +0.23% [-3.67, +4.29] at t+5. On the same "
        "focal cohorts, when the leads entered jointly, the t+1 estimates were -3.60% [-6.71, -0.39] in Full OpenAlex and "
        "-4.35% [-7.74, -0.84] in SCImago. The t+3 through t+5 intervals included zero.",
    )
    report.sources("07_15 and claim_audit/estimate_unresolved_contrasts.R", "temporal_results.csv and claim_audit/placebo_lead_contrasts.csv")
    report.item(
        11, "EffJ calculated without the focal paper’s own follow-ons",
        "We recalculated EffJ after removing follow-on papers that contributed to their focal paper's subfield-year "
        "journal counts. On the same sample, the CJR estimate changed from -4.25% [-6.96, -1.47] to "
        "-3.84% [-6.56, -1.04]. The negative association persisted after this exclusion.",
    )
    report.sources("07_07 and 07_08", "sensitivity_results.csv and leaveout_exposure_summary.csv")
    report.finish_page()

    report.start_page()
    report.item(
        12, "EffJ in follow-on papers’ own topic-years",
        "Among families with EffJ available for every follow-on paper, the estimate was -2.92% [-6.79, +1.12] "
        "using the focal paper's topic and publication year and -9.35% [-10.78, -7.89] using the mean log EffJ "
        "of the follow-on papers' own topic-years. The negative association was stronger using the follow-on papers' "
        "publication environments on this sample.",
    )
    report.sources("07_02 and 07_08", "sensitivity_results.csv")
    report.item(
        13, "EffJ across random half-samples",
        "Across ten splits, the two estimates of log EffJ had a mean correlation of 0.967 using observed journal "
        "shares and 0.929 using the unbiased concentration estimator. After removing topic and field-year fixed "
        "effects, the correlations fell to 0.716 and 0.565, respectively. The splits agreed less on changes within "
        "topics than on differences in levels. ",
    )
    report.sources("07_07 and 07_08", "half_sample_reliability.csv")
    report.item(
        14, "Topic fixed effects in the first-difference model",
        "We added topic fixed effects to the model of annual changes in log CJR to account for topic-specific linear "
        "trends in levels. The estimate was -0.62% [-4.03, +2.91] with precision weights and "
        "+4.03% [-2.74, +11.26] without weights.",
    )
    report.sources("07_15", "temporal_results.csv")
    report.finish_page()
    report.start_page()
    aligned = pair_results("claim_audit/pair_aligned_controls.csv").set_index("specification")
    main = aligned.loc["Main subfield-year specification"]
    adjusted = aligned.loc["Add original paper-pair controls"]
    report.item(
        15, "Pair controls in the main subfield-year specification",
        "We used the main subfield-year PPML at the level of individual citation opportunities. "
        "Both fits included the main fixed effects and five subfield-year controls. "
        "The second fit added the original controls for similarity, overlap, and the time between publication dates.",
        f"On the same {int(main.opportunities):,} opportunities, the estimated CJR change for a doubling of EffJ "
        f"was {cjr_interval(main)} in the main specification and {cjr_interval(adjusted)} with the pair controls.",
    )
    report.figure("item_15.pdf", width=495)
    report.sources("claim_audit/estimate_pair_similarity_interactions.R --controls-only",
                   "claim_audit/pair_aligned_controls.csv")
    report.finish_page()
    report.start_page()
    interactions = pair_results("claim_audit/pair_similarity_interactions.csv")
    estimates = interactions.query("universe == 'full'").set_index("contrast")
    values = []
    for variable in ("sim_z", "coupling_z", "jaccard_z"):
        value = estimates.loc[f"same_journal:log_eff_j:{variable}"]
        values.append(f"{value.estimate:+.3f} [{value.low:+.3f}, {value.high:+.3f}]")
    report.item(
        16, "Similarity interactions in the main PPML model",
        "We estimated the main PPML model at the citation-opportunity level. We added similarity × "
        "same-journal status, similarity × log EffJ, and similarity × same-journal status × log EffJ "
        "for SPECTER2, bibliographic coupling, and topic Jaccard. The three-way coefficients give the "
        "change in the EffJ slope for the same-journal citation advantage per SD of each similarity measure.",
        f"Those coefficients were {', '.join(values)}, respectively.",
    )
    report.figure("item_16.pdf", width=500)
    report.sources("claim_audit/estimate_pair_similarity_interactions.R", "claim_audit/pair_similarity_interactions.csv")
    report.finish_page()
    report.start_page()
    similarity = pair_results("claim_audit/similarity_selection_translation.csv")
    sim_full = similarity.query("universe == 'full'").set_index("contrast")
    def similarity_interval(row):
        return f"{row.estimate:+.4f} [{row.low:+.4f}, {row.high:+.4f}]"
    report.item(
        17, "Within-topic similarity and the selection explanation",
        "We used separate topic and broad-field-year fixed effects for within- and across-journal pairs.",
        f"For an EffJ doubling in Full OpenAlex, cross-journal SPECTER2 similarity changed by "
        f"{similarity_interval(sim_full.loc['Cross-journal slope per EffJ doubling'])} SD. The difference "
        f"between within and across journals changed by {similarity_interval(sim_full.loc['Same-minus-cross slope per EffJ doubling'])} SD.",
    )
    report.figure("item_17.pdf", width=465)
    report.sources("claim_audit/estimate_similarity_selection_translation.R", "claim_audit/similarity_selection_translation.csv")
    report.finish_page()

    report.start_page()
    report.item(
        18, "Similarity sorting translated into CJR changes",
        "We averaged the fitted association between text similarity and citation rates. Applying this gradient "
        f"to the earlier selection specification implied a CJR change of "
        f"{similarity_interval(sim_full.loc['Original gap implied CJR change'])}% in Full OpenAlex. Applying "
        f"it to the within-topic estimate implied {similarity_interval(sim_full.loc['Within-topic gap implied CJR change'])}%.",
    )
    report.figure("item_18.pdf", width=465)
    report.sources("claim_audit/estimate_similarity_selection_translation.R", "claim_audit/similarity_selection_translation.csv")
    baseline = full_structure.loc["Baseline: family and later-year FE"]
    omitted = full_structure.loc["Original pair model without either overlap control"]
    report.item(
        19, "Paper-pair model without topic Jaccard and bibliographic coupling",
        f"On the same {int(baseline.observations):,} opportunities, the estimate with both "
        f"controls was {cjr_interval(baseline, 'effect_for_effj_doubling')}. Without either control "
        f"it was {cjr_interval(omitted, 'effect_for_effj_doubling')}.",
    )
    report.figure("item_19.pdf")
    report.sources("07_13", "pair_structure_results.csv")
    report.finish_page()
    report.start_page()
    write_permutation_items(report)
    dyad = pair_results("claim_audit/pairs_dyad_common_samples.csv").query(
        "universe == 'full'"
    ).set_index("specification")
    report.item(
        22, "Counting each citation pair once",
        "The main analysis counts an ordered pair once for each focal paper that both articles cite. "
        "The original CJR change for an EffJ doubling was −8.51% [−11.67, −5.24]. It was −9.06% "
        "[−12.16, −5.86] under deduplication and −8.88% [−11.83, −5.82] under inverse multiplicity weights.",
        f"In the model of individual citation opportunities, the estimate was "
        f"{cjr_interval(dyad.loc['Original fixed effects all memberships'])} with all assignments, "
        f"{cjr_interval(dyad.loc['Original fixed effects unique dyads'])} counting each directed pair once, "
        f"and {cjr_interval(dyad.loc['Original fixed effects inverse multiplicity'])} with inverse multiplicity weights.",
    )
    report.figure("item_22.pdf", width=455)
    report.sources("claim_audit/estimate_main_pair_sensitivities.R and estimate_common_sample_models.R", "claim_audit/main_pair_sensitivities_full.csv and pairs_dyad_common_samples.csv")
    report.finish_page()
    report.start_page()
    inference = pair_results("claim_audit/pair_inference_full.csv").query(
        "specification == 'Original focal-family and later-year fixed effects'"
    ).set_index("inference")
    report.item(
        23, "Confidence intervals allowing dependence between observations",
        "We recalculated standard errors for the original paper-pair model. The four approaches account for "
        "dependence between observations within the same topic, sharing either paper in either role, both together, "
        "or within the same topic, focal paper, directed pair, and citing paper.",
        f"The estimates and 95% intervals were {cjr_interval(inference.loc['topic'])}, "
        f"{cjr_interval(inference.loc['dyadic'])}, {cjr_interval(inference.loc['topic_and_dyadic'])}, "
        f"and {cjr_interval(inference.loc['four_way'])}, respectively. In the main aggregated model, allowing "
        "dependence within topics and between pairs containing the same article gave −8.51% [−11.68, −5.23].",
    )
    report.place_figure(PdfReader(REVISION / "figures" / "item_23.pdf").pages[0], width=BODY_WIDTH)
    report.sources("claim_audit/estimate_pair_inference_and_strata.R and estimate_main_dyadic_covariance.py", "claim_audit/pair_inference_full.csv and main_dyadic_inference_full.csv")
    report.finish_page()

    report.start_page()
    report.item(
        24, "Families led by the same focal corresponding author at the same institution",
        "This model groups focal-paper families by the focal corresponding author and institution, field, "
        "subfield, and publication cohort. The outcome compares within- and across-journal citation rates among "
        "follow-ons. For an EffJ doubling, CJR was 5.08% lower [2.87, 7.24] in Full OpenAlex and 5.47% lower "
        "[3.01, 7.86] in SCImago.",
    )
    report.sources("03_03 and 03_04")
    report.item(
        25, "Share of the association accounted for by early CJR",
        "Multiplying the two coefficients gave 11.15%. Subtracting the EffJ coefficient in the joint model from "
        "the total EffJ coefficient and dividing by the total gave 10.23%. The product corresponds to a -0.18% change in "
        "relative across-journal later uptake for an EffJ doubling. Coefficient b was 0.048112 per one-unit "
        "increase in log early CJR.",
    )
    report.sources("07_15 and 04_03", "joint_decomposition_comparison.csv")
    report.item(
        26, "Later uptake using the independent topic classification",
        "We used the same focal-paper families and early cross-versus-within citation odds. Standard errors were "
        "clustered by corresponding author and by OpenAlex topic or text cluster. Across the text classifications, "
        "doubling the early odds was associated with +2.22% to +2.25% later uptake in Full OpenAlex and "
        "+2.16% to +2.20% in SCImago.",
    )
    report.sources("07_19 and 07_27", "within_field_taxonomy/later_uptake_matched_taxonomy_results.csv")
    report.finish_page()
    report.start_page()
    report.item(
        27, "Families with more than 20 follow-on papers",
        "The capped CJR estimate was -8.51% [-11.67, -5.24]. With no upper limit it was -20.06% [-29.39, -9.48]. It moved to "
        "-8.83% [-13.46, -3.95] when we excluded the largest 1% of families (more than 47 follow-ons) and "
        "to -6.48% [-10.22, -2.59] when each family had equal total weight. The largest family, for "
        "Global Cancer Statistics 2020, had 29,281 follow-ons. Large families account for much of the "
        "more negative estimate without an upper limit.",
    )
    report.place_figure(PdfReader(REVISION / "manuscript_figures" / "figure_s28_no_upper_limit_sensitivity.pdf").pages[0], BODY_WIDTH)
    report.sources("07_07, 07_08, and 07_12", "sensitivity_results.csv and largest_families_with_titles.csv")
    report.finish_page()

    report.start_page()
    rates = pd.read_csv(ANALYSIS / "citation_rate_components.csv").set_index(
        ["sample", "specification", "outcome"]
    ).sort_index()["effect_pp"]
    main = rates.loc[("original_openalex", "baseline")]
    trends = rates.loc[("original_openalex", "subfield_trends")]
    matched_openalex = rates.loc[("matched_openalex", "baseline")]
    matched_text = rates.loc[("matched_text", "baseline")]
    report.item(
        28, "Changes in citation rates within and across journals",
        "We used the fitted CJR to weight across-journal opportunities, then fitted a Poisson model "
        "for total citations in each subfield and year. We used the same two models under OpenAlex topics "
        "and clusters from titles and abstracts on matched papers and families.",
        f"In the main sample, an EffJ doubling was associated with changes of {main['within']:+.3f} percentage "
        f"points within journals and {main['across']:+.3f} percentage points across journals. With separate "
        f"trends by subfield, the changes were {trends['within']:+.3f} and {trends['across']:+.3f} percentage "
        "points, respectively.",
        f"In the matched sample, the within-journal rate rose by {matched_openalex['within']:.3f} percentage "
        f"points under OpenAlex topics and by {matched_text['within']:.3f} percentage points under text clusters. "
        "The within-journal increase contributed more to the decline in CJR under both classifications.",
    )
    report.figure("item_28.pdf")
    report.sources("07_35", "citation_rate_components.csv")
    report.finish_page()
    report.start_page()
    wild = pd.read_csv(TAXONOMY / "text_taxonomy_wild_score_intervals.csv")
    pooled = wild.query("scope == 'pooled'")
    report.item(
        29, "Wild cluster bootstrap for the text classification",
        f"We calculated intervals for {len(wild)} pooled and field-specific Poisson models in Full OpenAlex, "
        f"with {wild.clusters.min():,} to {wild.clusters.max():,} text clusters and 999 draws per model. "
        "We applied Webb's six-point weights to the fitted cluster scores to approximate the confidence intervals. "
        f"The pooled intervals were below zero in {pooled.confidence_high.lt(0).sum()} of {len(pooled)} fits.",
    )
    report.sources("07_05 and 07_28", "within_field_taxonomy/text_taxonomy_wild_score_intervals.csv")
    conditional = pair_results("claim_audit/pair_conditional_logit_results.csv").set_index("universe")
    row = conditional.loc["full"]
    comparison = (
        f"The original logit on the same observations gave {row.unconditional_odds_ratio_change_percent:+.2f}% "
        f"[{row.unconditional_confidence_low:+.2f}, {row.unconditional_confidence_high:+.2f}]."
    )
    report.item(
        30, "Conditional logit for paper-pair citation odds",
        "We fit an exact conditional logit using each focal family's observed citation total and retaining "
        "later-publication-year effects and the original pair covariates. We clustered by focal topic.",
        f"An EffJ doubling corresponded to an odds-ratio change of "
        f"{cjr_interval(row, 'odds_ratio_change_percent')} in {int(row.pairs):,} opportunities. {comparison}",
    )
    report.sources("claim_audit/estimate_pair_conditional_logit.R", "claim_audit/pair_conditional_logit_results.csv")
    report.item(32, "Optional analysis with a longer window in another field",
                "We did not extend the analysis to a field with fewer citations or use a longer window for that extension.")
    report.finish_page()


def write_permutation_items(report):
    slopes = pd.read_csv(ANALYSIS / "fine_permutation_summary.csv").query(
        "specification == 'Context-adjusted'"
    ).set_index("universe")
    design = pd.read_csv(ANALYSIS / "fine_permutation_design.csv").set_index("universe")
    levels = pd.read_csv(ANALYSIS / "claim_audit/fine_permutation_level.csv").set_index("universe")
    reference = pd.read_csv(ANALYSIS / "claim_audit/fine_permutation_level_reference.csv").set_index("universe")
    ppml = pd.read_csv(ANALYSIS / "claim_audit/main_permutation_reference.csv").set_index("universe")
    draws = pd.read_csv(ANALYSIS / "fine_permutation_draws.csv")
    assert design.loc["full", "pairs"] == 88_311_686
    assert levels.loc["full", "opportunities"] == reference.loc["full", "observations"] == design.loc["full", "pairs"]
    slope = slopes.loc["full"]
    level = levels.loc["full"]
    observed = reference.loc["full"]
    retained = draws.query(
        "universe == 'full' and specification == 'Context-adjusted' and permutation > 0 and converged"
    ).contributing_opportunities.median()
    slope_text = (
        f"The original labels gave a {slope.observed_cjr_change_percent:+.2f}% CJR change for an EffJ doubling "
        f"({int(ppml.loc['full', 'contributing_opportunities']):,} opportunities retained). "
        f"The median shuffled fit retained {int(retained):,} opportunities. The two-sided permutation p value "
        f"was {slope.two_sided_p:.3f} ({int(slope.valid_null_fits)} converged shuffles)."
    )
    level_text = (
        f"The observed difference was {observed.estimate:.2f} percentage points "
        f"[{observed.confidence_low:.2f}, {observed.confidence_high:.2f}]. The shuffled mean was "
        f"{level.null_mean_gap_pp:.2f} points. The central 95% of shuffled values ranged from "
        f"{level.null_low_gap_pp:.2f} to {level.null_high_gap_pp:.2f} points "
        f"(one-sided permutation p = {level.upper_tail_p:.3f})."
    )
    report.item(
        20, "Journal-label reassignment and the main EffJ association",
        "We used all 88,311,686 eligible citation opportunities. We kept papers, citations, family membership, and EffJ fixed. In each of 999 shuffles, "
        "we reassigned journal labels within publication year and 2,500 clusters based on titles and abstracts.",
        "We rebuilt within-journal and across-journal counts for each assignment and fitted the main PPML "
        "model with the same context controls and fixed effects. The retained counts below reflect the "
        "opportunities contributing to estimation after the fixed-effect restrictions.",
        slope_text,
    )
    report.figure("item_20.pdf", width=480)
    report.sources("07_16 and 07_17", "fine_permutation_design.csv and fine_permutation_draws.csv")
    report.finish_page()
    report.start_page()
    report.item(
        21, 'Fine-cluster shuffles in the original focal-family LPM',
        'We sharpened the original journal-label test by shuffling labels within publication year and 2,500 title-and-abstract clusters. Each shuffle preserves the number of papers assigned to each journal in each group, while keeping papers, citations, dates, focal-family membership, and EffJ fixed. We retained the original focal-family fixed-effect linear probability model, with same-journal status and its interaction with log EffJ. Centering log EffJ at the family-level median makes the reported same-journal coefficient the difference between citation probabilities within and across journals at that EffJ.',
        level_text,
    )
    report.figure("item_21.pdf", width=480)
    report.sources("claim_audit/calculate_fine_cluster_permutation_statistics.py and estimate_fine_permutation_level.R", "fine_cluster_permutation_statistics.csv and claim_audit/fine_permutation_level_reference.csv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REVISION / "revision_results.pdf")
    parser.add_argument("--sjr-figure", type=Path)
    args = parser.parse_args()
    writer = PdfWriter()
    figures = REVISION / "figures"
    report = Report(writer, figures, args.sjr_figure or figures / "journal_pair_sjr.pdf")
    write_report(report)
    assert report.items == [*range(1, 31), 32]
    for title, page_index, top in report.outlines:
        writer.add_outline_item(title, page_index, fit=Fit.fit_horizontally(top))
    writer.add_metadata({"/Title": "JASIST revision analysis results",
                         "/Subject": "Results in the order of the revision response's Analysis table"})
    for path in [
        ANALYSIS / "fine_cluster_permutation_statistics.csv",
        ANALYSIS / "claim_audit" / "calculate_fine_cluster_permutation_statistics.py",
    ]:
        writer.add_attachment(path.name, path.read_bytes())
    with NamedTemporaryFile(dir=args.output.parent, suffix=".pdf", delete=False) as stream:
        writer.write(stream)
        temporary = Path(stream.name)
    temporary.chmod(args.output.stat().st_mode & 0o777 if args.output.exists() else 0o644)
    temporary.replace(args.output)


if __name__ == "__main__":
    main()
