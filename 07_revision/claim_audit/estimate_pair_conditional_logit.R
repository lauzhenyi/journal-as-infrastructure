script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- dirname(normalizePath(script_file))

suppressPackageStartupMessages({library(arrow); library(data.table); library(survival); library(splines); library(Rcpp); library(fixest)})

fit_conditional_logit <- function(design, labels, group_sizes, topic, term, threads) {
  n <- nrow(design)
  scales <- vapply(seq_len(ncol(design)),function(j) sd(design[,j]),numeric(1))
  stopifnot(all(scales > 0),term %in% colnames(design))
  positions <- match(term,colnames(design))
  predictor <- function(beta) fixest:::cpp_xbeta(design,beta/scales,threads)
  previous <- NULL
  cached <- NULL
  evaluate <- function(beta) {
    if (!identical(beta,previous)) {
      value <- conditional_logit_residuals(predictor(beta),group_sizes,labels,threads)
      cached <<- list(objective=value$loss/n,
        gradient=conditional_cross_product(design,value$derivative,threads)/(n*scales))
      previous <<- beta
    }
    cached
  }
  objective <- function(b) evaluate(b)$objective
  gradient <- function(b) evaluate(b)$gradient
  optimum <- optim(rep(0,ncol(design)),objective,gradient,method="BFGS",
                   control=list(maxit=50,reltol=1e-10))
  coefficient <- optimum$par
  for (iteration in seq_len(6L)) {
    value <- evaluate(coefficient)
    error <- max(abs(value$gradient))
    message("Conditional logit | Newton iteration ",iteration,
            " | largest scaled score ",format(error,digits=4))
    hessian <- optimHess(coefficient,objective,gradient,
                         control=list(ndeps=rep(1e-4,ncol(design))))
    if (error < 1e-8) break
    displacement <- solve(hessian,value$gradient)
    step <- 1
    while (objective(coefficient-step*displacement) > value$objective+1e-13) {
      step <- step/2
      stopifnot(step >= 2^-20)
    }
    coefficient <- coefficient-step*displacement
  }
  stopifnot(error < 1e-8)
  target <- replace(numeric(ncol(design)),positions,1/scales[positions])
  direction <- solve(hessian,target)
  fitted <- conditional_logit_residuals(predictor(coefficient),group_sizes,labels,threads)
  influence <- fitted$derivative * predictor(direction) / n
  topic_scores <- rowsum(influence,topic)
  g <- nrow(topic_scores)
  list(estimate=coefficient[positions]/scales[positions],
       se=sqrt(sum(topic_scores^2)*g/(g-1)),clusters=g)
}

conditional_covariates <- function(d, cosine_knots, cosine_boundaries, date_knots, date_boundaries) {
  year_levels <- sort(unique(d$later_year))[-1L]
  controls <- c("bibliographic_coupling_cosine","shared_topic_jaccard","author_overlap",
                "institution_overlap","country_overlap")
  columns <- c("same_journal","same_journal:openalex_log_eff_j",
               paste0("cosine_basis_",1:4), controls, paste0("date_basis_",1:3),
               paste0("later_year_",year_levels))
  design <- matrix(0,nrow(d),length(columns),dimnames=list(NULL,columns))
  design[,"same_journal"] <- d$same_journal
  design[,"same_journal:openalex_log_eff_j"] <- d$same_journal*d$openalex_log_eff_j
  for (control in controls) design[,control] <- d[[control]]
  for (start in seq.int(1L,nrow(d),by=1000000L)) {
    rows <- seq.int(start,min(start+999999L,nrow(d)))
    design[rows,paste0("cosine_basis_",1:4)] <- ns(d$cosine_similarity[rows],knots=cosine_knots,
                                                 Boundary.knots=cosine_boundaries)
    design[rows,paste0("date_basis_",1:3)] <- ns(d$log_date_distance[rows],knots=date_knots,
                                                Boundary.knots=date_boundaries)
  }
  for (year in year_levels) design[,paste0("later_year_",year)] <- d$later_year==year
  design
}

