#!/usr/bin/env Rscript
# Compare restrictions and specifications on shared observations.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- dirname(normalizePath(script_file))

suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest); library(splines)})
setFixest_nthreads(4)
setDTthreads(4)

directory <- "revision/analysis/claim_audit"
data_directory <- "revision/analysis/data"
args <- commandArgs(TRUE)
audit_mode <- args[1]
checks <- if (length(args) >= 2L) args[2] else "primary"
stopifnot(audit_mode %in% c("pairs", "publishers"), checks %in% c("primary", "author", "similarity", "dyad"))
dyad_only <- audit_mode == "pairs" && checks == "dyad"
figure_models <- "--figure-models" %in% args
stopifnot(!figure_models || dyad_only)
if (audit_mode == "pairs") arrow::set_cpu_count(4L)
primary_output <- file.path(directory, "pairs_primary_common_samples.csv")
dyad_output <- file.path(directory, "pairs_dyad_common_samples.csv")
dyad_checkpoint <- sub("\\.csv$", ".checkpoint.csv", dyad_output)
results <- list()
record <- function(model, universe, comparison, specification, term, direction = 1, contrast = NULL) {
  if (is.null(contrast)) {
    estimate <- coef(model)[[term]]
    error <- se(model)[[term]]
  } else {
    estimate <- sum(coef(model)[names(contrast)] * contrast)
    covariance <- vcov(model)[names(contrast), names(contrast), drop = FALSE]
    error <- sqrt(drop(t(contrast) %*% covariance %*% contrast))
  }
  effects <- 100 * expm1(log(2) * (direction * estimate + c(0, -1.96, 1.96) * error))
  stopifnot(!isFALSE(model$convStatus), all(is.finite(effects)))
  results[[length(results) + 1L]] <<- data.table(
    universe, comparison, specification, coefficient = estimate, standard_error = error,
    effect_percent = effects[1], confidence_low = effects[2], confidence_high = effects[3],
    observations = nobs(model)
  )
  if (dyad_only) write_pair_results(rbindlist(results), dyad_checkpoint)
  message(universe, " | ", specification, " | ", round(effects[1], 2), " | N=", nobs(model))
}

