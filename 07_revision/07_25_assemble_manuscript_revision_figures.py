#!/usr/bin/env python3
"""Collect manuscript figures and insert the harmonized taxonomy comparison."""
from pathlib import Path
import argparse
import csv
import hashlib
import shutil
import subprocess
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

ROOT=next(p for p in Path(__file__).resolve().parents if (p/'source_code').is_dir() and (p/'results').is_dir())
OUTPUT=ROOT/'revision/manuscript_figures'
ANALYSIS=ROOT/'revision/analysis/within_field_taxonomy'
parser=argparse.ArgumentParser()
parser.add_argument('--s2-only',action='store_true')
parser.add_argument('--family-size-only',action='store_true')
parser.add_argument('--cjr-comparisons-only', action='store_true')
parser.add_argument('--citation-rate-components-only', action='store_true')
args=parser.parse_args()
with (OUTPUT/'figure_manifest.csv').open() as stream:
 rows=list(csv.DictReader(stream))

def record(output,source,operation):
 rows[:]=[row for row in rows if row['figure']!=output.name]
 rows.append(dict(figure=output.name,source=str(source.relative_to(ROOT)),operation=operation,
  sha256=hashlib.sha256(output.read_bytes()).hexdigest()))

def append_family_size_panel():
 """Copy the four-panel Figure S28 drawn by 06_07_render_no_upper_limit_figure.R.

 Panel d (formerly revision/figures/item_27.pdf appended below panels a-c) is now
 drawn in the same R script from revision/analysis/sensitivity_results.csv.
 """
 source=ROOT/'results/direct_outcome_gap/figures/appendix/figure_s28_no_upper_limit_sensitivity.pdf'
 target=OUTPUT/'figure_s28_no_upper_limit_sensitivity.pdf'
 shutil.copyfile(source,target)
 shutil.copyfile(source,ROOT/'revision/manuscript_revision'/target.name)
 record(target,source,'Four-panel figure drawn by 06_07; panel d uses sensitivity_results.csv')

def save_manifest():
 with (OUTPUT/'figure_manifest.csv').open('w',newline='') as stream:
  writer=csv.DictWriter(stream,fieldnames=['figure','source','operation','sha256'])
  writer.writeheader()
  writer.writerows(sorted(rows,key=lambda row:row['figure']))

def copy_manuscript_figure(item, filename, operation):
 source = ROOT / 'revision/figures' / item
 target = OUTPUT / filename
 shutil.copyfile(source, target)
 shutil.copyfile(source, ROOT / 'revision/manuscript_revision' / target.name)
 shutil.copyfile(source.with_suffix('.png'), ROOT / 'revision/manuscript_figures_png' / target.with_suffix('.png').name)
 record(target, source, operation)

if args.citation_rate_components_only:
 # Percent-change version used in the manuscript, drawn by 07_36 (within orange, across blue).
 target = OUTPUT / 'figure_s30_citation_rate_components.pdf'
 subprocess.run(['Rscript', str(ROOT / 'source_code/07_revision/07_36_render_citation_rate_components_figure.R'),
  str(target)], cwd=ROOT, check=True)
 shutil.copyfile(target, ROOT / 'revision/manuscript_revision' / target.name)
 record(target, ROOT / 'revision/analysis/citation_rate_components.csv',
  'Percent change in within- and across-journal citation rates (07_36)')
 save_manifest()
 raise SystemExit(0)

if args.cjr_comparisons_only:
 copy_manuscript_figure('item_15.pdf', 'figure_s23_pair_controls_in_main_model.pdf',
  'Main subfield-year model with and without paper-pair controls')
 save_manifest()
 raise SystemExit(0)

if args.family_size_only:
 append_family_size_panel()
 save_manifest()
 print('Appended the existing plot as Figure S28 panel d')
 raise SystemExit(0)

