#!/usr/bin/env Rscript
# Estimate citation rates and the EffJ association before and after controlling for journal status.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- file.path(dirname(normalizePath(script_file)), "claim_audit")

suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest);library(splines)})
setFixest_nthreads(3);setDTthreads(3)
O<-'revision/analysis'
source(file.path(helper_dir, "read_pair_sample.R"))

arrow::set_cpu_count(3L)
columns <- c(setdiff(pair_model_columns, c('universe','analytic_field','focal_publication_year')),
             'later_log_sjr','earlier_log_sjr','abs_log_sjr_gap')
pair_path <- file.path(O,'data/pairs_enriched.parquet')
output <- file.path(O,'journal_status_boundary_levels.csv')
checkpoint <- sub("\\.csv$", ".checkpoint.csv", output)
message('Reading OpenAlex pairs with SJR for both journals')
dataset <- arrow::open_dataset(pair_path)
selected <- dplyr::filter(dataset, universe == 'full', !is.na(later_log_sjr),
                          !is.na(earlier_log_sjr), !is.na(abs_log_sjr_gap))
x <- as.data.table(as.data.frame(dplyr::select(selected, dplyr::all_of(columns))))
rm(dataset,selected)
x <- x[is.finite(later_log_sjr) & is.finite(earlier_log_sjr) & is.finite(abs_log_sjr_gap)]
raw_pairs <- nrow(x)
stopifnot(!any(vapply(x, anyNA, logical(1))))
x[, `:=`(later_year=year(later_date), log_date_distance=log1p(publication_date_distance_days))]
x[, c('later_date','publication_date_distance_days') := NULL]
support <- fepois(tie_count ~ 1 | focal_work_id + later_year, x,
                  only.env=TRUE, fixef.rm='perfect_fit', mem.clean=TRUE, notes=FALSE)
retained <- seq_len(support$nobs_origin)
for (selection in support$res$obs_selection) retained <- retained[selection]
stopifnot(length(retained) == support$nobs)
rm(support); gc()
x <- x[retained]
rm(retained); gc()
center <- median(unique(x[, .(focal_work_id,openalex_log_eff_j)])$openalex_log_eff_j)
x[, centered_effj := openalex_log_eff_j-center]
x[, openalex_log_eff_j := NULL]

rhs <- paste('same_journal + same_journal:centered_effj + ns(cosine_similarity,df=4)',
  '+ bibliographic_coupling_cosine + shared_topic_jaccard + author_overlap',
  '+ institution_overlap + country_overlap + ns(log_date_distance,df=3)')
results <- list()
if (file.exists(checkpoint) && file.mtime(checkpoint) >= file.mtime(pair_path)) {
  saved <- fread(checkpoint)
  stopifnot(all(saved$observations == nrow(x)), !anyDuplicated(saved$status_controls),
            all(saved$status_specification == 'Linear log SJR levels and absolute log SJR difference'))
  results <- list(saved)
}
for (adjusted in c(FALSE,TRUE)) {
  if (length(results) && adjusted %in% rbindlist(results)$status_controls) next
  adjustment <- if (adjusted) '+ later_log_sjr + earlier_log_sjr + abs_log_sjr_gap' else ''
  formula <- as.formula(paste('tie_count ~',rhs,adjustment,'| focal_work_id + later_year'))
  message(if (adjusted) 'Fitting the model with journal status controls' else 'Fitting the common-sample baseline')
  model <- fepois(formula, x, vcov=~focal_topic_id, mem.clean=TRUE, lean=TRUE,
                  fixef.rm='perfect_fit', glm.iter=50, fixef.iter=6000, notes=FALSE)
  stopifnot(isTRUE(model$convStatus), nobs(model)==nrow(x))
  level <- unname(coef(model)['same_journal'])
  level_se <- unname(se(model)['same_journal'])
  slope <- unname(coef(model)['same_journal:centered_effj'])
  slope_se <- unname(se(model)['same_journal:centered_effj'])
  cjr <- 100*expm1(log(2)*(-slope+c(0,-1.96,1.96)*slope_se))
  stopifnot(is.finite(level), is.finite(level_se), all(is.finite(cjr)))
  results[[length(results)+1L]] <- data.table(universe='full', status_controls=adjusted,
    log_same_vs_cross_rate_ratio=level, standard_error=level_se, same_vs_cross_rate_ratio=exp(level),
    confidence_low=exp(level-1.96*level_se), confidence_high=exp(level+1.96*level_se),
    p_value=unname(pvalue(model)['same_journal']), median_effj=exp(center), raw_pairs=raw_pairs,
    observations=nobs(model), converged=TRUE, effect_percent=cjr[1],
    cjr_confidence_low=cjr[2], cjr_confidence_high=cjr[3],
    status_specification='Linear log SJR levels and absolute log SJR difference')
  write_pair_results(rbindlist(results),checkpoint)
  rm(model); gc()
}
write_pair_results(rbindlist(results),output)
unlink(checkpoint)
print(rbindlist(results))
