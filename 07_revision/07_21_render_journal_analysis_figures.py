#!/usr/bin/env python3
"""Render annotated forest plots from the retained analysis estimates."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
import pandas as pd

R=next(p for p in Path(__file__).resolve().parents if (p/'source_code').is_dir() and (p/'results').is_dir())
O=R/'revision/analysis';F=O/'figures';F.mkdir(exist_ok=True)
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':16,
 'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,
 'pdf.fonttype':42,'ps.fonttype':42,'savefig.dpi':300})
annotations=[];layout_checks=[]

def annotate(ax,b,y,lo,hi,color,metadata,fontsize):
    label=f'{b:+.2f}% [{lo:+.2f}, {hi:+.2f}]'
    artist=ax.annotate(label,(b,y),xytext=(0,5),textcoords='offset points',
        ha='center',va='bottom',fontsize=fontsize,color=color,annotation_clip=False)
    annotations.append({**metadata,'estimate':float(b),'confidence_low':float(lo),
        'confidence_high':float(hi),'annotation':label,'unit':'Percent CJR change'})
    return artist

def verify_labels(fig,axes,artists,name):
    """Check rendered numeric labels after keeping them inside their axes."""
    fig.canvas.draw();renderer=fig.canvas.get_renderer()
    for ax,labels in zip(axes,artists):
        bounds=ax.get_window_extent(renderer)
        for label in labels:
            box=label.get_window_extent(renderer)
            dx=max(0,bounds.x0+3-box.x0)+min(0,bounds.x1-3-box.x1)
            if dx:
                x,y=label.get_position();label.set_position((x+dx*72/fig.dpi,y))
    fig.canvas.draw();renderer=fig.canvas.get_renderer();overlaps=0;clipped=0
    for ax,labels in zip(axes,artists):
        boxes=[a.get_window_extent(renderer) for a in labels]
        for i,a in enumerate(boxes):
            overlaps+=sum(a.overlaps(b) for b in boxes[i+1:])
            clipped+=int(a.x0<0 or a.y0<0 or a.x1>fig.bbox.width or a.y1>fig.bbox.height)
    if overlaps or clipped:raise RuntimeError(f'{name}: {overlaps} overlapping labels, {clipped} clipped labels')
    layout_checks.append({'figure':name,'numeric_labels':int(sum(map(len,artists))),
        'overlapping_numeric_labels':int(overlaps),'clipped_numeric_labels':int(clipped)})

def render_boundary_checks():
    s=pd.read_csv(O/'sensitivity_results.csv').query("universe=='full'")
    p=pd.read_csv(O/'pair_structure_results.csv').query("universe=='full'")
    core=pd.read_csv(O/'core_publication_results.csv').query("universe=='full'").iloc[0]
    left=[]
    for tag,label in [('Capped 2-20','Primary sample'),('core_sources','Core sources'),
     ('exclude_mdpi','Exclude MDPI'),
     ('Exclude top 1 percent by size','Remove largest 1%'),
     ('Uncapped equal-family opportunities','Equal-family weights')]:
        a=s[s.specification.eq(tag)].iloc[0]
        left.append((label,a.effect_percent,a.confidence_low,a.confidence_high))
    left.insert(2,('Core publications',core.effect_percent,core.confidence_low,core.confidence_high))
    right=[]
    for tag,label in [('Baseline: family and later-year FE','Original pair model'),
     ('Topic-by-boundary and field-year-by-boundary FE','Topic / year by boundary FE'),
     ('Original pair model without either overlap control','Original model without overlap controls'),
     ('Journal-pair FE: ordered_journal_pair','Ordered journal-pair FE'),
     ('Common-sample baseline: ordered_journal_pair','Journal-pair common baseline'),
     ('Unique dyads: lexically first focal family','Unique dyads')]:
        a=p[p.specification.eq(tag)].iloc[0]
        right.append((label,a.effect_for_effj_doubling,a.confidence_low,a.confidence_high))
    fig,axes=plt.subplots(1,2,figsize=(14,9),gridspec_kw={'width_ratios':[1,1.1]})
    artists=[]
    for ax,rows,title,color,xlim in [(axes[0],left,'A  Topic-year models','#235b7f',(-19,7)),
                                    (axes[1],right,'B  Paper-pair models','#9d4a32',(-16,29))]:
        labels=[]
        for i,(label,b,lo,hi) in enumerate(rows):
            y=len(rows)-1-i
            ax.errorbar(b,y,xerr=[[b-lo],[hi-b]],fmt='o',color=color,ms=5,capsize=2,lw=1.2)
            labels.append(annotate(ax,b,y,lo,hi,color,{'figure':'journal_boundary_checks',
                'panel':title,'specification':label},16))
        artists.append(labels)
        ax.set_yticks(np.arange(len(rows)),[r[0] for r in rows][::-1])
        ax.set_xlim(*xlim);ax.set_ylim(-.45,len(rows)-.35)
        ax.axvline(0,color='.55',lw=.8,ls='--');ax.grid(axis='x',color='.9',lw=.7)
        ax.set_title(title,loc='left',fontsize=16,pad=18)
        ax.set_xlabel('CJR change for EffJ doubling (%)');ax.tick_params(axis='y',length=0)
    fig.subplots_adjust(left=.24,right=.98,bottom=.12,top=.90,wspace=1.3)
    verify_labels(fig,axes,artists,'journal_boundary_checks')
    for ext in ['png','pdf']:fig.savefig(F/f'journal_boundary_checks.{ext}')
    plt.close(fig)


def render_taxonomy_comparison(output_directory=None):
    renderer = R / 'source_code/07_revision/07_34_render_analysis_figures.R'
    with TemporaryDirectory() as directory:
        subprocess.run(['Rscript', str(renderer), '--items=01', f'--output-dir={directory}'],
                       cwd=R, check=True)
        for ext in ('pdf', 'png'):
            source = Path(directory) / f'item_01.{ext}'
            if output_directory is None:
                shutil.copyfile(source, R / 'revision/figures' / source.name)
                shutil.copyfile(source, F / f'text_taxonomy_comparison.{ext}')
            else:
                shutil.copyfile(source, output_directory / f'figure_s3_taxonomy.{ext}')


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument('--taxonomy-only', action='store_true')
    parser.add_argument('--output-directory', type=Path)
    args = parser.parse_args()
    if not args.taxonomy_only:
        render_boundary_checks()
    render_taxonomy_comparison(args.output_directory)
    print('Rendered text-taxonomy comparisons')