if (audit_mode == "pairs") {
  source(file.path(helper_dir, "read_pair_sample.R"))
  term <- "same_journal:log_eff_j"
  clean <- "ns(cosine_similarity, df = 4) + author_overlap + institution_overlap + country_overlap + ns(log_date_distance, df = 3)"
  original <- paste(clean, "+ bibliographic_coupling_cosine + shared_topic_jaccard")
  base <- "focal_work_id + later_year"
  revised <- paste(base, "+ focal_topic_id^same_journal + field_year^same_journal")
  fit_pair <- function(data, fe = base, controls = original, journal_pair = FALSE, weight = NULL,
                       lean = FALSE) {
    rhs <- if (journal_pair) term else paste("same_journal +", term)
    formula <- as.formula(paste("tie_count ~", rhs, "+", controls, "|", fe))
    fepois(formula, data, weights = weight, vcov = ~focal_topic_id,
           fixef.rm = "perfect_fit", notes = FALSE, mem.clean = TRUE,
           fixef.iter = 6000, glm.iter = 50, lean = lean)
  }
  universes <- if (checks == "author") c("full", "scimago") else "full"
  for (u in universes) {
    extra_columns <- switch(checks,
      primary=c("later_source_id", "earlier_source_id"),
      author="citing_author_id",
      dyad=c("later_work_id", "earlier_work_id"),
      similarity=character())
    input <- if (checks == "author") {
      file.path(data_directory, "pairs_enriched.parquet")
    } else {
      "results/direct_outcome_gap/pair_level_boundary_pairs.parquet"
    }
    if (dyad_only && file.exists(dyad_checkpoint) &&
        file.mtime(dyad_checkpoint) >= file.mtime(input)) {
      checkpoint <- fread(dyad_checkpoint)
      stopifnot(all(checkpoint$universe == u & checkpoint$comparison == "Dyad weights"),
                all(checkpoint$observations > 832110L), !anyDuplicated(checkpoint$specification))
      results <- list(checkpoint)
    }
    message("Reading citation opportunities for ", u)
    x <- read_pair_sample(u, input,
                         c(pair_model_columns, extra_columns))
    x[, `:=`(log_eff_j = openalex_log_eff_j, later_year = year(later_date),
      field_year = paste(analytic_field, focal_publication_year),
      log_date_distance = log1p(publication_date_distance_days))]
    if (checks == "primary") {
      b <- fit_pair(x)
      record(b, u, "Pair specification", "Original on full estimation sample", term, -1)
      rm(b); gc()

      x[, ordered_journals := .GRP, by=.(later_source_id, earlier_source_id)]
      x[, unordered_journals := .GRP, by=.(pmin(later_source_id, earlier_source_id), pmax(later_source_id, earlier_source_id))]
      for (journal_fe in c("ordered_journals", "unordered_journals")) {
        m <- fit_pair(x, paste(base, journal_fe, sep = " + "), journal_pair = TRUE)
        z <- x[obs(m)]
        record(fit_pair(z), u, journal_fe, "Original on retained sample", term, -1)
        record(m, u, journal_fe, "Journal-pair fixed effects", term, -1)
      }
    }

    if (checks == "similarity") {
      x[, sim_z := as.numeric(scale(cosine_similarity))]
      for (s in c("coupling_z", "jaccard_z")) {
        value <- if (s == "coupling_z") "bibliographic_coupling_cosine" else "shared_topic_jaccard"
        x[, (s) := as.numeric(scale(get(value))) ]
      }
      terms <- unlist(lapply(c("sim_z", "coupling_z", "jaccard_z"), function(s)
        c(paste0("same_journal:", s), paste0("log_eff_j:", s), paste0("same_journal:log_eff_j:", s))))
      interaction <- paste(original, "+", paste(terms, collapse = "+"))
      flexible <- fit_pair(x, base, interaction)
      table <- as.data.table(coeftable(flexible), keep.rownames = "term")[term %in% terms]
      setnames(table, names(table)[2:5], c("coefficient", "standard_error", "statistic", "p_value"))
      table[, `:=`(universe = u, comparison = "Similarity", specification = "Original pair model with similarity interactions",
                   confidence_low = coefficient - 1.96 * standard_error,
                   confidence_high = coefficient + 1.96 * standard_error, observations = nobs(flexible))]
      results[[length(results) + 1L]] <- table
    }
    if (checks == "author") {
      author_fe <- paste(revised, "+ citing_author_id^same_journal")
      m <- fit_pair(x[!is.na(citing_author_id)], author_fe, clean)
      z <- x[!is.na(citing_author_id)][obs(m)]
      record(fit_pair(z, revised, clean), u, "Citing author", "Boundary fixed effects on author-FE sample", term, -1)
      record(m, u, "Citing author", "Add citing author by boundary fixed effects", term, -1)
    }
    if (checks == "dyad") {
      x[, c("universe", "analytic_field", "focal_publication_year", "later_date",
            "openalex_log_eff_j", "publication_date_distance_days") := NULL]
      x[, dyad := .GRP, by=.(later_work_id, earlier_work_id)]
      setorder(x, later_work_id, earlier_work_id, focal_work_id)
      x[, c("later_work_id", "earlier_work_id") := NULL]
      x[, weight := 1 / .N, by = dyad]
      specifications <- "Original fixed effects"
      if (!figure_models) specifications <- c(specifications,"Boundary fixed effects")
      for (label in specifications) {
        fe <- if (label == "Original fixed effects") base else revised
        controls <- if (label == "Original fixed effects") original else clean
        done <- if (length(results)) rbindlist(results)$specification else character()
        labels <- paste(label, c("all memberships", "inverse multiplicity", "unique dyads",
                                 "all memberships of retained dyads"))
        if (all(labels[seq_len(if (figure_models) 3L else 4L)] %in% done)) next
        if (!labels[1] %in% done && label == "Original fixed effects") {
          baseline <- fread(primary_output)[universe == u & specification == "Original on full estimation sample"]
          stopifnot(nrow(baseline) == 1L, baseline$observations == 67169368L)
          baseline[, `:=`(comparison = "Dyad weights", specification = labels[1])]
          results[[length(results) + 1L]] <- baseline
          write_pair_results(rbindlist(results), dyad_checkpoint)
          done <- c(done, labels[1])
        }
        message(u, " | ", label, " | all memberships")
        if (!labels[1] %in% done) record(fit_pair(x, fe, controls, lean = TRUE), u, "Dyad weights", labels[1], term, -1)
        gc()
        message(u, " | ", label, " | inverse multiplicity")
        if (!labels[2] %in% done) record(fit_pair(x, fe, controls, weight = ~weight, lean = TRUE), u, "Dyad weights", labels[2], term, -1)
        gc()
        if (all(labels[3:4] %in% done)) next
        message(u, " | ", label, " | unique dyads")
        unique_dyads <- x[!duplicated(dyad)]
        if (figure_models) {
          record(fit_pair(unique_dyads, fe, controls, lean=TRUE),u,"Dyad weights",labels[3],term,-1)
          rm(unique_dyads); gc()
          next
        }
        if (labels[3] %in% done) {
          support <- fepois(as.formula(paste("tie_count ~ 1 |", fe)), data = unique_dyads,
                            only.env = TRUE, fixef.rm = "perfect_fit", notes = FALSE)
          retained <- seq_len(support$nobs_origin)
          for (selection in support$res$obs_selection) retained <- retained[selection]
          kept <- unique_dyads$dyad[retained]
          stopifnot(length(kept) == rbindlist(results)[specification == labels[3], observations])
          rm(support, retained)
        } else {
          m <- fit_pair(unique_dyads, fe, controls)
          kept <- unique_dyads$dyad[obs(m)]
          record(m, u, "Dyad weights", labels[3], term, -1)
          rm(m)
        }
        rm(unique_dyads); gc()
        if (labels[4] %in% done) next
        z <- x[dyad %in% kept]
        rm(kept); gc()
        message(u, " | ", label, " | all memberships of retained dyads")
        record(fit_pair(z, fe, controls, lean = TRUE), u, "Dyad weights", labels[4], term, -1)
        rm(z); gc()
      }
    }
    rm(x); gc()
  }
  output <- file.path(directory, paste0("pairs_", checks, "_common_samples.csv"))
  temporary <- sub("\\.csv$", ".partial.csv", output)
  updates <- rbindlist(results)
  if (checks == "dyad") {
    write_pair_results(updates, output)
    unlink(dyad_checkpoint)
  } else {
    fwrite(updates, temporary)
    stopifnot(file.rename(temporary, output))
  }
}

