#!/usr/bin/env Rscript
# Put the matched absolute-rate estimates on their own observed rate scales.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(2)
setDTthreads(2)
root <- 'revision/analysis/within_field_taxonomy'
reference <- fread(file.path(root,'matched_taxonomy_results.csv'))[design=='author' & grepl('^Component OLS',specification)]
rows <- list()
for (tag in unique(reference$taxonomy_configuration)) for (taxonomy_name in c('openalex','text')) {
 d <- as.data.table(read_parquet(file.path(root,'data/text',tag,paste0(taxonomy_name,'_author.parquet'))))
 d[,field_year_id:=paste(analytic_field,publication_year)]
 universes <- unique(reference[taxonomy_configuration==tag, universe])
 for (u in universes) for (boundary in c('within','cross')) {
  z <- d[universe==u & pair_type==boundary]
  z[,rate_percent:=100*tie_count/possible_pairs]
  m <- feols(rate_percent ~ log_eff_j+log_cell_n+top1_journal_share+oa_share+mean_log_authors+mean_log_sjr |
     corresponding_author_id+corresponding_institution_id+topic_id+field_year_id,
     data=z,vcov=~corresponding_author_id,notes=TRUE)
  old <- reference[taxonomy_configuration==tag & taxonomy==taxonomy_name & universe==u & specification==paste('Component OLS',boundary)]
  b <- coef(m)[['log_eff_j']];s <- se(m)[['log_eff_j']]
  delta <- (b+c(0,-1.96,1.96)*s)*log(2)
  stopifnot(nrow(old)==1L,abs(delta[1]-old$effect)<1e-7,nobs(m)==old$observations)
  baseline <- mean(z[obs(m)]$rate_percent)
  rows[[length(rows)+1L]] <- data.table(taxonomy_configuration=tag,taxonomy=taxonomy_name,universe=u,boundary=boundary,
    effect_pp=delta[1],confidence_low_pp=delta[2],confidence_high_pp=delta[3],
    mean_rate_percent=baseline,relative_change_percent=100*delta[1]/baseline,
    relative_confidence_low=100*delta[2]/baseline,relative_confidence_high=100*delta[3]/baseline,
    observations=nobs(m))
  fwrite(rbindlist(rows),'revision/analysis/claim_audit/matched_rate_components.csv')
 }
 cat('Completed',tag,taxonomy_name,'\n');flush.console()
}

answer <- rbindlist(rows)
answer[,direction:=ifelse(boundary=='within',-1,1)]
answer[,log_cjr_contribution:=direction*log1p(effect_pp/mean_rate_percent)]
answer[,a:=direction*log1p(confidence_low_pp/mean_rate_percent)]
answer[,b:=direction*log1p(confidence_high_pp/mean_rate_percent)]
answer[,`:=`(log_contribution_low=pmin(a,b),log_contribution_high=pmax(a,b))]
answer[,c('direction','a','b'):=NULL]
fwrite(answer,'revision/analysis/claim_audit/matched_rate_components.csv')
