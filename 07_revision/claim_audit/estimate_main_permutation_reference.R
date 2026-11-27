#!/usr/bin/env Rscript
# Use the main PPML specification for the observed EffJ-slope permutation statistic.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(2)
rows<-list()
panel <- open_dataset("results/direct_outcome_gap/temporal_coordination_topic_year.parquet")
for (u in "full") {
 d<-as.data.table(as.data.frame(dplyr::filter(panel,universe==u)))
 expected <- c(full=88311686)
 stopifnot(sum(d$possible_pairs) == expected[[u]])
 d<-d[possible_pairs>0]
 d[,`:=`(field_year_id=paste(analytic_field,publication_year),log_possible_pairs=log(possible_pairs),same_journal=1-is_cross_journal)]
 d[,pair_type:=ifelse(same_journal==1L,"within","cross")]
 m<-fepois(tie_count~same_journal:log_eff_j+same_journal:log_cell_n+same_journal:top1_journal_share+
  same_journal:oa_share+same_journal:mean_log_authors+same_journal:mean_log_sjr|
  panel_id+topic_id^pair_type+field_year_id^pair_type,d,offset=~log_possible_pairs,vcov=~topic_id,
  fixef.rm='perfect_fit',notes=TRUE)
 stopifnot(m$convStatus)
 b<-coef(m)[['same_journal:log_eff_j']];s<-se(m)[['same_journal:log_eff_j']]
 effect<-100*expm1((-b+c(0,-1.96,1.96)*s)*log(2))
 rows[[u]]<-data.table(universe=u,coefficient=b,confidence_low_coefficient=b-1.96*s,confidence_high_coefficient=b+1.96*s,
  cjr_change_percent=effect[1],confidence_low=effect[2],confidence_high=effect[3],observations=nobs(m),
  contributing_opportunities=sum(d[obs(m)]$possible_pairs),converged=m$convStatus)
 print(rows[[u]])
}
fwrite(rbindlist(rows),'revision/analysis/claim_audit/main_permutation_reference.csv')
