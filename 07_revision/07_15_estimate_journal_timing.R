#!/usr/bin/env Rscript
# Estimate exposure leads outside the citation window and topic trends.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(3)
out<-'revision/analysis';results<-list()
d<-as.data.table(read_parquet('results/direct_outcome_gap/temporal_coordination_topic_year.parquet'))
d[,log_possible_pairs:=log(possible_pairs)]
save_result<-function(m,label,u,target,n,h=NA_integer_){
 b<-coef(m)[target];s<-se(m)[target]
 results[[length(results)+1]]<<-data.table(universe=u,specification=label,lead_or_horizon=h,term=target,
  coefficient=b,standard_error=s,effect_percent=100*expm1(b*log(2)),
  confidence_low=100*expm1((b-1.96*s)*log(2)),confidence_high=100*expm1((b+1.96*s)*log(2)),
  p_value=pvalue(m)[target],raw_observations=n,observations=nobs(m),
  converged=if(is.null(m$convStatus)) TRUE else m$convStatus)
 fwrite(rbindlist(results,fill=TRUE),file.path(out,'temporal_results.csv'))
}
ctx<-'+is_cross_journal:log_cell_n+is_cross_journal:top1_journal_share+is_cross_journal:oa_share+is_cross_journal:mean_log_authors+is_cross_journal:mean_log_sjr'
for(u in c('full','scimago')){
 x<-d[universe==u]
 ex<-unique(x[,.(analytic_field,publication_year,topic_id,log_eff_j)])
 for(h in c(1L,3L,4L,5L)){
  z<-copy(ex);z[,`:=`(publication_year=publication_year-h,lead_log_eff_j=log_eff_j,log_eff_j=NULL)]
  a<-merge(x,z,by=c('analytic_field','publication_year','topic_id'))
  a<-a[complete.cases(a)]
  for(adjusted in c(FALSE,TRUE)){
   rhs<-if(adjusted)ctx else ''
   fe<-'|panel_id+topic_id^pair_type+field_year_id^pair_type'
   for(kind in c('current','lead','joint')){
    exposure<-switch(kind,current='is_cross_journal:log_eff_j',lead='is_cross_journal:lead_log_eff_j',joint='is_cross_journal:log_eff_j+is_cross_journal:lead_log_eff_j')
    m<-fepois(as.formula(paste('tie_count~',exposure,rhs,fe)),data=a,offset=~log_possible_pairs,vcov=~topic_id,fixef.rm='perfect_fit',notes=TRUE)
    targets<-if(kind=='joint')c('is_cross_journal:log_eff_j','is_cross_journal:lead_log_eff_j') else exposure
    for(t in targets)save_result(m,paste(if(adjusted)'Context-adjusted' else 'Reduced',kind),u,t,nrow(a),h)
   }
  }
 }
 # Consecutive changes with topic FE remove linear topic trends from levels.
 z<-as.data.table(read_parquet('results/direct_outcome_gap/cjr_first_difference_transitions.parquet'))[universe==u]
 z<-z[tie_count_cross>0 & tie_count_within>0 & lag_tie_count_cross>0 & lag_tie_count_within>0]
 z[,`:=`(delta_log_cjr=log(tie_count_cross/possible_pairs_cross)-log(tie_count_within/possible_pairs_within)-log(lag_tie_count_cross/lag_possible_pairs_cross)+log(lag_tie_count_within/lag_possible_pairs_within),
   precision_weight=1/(1/tie_count_cross+1/tie_count_within+1/lag_tie_count_cross+1/lag_tie_count_within))]
 for(trend in c(FALSE,TRUE))for(weighted in c(FALSE,TRUE)){
  fe<-if(trend)'field_transition_id+topic_id' else 'field_transition_id'
  f<-as.formula(paste('delta_log_cjr~delta_log_eff_j+delta_log_cell_n+delta_top1_journal_share+delta_oa_share+delta_mean_log_authors+delta_mean_log_sjr|',fe))
  m<-feols(f,data=z,weights=if(weighted)~precision_weight else NULL,vcov=~topic_id,notes=TRUE)
  save_result(m,paste('Annual first difference',if(trend)'with topic trends' else 'original',if(weighted)'precision weighted' else 'unweighted'),u,'delta_log_eff_j',nrow(z),1L)
 }
}
# Reconcile both nonlinear associational decompositions from retained unrounded estimates.
j<-fread('results/cumulative_handoff/joint_effj_cjr_handoff_results.csv')
j[,`:=`(product_share_percent=100*indirect_log_effect_per_log_effj/total_log_effect_per_log_effj,
  difference_log_coefficient=total_log_effect_per_log_effj-direct_log_effect_per_log_effj,
  difference_share_percent=100*(total_log_effect_per_log_effj-direct_log_effect_per_log_effj)/total_log_effect_per_log_effj,
  b_unit='Per one-unit increase in log early CJR')]
fwrite(j,file.path(out,'joint_decomposition_comparison.csv'))
