#!/usr/bin/env Rscript
# SUPERSEDED: retained for provenance only. Its output
# (revision/analysis/dyadic_inference_results.csv) is not the source of the
# reported response item 23 numbers; those come from
# claim_audit/estimate_pair_inference_and_strata.R and
# claim_audit/estimate_main_dyadic_covariance.py (see README.md).
# Allow a paper to induce dependence in either endpoint role, plus topic dependence.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest);library(splines)})
setFixest_nthreads(3)
O<-'revision/analysis';d<-as.data.table(read_parquet(file.path(O,'data/pairs_enriched.parquet')));res<-list()
d[,`:=`(log_eff_j=openalex_log_eff_j,later_year=year(later_date),field_year=paste(analytic_field,focal_publication_year),log_date_distance=log1p(publication_date_distance_days))]
for(u in c('full','scimago')){
 x<-d[universe==u]
 m<-fepois(tie_count~same_journal+same_journal:log_eff_j+ns(cosine_similarity,df=4)+author_overlap+institution_overlap+country_overlap+ns(log_date_distance,df=3)|focal_work_id+later_year+focal_topic_id^same_journal+field_year^same_journal,
 data=x,vcov=~focal_topic_id,fixef.rm='perfect_fit',data.save=TRUE,notes=TRUE)
 z<-x[obs(m)];S<-m$scores;bread<-m$cov.iid;term<-'same_journal:log_eff_j';j<-match(term,names(coef(m)))
 # Only the target influence function is needed for its variance.
 influence<-as.vector(S%*%bread[,j])
 meat<-function(g,v=influence)sum(rowsum(v,as.character(g),reorder=FALSE)^2)
 pair<-paste(z$later_work_id,z$earlier_work_id,sep='|');topic<-z$focal_topic_id
 node<-c(z$later_work_id,z$earlier_work_id);node_values<-c(influence,influence)
 dyadic<-meat(node,node_values)-meat(pair)
 within_topic_dyadic<-meat(paste(rep(topic,2),node,sep='|'),node_values)-meat(paste(topic,pair,sep='|'))
 combined<-meat(topic)+dyadic-within_topic_dyadic
 for(label in c('Topic clustering','Dyadic: shared paper in either role','Topic plus dyadic dependence')){
  variance<-switch(label,'Topic clustering'=meat(topic),'Dyadic: shared paper in either role'=dyadic,'Topic plus dyadic dependence'=combined)
  if(variance<=0)stop('Nonpositive dyadic target variance')
  b<-coef(m)[j];s<-sqrt(variance)
  res[[length(res)+1]]<-data.table(universe=u,inference=label,coefficient=b,standard_error=s,effect_percent=100*expm1(-b*log(2)),
   confidence_low=100*expm1(-(b+1.96*s)*log(2)),confidence_high=100*expm1(-(b-1.96*s)*log(2)),
   p_value=2*pnorm(-abs(b/s)),observations=nobs(m),small_sample_correction='Asymptotic sandwich')
 }
 fwrite(rbindlist(res),file.path(O,'dyadic_inference_results.csv'))
}
