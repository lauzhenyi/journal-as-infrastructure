#!/usr/bin/env python3
"""Replace taxonomy sections while preserving the other analysis report pages."""
import argparse
from pathlib import Path
from io import BytesIO
import json
import re
import numpy as np
import pandas as pd
import pdfplumber
from pypdf import PdfReader,PdfWriter
from pypdf.generic import ContentStream,NameObject,TextStringObject,ArrayObject
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph,Table,TableStyle

R=next(p for p in Path(__file__).resolve().parents if (p/'source_code').is_dir() and (p/'results').is_dir())
O=R/'revision/analysis'
W=O/'within_field_taxonomy'
target=R/'revision/revision_results.pdf'
parser=argparse.ArgumentParser()
parser.add_argument('--source',type=Path,default=target)
parser.add_argument('--output',type=Path,default=target)
parser.add_argument('--figure',type=Path,default=R/'revision/figures/item_01.png')
parser.add_argument('--seed-data',type=Path,default=W/'seed_sensitivity_results.csv')
args=parser.parse_args()
target=args.output
config=json.loads((W/'configuration.json').read_text())
ks=config['selected_k']
seeds=config['seeds']
nconfig=len(ks)*len(seeds)
tax=pd.read_csv(W/'matched_taxonomy_results.csv')
later=pd.read_csv(W/'later_uptake_matched_taxonomy_results.csv')
agree=pd.read_csv(W/'text_taxonomy_agreement.csv')
wild=pd.read_csv(W/'text_taxonomy_wild_score_intervals.csv')
seed_results=pd.read_csv(args.seed_data)
assert len(seed_results)==60 and seed_results.universe.eq('full').all()
assert not seed_results.duplicated(['design','universe','seed']).any()
assert len(later)==4*nconfig and later.converged.all()
pool=tax.query("specification == 'Context-adjusted' and scope == 'pooled' and taxonomy == 'text'")
components=tax.query("universe == 'full' and design == 'author' and scope == 'pooled'")

def bounds(frame,column):
 return f'{frame[column].min():+.2f} to {frame[column].max():+.2f}'

def subset(universe,design):
 return pool[pool.universe.eq(universe)&pool.design.eq(design)]

def comp(taxonomy,boundary):
 return bounds(components[components.taxonomy.eq(taxonomy)&components.specification.eq('Component OLS '+boundary)],'effect')

def uptake(universe):
 return bounds(later.query("universe == @universe and taxonomy == 'text'"),'effect_percent')

def significant_pooled_intervals():
 return int(wild.query("scope == 'pooled'").confidence_high.lt(0).sum())

replacement={
24:(
 "The model compares families led by the same corresponding author at the same institution.",
 "New citing-author FE models 0.",
 "Code in source_code: Existing design: 03_03, 03_04, 07_28 | Description choice only",
 "Data: within_field_taxonomy/matched_taxonomy_results.csv"),
26:(
 "Used matched focal families, the same early odds predictor, and two-way clustering by author and classification.",
 f"Later uptake per early odds doubling: Full text {uptake('full')}%; SCImago text {uptake('scimago')}%.",
 "Code in source_code: yes - 07_02, 07_19, 07_27 | Results available",
 "Data: within_field_taxonomy/later_uptake_matched_taxonomy_results.csv"),
28:(
 "Used the same OLS models to compare families led by the same author at the same institution.",
 f"Changes in percentage points: OpenAlex within {comp('openalex','within')}, cross {comp('openalex','cross')}; text within {comp('text','within')}, cross {comp('text','cross')}.",
 "Code in source_code: yes - 07_05, 07_28 | Results available",
 "Data: within_field_taxonomy/matched_taxonomy_results.csv"),
29:(
 "Computed linearized PPML intervals with Webb six-point cluster-score multipliers for pooled and field-specific text models.",
 f"{len(wild)} models; 999 draws each; {int(wild.clusters.min()):,}-{int(wild.clusters.max()):,} clusters. Pooled intervals below zero in Full OpenAlex: {significant_pooled_intervals()}/{nconfig}.",
 "Code in source_code: yes - 07_05, 07_28 | Results available",
 "Data: within_field_taxonomy/text_taxonomy_wild_score_intervals.csv"),
33:(
 "Both taxonomies use matched focal families, the same controls and offsets, and broad-field-year-by-boundary fixed effects.",
 "Citation and opportunity counts match between taxonomies in each original configuration. Item 01 reports the 30-seed check on fixed samples.",
 "Code in source_code: yes - 07_05, 07_27, 07_28 | Results available; repeats 1 and 28",
 "Data: within_field_taxonomy/matched_sample_by_field.csv; validation.json"),
}
source=PdfReader(args.source)
width=float(source.pages[0].mediabox.width);height=float(source.pages[0].mediabox.height);margin=34;usable=width-2*margin
body=ParagraphStyle('body',fontName='Helvetica',fontSize=9,leading=11,spaceAfter=3)
small=ParagraphStyle('small',parent=body,fontSize=8.2,leading=10,textColor=colors.HexColor('#454545'))
title=ParagraphStyle('title',parent=body,fontSize=18,leading=23)
heading=ParagraphStyle('heading',parent=body,fontSize=11,leading=15)
def paragraph(canvas,text,y,style=body):
 p=Paragraph(text,style);_,h=p.wrap(usable,height);p.drawOn(canvas,margin,y-h);return y-h-4
