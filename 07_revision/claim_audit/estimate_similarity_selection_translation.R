#!/usr/bin/env Rscript
# Evaluate within-topic selection and translate it using the original pair model.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- dirname(normalizePath(script_file))

suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest);library(splines)})

out <- 'revision/analysis/claim_audit'

estimate <- function(m,w) {
 b<-sum(coef(m)[names(w)]*w)
 s<-sqrt(drop(t(w)%*%vcov(m)[names(w),names(w),drop=FALSE]%*%w))
 c(b,s)
}
similarity_cluster_influence <- function(m,w,d) {
 vector <- setNames(numeric(length(coef(m))),names(coef(m)));vector[names(w)]<-w
 row_score <- drop(m$scores %*% (m$cov.iid %*% vector))
 score <- rowsum(row_score,d$focal_topic_id[obs(m)])
 raw <- drop(score)
 wanted <- estimate(m,w)[2]
 setNames(raw*wanted/sqrt(sum(raw^2)),rownames(score))
}

prepare_similarity_gradient <- function(original, d) {
  similarity_sd <- sd(d$cosine_similarity)
  # Infer the fitted spline knots from the complete input.
  values <- d$cosine_similarity[obs(original)]
  cosine_knots <- quantile(d$cosine_similarity, c(.25, .50, .75), names=FALSE)
  cosine_bounds <- range(d$cosine_similarity)
  step <- similarity_sd*1e-5
  chunks <- seq.int(1L, length(values), by=1000000L)
  derivative_sums <- lapply(chunks, function(start) {
    z <- values[start:min(start+999999L,length(values))]
    plus <- ns(z+step,knots=cosine_knots,Boundary.knots=cosine_bounds)
    minus <- ns(z-step,knots=cosine_knots,Boundary.knots=cosine_bounds)
    colSums(plus-minus)
  })
  terms <- names(coef(original))[grepl('^ns\\(cosine_similarity',names(coef(original)))]
  stopifnot(length(terms)==4L)
  gradient_weights <- setNames(Reduce(`+`,derivative_sums) / length(values) / (2*step) * similarity_sd,terms)
  rm(values,derivative_sums)
  list(estimate=estimate(original,gradient_weights),
       influence=similarity_cluster_influence(original,gradient_weights,d), observations=nobs(original),
       similarity_sd=similarity_sd)
}

