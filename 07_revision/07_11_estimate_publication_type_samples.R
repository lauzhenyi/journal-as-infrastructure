#!/usr/bin/env Rscript
# Estimate core-publication and PubMed-type restrictions with common-sample comparisons.
script_file <- if (sys.nframe() > 0L) {
  sys.frame(1)$ofile
} else {
  sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
}
helper_dir <- file.path(dirname(normalizePath(script_file)), "claim_audit")

suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest);library(splines)})
setFixest_nthreads(3)
setDTthreads(3)
arrow::set_cpu_count(3L)
O<-'revision/analysis';D<-file.path(O,'data');args<-commandArgs(TRUE);mode<-if(length(args))args[1] else 'all';res<-list()
record<-function(m,label,u,term,n,direction=1){
 b<-coef(m)[term];s<-se(m)[term]
 res[[length(res)+1]]<<-data.table(universe=u,specification=label,coefficient=b,standard_error=s,
 effect_percent=100*expm1(direction*b*log(2)),confidence_low=100*expm1((direction*b-1.96*s)*log(2)),confidence_high=100*expm1((direction*b+1.96*s)*log(2)),
 p_value=pvalue(m)[term],raw_observations=n,observations=nobs(m),converged=if(is.null(m$convStatus))TRUE else m$convStatus)
}
if(mode%in%c('all','core')){
 d<-as.data.table(read_parquet(file.path(D,'core_publications_panel.parquet')))
 d[,`:=`(is_cross_journal=1-as.integer(same_journal),pair_type=ifelse(same_journal,'within','cross'),
 panel_id=paste(analytic_field,publication_year,topic_id),field_year_id=paste(analytic_field,publication_year),log_possible_pairs=log(possible_pairs))]
 for(u in c('full','scimago')){
  x<-d[universe==u & possible_pairs>0]
  m<-fepois(tie_count~is_cross_journal:log_eff_j+is_cross_journal:log_cell_n+is_cross_journal:top1_journal_share+
   is_cross_journal:oa_share+is_cross_journal:mean_log_authors+is_cross_journal:mean_log_sjr|
   panel_id+topic_id^pair_type+field_year_id^pair_type,data=x,offset=~log_possible_pairs,vcov=~topic_id,fixef.rm='perfect_fit',notes=TRUE)
  record(m,'Core publications: core source, English, authors, affiliations',u,'is_cross_journal:log_eff_j',nrow(x))
 }
 fwrite(rbindlist(res),file.path(O,'core_publication_results.csv'))
}
if(mode%in%c('all','medicine')){
 source(file.path(helper_dir, "read_pair_sample.R"))
 res<-list();coverage<-list()
 types<-as.data.table(read_parquet(file.path(D,'pubmed_publication_types.parquet')))
 metadata<-as.data.table(read_parquet(file.path(D,'work_metadata.parquet'),col_select=c('work_id','pmid')))
 metadata<-metadata[!is.na(pmid)]
 metadata[,pmid:=sub('.*/','',pmid)]
 typed<-metadata[types[publication_types!=''],on='pmid',nomatch=0L,.(work_id,excluded_nonresearch)]
 stopifnot(!anyDuplicated(typed,by='work_id'))
 rm(metadata,types);gc()
 f<-tie_count~same_journal+same_journal:log_eff_j+ns(cosine_similarity,df=4)+author_overlap+institution_overlap+country_overlap+ns(log_date_distance,df=3)|
 focal_work_id+later_year+focal_topic_id^same_journal+focal_publication_year^same_journal
 for(u in c('full','scimago')){
  columns<-c(setdiff(pair_model_columns,c('analytic_field','bibliographic_coupling_cosine','shared_topic_jaccard')),
             'later_work_id','earlier_work_id')
  d<-read_pair_sample(u,file.path(D,'pairs_enriched.parquet'),columns=columns,field_name='medicine')
  d[,`:=`(log_eff_j=openalex_log_eff_j,later_year=year(later_date),log_date_distance=log1p(publication_date_distance_days))]
  d[,later_excluded:=typed[.(later_work_id),on=.(work_id),excluded_nonresearch]]
  d[,earlier_excluded:=typed[.(earlier_work_id),on=.(work_id),excluded_nonresearch]]
  coverage[[u]]<-d[,.(raw_pairs=.N,both_types_observed=sum(!is.na(later_excluded)&!is.na(earlier_excluded)),
    nonresearch_pair=sum((later_excluded|earlier_excluded)&!is.na(later_excluded)&!is.na(earlier_excluded),na.rm=TRUE)),by=universe]
  for(tag in c('All Medicine pairs','PubMed types observed for both papers','Remove non-research publication types')){
   message(u,' | ',tag)
   x<-switch(tag,'All Medicine pairs'=d,
     'PubMed types observed for both papers'=d[!is.na(later_excluded)&!is.na(earlier_excluded)],
     'Remove non-research publication types'=d[!later_excluded & !earlier_excluded])
   m<-fepois(f,data=x,vcov=~focal_topic_id+later_work_id+earlier_work_id,fixef.rm='perfect_fit',
     notes=TRUE,mem.clean=TRUE,lean=TRUE)
   stopifnot(isTRUE(m$convStatus))
   record(m,tag,u,'same_journal:log_eff_j',nrow(x),-1)
   rm(x,m);gc()
  }
  rm(d);gc()
 }
 fwrite(rbindlist(res),file.path(O,'pubmed_type_results.csv'))
 fwrite(rbindlist(coverage),file.path(O,'pubmed_type_coverage.csv'))
}
