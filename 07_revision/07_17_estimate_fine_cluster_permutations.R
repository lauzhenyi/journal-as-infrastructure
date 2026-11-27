#!/usr/bin/env Rscript
# Estimate the main topic-year PPML slope for actual and shuffled labels.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(4)
O<-'revision/analysis';results<-list();summary_rows<-list()
design <- fread(file.path(O, 'fine_permutation_design.csv'))
args <- commandArgs(TRUE)
stopifnot(!length(args) || identical(args, "full"))
design <- design[universe == "full"]
stopifnot(nrow(design) == 1L, design$pairs == 88311686, design$permutations == 999L)
for(u in "full"){
 d<-open_dataset(file.path(O,'data',paste0('fine_permutation_',u,'.parquet')))
 for(rep in 0:999){
  x<-as.data.table(as.data.frame(dplyr::filter(d,permutation==rep)))
  stopifnot(sum(x$possible_pairs) == design[universe == u, pairs])
  x<-x[possible_pairs>0];x[,`:=`(field_year_id=paste(analytic_field,publication_year),log_possible_pairs=log(possible_pairs))]
  for(adjusted in c(FALSE,TRUE)){
   rhs<-if(adjusted)'+is_cross_journal:log_cell_n+is_cross_journal:top1_journal_share+is_cross_journal:oa_share+is_cross_journal:mean_log_authors+is_cross_journal:mean_log_sjr' else ''
   f<-as.formula(paste('tie_count~is_cross_journal:log_eff_j',rhs,'|panel_id+topic_id^pair_type+field_year_id^pair_type'))
   m<-fepois(f,data=x,offset=~log_possible_pairs,vcov='iid',fixef.rm='perfect_fit',notes=FALSE,warn=TRUE)
   results[[length(results)+1]]<-data.table(universe=u,permutation=rep,specification=if(adjusted)'Context-adjusted' else 'Reduced',
    coefficient=coef(m)['is_cross_journal:log_eff_j'],observations=nobs(m),
    contributing_opportunities=sum(x[obs(m)]$possible_pairs),
    converged=if(is.null(m$convStatus))TRUE else m$convStatus)
  }
  if(rep%%100==0)message(u,' ',rep)
 }
 z<-rbindlist(results)[universe==u]
 for(spec in unique(z$specification)){
  obs<-z[permutation==0 & specification==spec & converged,coefficient]
  null<-z[permutation>0 & specification==spec & converged & is.finite(coefficient),coefficient]
  if(length(obs)!=1L)stop('Actual-label statistic failed to converge')
  lower<-(1+sum(null<=obs))/(length(null)+1)
  upper<-(1+sum(null>=obs))/(length(null)+1)
  summary_rows[[length(summary_rows)+1]]<-data.table(universe=u,specification=spec,observed_coefficient=obs,
   observed_cjr_change_percent=100*expm1(obs*log(2)),null_mean=mean(null),null_low=quantile(null,.025),null_high=quantile(null,.975),
   valid_null_fits=length(null),failed_null_fits=999-length(null),
   lower_tail_p=lower,two_sided_p=min(1,2*min(lower,upper)))
 }
 fwrite(rbindlist(results),file.path(O,'fine_permutation_draws.csv'))
 fwrite(rbindlist(summary_rows),file.path(O,'fine_permutation_summary.csv'))
}
