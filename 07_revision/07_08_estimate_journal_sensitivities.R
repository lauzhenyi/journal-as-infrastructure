#!/usr/bin/env Rscript
# Estimate publication, timing, family-size, and split-half sensitivities.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(3)
setDTthreads(3)
O<-'revision/analysis';D<-file.path(O,'data');res<-list()
if(Sys.getenv('SENSITIVITY_PAIR_ONLY')=='1')stop('The directed paper-pair sensitivity fits were removed.')
timing_only<-Sys.getenv('SENSITIVITY_TIMING_ONLY')=='1'
if(timing_only)res<-list(fread(file.path(O,'sensitivity_results.csv'))[!startsWith(specification,'Complete follow-on exposure sample')])
result_path<-file.path(O,if(timing_only)'follow_on_timing_results.csv' else 'sensitivity_results.csv')
record<-function(m,label,u,term,raw_n,design='Topic-year'){
 if(!term%in%names(coef(m)))stop(paste('Missing term',label,term))
 b<-coef(m)[term];s<-se(m)[term];direction<-if(startsWith(term,'same_journal')) -1 else 1
 res[[length(res)+1]]<<-data.table(universe=u,specification=label,design=design,coefficient=b,standard_error=s,
  effect_percent=100*expm1(direction*b*log(2)),
  confidence_low=100*expm1((direction*b-1.96*s)*log(2)),confidence_high=100*expm1((direction*b+1.96*s)*log(2)),
  p_value=pvalue(m)[term],raw_observations=raw_n,observations=nobs(m),
  converged=if(is.null(m$convStatus))TRUE else m$convStatus)
 fwrite(rbindlist(res,fill=TRUE),result_path)
 message(u,' ',label,' ',round(res[[length(res)]]$effect_percent,3),' N=',nobs(m))
}
ctx<-'is_cross_journal:log_cell_n+is_cross_journal:top1_journal_share+is_cross_journal:oa_share+is_cross_journal:mean_log_authors+is_cross_journal:mean_log_sjr'
prep<-function(d){
 d[,`:=`(field_year_id=paste(analytic_field,publication_year),panel_id=paste(analytic_field,publication_year,topic_id),
   log_possible_pairs=log(possible_pairs))];d
}
fit_topic<-function(x,exposure='log_eff_j',family=FALSE){
 fe<-if(family)'focal_work_id+topic_id^pair_type+field_year_id^pair_type' else 'panel_id+topic_id^pair_type+field_year_id^pair_type'
 fepois(as.formula(paste('tie_count~is_cross_journal:',exposure,'+',ctx,'|',fe)),data=x,offset=~log_possible_pairs,
  vcov=~topic_id,fixef.rm='perfect_fit',notes=TRUE)
}
if(!timing_only)for(tag in c('core_sources','exclude_mdpi_frontiers','exclude_five_largest_oa_publishers')){
 d<-as.data.table(read_parquet(file.path(D,paste0(tag,'_panel.parquet'))))
 d[,`:=`(is_cross_journal=1-as.integer(same_journal),pair_type=ifelse(same_journal,'within','cross'))]
 d<-prep(d[possible_pairs>0])
 for(u in c('full','scimago')){x<-d[universe==u];m<-fit_topic(x);record(m,tag,u,'is_cross_journal:log_eff_j',nrow(x))}
}
long_family<-function(f){
 a<-copy(f);a[,`:=`(is_cross_journal=0L,pair_type='within',possible_pairs=within_possible_pairs,tie_count=within_ties)]
 b<-copy(f);b[,`:=`(is_cross_journal=1L,pair_type='cross',possible_pairs=cross_possible_pairs,tie_count=cross_ties)]
 prep(rbindlist(list(a,b),fill=TRUE)[possible_pairs>0])
}
f<-as.data.table(read_parquet(file.path(D,'family_timing.parquet')))
f[,log_cell_n:=log(cell_n)]
g<-as.data.table(read_parquet(file.path(D,'followon_timing.parquet')))
f<-merge(f,g[,.(universe,focal_work_id,exposure_observed,followon_log_eff_j)],by=c('universe','focal_work_id'))
for(u in c('full','scimago')){
 x<-f[universe==u & within_possible_pairs>0 & cross_possible_pairs>0]
 a<-long_family(x)
 if(!timing_only)for(ex in c('log_eff_j','leaveout_log_eff_j')){
  m<-fit_topic(a,ex,TRUE);record(m,paste('Family timing',ex),u,paste0('is_cross_journal:',ex),nrow(a),'Focal family')
 }
 x<-x[exposure_observed==member_count & !is.na(followon_log_eff_j)];a<-long_family(x)
 for(ex in c('log_eff_j','followon_log_eff_j')){
  m<-fit_topic(a,ex,TRUE);record(m,paste('Complete follow-on exposure sample',ex),u,paste0('is_cross_journal:',ex),nrow(a),'Focal family')
 }
}
rm(f,g);gc()
if(timing_only)quit(status=0)
# Opportunity-weighted and equally weighted families are separate estimands.
all<-as.data.table(read_parquet(file.path(D,'families_all.parquet')))[publication_year>=2016 & member_count>=2]
cut<-as.data.table(read_parquet(file.path(D,'family_size_cutoffs.parquet')))
all<-merge(all,cut,by='universe')
for(u in c('full','scimago'))for(tag in c('Capped 2-20','Uncapped','Exclude top 1 percent by size','Uncapped equal-family opportunities')){
 x<-all[universe==u]
 if(tag=='Capped 2-20')x<-x[member_count<=20]
 if(tag=='Exclude top 1 percent by size')x<-x[member_count<=p99]
 x[,w:=if(tag=='Uncapped equal-family opportunities')1/(within_possible_pairs+cross_possible_pairs) else 1]
 x<-x[is.finite(w)]
 z<-x[,.(log_eff_j=first(log_eff_j),log_cell_n=log(first(cell_n)),top1_journal_share=first(top1_journal_share),
   oa_share=first(oa_share),mean_log_authors=first(mean_log_authors),mean_log_sjr=first(mean_log_sjr),
   within_possible_pairs=sum(within_possible_pairs*w),cross_possible_pairs=sum(cross_possible_pairs*w),
   within_ties=sum(within_ties*w),cross_ties=sum(cross_ties*w)),by=.(analytic_field,publication_year,topic_id)]
 a<-long_family(z[within_possible_pairs>0 & cross_possible_pairs>0]);m<-fit_topic(a)
 record(m,tag,u,'is_cross_journal:log_eff_j',nrow(a))
}
rm(all);gc()
# Half-sample correlations in levels and after topic and field-year effects.
h<-as.data.table(read_parquet(file.path(D,'half_sample_exposure.parquet')));half<-list()
for(u in c('full','scimago'))for(seed_value in unique(h$seed)){
 x<-h[universe==u & seed==seed_value];x[,field_year_id:=paste(analytic_field,publication_year)]
 for(kind in c('plug','unbiased')){
  x<-x[is.finite(get(paste0(kind,'0'))) & is.finite(get(paste0(kind,'1')))]
  a<-feols(as.formula(paste0(kind,'0~1|topic_id+field_year_id')),data=x,notes=FALSE)
  b<-feols(as.formula(paste0(kind,'1~1|topic_id+field_year_id')),data=x,notes=FALSE)
  half[[length(half)+1]]<-data.table(universe=u,seed=seed_value,estimator=kind,cells=nrow(x),
   correlation=cor(x[[paste0(kind,'0')]],x[[paste0(kind,'1')]]),within_topic_correlation=cor(resid(a),resid(b)))
 }
}
fwrite(rbindlist(half),file.path(O,'half_sample_reliability.csv'))
