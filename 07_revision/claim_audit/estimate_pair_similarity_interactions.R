#!/usr/bin/env Rscript
# Add similarity interactions to the primary model on individual citation opportunities.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- dirname(normalizePath(script_file))

suppressPackageStartupMessages({library(arrow); library(data.table); library(fixest); library(splines)})
setFixest_nthreads(3)
setDTthreads(3)
arrow::set_cpu_count(3L)
directory <- "revision/analysis/claim_audit"
interactions_only <- "--interactions-only" %in% commandArgs(TRUE)
matrix_fit <- "--matrix-fit" %in% commandArgs(TRUE)
controls_only <- "--controls-only" %in% commandArgs(TRUE)
stopifnot(!matrix_fit || interactions_only, !controls_only || !interactions_only)
source(file.path(helper_dir, "read_pair_sample.R"))
panel <- as.data.table(read_parquet("results/direct_outcome_gap/temporal_coordination_topic_year.parquet"))
keys <- c("universe", "analytic_field", "publication_year", "topic_id", "is_cross_journal")
context <- c("log_cell_n", "top1_journal_share", "oa_share", "mean_log_authors", "mean_log_sjr")
columns <- c(keys, "panel_id", "field_year_id", "pair_type", "log_eff_j", context)
prepare_pairs <- function(u, require_sjr = FALSE) {
  model_columns <- c("analytic_field","focal_publication_year","focal_topic_id",
    "openalex_log_eff_j","same_journal","tie_count","cosine_similarity","bibliographic_coupling_cosine",
    "shared_topic_jaccard","author_overlap","institution_overlap","country_overlap","publication_date_distance_days")
  if (require_sjr) {
    dataset <- arrow::open_dataset("revision/analysis/data/pairs_enriched.parquet")
    selected <- dplyr::filter(dataset, universe == u, later_sjr > 0, earlier_sjr > 0)
    selected_columns <- c(model_columns, "later_log_sjr", "earlier_log_sjr")
    x <- as.data.table(as.data.frame(dplyr::select(selected, dplyr::all_of(selected_columns))))
  } else {
    x <- read_pair_sample(u, columns = model_columns)
  }
  setnames(x,c("focal_publication_year","focal_topic_id"),c("publication_year","topic_id"))
  x[,is_cross_journal:=1L-same_journal]
  x[,log_date_distance:=log1p(publication_date_distance_days)]
  lookup <- panel[universe==u,..columns]
  join_keys <- setdiff(keys,"universe")
  stopifnot(!anyDuplicated(lookup,by=join_keys))
  positions <- lookup[x,on=join_keys,which=TRUE]
  matched <- !is.na(positions)
  if (!all(matched)) x <- x[matched]
  for (name in setdiff(columns,keys)) set(x,j=name,value=lookup[[name]][positions[matched]])
  stopifnot(max(abs(x$log_eff_j-x$openalex_log_eff_j))<1e-10)
  x[,c("analytic_field","publication_year","openalex_log_eff_j","publication_date_distance_days"):=NULL]
  x
}
measures <- c(sim_z="cosine_similarity",coupling_z="bibliographic_coupling_cosine",jaccard_z="shared_topic_jaccard")
interactions <- unlist(lapply(names(measures),function(s)
  c(paste0("same_journal:",s),paste0("log_eff_j:",s),paste0("same_journal:log_eff_j:",s))))
main_terms <- paste(c("is_cross_journal:log_eff_j",paste0("is_cross_journal:",context)),collapse=" + ")
fixed_effects <- "panel_id + topic_id^pair_type + field_year_id^pair_type"
main_formula <- as.formula(paste("tie_count ~",main_terms,"|",fixed_effects))
similarity_terms <- paste("ns(cosine_similarity,df=4) + bibliographic_coupling_cosine + shared_topic_jaccard",
                          "+ author_overlap + institution_overlap + country_overlap + ns(log_date_distance,df=3)")
similarity_formula <- as.formula(paste("tie_count ~",main_terms,"+",similarity_terms,"|",fixed_effects))
formula <- as.formula(paste("tie_count ~",main_terms,"+",similarity_terms,"+",
                            paste(interactions,collapse=" + "),"|",fixed_effects))
