#!/usr/bin/env python3
"""Check statistical outputs, matched samples, code copies and data reconciliation."""
from pathlib import Path
import hashlib
import json
import platform
import duckdb
import numpy as np
import pandas as pd

R=next(p for p in Path(__file__).resolve().parents if (p / 'source_code').is_dir() and (p / 'results').is_dir());O=R/'revision/analysis';D=O/'data'
W=O/'within_field_taxonomy'
configuration=json.loads((W/'configuration.json').read_text())
tags={f'k{k}_seed{s}' for k in configuration['selected_k'] for s in configuration['seeds']}
nconfig=len(tags)
checks={};c=duckdb.connect()
tax=pd.read_csv(W/'matched_taxonomy_results.csv');later=pd.read_csv(W/'later_uptake_matched_taxonomy_results.csv')
expected_models={('full', tag):28 for tag in tags}
expected_models['scimago','k1302_seed17']=28
assert tax.groupby(['universe','taxonomy_configuration']).size().to_dict()==expected_models
assert set(later.configuration)==tags and len(later)==4*nconfig
assert not tax.duplicated(['universe','taxonomy_configuration','taxonomy','design','scope','specification']).any()
assert tax.query("scope=='pooled'").converged.all()
assert later.converged.all()
assert np.isfinite(tax[['coefficient','standard_error','effect','confidence_low','confidence_high']]).all().all()
assert np.isfinite(later[['coefficient','standard_error','effect_percent','confidence_low','confidence_high']]).all().all()
checks['taxonomy_models']={'rows':len(tax),'configurations':nconfig,'selected_k':configuration['selected_k'],'failed_fits':int((~tax.converged).sum())}
checks['later_uptake_models']={'rows':len(later),'failed_fits':int((~later.converged).sum())}
keys='universe,analytic_field,publication_year,corresponding_author_id,corresponding_institution_id,pair_type'
for tag in sorted(tags):
 a=W/'data/text'/tag/'openalex_author.parquet';b=W/'data/text'/tag/'text_author.parquet'
 mismatch=c.execute(f"""WITH a AS(SELECT {keys},tie_count,possible_pairs FROM read_parquet('{a}')),
 b AS(SELECT {keys},tie_count,possible_pairs FROM read_parquet('{b}'))
 SELECT count(*) FROM a FULL JOIN b USING({keys})
 WHERE a.tie_count IS DISTINCT FROM b.tie_count OR a.possible_pairs IS DISTINCT FROM b.possible_pairs""").fetchone()[0]
 assert mismatch==0,(tag,mismatch)
checks['matched_portfolio_counts']=f'Identical raw portfolio-boundary counts under both taxonomies in all {nconfig} configurations'
granularity=pd.read_csv(W/'granularity_by_field.csv')
expected=granularity.analytic_field.map(configuration['openalex_topics_by_field'])
text=granularity.taxonomy.eq('text')
assert granularity.loc[text,'k'].eq((expected*granularity.k_multiplier)[text]).all()
panel=pd.read_csv(W/'matched_sample_by_field.csv')
pair_keys=['taxonomy_configuration','design','universe','analytic_field']
totals=['focal_families','within_opportunities','cross_opportunities','within_ties','cross_ties']
assert panel.query("taxonomy=='openalex'").set_index(pair_keys)[totals].equals(
 panel.query("taxonomy=='text'").set_index(pair_keys)[totals])
checks['within_field_topic_counts']=configuration['openalex_topics_by_field']
integrity=pd.read_csv(O/'data_integrity.csv');assert integrity.violations.eq(0).all()
checks['data_integrity']=integrity.to_dict(orient='records')
date_failures=c.execute(f"SELECT count(*) FROM read_parquet('{R}/results/direct_outcome_gap/pair_level_boundary_pairs.parquet') WHERE later_date<=earlier_date OR later_date IS NULL OR earlier_date IS NULL").fetchone()[0]
assert date_failures==0
checks['pair_date_order_violations']=date_failures
original_pairs=c.execute(f"SELECT count(*) FROM read_parquet('{R}/results/direct_outcome_gap/pair_level_boundary_pairs.parquet')").fetchone()[0]
enriched_pairs=c.execute(f"SELECT count(*) FROM read_parquet('{D}/pairs_enriched.parquet')").fetchone()[0]
assert original_pairs==enriched_pairs
checks['enriched_pair_join']={'original_rows':original_pairs,'enriched_rows':enriched_pairs}
flow=pd.read_csv(O/'sample_reconciliation.csv').query("universe=='full'")
assert flow.opportunities.sum()==88311686 and flow.realized_citations.sum()==6308954
checks['main_sample']={'opportunities':int(flow.opportunities.sum()),'realized_citations':int(flow.realized_citations.sum()),'first_model_year':2016}
medicine_counts=dict(c.execute(f"""SELECT universe,count(*) FROM read_parquet('{D}/medicine_pair_pmids.parquet')
 GROUP BY universe""").fetchall())