buffer=BytesIO();canvas=Canvas(buffer,pagesize=(width,height));y=height-margin
y=paragraph(canvas,'JASIST revision analysis results',y,title)
y=paragraph(canvas,'34 Analysis rows in revision-response order: 30 rows have numerical results (including 2 repeated requests); 2 are description/model choices; 1 preprint analysis is unavailable; 1 optional extension was not undertaken.',y)
y=paragraph(canvas,'Numbers are Full OpenAlex unless marked SCImago. CJR values are percent changes for an EffJ doubling; brackets are 95% CIs. Other scales are labeled. Numbered code is in source_code/07_revision/; numerical tables are in revision/analysis/.',y)
y-=3;y=paragraph(canvas,'01 Text taxonomy models',y,heading)
y=paragraph(canvas,'We fitted 1,302 title-and-abstract clusters within the six broad fields, matching their OpenAlex topic counts. We held training articles and the analysis sample fixed within each model and varied the clustering seed (101-130). Each pooled estimate gives equal weight to the 30 seed estimates. Its 95% CI uses the upper bound on the standard error across possible correlations between those estimates.',y)
headers=[['Model','Pooled [95% CI]','Seed range','Negative','95% CIs below 0']]
rows=headers[:]
for design,label in [('topic','Topic-year'),('author','Same author at the same institution')]:
 values=seed_results[seed_results.design.eq(design)]
 estimate=values.effect_percent.mean()
 # Upper bound on the pooled Wald half-width on the percent-change scale.
 log_half_width=(np.log1p(values.confidence_high/100)-np.log1p(values.confidence_low/100))/2
 half_width=((100+values.effect_percent)*log_half_width).mean()
 rows.append([label,f'{estimate:+.2f}% [{estimate-half_width:+.2f}, {estimate+half_width:+.2f}]',
              f'{values.effect_percent.min():+.2f} to {values.effect_percent.max():+.2f}%',
              f'{values.effect_percent.lt(0).sum()}/30',f'{values.confidence_high.lt(0).sum()}/30'])
t=Table(rows,colWidths=[usable*.40,usable*.215,usable*.17,usable*.075,usable*.14])
t.setStyle(TableStyle([
 ('FONTNAME',(0,0),(-1,-1),'Helvetica'),('FONTSIZE',(0,0),(-1,-1),8.1),
 ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#eaf0f4')),
 ('TOPPADDING',(0,0),(-1,-1),3.3),('BOTTOMPADDING',(0,0),(-1,-1),3.3),
 ('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#d4dce1'))]))
