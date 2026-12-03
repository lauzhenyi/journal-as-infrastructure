#!/usr/bin/env python3
"""R1 C27: what kind of focal papers anchor lineages with >47 follow-ons?

Size groups follow estimate_family_size_sensitivity.R: families_all.parquet,
Full OpenAlex, focal publication_year >= 2016, member_count >= 48
(-> 44,035 lineages). Comparison group: a seeded random sample of 44,035
lineages with 2-20 follow-ons from the same table/years.

OpenAlex work type and title come from the raw OpenAlex analytic_work files.
Titles are flagged with the keyword regexes in CATEGORIES (case-insensitive;
a title can carry several flags). `primary_category` assigns the first
matching category in the listed order, else 'other'.
Outputs: r2_c27_anchor_categories.csv, r2_c27_anchor_types.csv,
r2_c27_largest_lineages.csv, r2_c27_anchor_titles.parquet. Run from the project root.
"""
from pathlib import Path
import duckdb
import pandas as pd

ROOT = Path.cwd()
DATA = ROOT / "revision/analysis/data"
OUT = ROOT / "revision/analysis/claim_audit"
RAW = "/Volumes/Extreme SSD 1/openalex_20260203/analytic_work/*.parquet"
SEED = 20261203

# Classification keyword list (regular expressions, matched case-insensitively on titles).
CATEGORIES = {
    "covid_or_clinical_case_report": (
        r"covid|sars-cov-2|2019-ncov|ncov-2019|coronavirus|"
        r"wuhan|case series|clinical characteristics|clinical features|clinical course"
    ),
    "statistics_or_epidemiological_report": (
        r"statistics|global burden|burden of|incidence|prevalence|estimates|mortality|"
        r"epidemiolog|surveillance|registry|cancer facts|trends in|systematic analysis"
    ),
    "guideline_consensus_recommendation": (
        r"guideline|consensus|recommendation|position (?:paper|statement)|statement|"
        r"expert (?:panel|opinion)|standards of|best practice|practice parameter|criteria|"
        r"classification of|nomenclature|reporting (?:items|standards)|checklist"
    ),
    "methods_software_database_tool": (
        r"software|package|database|toolkit|\btool\b|tools\b|web ?server|server\b|pipeline|"
        r"\bprogram\b|platform|resource|atlas|\bdataset|data set|benchmark|version [0-9]|"
        r"\bupdate|algorithm|a method for|new method|framework for|reanalysis|density functional|"
        r"functional theory|basis set|force field|code\b"
    ),
}

c = duckdb.connect()
c.execute("SET threads=4; SET memory_limit='8GB'; SET preserve_insertion_order=false")
c.execute(f"""
CREATE TABLE groups AS
WITH base AS (
  SELECT focal_work_id, analytic_field, publication_year, member_count, eff_j, source_name
  FROM read_parquet('{DATA}/families_all.parquet')
  WHERE universe = 'full' AND publication_year >= 2016 AND member_count >= 2)
SELECT *, '48+' AS size_group FROM base WHERE member_count >= 48
UNION ALL
SELECT * FROM (SELECT *, '2-20 (random sample)' AS size_group FROM base
               WHERE member_count BETWEEN 2 AND 20
               ORDER BY hash(focal_work_id || ':{SEED}') LIMIT 44035)""")
print(c.execute("SELECT size_group, count(*) FROM groups GROUP BY 1").fetchall(), flush=True)
c.execute(f"""
CREATE TABLE meta AS
SELECT g.*, w.title, w.work_type, w.primary_topic_name, w.pmid, pm.publication_types AS pubmed_types
FROM groups g LEFT JOIN (
  SELECT work_id, title, work_type, primary_topic_name, pmid FROM read_parquet('{RAW}')
  WHERE work_id IN (SELECT focal_work_id FROM groups)) w
ON g.focal_work_id = w.work_id
LEFT JOIN read_parquet('{DATA}/pubmed_publication_types.parquet') pm
  ON pm.pmid = regexp_extract(w.pmid, '[0-9]+$')""")
d = c.execute("SELECT * FROM meta").fetchdf()
assert d.focal_work_id.is_unique
title = d["title"].fillna("").str.lower()
for name, pattern in CATEGORIES.items():
    d[name] = title.str.contains(pattern, regex=True)
d["any_flag"] = d[list(CATEGORIES)].any(axis=1)
d["primary_category"] = "other"
for name in reversed(list(CATEGORIES)):
    d.loc[d[name], "primary_category"] = name
# PubMed publication types (medicine-heavy; only works with a PMID in the fetched file).
pt = d["pubmed_types"].fillna("")
d["has_pubmed_type"] = d["pubmed_types"].notna()
d["pubmed_review"] = pt.str.contains(r"Review|Meta-Analysis", regex=True)
d["pubmed_guideline_or_consensus"] = pt.str.contains(r"Guideline|Consensus", regex=True)
d["pubmed_case_report"] = pt.str.contains("Case Reports")
d["pubmed_nonresearch_editorial_letter_comment"] = pt.str.contains(r"Editorial|Letter|Comment|News", regex=True)
d.to_parquet(OUT / "r2_c27_anchor_titles.parquet", index=False)
PUBMED = ["pubmed_review", "pubmed_guideline_or_consensus", "pubmed_case_report",
          "pubmed_nonresearch_editorial_letter_comment"]

rows = []
for group, x in d.groupby("size_group"):
    n = len(x)
    rows.append({"size_group": group, "measure": "lineages", "category": "all", "count": n, "share": 1.0})
    rows.append({"size_group": group, "measure": "title_missing", "category": "title_missing",
                 "count": int(x.title.isna().sum()), "share": x.title.isna().mean()})
    for name in list(CATEGORIES) + ["any_flag"]:
        rows.append({"size_group": group, "measure": "flag (multi-label)", "category": name,
                     "count": int(x[name].sum()), "share": x[name].mean()})
    m = int(x.has_pubmed_type.sum())
    rows.append({"size_group": group, "measure": "PubMed type available", "category": "has_pubmed_type",
                 "count": m, "share": m / n})
    for name in PUBMED:
        rows.append({"size_group": group, "measure": "PubMed type (share of those with PubMed type)",
                     "category": name, "count": int(x[name].sum()), "share": x[name].sum() / max(m, 1)})
    for name, k in x.primary_category.value_counts().items():
        rows.append({"size_group": group, "measure": "primary category (exclusive, priority order)",
                     "category": name, "count": int(k), "share": k / n})
    for name, k in x.analytic_field.value_counts().items():
        rows.append({"size_group": group, "measure": "analytic field", "category": name,
                     "count": int(k), "share": k / n})
pd.DataFrame(rows).to_csv(OUT / "r2_c27_anchor_categories.csv", index=False)

types = (d.assign(work_type=d.work_type.fillna("missing"))
         .groupby(["size_group", "work_type"]).size().rename("count").reset_index())
types["share"] = types["count"] / types.groupby("size_group")["count"].transform("sum")
types.to_csv(OUT / "r2_c27_anchor_types.csv", index=False)

largest = (d[d.size_group == "48+"].sort_values("member_count", ascending=False).head(20)
           [["focal_work_id", "member_count", "publication_year", "analytic_field", "source_name",
             "work_type", "pubmed_types", "primary_category", "title"]])
largest.to_csv(OUT / "r2_c27_largest_lineages.csv", index=False)
pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 110)
print(pd.read_csv(OUT / "r2_c27_anchor_categories.csv").to_string(index=False))
print(types.to_string(index=False))
print(largest[["member_count", "work_type", "primary_category", "title"]].to_string(index=False))
