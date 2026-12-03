#!/usr/bin/env python3
"""Record whether verified preprint-to-journal links and first dates are available."""
from pathlib import Path
import json
import duckdb
R=next(p for p in Path(__file__).resolve().parents if (p / 'source_code').is_dir() and (p / 'results').is_dir());O=R/'revision/analysis';c=duckdb.connect()
schema=c.execute("DESCRIBE SELECT * FROM read_parquet('/Volumes/Extreme SSD/openalex_20260203/analytic_work/*.parquet')").fetchall()
cols=[r[0] for r in schema]
record={'analysis':'Preprint availability before the citing paper','status':'Not estimable from retained metadata',
 'available_version_field':'publication_version','verified_preprint_journal_links':False,'first_preprint_dates':False,
 'required_columns':['journal_work_id','preprint_id','first_preprint_date','link_source'],
 'reason':'The cleaned work tables retain the primary publication version. They do not retain verified links to preprint versions or their first public dates.',
 'source_columns':cols}
(O/'preprint_metadata_audit.json').write_text(json.dumps(record,indent=2)+'\n')
print(record['status'])
