#!/usr/bin/env python3
"""Render the similarity, permutation, and citation-rate comparisons in the response."""
import argparse
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd

ROOT = Path.cwd()  # Run from the project root, as for the other stage 07 scripts.
ANALYSIS = ROOT/'revision/analysis'
AUDIT = ANALYSIS/'claim_audit'
BLUE, ORANGE = '#235b7f', '#a43f26'

def number(value, digits=2, percent=False):
    return f'{value:+.{digits}f}'.replace('-', '−') + ('%' if percent else '')

def label(point, low, high, digits=2, percent=False):
    return f'{number(point,digits,percent)} [{number(low,digits)}, {number(high,digits)}]'

def save(fig, output, item):
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    for text in fig.findobj(plt.Text):
        if not text.get_visible() or not text.get_text():
            continue
        box = text.get_window_extent(renderer)
        if box.width and box.height and (box.x0 < -1 or box.y0 < -1 or box.x1 > fig.bbox.width+1 or box.y1 > fig.bbox.height+1):
            raise ValueError(f'Item {item}: text outside the figure: {text.get_text()}')
    for extension in ('pdf','png'):
        fig.savefig(output/f'item_{item:02d}.{extension}', dpi=300)
    plt.close(fig)

def forest(groups, limits, ticks, xlabel, digits=2, percent=False, height_override=None):
    rows = sum(len(values) for _,values in groups)
    height = height_override or 50 + len(groups)*24 + rows*28
    fig, ax = plt.subplots(figsize=(6.5,height/72))
    fig.subplots_adjust(left=.38,right=.975,bottom=35/height,top=1-8/height)
    y = rows + len(groups)*.85
    labels, positions = [], []
    for group, values in groups:
        ax.text(-.59,y,group,transform=ax.get_yaxis_transform(),ha='left',va='center',fontsize=9,fontweight='bold')
        y -= .85
        for name,point,low,high in values:
            ax.errorbar(point,y,xerr=[[point-low],[high-point]],fmt='o',color=BLUE,markersize=4,
                        linewidth=1.15,capsize=2)
            ax.annotate(label(point,low,high,digits,percent),(point,y),xytext=(0,7),textcoords='offset points',
                        ha='center',fontsize=8.4,color=BLUE)
            labels.append(name);positions.append(y);y-=1
    ax.set(yticks=positions,yticklabels=labels,xlim=limits,xticks=ticks,ylim=(y+.2,rows+len(groups)*.85+.6))
    ax.set_xlabel(xlabel,fontsize=9)
    ax.tick_params(axis='both',labelsize=8.5)
    ax.tick_params(axis='y',length=0,pad=8)
    ax.axvline(0,color='.55',linewidth=.7,linestyle='--')
    ax.grid(axis='x',color='.89',linewidth=.55)
    ax.set_axisbelow(True)
    ax.spines[['left','right','top']].set_visible(False)
    return fig

def coefficient_table():
    data = pd.read_csv(AUDIT/'pair_similarity_interactions.csv')
    labels = [('sim_z','SPECTER2'),('coupling_z','Bibliographic\ncoupling'),('jaccard_z','Topic Jaccard')]
    rows=[]
    for variable,name in labels:
        terms=[(f'same_journal:{variable}','Same-journal × similarity'),
               (f'log_eff_j:{variable}','Log EffJ × similarity'),
               (f'same_journal:log_eff_j:{variable}','Same-journal × log EffJ × similarity')]
        for j,(term,description) in enumerate(terms):
            estimate = data[(data.universe == 'full') & (data.contrast == term)].iloc[0]
            rows.append([name if j == 1 else '', description,
                         label(estimate.estimate, estimate.low, estimate.high, 3)])
    fig,ax=plt.subplots(figsize=(6.5,3.12))
    ax.set_axis_off()
    table=ax.table(cellText=rows,colLabels=['Similarity','Interaction','Coefficient [95% CI]'],
                   colWidths=[.18,.46,.36],cellLoc='center',bbox=[0,.03,1,.91])
    table.auto_set_font_size(False);table.set_fontsize(8.1)
    for (i,j),cell in table.get_celld().items():
        cell.set_edgecolor('#d9d9d9');cell.set_linewidth(.35)
        cell.PAD=.035
        if i==0:
            cell.set_facecolor('#edf0f2');cell.set_text_props(weight='bold')
        if j==1:cell.set_text_props(ha='left')
    fig.subplots_adjust(left=.012,right=.988,top=.99,bottom=.01)
    return fig