_,th=t.wrap(usable,height);t.drawOn(canvas,margin,y-th);y-=th+5
groups=seed_results.groupby('design').common_groups.first()
y=paragraph(canvas,f"In Full OpenAlex, the fixed samples contained {int(groups['topic']):,} focal families in the topic-year model and {int(groups['author']):,} groups in the model comparing families led by the same author at the same institution.",y)
y=paragraph(canvas,'The two designs had similar interval widths. Estimates for families led by the same author at the same institution were closer to zero.',y)
y=paragraph(canvas,'Code: source_code/07_revision/07_29_estimate_clustering_seed_sensitivity.py',y,small)
y=paragraph(canvas,'Data: within_field_taxonomy/seed_sensitivity_results.csv',y,small)
from PIL import Image as PILImage
im=args.figure;iw,ih=PILImage.open(im).size
image_width=min(usable, (y-156)*iw/ih);image_h=image_width*ih/iw
canvas.drawImage(str(im),(width-image_width)/2,y-image_h,width=image_width,height=image_h,preserveAspectRatio=True);y-=image_h+5
y=paragraph(canvas,'02 Cluster sizes and agreement',y,heading)
y=paragraph(canvas,f'Text assignments cover {int(agree.articles.iloc[0]):,} articles. Cluster sizes range from {agree.size_min.min():,} to {agree.size_max.max():,} articles. Agreement with OpenAlex topics on 240,000 articles: NMI {agree.normalized_mutual_information.min():.3f}-{agree.normalized_mutual_information.max():.3f}; ARI {agree.adjusted_rand_index.min():.3f}-{agree.adjusted_rand_index.max():.3f}.',y)
y=paragraph(canvas,'Code in source_code: yes - 07_12, 07_27 | Results available',y,small)
y=paragraph(canvas,'Data: within_field_taxonomy/text_taxonomy_agreement.csv; granularity_by_field.csv',y,small)
if y<margin+14:raise RuntimeError(f'First page overflow: {y}')
canvas.setFont('Helvetica',8);canvas.setFillColor(colors.HexColor('#555555'));canvas.drawString(margin,22,'Analysis outputs checked 13 Nov 2026');canvas.drawRightString(width-margin,22,'1');canvas.save();buffer.seek(0)

prefixes={
 24:('No citing-author FE model', 'The portfolio comparison', 'The model compares families led', 'New citing-author FE models', 'institution.', 'Code in source_code: Existing design'),
 26:('Matched the early cross/within', 'Used matched focal families', 'Later-uptake relative change', 'Later uptake per early odds doubling', 'Code in source_code: yes - 07_02, 07_04', 'Code in source_code: yes - 07_02, 07_19', 'Data: later_uptake_matched_taxonomy_results.csv', 'Data: within_field_taxonomy/later_uptake'),
 28:('Estimated separate within-', 'Estimated within- and across-journal rates', 'Used the same OLS models', 'Same author at the same institution, changes in percentage points', '+0.05 to +0.39, cross -0.12 to +0.08.', 'Author-institution portfolios, percentage points:', 'Changes in percentage points:', '-0.02 to +0.12.', 'cross -0.02 to +0.12.'),
 29:('Computed linearized PPML intervals', '84 models; 999 draws each;', 'Code in source_code: yes - 07_05, 07_06', 'Data: text_taxonomy_wild_score_intervals.csv', 'Data: within_field_taxonomy/text_taxonomy_wild_score_intervals.csv'),
 33:('Used the same field-specific exposure cells', 'Both taxonomies use matched focal families', '6 configurations; 336 model rows', 'Citation and opportunity counts match', 'samples.', 'Data: matched_taxonomy_results.csv; validation.json', 'Data: within_field_taxonomy/matched_sample_by_field.csv', 'Code in source_code: yes - 07_05, 07_27, 07_28'),
}
def obsolete_block(text,items):
 return (any(text.startswith(prefix) for item in items for prefix in prefixes[item])
         or (28 in items and text in ('Data: matched_taxonomy_results.csv','Data: within_field_taxonomy/matched_taxonomy_results.csv','Code in source_code: yes - 07_05, 07_28 | Results available'))
         or (28 in items and text=='Code in source_code: yes - 07_04, 07_05, 07_06 | Results available')
         or (33 in items and text.startswith('Code in source_code: yes - 07_04, 07_05, 07_06'))
         or (items and text.startswith('Analysis outputs checked ')))