med=pd.read_csv(O/'pubmed_boundary_descriptives.csv')
pubmed=pd.read_csv(O/'pubmed_type_coverage.csv').set_index('universe')
assert pubmed.raw_pairs.to_dict()==medicine_counts
observed=med.query("sample_group=='PubMed-observed'").groupby('universe').opportunities.sum()
restricted=med.query("sample_group=='Non-research excluded'").groupby('universe').opportunities.sum()
assert observed.to_dict()==pubmed.both_types_observed.to_dict()
assert restricted.to_dict()==(pubmed.both_types_observed-pubmed.nonresearch_pair).to_dict()
checks['pubmed_join_cardinality']='Reconciles with Medicine model input counts'
for name in ['pair_structure_results','sensitivity_results','temporal_results','core_publication_results','pubmed_type_results','journal_status_boundary_levels']:
 x=pd.read_csv(O/(name+'.csv'))
 if 'converged' in x:assert x.converged.all(),name
checks['retained_model_convergence']='All retained regression results converged'
null=pd.read_csv(O/'fine_permutation_draws.csv')
checks['permutation_convergence']={'total_fits':len(null),'failed_fits':int((~null.converged).sum()),'failed_fit_action':'Excluded from null summaries; counts reported'}
assert null[null.permutation.eq(0)].converged.all()
wild=pd.read_csv(W/'text_taxonomy_wild_score_intervals.csv');assert wild.groupby(['universe','configuration']).size().to_dict()=={('full', tag):7 for tag in tags}
assert wild.repetitions.eq(999).all()
assert np.isfinite(wild[['confidence_low','confidence_high']]).all().all()
checks['wild_score_intervals']={'models':len(wild),'draws_per_model':999,'min_clusters':int(wild.clusters.min()),'max_clusters':int(wild.clusters.max())}
# Check the numbered source collection without depending on generated reports.
manifest=pd.read_csv(R/'source_code/ORIGIN_MANIFEST.csv')
revision_sources=manifest[manifest.collection_file.str.startswith('07_revision/')]
for row in revision_sources.itertuples():
 a=R/row.origin;b=R/'source_code'/row.collection_file
 assert a.read_bytes()==b.read_bytes(),row.collection_file
checks['mirrored_source_scripts']=len(revision_sources)
for line in (R/'source_code/CHECKSUMS.sha256').read_text().splitlines():
 digest,relative=line.split('  ',1)
 target=R/'source_code'/relative
 assert target.is_file(),relative
 assert hashlib.sha256(target.read_bytes()).hexdigest()==digest,relative
checks['source_checksums']='All indexed source files match'
figure_dir=R/'revision/manuscript_figures'
if (figure_dir/'figure_manifest.csv').exists():
 figures=pd.read_csv(figure_dir/'figure_manifest.csv')
 assert figures.figure.is_unique
 for row in figures.itertuples():
  path=figure_dir/row.figure
  assert hashlib.sha256(path.read_bytes()).hexdigest()==row.sha256,row.figure
  if row.operation.startswith('Copied unchanged'):
   assert path.read_bytes()==(R/row.source).read_bytes(),row.figure
 checks['manuscript_figures']={'files':len(figures),'directory':'revision/manuscript_figures','source_hashes':'Verified'}
composition_path=W/'text_taxonomy_field_composition_results.csv'
if composition_path.exists():
 composition=pd.read_csv(composition_path)
 assert len(composition)==24 and composition.converged.all()
 tag=f"k{configuration['selected_k'][0]}_seed{configuration['seeds'][0]}"
 assert composition.taxonomy_configuration.eq(tag).all()
 assert composition.groupby('design').size().eq(12).all()
 assert not composition.duplicated(['design','scope']).any()
 assert np.isfinite(composition[['effect','confidence_low','confidence_high']]).all().all()
 loo=composition[composition.scope.str.startswith('exclude_')]
 checks['text_taxonomy_field_composition']={'rows':len(composition),'configuration':tag,
  'failed_fits':int((~composition.converged).sum()),'leave_one_field_out_models':len(loo),
  'leave_one_field_out_intervals_below_zero':int(loo.confidence_high.lt(0).sum())}
checks['python_version']=platform.python_version()
checks['date']=__import__('datetime').datetime.now(__import__('zoneinfo').ZoneInfo('Asia/Taipei')).date().isoformat()
(O/'validation.json').write_text(json.dumps(checks,indent=2)+'\n')
# Preserve the original estimation provenance and update only source packaging.
provenance=json.loads((O/'provenance.json').read_text())
provenance['source_manifest']='source_code/ORIGIN_MANIFEST.csv'
provenance['results']=[{'path':str(p.relative_to(R)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted([*O.glob('*.csv'),*W.glob('*.csv')])]
provenance['source_packaging_date']=checks['date']
provenance['numbered_revision_scripts']=len(revision_sources)
provenance['taxonomy_reestimated_date']=checks['date']
provenance['taxonomy_configuration']=configuration
(O/'provenance.json').write_text(json.dumps(provenance,indent=2)+'\n')
print(json.dumps(checks,indent=2))