if (sys.nframe() == 0L) {
threads <- as.integer(Sys.getenv("JASIST_LOGIT_THREADS","4"))
setFixest_nthreads(threads)
setDTthreads(min(4L,threads))
arrow::set_cpu_count(min(4L,threads))

specification <- tie_count ~ same_journal + same_journal:openalex_log_eff_j +
  ns(cosine_similarity,knots=cosine_knots,Boundary.knots=cosine_boundaries) +
  bibliographic_coupling_cosine + shared_topic_jaccard + author_overlap + institution_overlap +
  country_overlap + ns(log_date_distance,knots=date_knots,Boundary.knots=date_boundaries) +
  factor(later_year) + strata(focal_work_id)
term <- "same_journal:openalex_log_eff_j"
directory <- "revision/analysis/claim_audit"
source(file.path(helper_dir, "read_pair_sample.R"))
output <- file.path(directory,"pair_conditional_logit_results.csv")
checkpoint <- sub("\\.csv$", ".checkpoint.csv", output)
pair_path <- "results/direct_outcome_gap/pair_level_boundary_pairs.parquet"
u <- "full"
message("Reading citation opportunities for ",u)
d <- read_pair_sample(u, columns=setdiff(pair_model_columns,
  c("universe","analytic_field","focal_publication_year")))
d[, `:=`(later_year=year(later_date), log_date_distance=log1p(publication_date_distance_days))]
d[, c("later_date","publication_date_distance_days") := NULL]
# Retain the original spline bases when conditioning removes uninformative families.
cosine_knots <- quantile(d$cosine_similarity, c(.25, .50, .75), names=FALSE)
cosine_boundaries <- range(d$cosine_similarity)
date_knots <- quantile(d$log_date_distance, c(1/3, 2/3), names=FALSE)
date_boundaries <- range(d$log_date_distance)
eligibility <- d[, .(events=sum(tie_count), opportunities=.N), by=focal_work_id]
d <- d[focal_work_id %chin% eligibility[events>0 & events<opportunities, focal_work_id]]
rm(eligibility);gc()
if (file.exists(checkpoint) && file.mtime(checkpoint) >= file.mtime(pair_path)) {
  conditional <- fread(checkpoint)
  stopifnot(nrow(conditional)==1L,conditional$pairs==nrow(d))
} else {
  setorder(d,focal_work_id)
  sourceCpp(file.path(helper_dir, "conditional_logit_scores.cpp"))
  message(u," | Exact conditional logit | N=",nrow(d))
  groups <- d[,.(n=.N,topic=first(focal_topic_id),n_topics=uniqueN(focal_topic_id)),by=focal_work_id]
  stopifnot(all(groups$n_topics==1L))
  if ("--compact-exact" %in% commandArgs(TRUE)) {
    design <- conditional_covariates(d,cosine_knots,cosine_boundaries,date_knots,date_boundaries)
    estimate <- fit_conditional_logit(design,as.integer(d$tie_count),groups$n,d$focal_topic_id,term,8L)
    b <- estimate$estimate
    se <- estimate$se
    clusters <- estimate$clusters
    rm(design)
  } else {
    m <- clogit(specification,data=d,method="exact",x=TRUE,y=TRUE,
                control=coxph.control(iter.max=35,eps=1e-9))
    stopifnot(all(is.finite(coef(m))), m$iter < 35)
    stopifnot(nrow(d)==nrow(m$x),identical(as.integer(d$tie_count),as.integer(m$y[,2])))
    coefs <- coef(m)
    score <- conditional_group_scores(m$x,groups$n,as.integer(d$tie_count),drop(m$x%*%coefs))
    stopifnot(max(abs(colSums(score)))<0.2)
    topic_score <- rowsum(score,groups$topic)
    draws <- topic_score %*% m$var[,which(names(coefs)==term)]
    clusters <- nrow(topic_score)
    se <- sqrt(sum(draws^2) * clusters/(clusters-1))
    b <- coefs[[term]]
    rm(m,score,topic_score)
  }
  odds <- 100*expm1(log(2)*(b+c(0,-1.96,1.96)*se))
  conditional <- data.table(universe=u, pairs=nrow(d), informative_families=nrow(groups), topic_clusters=clusters,
    coefficient=b, standard_error=se, odds_ratio_change_percent=odds[1],confidence_low=odds[2],confidence_high=odds[3])
  write_pair_results(conditional, checkpoint)
  rm(groups); gc()
}
if ("--conditional-only" %in% commandArgs(TRUE)) quit(save="no")
message(u," | Logit with focal-paper fixed effects | N=",nrow(d))
  unconditional <- feglm(tie_count ~ same_journal + same_journal:openalex_log_eff_j +
    ns(cosine_similarity,knots=cosine_knots,Boundary.knots=cosine_boundaries) +
    bibliographic_coupling_cosine + shared_topic_jaccard +
    author_overlap + institution_overlap + country_overlap +
    ns(log_date_distance,knots=date_knots,Boundary.knots=date_boundaries) |
    focal_work_id+later_year, data=d, family="binomial", vcov=~focal_topic_id,
    fixef.rm="perfect_fit", notes=FALSE, verbose=1, glm.iter=100, glm.tol=1e-9,
    fixef.iter=100000, fixef.tol=1e-9, mem.clean=TRUE, lean=TRUE)
  stopifnot(unconditional$convStatus,nobs(unconditional)==nrow(d))
  unconditional_b <- coef(unconditional)[[term]]
  unconditional_se <- sqrt(vcov(unconditional)[term,term])
rm(d)
unconditional_odds <- 100*expm1(log(2)*(unconditional_b+c(0,-1.96,1.96)*unconditional_se))
conditional[, `:=`(unconditional_odds_ratio_change_percent=unconditional_odds[1],
  unconditional_confidence_low=unconditional_odds[2],unconditional_confidence_high=unconditional_odds[3])]
print(conditional)
rm(unconditional); gc()
write_pair_results(conditional,output)
unlink(checkpoint)
}
