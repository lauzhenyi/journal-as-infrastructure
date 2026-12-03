#!/usr/bin/env Rscript
# Run the shared implementation of this analysis stage.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- dirname(normalizePath(script_file))

quit(status=system2("python3", c(shQuote(file.path(helper_dir, "estimate_fine_permutation_level.py")), "--observed-only")))
