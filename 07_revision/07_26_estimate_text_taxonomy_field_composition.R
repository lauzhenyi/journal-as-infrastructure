#!/usr/bin/env Rscript
# Estimate field-specific and leave-one-field-out models for the primary text classification.
suppressPackageStartupMessages({library(arrow);library(data.table);library(fixest)})
setFixest_nthreads(3);setDTthreads(3)
args<-commandArgs(TRUE)
designs<-if(length(args))args[1] else c('topic','author')
stopifnot(all(designs %in% c('topic','author')))
out<-'revision/analysis/within_field_taxonomy';results<-list()
configuration<-jsonlite::fromJSON(file.path(out,'configuration.json'))
tag<-paste0('k',configuration$selected_k[1],'_seed',configuration$seeds[1])
fields<-c('biology','chemistry','geology','materials_science','medicine','physics')
ctx<-'is_cross_journal:log_cell_n+is_cross_journal:top1_journal_share+is_cross_journal:oa_share+is_cross_journal:mean_log_authors+is_cross_journal:mean_log_sjr'
for(design in designs){
 path<-file.path(out,'data/text',tag,paste0('text_',design,'.parquet'))
 d<-as.data.table(read_parquet(path))[universe=='full']
 d[,`:=`(field_year_id=paste(analytic_field,publication_year),log_possible_pairs=log(possible_pairs))]
 output<-file.path(out,paste0('text_taxonomy_field_composition_',design,'.csv'))
 retained<-list()
 for(scope in c(fields,paste0('exclude_',fields))){
  if(design=='topic' && scope %in% fields){
   old<-fread(file.path(out,'matched_taxonomy_results.csv'))
   index<-which(old$universe=='full' & old$taxonomy_configuration==tag & old$taxonomy=='text' &
    old$design==design & old$scope==scope & old$specification=='Context-adjusted')
   row<-old[index]
   stopifnot(nrow(row)==1);retained[[length(retained)+1]]<-row
  }else{
   x<-if(startsWith(scope,'exclude_'))d[analytic_field!=sub('^exclude_','',scope)] else d[analytic_field==scope]
   cluster<-if(design=='topic')~topic_id else ~corresponding_author_id
   formula<-as.formula(paste('tie_count~is_cross_journal:log_eff_j+',ctx,
    '|panel_id+topic_id^pair_type+field_year_id^pair_type'))
   m<-fepois(formula,data=x,offset=~log_possible_pairs,vcov=cluster,fixef.rm='perfect_fit')
   term<-'is_cross_journal:log_eff_j';b<-coef(m)[term];s<-se(m)[term]
   retained[[length(retained)+1]]<-data.table(universe='full',taxonomy_configuration=tag,taxonomy='text',
    design=design,scope=scope,specification='Context-adjusted',term=term,coefficient=b,standard_error=s,
    effect=100*expm1(b*log(2)),confidence_low=100*expm1((b-1.96*s)*log(2)),
    confidence_high=100*expm1((b+1.96*s)*log(2)),p_value=pvalue(m)[term],
    raw_observations=nrow(x),observations=nobs(m),converged=if(is.null(m$convStatus))TRUE else m$convStatus)
  }
  fwrite(rbindlist(retained),output)
  message('Completed ',design,' ',scope)
 }
 results[[design]]<-rbindlist(retained)
}
if(length(designs)==2)fwrite(rbindlist(results),file.path(out,'text_taxonomy_field_composition_results.csv'))