finish_similarity_translation <- function(d, fitted_gradient) {
  rows <- list()
  u <- "full"
  gradient <- fitted_gradient$estimate
  gradient_influence <- fitted_gradient$influence
  original_n <- fitted_gradient$observations
  d[,sim_z:=(cosine_similarity-mean(cosine_similarity))/fitted_gradient$similarity_sd]
  record <- function(label,b,s,n,unit,transform=identity) {
   values<-transform(b+c(0,-1.96,1.96)*s)
   rows[[length(rows)+1L]] <<- data.table(universe=u,contrast=label,estimate=values[1],low=values[2],high=values[3],
     observations=n,unit=unit)
  }
  record('Original pair model average similarity gradient',gradient[1],gradient[2],original_n,'Log citation rate per similarity SD')
  term <- function(m)names(coef(m))[grepl('same_journal:log_eff_j|log_eff_j:same_journal',names(coef(m)))]
  for (kind in c('Original gap','Within-topic gap')) {
   message(u,' | ',kind)
   if (kind=='Original gap') {
    m <- feols(sim_z~same_journal+same_journal:log_eff_j+ns(log_date_distance,df=3)|focal_work_id+later_year,
      d,vcov=~focal_topic_id,fixef.rm='none',notes=TRUE,mem.clean=TRUE)
   } else {
    m <- feols(sim_z~log_eff_j+same_journal+same_journal:log_eff_j+ns(log_date_distance,df=3)|
      focal_topic_id+field_year+focal_topic_id^same_journal+field_year^same_journal,
      d,vcov=~focal_topic_id,notes=TRUE,mem.clean=TRUE)
    for (label in c('Cross-journal slope','Same-minus-cross slope')) {
     w<-setNames(1,if(label=='Cross-journal slope')'log_eff_j' else term(m))
     value<-estimate(m,w)
     record(paste(label,'per log EffJ'),value[1],value[2],nobs(m),'Similarity SD')
     record(paste(label,'per EffJ doubling'),value[1]*log(2),value[2]*log(2),nobs(m),'Similarity SD')
    }
   }
   w<-setNames(log(2),term(m))
   value<-estimate(m,w)
   record(paste(kind,'per EffJ doubling'),value[1],value[2],nobs(m),'Similarity SD')
   influence_gap<-similarity_cluster_influence(m,w,d)
   common<-union(names(influence_gap),names(gradient_influence))
   a<-b<-setNames(rep(0,length(common)),common)
   a[names(influence_gap)]<-influence_gap;b[names(gradient_influence)]<-gradient_influence
   implied_log <- -value[1]*gradient[1]
   implied_error <- sqrt(sum((gradient[1]*a+value[1]*b)^2))
   record(paste(kind,'implied CJR change'),implied_log,implied_error,nobs(m),'Percent',function(z)100*expm1(z))
   rm(m);gc()
  }
  current <- rbindlist(rows)[universe==u]
  pick <- function(name)current[contrast==name,estimate]
  fwrite(data.table(universe=u,gap_sd=pick('Original gap per EffJ doubling'),
    log_rate_gradient_per_sd=gradient[1],
    implied_cjr_change_percent=pick('Original gap implied CJR change'),
    within_topic_gap_sd_per_doubling=pick('Within-topic gap per EffJ doubling'),
    within_topic_implied_cjr_change_percent=pick('Within-topic gap implied CJR change')),
    file.path('revision/analysis',paste0('similarity_translation_',u,'.csv')))
  print(current)
  write_pair_results(rbindlist(rows),file.path(out,'similarity_selection_translation.csv'))
  d[,sim_z:=NULL]
}

if (sys.nframe() == 0L) {
  setFixest_nthreads(3)
  setDTthreads(3)
  arrow::set_cpu_count(3L)
  source(file.path(helper_dir, "read_pair_sample.R"))
  u <- "full"
  pair_path <- 'results/direct_outcome_gap/pair_level_boundary_pairs.parquet'
  checkpoint <- file.path(out,'similarity_gradient.checkpoint.rds')
  message('Reading citation opportunities for ',u)
  d <- read_pair_sample(u, columns=setdiff(pair_model_columns,'universe'))
  d[, `:=`(later_year=year(later_date),field_year=paste(analytic_field,focal_publication_year),
    log_date_distance=log1p(publication_date_distance_days),log_eff_j=openalex_log_eff_j)]
  d[,c('later_date','analytic_field','focal_publication_year','publication_date_distance_days','openalex_log_eff_j'):=NULL]
  if (file.exists(checkpoint) && file.mtime(checkpoint) >= file.mtime(pair_path)) {
    fitted_gradient <- readRDS(checkpoint)
    stopifnot(fitted_gradient$observations == 67169368L)
  } else {
    message(u,' | Original pair model')
    original <- fepois(tie_count~same_journal+same_journal:log_eff_j+ns(cosine_similarity,df=4)+
      bibliographic_coupling_cosine+shared_topic_jaccard+author_overlap+institution_overlap+country_overlap+
      ns(log_date_distance,df=3)|focal_work_id+later_year,d,vcov=~focal_topic_id,notes=TRUE,
      fixef.iter=6000,mem.clean=TRUE)
    stopifnot(original$convStatus,nobs(original)==67169368L)
    fitted_gradient <- prepare_similarity_gradient(original,d)
    staged <- paste0(checkpoint,'.tmp')
    saveRDS(fitted_gradient,staged)
    stopifnot(file.rename(staged,checkpoint))
    rm(original);gc()
  }
  finish_similarity_translation(d,fitted_gradient)
  unlink(checkpoint)
}