def strings(operands,operator):
 if operator==b'Tj':return str(operands[0])
 if operator==b'TJ':return ''.join(str(x) for x in operands[0] if isinstance(x,TextStringObject))
 return ''
def remove_blocks(page,items):
 stream=ContentStream(page.get_contents(),source);new=[];block=None;removed=0
 for operands,operator in stream.operations:
  if operator==b'BT':block=[]
  if block is None:new.append((operands,operator));continue
  block.append((operands,operator))
  if operator==b'ET':
   text=''.join(strings(o,op) for o,op in block).strip()
   if obsolete_block(text,items):removed+=1
   else:new.extend(block)
   block=None
 if removed<4*len(items)+1:raise RuntimeError(f'Expected at least {4*len(items)+1} text blocks, removed {removed}')
 stream.operations=new;page[NameObject('/Contents')]=stream

writer=PdfWriter();writer.add_page(PdfReader(buffer).pages[0])
with pdfplumber.open(args.source) as layout:
 for i,page in enumerate(source.pages[1:],1):
  text=page.extract_text() or '';items=[item for item in replacement if re.search(rf'(?m)^{item:02d} ',text)]
  if items:
   lines=layout.pages[i].extract_text_lines()
   overlays=BytesIO();cv=Canvas(overlays,pagesize=(width,height))
   for item in items:
    idx=next(j for j,line in enumerate(lines) if line['text'].startswith(f'{item:02d} '))
    code=next(line for line in lines[idx+1:] if line['text'].startswith('Code in source_code:'))
    data=next(line for line in lines[idx+1:] if line['text'].startswith('Data:'))
    top=lines[idx]['bottom']+3;bottom=code['top']-2;available=bottom-top
    text1,text2,code_text,data_text=replacement[item]
    chosen=None
    for size in [9,8.8,8.5]:
     st=ParagraphStyle('replacement',parent=body,fontSize=size,leading=size+2)
     parts=[Paragraph(text1,st),Paragraph(text2,st)];heights=[p.wrap(usable,height)[1] for p in parts]
     if sum(heights)+2<=available+1:chosen=(parts,heights);break
    if chosen is None:raise RuntimeError(f'Item {item}: replacement exceeds existing space ({available})')
    yy=height-top
    for p,h in zip(*chosen):p.drawOn(cv,margin,yy-h);yy-=h+2
    for line,content in [(code,code_text),(data,data_text)]:
     p=Paragraph(content,small)
     _,h=p.wrap(usable,height)
     p.drawOn(cv,margin,height-line['top']-h+1)
   cv.setFont('Helvetica',8);cv.setFillColor(colors.HexColor('#555555'))
   cv.drawString(margin,22,'Analysis outputs checked 13 Nov 2026')
   cv.save();overlays.seek(0);remove_blocks(page,items);page.merge_page(PdfReader(overlays).pages[0])
  writer.add_page(page)
writer.add_metadata({'/Title':'JASIST revision analysis results','/Subject':'Within-field text taxonomy comparisons; updated 13 November 2026'})
temporary=target.with_suffix('.updated.pdf')
with temporary.open('wb') as f:writer.write(f)
temporary.replace(target)
updated=PdfReader(target)
assert len(updated.pages)==len(source.pages)
assert '1,302' in updated.pages[0].extract_text() and '101-130' in updated.pages[0].extract_text()
if target == R/'revision/revision_results.pdf':
 (W/'report_update.json').write_text(json.dumps({'date':'2026-11-13','selected_k':ks,
 'sensitivity_seeds':list(range(101,131)), 'updated_items':[1,2,*replacement],'report_pages':len(updated.pages)},indent=2)+'\n')
print('Updated taxonomy report sections')
