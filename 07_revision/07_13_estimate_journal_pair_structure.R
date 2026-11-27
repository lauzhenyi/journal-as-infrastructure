#!/usr/bin/env Rscript
# Estimate journal proximity, within-topic change, similarity and dependence checks.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- file.path(dirname(normalizePath(script_file)), "claim_audit")

suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest);library(splines)})
setFixest_nthreads(4)
setDTthreads(4)
arrow::set_cpu_count(4L)
out <- 'revision/analysis';dir.create(out,recursive=TRUE,showWarnings=FALSE)
source(file.path(helper_dir, "read_pair_sample.R"))
controls_only <- '--controls-only' %in% commandArgs(TRUE)
requested_only <- controls_only || '--journal-and-controls' %in% commandArgs(TRUE)
prepare_pairs <- function(u) {
  if (requested_only) {
    columns <- setdiff(pair_model_columns, c('universe','analytic_field','focal_publication_year'))
    if (!controls_only) columns <- c(columns,'later_source_id','earlier_source_id')
    d <- read_pair_sample(u, columns=columns)
    stopifnot(!any(vapply(d, anyNA, logical(1))))
    d[, `:=`(later_year=year(later_date),log_date_distance=log1p(publication_date_distance_days),
      log_eff_j=openalex_log_eff_j)]
    d[, c('later_date','publication_date_distance_days','openalex_log_eff_j') := NULL]
    return(d)
  }
  d <- read_pair_sample(u,columns=c('universe','focal_work_id','focal_topic_id','focal_publication_year',
    'later_date','analytic_field','later_work_id','earlier_work_id','later_source_id','earlier_source_id',
    'openalex_log_eff_j','cosine_similarity','bibliographic_coupling_cosine','shared_topic_jaccard',
    'author_overlap','institution_overlap','country_overlap','publication_date_distance_days','same_journal','tie_count'))
  d[,`:=`(row_id=.I,later_year=as.integer(format(later_date,'%Y')),
    field_year=paste(analytic_field,focal_publication_year),log_date_distance=log1p(publication_date_distance_days),
    log_eff_j=openalex_log_eff_j)]
  d[,ordered_journal_pair:=.GRP,by=.(later_source_id,earlier_source_id)]
  d[,unordered_journal_pair:=.GRP,by=.(pmin(later_source_id,earlier_source_id),pmax(later_source_id,earlier_source_id))]
  d[,dyad_id:=.GRP,by=.(later_work_id,earlier_work_id)]
  d[,sim_z:=(cosine_similarity-mean(cosine_similarity))/sd(cosine_similarity)]
  d[,coupling_z:=as.numeric(scale(bibliographic_coupling_cosine))]
  d[,jaccard_z:=as.numeric(scale(shared_topic_jaccard))]
  d
}
results <- list(); diagnostics <- list()
journal_pair_support <- list()
checkpoint <- file.path(out,'pair_structure_results.partial.rds')
pair_path <- 'results/direct_outcome_gap/pair_level_boundary_pairs.parquet'
if (requested_only && file.exists(checkpoint) && file.mtime(checkpoint)>=file.mtime(pair_path)) {
  saved <- readRDS(checkpoint)
  results <- saved$results
  diagnostics <- saved$diagnostics
  journal_pair_support <- saved$journal_pair_support
}
save_checkpoint <- function() {
  staged <- paste0(checkpoint,'.tmp')
  saveRDS(list(results=results,diagnostics=diagnostics,journal_pair_support=journal_pair_support),staged)
  stopifnot(file.rename(staged,checkpoint))
}
resume <- Sys.getenv('PAIR_ANALYSIS_RESUME')=='1'
if(resume){
 results<-list(fread(file.path(out,'pair_structure_results.csv')))
 diagnostics<-list(fread(file.path(out,'pair_model_diagnostics.csv')))
}
basic <- 'ns(cosine_similarity,df=4)+bibliographic_coupling_cosine+shared_topic_jaccard+author_overlap+institution_overlap+country_overlap+ns(log_date_distance,df=3)'
clean <- 'ns(cosine_similarity,df=4)+author_overlap+institution_overlap+country_overlap+ns(log_date_distance,df=3)'
base_fe <- 'focal_work_id+later_year'
change_fe <- paste0(base_fe,'+focal_topic_id^same_journal+field_year^same_journal')
term <- 'same_journal:log_eff_j'
omitted_controls <- c(
  'Original pair model without topic Jaccard' = paste(clean, '+ bibliographic_coupling_cosine'),
  'Original pair model without bibliographic coupling' = paste(clean, '+ shared_topic_jaccard'),
  'Original pair model without either overlap control' = clean
)
record <- function(m,label,u,raw_n,reference=NA_real_,kind='CJR',target=term){
  if(!target %in% names(coef(m)))target<-paste(rev(strsplit(target,':',fixed=TRUE)[[1]]),collapse=':')
  if(!target %in% names(coef(m))) stop(paste('Missing target',target,label))
  b<-unname(coef(m)[target]);s<-unname(se(m)[target]);sgn<-if(kind=='CJR') -1 else 1
  if(grepl('sim_z|coupling_z|jaccard_z',target))kind<-'gradient'
  results[[length(results)+1]] <<- data.table(universe=u,specification=label,term=target,coefficient=b,standard_error=s,
    effect_for_effj_doubling=if(kind=='CJR')100*expm1(-b*log(2)) else if(kind=='gradient')b else b*log(2),
    confidence_low=if(kind=='CJR')100*expm1(-(b+1.96*s)*log(2)) else if(kind=='gradient')b-1.96*s else (b-1.96*s)*log(2),
    confidence_high=if(kind=='CJR')100*expm1(-(b-1.96*s)*log(2)) else if(kind=='gradient')b+1.96*s else (b+1.96*s)*log(2),
    p_value=pvalue(m)[target],raw_observations=raw_n,observations=nobs(m),
    percent_of_reference=100*nobs(m)/reference,effect_unit=if(kind=='CJR')'Percent CJR change' else if(kind=='gradient')'Unscaled log citation-rate gradient coefficient' else 'SD similarity change')
  diagnostics[[length(diagnostics)+1]] <<- data.table(universe=u,specification=label,converged=if(is.null(m$convStatus)) TRUE else m$convStatus,
    iterations=if(is.null(m$iterations)) NA_integer_ else max(m$iterations),raw_observations=raw_n,observations=nobs(m),
    collinear_variables=paste(m$collin.var,collapse=';'),removed_fe_groups=sum(lengths(m$fixef_removed)))
  if (requested_only) {
    save_checkpoint()
  } else {
    fwrite(rbindlist(results,fill=TRUE),file.path(out,'pair_structure_results.csv'))
    fwrite(rbindlist(diagnostics,fill=TRUE),file.path(out,'pair_model_diagnostics.csv'))
  }
  message(u,' | ',label,' | ',round(b,5),' | N=',nobs(m))
}
fit <- function(x,fe=base_fe,controls=basic,rhs=paste('same_journal+',term),vc=~focal_topic_id,wt=NULL,
                lean=requested_only){
  if(grepl('^same_journal',fe,fixed=TRUE)) rhs<-term
  f <- as.formula(paste('tie_count~',rhs,'+',controls,'|',fe))
  fepois(f,data=x,vcov=vc,weights=wt,fixef.rm='perfect_fit',notes=TRUE,
         mem.clean=TRUE,fixef.iter=6000,glm.iter=50,lean=lean)
}
if (requested_only) {
  retained_rows <- function(data, fe) {
    support <- fepois(as.formula(paste('tie_count ~ 1 |',fe)), data,
      fixef.rm='perfect_fit', only.env=TRUE, mem.clean=TRUE, notes=FALSE)
    rows <- seq_len(support$nobs_origin)
    for (selection in support$res$obs_selection) rows <- rows[selection]
    stopifnot(length(rows)==support$nobs)
    rows
  }
  pair_effects <- if (controls_only) character() else c('unordered_journal_pair','ordered_journal_pair')
  baseline_label <- 'Baseline: family and later-year FE'
  expected_specs <- c(baseline_label,names(omitted_controls))
  if (!controls_only) expected_specs <- c(expected_specs,paste('Journal-pair FE:',pair_effects),
    paste('Common-sample baseline:',pair_effects))
  for (u in "full") {
    previous <- if (length(results)) rbindlist(results)[universe==u] else
      data.table(specification=character(),observations=integer())
    done <- previous$specification
    if (all(expected_specs %in% done) && (controls_only || !is.null(journal_pair_support[[u]]))) next
    message('Reading citation opportunities for ',u)
    x <- prepare_pairs(u)
    n <- nrow(x)
    if (baseline_label %in% done) {
      reference <- previous[specification==baseline_label,observations]
    } else {
      message(u,' | ',baseline_label)
      b <- fit(x)
      stopifnot(isTRUE(b$convStatus))
      reference <- nobs(b)
      record(b,baseline_label,u,n,reference)
      rm(b); gc()
    }
    for (pair_fe in pair_effects) {
      journal_label <- paste('Journal-pair FE:',pair_fe)
      common_label <- paste('Common-sample baseline:',pair_fe)
      need_support <- pair_fe=='ordered_journal_pair' && is.null(journal_pair_support[[u]])
      if (all(c(journal_label,common_label) %in% done) && !need_support) next
      if (pair_fe=='ordered_journal_pair') {
        x[, (pair_fe):=.GRP, by=.(later_source_id,earlier_source_id)]
      } else {
        x[, (pair_fe):=.GRP, by=.(pmin(later_source_id,earlier_source_id),pmax(later_source_id,earlier_source_id))]
      }
      fe <- paste(base_fe,pair_fe,sep='+')
      if (journal_label %in% done) {
        model_n <- previous[specification==journal_label,observations]
      } else {
        message(u,' | ',journal_label)
        m <- fit(x,fe=fe,rhs=term)
        stopifnot(isTRUE(m$convStatus))
        record(m,journal_label,u,n,reference)
        model_n <- nobs(m)
        rm(m); gc()
      }
      retained <- retained_rows(x,fe)
      stopifnot(length(retained)==model_n)
      if (need_support) {
        original <- retained_rows(x,base_fe)
        stopifnot(length(original)==reference)
        kept <- logical(n)
        kept[retained] <- TRUE
        support <- x[original,.(same_journal,tie_count,cosine_similarity,log_eff_j,ordered_journal_pair)]
        support[,retained_by_directed_journal_pair_fe:=kept[original]]
        journal_pair_support[[u]] <- support[,{
          pair_sizes <- tabulate(match(ordered_journal_pair,unique(ordered_journal_pair)))
          .(observations=.N,citation_rate=mean(tie_count),ordered_journal_pairs=length(pair_sizes),
            median_opportunities_per_pair=median(pair_sizes),mean_similarity=mean(cosine_similarity),
            median_effj=exp(median(log_eff_j)))
        },by=.(retained_by_directed_journal_pair_fe,same_journal)][,universe:=u]
        rm(original,kept,support);gc()
        save_checkpoint()
      }
      x[, (pair_fe):=NULL]
      if (!common_label %in% done) {
        common <- x[retained]
        message(u,' | ',common_label)
        m <- fit(common)
        stopifnot(isTRUE(m$convStatus),nobs(m)==nrow(common))
        record(m,common_label,u,nrow(common),reference)
        rm(m,common); gc()
      }
      rm(retained); gc()
    }
    if (!controls_only) x[, c('later_source_id','earlier_source_id'):=NULL]
    for (label in setdiff(names(omitted_controls),done)) {
      message(u,' | ',label)
      m <- fit(x,controls=omitted_controls[[label]])
      stopifnot(isTRUE(m$convStatus),nobs(m)==reference)
      record(m,label,u,n,reference)
      rm(m); gc()
    }
    rm(x); gc()
  }
  for (name in c('pair_structure_results','pair_model_diagnostics')) {
    path <- file.path(out,paste0(name,'.csv'))
    current <- if (name=='pair_structure_results') results else diagnostics
    updates <- rbindlist(current)
    old <- fread(path)[!updates,on=.(universe,specification)]
    staged <- sub('\\.csv$','.partial.csv',path)
    fwrite(rbindlist(list(old,updates),use.names=TRUE,fill=TRUE),staged)
    stopifnot(file.rename(staged,path))
  }
  if (controls_only) {
    if (!length(journal_pair_support)) unlink(checkpoint)
    quit(save='no')
  }
  common_path <- file.path(out,'claim_audit','pairs_primary_common_samples.csv')
  common_updates <- rbindlist(results)[universe=='full' &
    grepl('^(Journal-pair FE|Common-sample baseline):',specification)]
  common_updates[, `:=`(
    comparison=ifelse(grepl(' unordered_journal_pair$',specification),'unordered_journals','ordered_journals'),
    specification=ifelse(startsWith(specification,'Journal-pair FE:'),
      'Journal-pair fixed effects','Original on retained sample'),
    effect_percent=effect_for_effj_doubling
  )]
  common_columns <- names(fread(common_path,nrows=0L))
  old <- fread(common_path)[!common_updates,on=.(universe,comparison,specification)]
  staged <- sub('\\.csv$','.partial.csv',common_path)
  fwrite(rbindlist(list(old,common_updates[,..common_columns]),use.names=TRUE),staged)
  stopifnot(file.rename(staged,common_path))
  support <- rbindlist(journal_pair_support)
  setcolorder(support,c('universe','retained_by_directed_journal_pair_fe','same_journal'))
  write_pair_results(support,file.path(out,'claim_audit','journal_pair_support.csv'))
  unlink(checkpoint)
  quit(save='no')
}
for(u in "full"){
  x<-prepare_pairs(u);n<-nrow(x)
  if(!(resume && u=='full')){
  b<-fit(x);reference<-nobs(b);record(b,'Baseline: family and later-year FE',u,n,reference)
  baseline_rows <- obs(b)
  rm(b); gc()
  for(pair_fe in c('unordered_journal_pair','ordered_journal_pair')){
    m<-fit(x,fe=paste(base_fe,pair_fe,sep='+'),rhs=term)
    record(m,paste('Journal-pair FE:',pair_fe),u,n,reference)
    z<-x[obs(m)];common<-fit(z)
    record(common,paste('Common-sample baseline:',pair_fe),u,nrow(z),reference)
    rm(m,z,common); gc()
  }
  m<-fit(x,fe=change_fe);record(m,'Topic-by-boundary and field-year-by-boundary FE',u,n,reference)
  rm(m); gc()
  for (label in names(omitted_controls)) {
    sensitivity <- fit(x, fe=base_fe, controls=omitted_controls[[label]])
    stopifnot(identical(obs(sensitivity), baseline_rows), isTRUE(sensitivity$convStatus))
    record(sensitivity, label, u, n, reference)
    rm(sensitivity); gc()
  }
  rm(baseline_rows)
  interaction_terms<-unlist(lapply(c('sim_z','coupling_z','jaccard_z'),function(s)
    c(paste0('same_journal:',s),paste0('log_eff_j:',s),paste0('same_journal:log_eff_j:',s))))
  inter<-paste(basic,'+',paste(interaction_terms,collapse='+'))
  mi<-fit(x,fe=base_fe,controls=inter)
  for(t in interaction_terms){
    record(mi,'Similarity gradient interaction',u,n,reference,'gradient',t)
  }
  rm(mi); gc()
  inference_baseline <- fit(x, fe=change_fe, controls=clean)
  for(vc in list(~focal_topic_id+later_work_id,~focal_topic_id+later_work_id+earlier_work_id,~focal_topic_id+focal_work_id+dyad_id+later_work_id)){
    label<-paste('Multiway clustering',paste(all.vars(vc),collapse='+'))
    # Recompute the covariance on the same point estimate and sample.
    mm<-summary(inference_baseline,vcov=vc);record(mm,label,u,n,reference)
  }
  rm(inference_baseline,mm); gc()
  setorder(x,later_work_id,earlier_work_id,focal_work_id)
  unique_x<-x[!duplicated(dyad_id)]
  mu<-fit(unique_x,fe=change_fe,controls=clean);record(mu,'Unique dyads: lexically first focal family',u,nrow(unique_x),reference)
  rm(mu,unique_x); gc()
  x[,analysis_weight:=1/.N,by=dyad_id]
  mw<-fit(x,fe=change_fe,controls=clean,wt=~analysis_weight);record(mw,'Inverse dyad multiplicity weights',u,n,reference)
  rm(mw); gc()
  x[,analysis_weight:=1/.N,by=focal_work_id]
  mw<-fit(x,fe=change_fe,controls=clean,wt=~analysis_weight);record(mw,'Equal-family weights',u,n,reference)
  rm(mw); gc()
  }
  # Cross-journal semantic slope and the additional same-journal slope share topic FE.
  ms<-feols(sim_z~log_eff_j+same_journal+same_journal:log_eff_j+ns(log_date_distance,df=3)|
    focal_topic_id+field_year+focal_topic_id^same_journal+field_year^same_journal,
    data=x,vcov=~focal_topic_id,notes=TRUE)
  record(ms,'Within-topic cross-journal similarity slope',u,n,NA,'similarity','log_eff_j')
  record(ms,'Within-topic same-minus-cross similarity slope',u,n,NA,'similarity',term)
  fwrite(x[,.(raw_pairs=.N,unique_dyads=uniqueN(dyad_id),focal_families=uniqueN(focal_work_id)),by=same_journal],
    file.path(out,paste0('dyad_multiplicity_',u,'.csv')))
  rm(ms,x); gc()
}
# Use the original paper-pair curve for the reviewer-requested scale translation.
source(file.path(helper_dir, "estimate_similarity_selection_translation.R"))