def permutations(item):
    if item == 20:
        draws = pd.read_csv(ANALYSIS / 'fine_permutation_draws.csv').query(
            "universe == 'full' and specification == 'Context-adjusted' and converged"
        )
        reference = pd.read_csv(AUDIT / 'main_permutation_reference.csv').query("universe == 'full'").iloc[0]
        summary = pd.read_csv(ANALYSIS / 'fine_permutation_summary.csv').query(
            "universe == 'full' and specification == 'Context-adjusted'"
        ).iloc[0]
        actual = draws.loc[draws.permutation.eq(0)].iloc[0]
        values = -draws.loc[draws.permutation.gt(0), 'coefficient'].to_numpy()
        point, low, high = reference.coefficient, reference.confidence_low_coefficient, reference.confidence_high_coefficient
        assert actual.contributing_opportunities == reference.contributing_opportunities == 88_309_710
        np.testing.assert_allclose(-actual.coefficient, point, atol=1e-10)
        assert len(values) == summary.valid_null_fits
        p_value = summary.two_sided_p
        xlabel, digits, unit = 'Same-journal × log EffJ coefficient', 3, ''
    else:
        draws = pd.read_csv(ANALYSIS / 'fine_cluster_permutation_statistics.csv').query("universe == 'full'")
        reference = pd.read_csv(AUDIT / 'fine_permutation_level_reference.csv').query("universe == 'full'").iloc[0]
        assert len(draws) == 1000 and draws.pairs.eq(88_311_686).all()
        point, low, high = reference.estimate, reference.confidence_low, reference.confidence_high
        np.testing.assert_allclose(draws.loc[draws.draw.eq(0), 'level'].iloc[0], point, atol=1e-8)
        values = draws.loc[draws.draw.gt(0), 'level'].to_numpy()
        p_value = (1 + (values >= point).sum()) / (1 + len(values))
        xlabel = 'Citation probability within journals minus\ncitation probability across journals (percentage points)'
        digits, unit = 2, ' pp'

    fig, ax = plt.subplots(figsize=(9.6, 4.1))
    fig.subplots_adjust(left=.145, right=.96, bottom=.245 if item == 21 else .19, top=.81)
    xmin, xmax = min(0, values.min(), point), max(0, values.max(), point)
    padding = (xmax - xmin) * .05
    ax.set_xlim(xmin - padding, xmax + padding)
    bins = np.linspace(values.min(), values.max(), 25)
    height = np.histogram(values, bins=bins)[0].max()
    ax.hist(values, bins=bins, color='#548AA7', edgecolor='white' if item == 20 else 'none', linewidth=.45)
    ax.set_ylim(0, height*1.13)
    ax.axvline(point, color=ORANGE, linewidth=2, zorder=5)
    ax.text(.98, 1.055,
            f'Observed {number(point, digits)}{unit} (95% CI {number(low, digits)} to {number(high, digits)})'
            f'    $p$ = {p_value:.3f}',
            transform=ax.transAxes, ha='right', va='bottom', fontsize=14, color=ORANGE)
    ax.set_xlabel(xlabel, fontsize=17, labelpad=6)
    ax.set_ylabel('Permutations', fontsize=17, labelpad=8)
    ax.tick_params(labelsize=15, length=4)
    ax.xaxis.set_major_locator(plt.MaxNLocator(6, prune='both'))
    ax.yaxis.set_major_locator(plt.MaxNLocator(4, integer=True, prune='upper'))
    ax.spines[['top','right']].set_visible(False)
    ax.grid(axis='y', color='.90', linewidth=.6)
    ax.set_axisbelow(True)
    if item == 21:
        inset = ax.inset_axes([.29, .23, .40, .62])
        inset.hist(values, bins=bins, color='#548AA7', edgecolor='white', linewidth=.45)
        inset.set_title('Null distribution (zoom)', fontsize=12, pad=4)
        inset.tick_params(labelsize=11, length=3)
        inset.xaxis.set_major_locator(plt.MaxNLocator(4))
        inset.yaxis.set_major_locator(plt.MaxNLocator(3, integer=True))
        for spine in inset.spines.values():
            spine.set_color('.55')
    return fig

def render(output):
    output.mkdir(exist_ok=True,parents=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42,'font.size':9})
    save(coefficient_table(),output,16)
    selection=pd.read_csv(AUDIT/'similarity_selection_translation.csv')
    selection = selection.loc[selection.universe.eq('full')].set_index('contrast')
    def estimates(terms):
        return [('', [(name, *selection.loc[term, ['estimate', 'low', 'high']]) for term, name in terms])]
    groups = estimates([
        ('Cross-journal slope per EffJ doubling', 'Across-journal similarity'),
        ('Same-minus-cross slope per EffJ doubling', 'Within-minus-across similarity gap'),
    ])
    save(forest(groups,(-.065,.065),[-.06,-.03,0,.03,.06],'Similarity change in SDs when EffJ doubles',digits=4),output,17)
    groups = estimates([
        ('Original gap implied CJR change', 'Across-topic similarity gap'),
        ('Within-topic gap implied CJR change', 'Within-topic similarity gap'),
    ])
    save(forest(groups,(-3.2,3.2),[-3,-2,-1,0,1,2,3],'Implied percent change in CJR',percent=True),output,18)
    save(permutations(20),output,20)
    save(permutations(21),output,21)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-directory',type=Path,default=ROOT/'revision/figures')
    parser.add_argument('--permutation-item', type=int, choices=(20,21), action='append')
    args = parser.parse_args()
    if args.permutation_item:
        args.output_directory.mkdir(exist_ok=True, parents=True)
        plt.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42})
        for item in args.permutation_item:
            save(permutations(item), args.output_directory, item)
    else:
        render(args.output_directory)