# Reuse the manuscript theme and the existing layouts for Figures S6 and S1.
r_code=r'''
args <- commandArgs(TRUE)
renderer <- args[1]
output <- args[2]
comparison_data <- args[3]
composition_data <- args[4]
scimago_output <- args[5]
for (expression in parse(file=renderer)) {
  assignment <- is.call(expression) && identical(expression[[1]], as.name("<-"))
  if (assignment && identical(expression[[2]],as.name("s1a_data"))) break
  eval(expression, envir=.GlobalEnv)
}
comparison_labels <- c(author="Author–institution",topic="Within classification\nacross years")
configuration_labels <- c(k1302_seed17="k",k2604_seed17="2k")
assignment_levels <- c("Matched OpenAlex (2k)","Text clusters (2k)",
                       "Matched OpenAlex (k)","Text clusters (k)","Original OpenAlex")
assignment_labels <- if_else(startsWith(assignment_levels,"Matched OpenAlex"),
                             "OpenAlex, same sample",assignment_levels)
matched <- read_csv(args[3],show_col_types=FALSE) %>%
  filter(universe=="full",taxonomy_configuration %in% names(configuration_labels),
         scope=="pooled",specification=="Context-adjusted") %>%
  transmute(design,effect,confidence_low,confidence_high,
    assignment_label=paste0(if_else(taxonomy=="openalex","Matched OpenAlex","Text clusters"),
                            " (",configuration_labels[taxonomy_configuration],")"))
original <- bind_rows(
  read_csv(file.path(result_dir,"temporal_researcher_coordination_fe_results.csv"),
           show_col_types=FALSE) %>% mutate(design="author"),
  read_csv(file.path(result_dir,"temporal_coordination_fe_results.csv"),
           show_col_types=FALSE) %>% mutate(design="topic")
) %>%
  filter(universe=="full",analytic_field=="pooled",specification=="context_controls") %>%
  bind_cols(percent_ci_from_log(.$percent_change_for_effj_doubling,
                                .$standard_error_log_rate_doubling)) %>%
  transmute(design,effect=percent_change_for_effj_doubling,confidence_low=lower,
            confidence_high=upper,assignment_label="Original OpenAlex")
a <- bind_rows(matched,original) %>%
  mutate(comparison=factor(comparison_labels[design],levels=comparison_labels),
    assignment_label=factor(assignment_label,levels=assignment_levels),
    y_pos=as.numeric(assignment_label),
    estimate_label=sprintf("%.2f [%.2f, %.2f]",effect,confidence_low,confidence_high))
s2a <- ggplot(a,aes(x=effect,y=y_pos)) +
  geom_vline(xintercept=0,colour=dark_grey,linewidth=0.4) +
  geom_errorbar(aes(xmin=confidence_low,xmax=confidence_high),orientation="y",width=0,linewidth=0.7,colour=blue) +
  geom_label(aes(y=y_pos+0.44,label=estimate_label),family=font_family,size=2.4,
    colour=ink,fill="white",linewidth=0,label.padding=unit(0.04,"lines")) +
  geom_point(size=2.2,colour=blue) +
  facet_wrap(~comparison,nrow=1) +
  scale_y_continuous(breaks=seq_along(assignment_levels),labels=assignment_labels,limits=c(0.58,5.60)) +
  scale_x_continuous(limits=c(-13,1.5),breaks=c(-12,-8,-4,0)) +
  labs(x="Percent change in CJR when EffJ doubles",y=NULL,title="OpenAlex topics and independent text clusters") + theme_appendix()
b <- read_csv(args[4],show_col_types=FALSE) %>%
  mutate(comparison=factor(comparison_labels[design],levels=comparison_labels),
    excluded=str_starts(scope,"exclude_"),field=clean_field(str_remove(scope,"^exclude_")),
    row_label=if_else(excluded,paste0("Exclude ",field),field),
    row_label=factor(row_label,levels=rev(c(field_order,paste0("Exclude ",field_order)))),
    y_pos=as.numeric(row_label))
stopifnot(nrow(matched)==8,nrow(original)==2,nrow(b)==24,all(b$taxonomy_configuration=="k1302_seed17"))
s2b <- ggplot(b,aes(x=effect,y=y_pos)) +
  geom_vline(xintercept=0,colour=dark_grey,linewidth=0.4) +
  geom_hline(yintercept=6.5,colour=dark_grey,linewidth=0.45,linetype="dashed") +
  geom_errorbar(aes(xmin=confidence_low,xmax=confidence_high),orientation="y",width=0,linewidth=0.6,colour=blue) +
  geom_point(size=1.9,colour=blue) + facet_wrap(~comparison,nrow=1) +
  scale_y_continuous(breaks=1:12,labels=levels(b$row_label),limits=c(0.65,12.35)) +
  scale_x_continuous(breaks=scales::breaks_pretty(5)) +
  labs(x="Percent change in CJR when EffJ doubles",y=NULL,title="Field-specific and leave-one-field-out estimates") + theme_appendix()
figure <- s2a / s2b + plot_layout(heights=c(0.65,1.35)) +
  plot_annotation(tag_levels="a", theme=tag_theme)
ggsave(output,figure,device=cairo_pdf,width=183,height=166,units="mm",bg="white")
if (nzchar(scimago_output)) {
  comparison_labels <- c(corresponding_author="Author–institution",
                         topic_year="Within subfield across years")
  new_text <- read_csv(comparison_data,show_col_types=FALSE) %>%
    filter(taxonomy_configuration=="k1302_seed17",taxonomy=="text",scope=="pooled",
           specification=="Context-adjusted") %>%
    transmute(model_level=if_else(design=="author","corresponding_author","topic_year"),
              universe,specification="Title-abstract-only clusters",effect,
              lower=confidence_low,upper=confidence_high)
  expressions <- parse(file=renderer)
  for (name in c("s3_data","s3")) {
    expression <- Filter(function(e) is.call(e) && identical(e[[1]],as.name("<-")) &&
                         identical(e[[2]],as.name(name)),as.list(expressions))[[1]]
    eval(expression,envir=.GlobalEnv)
  }
  updated <- s3_data %>% filter(specification!="Title-abstract-only clusters")
  text_rows <- s3_data %>% filter(specification=="Title-abstract-only clusters") %>%
    select(-effect,-lower,-upper) %>%
    inner_join(select(new_text,model_level,universe,effect,lower,upper),by=c("model_level","universe"))
  stopifnot(nrow(text_rows)==4)
  s3$data <- bind_rows(updated,text_rows)
  ggsave(scimago_output,s3+plot_annotation(theme=tag_theme),device=cairo_pdf,
         width=183,height=105,units="mm",bg="white")
}
'''
target=OUTPUT/'figure_s6_assignment_full_openalex.pdf'
scimago=OUTPUT/'figure_s1_scimago_universe_robustness.pdf'
results=ANALYSIS/'matched_taxonomy_results.csv'
composition=ANALYSIS/'text_taxonomy_field_composition_results.csv'
subprocess.run(['Rscript','-e',r_code,str(ROOT/'scripts/render_appendix_figures.R'),str(target),
 str(results),str(composition),'' if args.s2_only else str(scimago)],cwd=ROOT,check=True)
assert 'Field-specific and leave-one-field-out estimates' in PdfReader(target).pages[0].extract_text()
record(target,results,'Original OpenAlex estimates from Figure 2b and matched comparisons at both cluster counts in panel a; panel b unchanged')
if not args.s2_only:
 copy_manuscript_figure('item_01.pdf', 'figure_s7_taxonomy.pdf',
  'Thirty clustering seeds for both models at 1,302 clusters in Full OpenAlex')
 record(scimago,results,'Updated text-cluster estimates with the OpenAlex topic count, seed 17')
if not args.s2_only:
 append_family_size_panel()
save_manifest()
assert all((OUTPUT/row['figure']).is_file() for row in rows)
print('Updated manuscript taxonomy figures')