if (audit_mode == "publishers") {
  panel <- as.data.table(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
  term <- "is_cross_journal:log_eff_j"
  formula <- tie_count ~ is_cross_journal:log_eff_j + is_cross_journal:log_cell_n +
    is_cross_journal:top1_journal_share + is_cross_journal:oa_share +
    is_cross_journal:mean_log_authors + is_cross_journal:mean_log_sjr |
    panel_id + topic_id^pair_type + field_year_id^pair_type
  keys <- c("analytic_field", "publication_year", "topic_id", "is_cross_journal")
  context <- c("log_eff_j", "log_cell_n", "top1_journal_share", "oa_share", "mean_log_authors", "mean_log_sjr")
  fit_panel <- function(x, removal = "singleton") {
    fepois(formula, data = x, offset = ~log(possible_pairs), vcov = ~topic_id, fixef.rm = removal, notes = FALSE)
  }
  for (tag in c("core_sources", "core_publications", "exclude_mdpi_frontiers", "exclude_five_largest_oa_publishers")) {
    restricted <- as.data.table(read_parquet(file.path(data_directory, paste0(tag, "_panel.parquet"))))
    restricted[, `:=`(is_cross_journal = 1L - as.integer(same_journal), pair_type = fifelse(same_journal, "within", "cross"),
                     panel_id = paste(analytic_field, publication_year, topic_id), field_year_id = paste(analytic_field, publication_year))]
    for (u in unique(panel$universe)) {
      p <- panel[universe == u]
      q <- restricted[universe == u & possible_pairs > 0]
      m <- fit_panel(q, "perfect_fit")
      record(fit_panel(p), u, tag, "Original", term)
      record(m, u, tag, "Restricted outcomes and recomputed context", term)
      q <- q[obs(m)]
      joint <- merge(p, q[, c(keys, context, "possible_pairs", "tie_count"), with = FALSE], by = keys, suffixes = c("", "_restricted"))
      joint <- joint[, if (.N == 2L) .SD, by = panel_id]
      stages <- list(
        "Original outcomes and context on common cells" = character(),
        "Original outcomes and recomputed EffJ" = "log_eff_j",
        "Original outcomes and recomputed context" = context,
        "Restricted outcomes and original context" = c("possible_pairs", "tie_count"),
        "Restricted outcomes and recomputed context on common cells" = c("possible_pairs", "tie_count", context)
      )
      for (label in names(stages)) {
        z <- copy(joint)
        for (column in stages[[label]]) set(z, j = column, value = z[[paste0(column, "_restricted")]])
        m <- fit_panel(z, "none")
        stopifnot(nobs(m) == nrow(joint))
        record(m, u, tag, label, term)
      }
    }
  }
  fwrite(rbindlist(results), file.path(directory, "publishers_common_samples.csv"))
}
