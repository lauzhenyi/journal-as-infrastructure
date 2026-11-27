#!/usr/bin/env Rscript
# Compare taxonomies under identical samples, controls and fixed effects.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(3)
setDTthreads(3)
args<-commandArgs(TRUE)
out<-if(length(args)>1L) args[2] else 'revision/analysis/within_field_taxonomy'
textdir<-file.path(out,'data/text');results<-list();wild<-list()
dir.create(file.path(out,'taxonomy_parts'),showWarnings=FALSE)
result_path<-if(length(args))file.path(out,'taxonomy_parts',paste0(args[1],'.csv')) else file.path(out,'matched_taxonomy_results.csv')
wild_path<-if(length(args))file.path(out,'taxonomy_parts',paste0(args[1],'_wild.csv')) else file.path(out,'text_taxonomy_wild_score_intervals.csv')
ctx<-'is_cross_journal:log_cell_n+is_cross_journal:top1_journal_share+is_cross_journal:oa_share+is_cross_journal:mean_log_authors+is_cross_journal:mean_log_sjr'
save_result<-function(m,tag,tax,design,scope,spec,term,raw_n,kind='relative'){
 b<-coef(m)[term];s<-se(m)[term]
 results[[length(results)+1]]<<-data.table(universe=u,taxonomy_configuration=tag,taxonomy=tax,design=design,scope=scope,specification=spec,
  term=term,coefficient=b,standard_error=s,effect=if(kind=='linear')b*log(2) else 100*expm1(b*log(2)),
  confidence_low=if(kind=='linear')(b-1.96*s)*log(2) else 100*expm1((b-1.96*s)*log(2)),
  confidence_high=if(kind=='linear')(b+1.96*s)*log(2) else 100*expm1((b+1.96*s)*log(2)),
  p_value=pvalue(m)[term],raw_observations=raw_n,observations=nobs(m),
  converged=if(is.null(m$convStatus))TRUE else m$convStatus)
 fwrite(rbindlist(results,fill=TRUE),result_path)
}
wild_score<-function(m,cluster,tag,tax,scope,term){
 # Webb six-point multipliers applied to the fitted PPML cluster scores.
 # This is a linearized wild-score interval, not a refitted response bootstrap.
 idx<-obs(m);g<-as.character(cluster[idx]);S<-rowsum(m$scores,g,reorder=FALSE)
 G<-nrow(S);K<-ncol(S);bread<-m$cov.iid
 set.seed(20261108);W<-matrix(sample(c(-sqrt(1.5),-1,-sqrt(.5),sqrt(.5),1,sqrt(1.5)),G*999,replace=TRUE),nrow=G)
 delta<-bread%*%t(S)%*%W*sqrt(G/(G-1))
 j<-match(term,names(coef(m)));draws<-coef(m)[j]+delta[j,]
 ci<-quantile(100*expm1(draws*log(2)),c(.025,.975))
 wild[[length(wild)+1]]<<-data.table(universe=u,configuration=tag,taxonomy=tax,scope=scope,clusters=G,repetitions=999,
  method='Webb six-point wild cluster score bootstrap; linearized PPML',
  confidence_low=ci[1],confidence_high=ci[2])
 fwrite(rbindlist(wild),wild_path)
}
if(length(args)) {
 tags<-args[1]
} else {
 config<-jsonlite::fromJSON(file.path(out,'configuration.json'))
 tags<-unlist(lapply(config$selected_k,function(k)paste0('k',k,'_seed',config$seeds)))
}
for(tag in tags)for(tax in c('openalex','text'))for(design in c('topic','author')){
 p<-file.path(textdir,tag,paste0(tax,'_',design,'.parquet'))
 attempt<-0L;d<-NULL
 while(is.null(d)){
  attempt<-attempt+1L
  if(file.exists(p))d<-tryCatch(as.data.table(read_parquet(p)),error=function(e)NULL)
  if(attempt>360L)stop(paste('Missing or incomplete panel',p))
  if(is.null(d))Sys.sleep(5)
 }
 d[,`:=`(field_year_id=paste(analytic_field,publication_year),log_possible_pairs=log(possible_pairs))]
 universes<-if(tag=='k1302_seed17')c('full','scimago') else 'full'
 for(u in universes){
 du<-d[universe==u]
 scopes<-if(design=='topic')c('pooled',sort(unique(du$analytic_field)))else 'pooled'
 for(scope in scopes){
  x<-du[scope=='pooled'|analytic_field==scope]
  for(adjusted in if(scope=='pooled')c(FALSE,TRUE) else TRUE){
   rhs<-if(adjusted)paste('+',ctx) else ''
   f<-as.formula(paste('tie_count~is_cross_journal:log_eff_j',rhs,'|panel_id+topic_id^pair_type+field_year_id^pair_type'))
   cl<-if(design=='topic')~topic_id else ~corresponding_author_id
   m<-fepois(f,data=x,offset=~log_possible_pairs,vcov=cl,fixef.rm='perfect_fit',notes=TRUE)
   save_result(m,tag,tax,design,scope,if(adjusted)'Context-adjusted' else 'Reduced','is_cross_journal:log_eff_j',nrow(x))
   if(u=='full' && tax=='text' && design=='topic' && adjusted)wild_score(m,x$topic_id,tag,tax,scope,'is_cross_journal:log_eff_j')
  }
 }
 # Identical topic and portfolio component models, in percentage points.
 for(boundary in c('within','cross')){
  z<-du[pair_type==boundary];z[,rate_percent:=100*tie_count/possible_pairs]
  rhs<-'log_eff_j+log_cell_n+top1_journal_share+oa_share+mean_log_authors+mean_log_sjr'
  fe<-if(design=='topic')'topic_id+field_year_id' else 'corresponding_author_id+corresponding_institution_id+topic_id+field_year_id'
  cl<-if(design=='topic')~topic_id else ~corresponding_author_id
  m<-feols(as.formula(paste('rate_percent~',rhs,'|',fe)),data=z,vcov=cl,notes=TRUE)
  save_result(m,tag,tax,design,'pooled',paste('Component OLS',boundary),'log_eff_j',nrow(z),'linear')
 }
 message('Completed ',tag,' ',tax,' ',design,' ',u)
 }
}
