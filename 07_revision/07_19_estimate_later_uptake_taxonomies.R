#!/usr/bin/env Rscript
# Align family-level later-uptake predictors, units and clustering across taxonomies.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(3)
setDTthreads(3)
O<-'revision/analysis/within_field_taxonomy';D<-file.path(O,'data');res<-list()
args<-commandArgs(TRUE);dir.create(file.path(O,'later_parts'),showWarnings=FALSE)
result_path<-if(length(args))file.path(O,'later_parts',paste0(args[1],'.csv')) else file.path(O,'later_uptake_matched_taxonomy_results.csv')
columns<-c('work_id','universe','analytic_field','publication_year','topic_id','corresponding_author_id','member_count','cross_ties','within_ties',
 'cross_possible_pairs','within_possible_pairs','eligible_late_citers','late_citers_with_handoff',
 'early_member_prior_citations','max_early_member_prior_citations','log_authors','oa_value')
prepare<-function(base){
base[,`:=`(log_early_cross_within_odds=log((cross_ties+.5)/(within_ties+.5)),
 any_early_tie=as.integer(cross_ties+within_ties>0),log_early_total_ties=log1p(cross_ties+within_ties),
 log_early_opportunity_odds=log(cross_possible_pairs/within_possible_pairs),
 log_early_opportunities=log(cross_possible_pairs+within_possible_pairs),log_late_members=log(eligible_late_citers),
 log_early_member_prior_citations=log1p(early_member_prior_citations),
 log_max_early_member_prior_citations=log1p(max_early_member_prior_citations),early_size=as.factor(member_count),
 log_eligible_late_citers=log(eligible_late_citers))]
base
}
f<-late_citers_with_handoff~log_early_cross_within_odds+any_early_tie+log_early_total_ties+
 log_early_opportunity_odds+log_early_opportunities+log_late_members+log_early_member_prior_citations+
 log_max_early_member_prior_citations+log_authors+oa_value|taxonomy_year+early_size+corresponding_author_id
config<-jsonlite::fromJSON(file.path(O,'configuration.json'))
tags<-unlist(lapply(config$selected_k,function(k)paste0('k',k,'_seed',config$seeds)))
baseline_tag<-tags[1]
if(length(args))tags<-args[1]
for(tag in tags){
 message('Loading family panel ',tag)
 base<-as.data.table(read_parquet('revision/analysis/data/later_family.parquet',col_select=all_of(columns)))
 assignment<-as.data.table(read_parquet(file.path(D,'text',paste0(tag,'.parquet'))))
 stopifnot(!anyDuplicated(assignment$work_id))
 d<-prepare(merge(base,assignment,by='work_id',sort=FALSE))
 rm(base,assignment)
 message('Loaded ',nrow(d),' families')
 for(u in c('full','scimago'))for(tax in c('openalex','text')){
  if(tax=='openalex' && tag!=baseline_tag)next
  x<-copy(d[universe==u]);x[,taxonomy_id:=if(tax=='openalex')as.character(topic_id) else paste(analytic_field,text_cluster_id,sep='||')]
  x[,taxonomy_year:=paste(taxonomy_id,publication_year)]
  m<-fepois(f,data=x,offset=~log_eligible_late_citers,vcov=~corresponding_author_id+taxonomy_id,fixef.rm='singleton',notes=TRUE)
  term<-'log_early_cross_within_odds';b<-coef(m)[term];s<-se(m)[term]
  res[[length(res)+1]]<-data.table(configuration=tag,universe=u,taxonomy=tax,coefficient=b,standard_error=s,
   effect_percent=100*expm1(b*log(2)),confidence_low=100*expm1((b-1.96*s)*log(2)),confidence_high=100*expm1((b+1.96*s)*log(2)),
   p_value=pvalue(m)[term],raw_families=nrow(x),estimation_families=nobs(m),
   converged=if(is.null(m$convStatus))TRUE else m$convStatus)
  fwrite(rbindlist(res),result_path)
  message(tag,' ',u,' ',tax,' ',round(100*expm1(b*log(2)),3))
 }
}
