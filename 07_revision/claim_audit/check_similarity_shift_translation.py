#!/usr/bin/env python3
"""L1208 check: "The 0.0266-SD shift from the earlier comparison implies -1.70%".

Implied CJR change = 100[exp(-g * ds) - 1], g = average SPECTER2 gradient of the
original pair PPML (log citation rate per similarity SD).
Sources:
  g, current gap:  revision/analysis/claim_audit/similarity_selection_translation.csv
  0.0266 SD:       results/direct_outcome_gap/SAME_JOURNAL_SIMILARITY_SELECTION_AUDIT.md
                   (earlier 832,110-pair sample, Full OpenAlex, pair-weighted; the CSV
                   it came from has since been overwritten by the all-pairs run)
  old g = 0.557:   revision/analysis/claim_audit/REMAINING_RESULTS.md (row 17-18)
Output: r2_l1208_similarity_shift_check.csv. Run from the project root.
"""
import math
from pathlib import Path
import pandas as pd

ROOT = Path.cwd()
OUT = ROOT / "revision/analysis/claim_audit"
t = pd.read_csv(OUT / "similarity_selection_translation.csv")
pick = lambda name: t.loc[t.contrast == name].iloc[0]
g = pick("Original pair model average similarity gradient")
gap = pick("Original gap per EffJ doubling")
within = pick("Within-topic gap per EffJ doubling")
f = lambda g_, ds: 100 * math.expm1(-g_ * ds)
rows = [
    ("Manuscript L1208 text", None, 0.0266, -1.70, "manuscript"),
    ("Current g x earlier 0.0266-SD gap", g.estimate, 0.0266, f(g.estimate, 0.0266),
     "g: similarity_selection_translation.csv (67,169,368 obs); ds: SAME_JOURNAL_SIMILARITY_SELECTION_AUDIT.md (832,110 pairs)"),
    ("Earlier g (0.557) x earlier 0.0266-SD gap", 0.557, 0.0266, f(0.557, 0.0266),
     "REMAINING_RESULTS.md reported -1.47% [-2.05, -0.89]"),
    ("Current g x current all-pairs gap", g.estimate, gap.estimate, f(g.estimate, gap.estimate),
     "similarity_selection_translation.csv row 'Original gap implied CJR change' = -2.642% [-3.053, -2.229]"),
    ("Current g x current within-topic gap", g.estimate, within.estimate, f(g.estimate, within.estimate),
     "CSV row 'Within-topic gap implied CJR change' = -0.420% [-1.141, 0.307]"),
]
d = pd.DataFrame(rows, columns=["calculation", "g_log_rate_per_sd", "delta_s_sd", "implied_cjr_change_percent", "source"])
d.to_csv(OUT / "r2_l1208_similarity_shift_check.csv", index=False)
pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 120)
print(d.to_string(index=False))