fit <- function(formula,data,lean=TRUE) {
  fepois(formula,data,offset=~log_possible_pairs,vcov=~topic_id,
         fixef.rm="perfect_fit",notes=TRUE,fixef.iter=6000,glm.iter=100,
         glm.tol=1e-10,fixef.tol=1e-8,mem.clean=TRUE,lean=lean)
}
fit_absorbed_poisson <- function(y, regressors, effects, topic, eta, beta) {
  n <- length(y)
  p <- ncol(regressors)
  threads <- getFixest_nthreads()
  fe <- fixest:::cpp_index_table_sum(effects, 0, FALSE, FALSE, FALSE, FALSE,
                                     rep(FALSE,length(effects)), threads)
  sizes <- lengths(fe$table)
  order <- order(sizes,decreasing=TRUE)
  ids <- fe$index[order]
  sizes <- sizes[order]
  counts <- unlist(fe$table[order],use.names=FALSE)
  algo <- fixest::demeaning_algo()
  blocks <- split(seq_len(p),(seq_len(p)-1L)%/%9L)
  project <- function(weights) {
    # Demean blocks separately, without retaining dense working matrices from earlier iterations.
    centered <- matrix(0,n,p)
    for (columns in blocks) {
      block <- fixest:::cpp_demean(0,regressors[,columns,drop=FALSE],weights,
        6000L,1e-8,sizes,ids,counts,integer(length(ids)),list(0),0,threads,
        algo$extraProj,algo$iter_warmup,algo$iter_projAfterAcc,algo$iter_grandAcc)
      centered[,columns] <- block$X_demean
      rm(block)
      gc()
    }
    centered
  }
  center_outcome <- function(working, weights) {
    fixest:::cpp_demean(working,0,weights,6000L,1e-8,sizes,ids,counts,integer(length(ids)),
      list(0),0,threads,algo$extraProj,algo$iter_warmup,algo$iter_projAfterAcc,
      algo$iter_grandAcc)$y_demean
  }
  cited <- which(y==1L)
  objective <- function(mean,eta) sum(mean)-sum(eta[cited])
  mean <- exp(eta)
  loss <- objective(mean,eta)
  converged <- FALSE
  for (iteration in seq_len(100L)) {
    working <- eta+(y-mean)/mean
    within_y <- center_outcome(working,mean)
    within_x <- project(mean)
    product <- fixest:::cpp_sparse_products(within_x,mean,within_y,nthreads=threads)
    updated <- drop(solve(product$XtX,product$Xty))
    fit <- working-within_y+fixest:::cpp_xbeta(within_x,updated,threads)
    rm(within_x,within_y,working)
    gc()
    updated_loss <- objective(exp(fit),fit)
    step <- 1
    while (!is.finite(updated_loss) || updated_loss > loss+1e-11*abs(loss)) {
      step <- step/2
      stopifnot(step >= 2^-20)
      fit <- (eta+fit)/2
      updated_loss <- objective(exp(fit),fit)
    }
    if (step < 1) updated <- beta+step*(updated-beta)
    beta <- updated
    eta <- fit
    mean <- exp(eta)
    converged <- abs(updated_loss-loss) < 1e-10*(0.1+abs(updated_loss))
    loss <- updated_loss
    message("Pair PPML | IRLS iteration ",iteration," | objective ",format(loss,digits=13))
    if (converged) break
  }
  stopifnot(converged)
  within_x <- project(mean)
  bread <- solve(fixest:::cpp_crossprod(within_x,mean,threads))
  outcome_score <- y-mean
  topic <- match(topic,unique(topic))
  scores <- vapply(seq_len(p),function(j) drop(rowsum(outcome_score*within_x[,j],topic,reorder=FALSE)),
                  numeric(max(topic)))
  clusters <- nrow(scores)
  nested <- fixest:::cpp_check_nested(ids,list(topic),sizes,n)==1L
  parameters <- if (all(nested)) p+1L else p+sum(sizes)-length(sizes)+1L-sum(sizes[nested]-1L)
  vcov <- bread%*%crossprod(scores)%*%bread*(n-1)/(n-max(parameters,p+1L))*clusters/(clusters-1)
  names(beta) <- rownames(vcov) <- colnames(vcov) <- colnames(regressors)
  standard_error <- sqrt(diag(vcov))
  list(coefficients=beta,covariance=vcov,standard_error=standard_error,
       p_value=2*pt(-abs(beta/standard_error),df=clusters-1L),convStatus=converged,
       iterations=iteration,observations=n)
}
fit_pair_matrix <- function(d, aggregate_coefficients, means = NULL, scales = NULL, status_terms = character()) {
  # All row-level opportunities have unit exposure in this specification.
  n <- nrow(d)
  composition <- paste0("is_cross_journal:", c("log_eff_j",context))
  similarity <- c(paste0("cosine_basis_",1:4),"bibliographic_coupling_cosine","shared_topic_jaccard",
                  "author_overlap","institution_overlap","country_overlap",paste0("date_basis_",1:3))
  terms <- c(composition, similarity, status_terms, if (!is.null(means)) interactions)
  regressors <- matrix(0, n, length(terms), dimnames=list(NULL,terms))
  for (name in c("log_eff_j",context)) {
    regressors[,paste0("is_cross_journal:",name)] <- d[["is_cross_journal"]] * d[[name]]
  }
  for (variable in c("cosine_similarity","log_date_distance")) {
    values <- d[[variable]]
    degrees <- if (variable=="cosine_similarity") 4L else 3L
    basis <- if (variable=="cosine_similarity") "cosine_basis_" else "date_basis_"
    knots <- quantile(values,seq_len(degrees-1L)/degrees,names=FALSE)
    boundaries <- range(values)
    for (start in seq.int(1L,n,by=2000000L)) {
      rows <- seq.int(start,min(start+1999999L,n))
      regressors[rows,paste0(basis,seq_len(degrees))] <-
        ns(values[rows],knots=knots,Boundary.knots=boundaries)
    }
  }
  controls <- c("bibliographic_coupling_cosine","shared_topic_jaccard","author_overlap",
                "institution_overlap","country_overlap")
  for (name in c(controls, status_terms)) regressors[,name] <- d[[name]]
  for (name in names(means)) {
    standardized <- (d[[measures[[name]]]]-means[[name]])/scales[[name]]
    regressors[,paste0("same_journal:",name)] <- d$same_journal*standardized
    regressors[,paste0("log_eff_j:",name)] <- d$log_eff_j*standardized
    regressors[,paste0("same_journal:log_eff_j:",name)] <- d$same_journal*d$log_eff_j*standardized
    rm(standardized)
  }
  d[, topic_boundary := .GRP, by=.(topic_id,pair_type)]
  d[, field_year_boundary := .GRP, by=.(field_year_id,pair_type)]
  effects <- list(panel_id=d$panel_id,topic_boundary=d$topic_boundary,
                  field_year_boundary=d$field_year_boundary)
  y <- d$tie_count
  topic <- d$topic_id
  eta <- d$starting_eta
  beta <- setNames(numeric(ncol(regressors)),colnames(regressors))
  beta[names(aggregate_coefficients)] <- aggregate_coefficients
  d[, (setdiff(names(d),"panel_id")):=NULL]
  rm(values); gc()
  fit_absorbed_poisson(y,regressors,effects,topic,eta,beta)
}
rows <- list(); diagnostics <- list()
term_key <- function(terms) {
  vapply(strsplit(terms,":",fixed=TRUE),function(parts)paste(sort(parts),collapse=":"),character(1))
}
if (sys.nframe() == 0L) {
u <- "full"
message("Reading citation opportunities for ",u)
d <- prepare_pairs(u)
raw_n <- nrow(d)
cell_columns <- c("panel_id","topic_id","field_year_id","pair_type","is_cross_journal","log_eff_j",context)
cells <- d[, .(possible_pairs=.N,tie_count=sum(tie_count)),by=cell_columns]
cells <- cells[, if(.N==2L) .SD,by=panel_id]
cells[, log_possible_pairs:=log(possible_pairs)]
aggregate <- fit(main_formula,cells,lean=FALSE)
stopifnot(aggregate$convStatus)
cells <- cells[obs(aggregate)]
eligible <- cells[d, on=.(panel_id,is_cross_journal), which=TRUE]
d <- d[!is.na(eligible)]
if (matrix_fit || controls_only) {
  starting_means <- aggregate$fitted.values/cells$possible_pairs
  d[, starting_eta:=log(starting_means[eligible[!is.na(eligible)]])]
}
rm(eligible);gc()
d[, log_possible_pairs:=0]
stopifnot(nrow(d)==sum(cells$possible_pairs))
record_diagnostic <- function(model,label,difference=NA_real_) {
  term <- "is_cross_journal:log_eff_j"
  custom <- !inherits(model,"fixest")
  observation_count <- if (custom) model$observations else nobs(model)
  standard_error <- if (custom) model$standard_error else se(model)
  effect <- 100*expm1(log(2)*(coef(model)[[term]]+c(0,-1.96,1.96)*standard_error[[term]]))
  diagnostics[[length(diagnostics)+1L]] <<- data.table(universe=u,specification=label,
    converged=model$convStatus,iterations=max(model$iterations),
    raw_observations=raw_n,observations=observation_count,possible_pairs=nrow(d),topic_year_cells=uniqueN(d$panel_id),
    coefficient=coef(model)[[term]],standard_error=standard_error[[term]],
    effect_percent=effect[1],confidence_low=effect[2],confidence_high=effect[3],
    similarity_reference=if(label=="Primary model with similarity interactions")"Mean of each similarity measure" else "Not applicable",
    coefficient_difference_from_aggregate=difference,
    collinear_variables=paste(model$collin.var,collapse=";"),removed_fe_groups=sum(lengths(model$fixef_removed)))
  message(u," | ",label," | N=",observation_count)
}
record_diagnostic(aggregate,"Primary model on aggregated opportunities")
aggregate_coefficients <- coef(aggregate)
rm(aggregate);gc()
if (controls_only) {
  # The offset model and the pair-level baseline have the same PPML score.
  stopifnot(nrow(d) == 88309710L, !any(vapply(d, anyNA, logical(1))))
  message("Fitting the main specification with the original pair covariates")
  controlled <- fit_pair_matrix(d, aggregate_coefficients)
  stopifnot(controlled$convStatus, controlled$observations == nrow(d))
  record_diagnostic(controlled, "Add original paper-pair controls")
  aligned <- rbindlist(diagnostics)[, .(specification, coefficient, standard_error,
    effect_percent, confidence_low, confidence_high, opportunities = possible_pairs)]
  aligned[1L, specification := "Main subfield-year specification"]
  write_pair_results(aligned, file.path(directory, "pair_aligned_controls.csv"))
  print(aligned)
  quit(save = "no")
}
if (!interactions_only) {
  baseline <- fit(main_formula,d)
  difference <- max(abs(coef(baseline)-aggregate_coefficients))
  stopifnot(baseline$convStatus,nobs(baseline)==nrow(d),difference<1e-5)
  record_diagnostic(baseline,"Primary model on individual opportunities",difference)
  rm(baseline);gc()
}
similarity_means <- vapply(measures,function(name) mean(d[[name]]),numeric(1))
similarity_scales <- vapply(measures,function(name) sd(d[[name]]),numeric(1))
if (!matrix_fit) {
  for (name in names(measures)) {
    set(d,j=name,value=(d[[measures[[name]]]]-similarity_means[[name]])/similarity_scales[[name]])
  }
}
gc()
if (!interactions_only) {
  controlled <- fit(similarity_formula,d)
  stopifnot(controlled$convStatus,nobs(controlled)==nrow(d))
  record_diagnostic(controlled,"Primary model with similarity controls")
  rm(controlled);gc()
}
message(u," | Fitting the similarity interactions")
m <- if (matrix_fit) {
  fit_pair_matrix(d,aggregate_coefficients,similarity_means,similarity_scales)
} else fit(formula,d)
observations <- if (matrix_fit) m$observations else nobs(m)
stopifnot(m$convStatus,observations==nrow(d))
record_diagnostic(m,"Primary model with similarity interactions")
b <- coef(m)
v <- if (matrix_fit) m$covariance else vcov(m)
p <- if (matrix_fit) m$p_value else pvalue(m)
names(b) <- term_key(names(b))
rownames(v) <- colnames(v) <- term_key(rownames(v))
names(p) <- term_key(names(p))
record <- function(label,w,transform=identity) {
  names(w) <- term_key(names(w))
  value <- sum(b[names(w)]*w)
  error <- sqrt(drop(t(w)%*%v[names(w),names(w),drop=FALSE]%*%w))
  ci <- transform(value+c(0,-1.96,1.96)*error)
  variable <- sub(".*:","",label)
  rows[[length(rows)+1L]] <<- data.table(universe=u,specification="Primary topic-year model with all similarity interactions",
    contrast=label,estimate=ci[1],low=ci[2],high=ci[3],observations=observations,
    outcome="Later follow-on cites earlier follow-on (0/1)",
    unit="Coefficient on the log scale; similarity per SD; EffJ in natural logs",
    similarity_mean=similarity_means[[variable]],similarity_sd=similarity_scales[[variable]],
    p_value=if(length(w)==1L && w[1]==1)p[names(w)] else NA_real_)
}
for (term in interactions) record(term,setNames(1,term))
print(rbindlist(rows)[universe==u])
print(rbindlist(diagnostics)[universe==u])
rm(m,d);gc()
write_pair_results(rbindlist(rows),file.path(directory,"pair_similarity_interactions.csv"))
write_pair_results(rbindlist(diagnostics),file.path(directory,"pair_similarity_model_diagnostics.csv"))
}
