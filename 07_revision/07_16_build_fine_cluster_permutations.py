#!/usr/bin/env python3
"""Permute journals over the complete population of eligible citation opportunities."""
import argparse
from pathlib import Path
import json
import time

import duckdb
import numba
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

ROOT=Path.cwd()
O=ROOT/'revision/analysis'; D=O/'data'
ORIGINAL='/Volumes/Extreme SSD/RA/computational_sociology/journal_structure_2026aug_six/journal_structure_six.duckdb'
numba.set_num_threads(5)

@numba.njit(parallel=True)
def evaluate(first_draw, draws, seed, labels, order, offsets, later, earlier, family,
             tie_later, tie_earlier, tie_family, sizes, family_ties, effj, cells, cell_count):
    counts=np.zeros((draws,cell_count,2),dtype=np.int64)
    statistics=np.empty((draws,3))
    for draw_index in numba.prange(draws):
        draw=first_draw+draw_index
        shuffled=labels.copy()
        if draw:
            np.random.seed(seed+draw)
            for group in range(len(offsets)-1):
                start,stop=offsets[group],offsets[group+1]
                for i in range(stop-1,start,-1):
                    j=start+np.random.randint(i-start+1)
                    a,b=order[i],order[j]
                    shuffled[a],shuffled[b]=shuffled[b],shuffled[a]
        same_n=np.zeros(len(sizes),dtype=np.int16)
        same_ties=np.zeros(len(sizes),dtype=np.int16)
        for i in range(len(family)):
            if shuffled[later[i]]==shuffled[earlier[i]]:
                same_n[family[i]]+=1
        for i in range(len(tie_family)):
            if shuffled[tie_later[i]]==shuffled[tie_earlier[i]]:
                same_ties[tie_family[i]]+=1
        a00=a01=a11=b0=b1=0.0
        active=0
        for f in range(len(sizes)):
            counts[draw_index,cells[f],0]+=same_n[f]
            counts[draw_index,cells[f],1]+=same_ties[f]
            w=same_n[f]*(1.0-same_n[f]/sizes[f])
            r=same_ties[f]-same_n[f]*family_ties[f]/sizes[f]
            x=effj[f]
            a00+=w; a01+=w*x; a11+=w*x*x; b0+=r; b1+=r*x
            if w>0:active+=1
        determinant=a00*a11-a01*a01
        statistics[draw_index,0]=100*(a11*b0-a01*b1)/determinant
        statistics[draw_index,1]=100*np.log(2)*(a00*b1-a01*b0)/determinant
        statistics[draw_index,2]=active
    return counts,statistics

def integer_columns(con,query):
    columns=con.execute(query).fetchnumpy()
    return tuple(np.asarray(columns[k],dtype=np.int32) for k in columns)

def publish_original(rows):
    directory = ROOT / "results/direct_outcome_gap"
    draws = pd.DataFrame(rows)
    for statistic, coefficient, effect, stem, scale in (
        ("level", "same_journal_coefficient", "same_journal_gap_pp", "journal_label_permutation_boundary", 100),
        ("slope", "interaction_coefficient", "interaction_pp_for_effj_doubling", "journal_label_permutation", 100*np.log(2)),
    ):
        keys = ["universe", "exposure", "shuffle_stratum"]
        summaries = []
        draw_tables = []
        for values, group in draws.groupby(keys, sort=False):
            observed = group.loc[group.permutation == 0].iloc[0]
            shuffled = group.loc[group.permutation > 0, keys + ["permutation", statistic]].rename(columns={statistic: effect})
            shuffled[coefficient] = shuffled[effect] / scale
            draw_tables.append(shuffled)
            null = shuffled[coefficient].to_numpy()
            actual = observed[statistic] / scale
            mean = null.mean()
            count = len(null)
            summaries.append(dict(zip(keys, values)) | {
                "permutations": count, f"actual_{coefficient}": actual, f"actual_{effect}": observed[statistic],
                "permutation_mean": mean, "permutation_sd": null.std(ddof=1),
                "permutation_q025": np.quantile(null, .025), "permutation_q975": np.quantile(null, .975),
                "empirical_p_upper": (1 + (null >= actual).sum()) / (count + 1),
                "empirical_p_two_sided": (1 + (np.abs(null - mean) >= abs(actual - mean)).sum()) / (count + 1),
                "pairs": observed.pairs, "works": observed.works, "focal_families": observed.families, "strata": observed.strata,
            })
        for kind, table in (("draws", pd.concat(draw_tables, ignore_index=True)), ("summary", pd.DataFrame(summaries))):
            output = directory / f"{stem}_{kind}.csv"
            temporary = output.with_suffix(".partial.csv")
            table.to_csv(temporary, index=False)
            temporary.replace(output)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--openalex-topic", action="store_true")
openalex_topic = parser.parse_args().openalex_topic
if not openalex_topic:
    status=ROOT/'results/direct_outcome_gap/text_only_cluster_metadata.json'
    while not json.loads(status.read_text()).get('assignment_population','').startswith('All eligible source articles and every follow-on'):
        print('Waiting for complete text-cluster assignments',flush=True)
        time.sleep(30)
draw_count = 1000 if openalex_topic else 999
con=duckdb.connect(config={'threads':5,'memory_limit':'12GB','temp_directory':'/private/tmp/journal_full_permutations'})
con.execute(f"ATTACH '{D}/journal_analysis.duckdb' AS prepared (READ_ONLY)")
con.execute(f"ATTACH '{ORIGINAL}' AS original (READ_ONLY)")
con.execute(f"CREATE VIEW main_panel AS SELECT * FROM read_parquet('{ROOT}/results/direct_outcome_gap/temporal_coordination_topic_year.parquet')")
summaries=[]; statistics_rows=[]
for universe in ("full",):
    con.execute(f"""CREATE OR REPLACE TEMP TABLE cells AS SELECT *,
        row_number() OVER(ORDER BY analytic_field,publication_year,topic_id)-1 AS cell
        FROM main_panel WHERE universe='{universe}' AND is_cross_journal=0""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE families AS SELECT f.focal_work_id,f.log_eff_j,c.cell,
        row_number() OVER(ORDER BY f.focal_work_id)-1 AS family
        FROM prepared.families f JOIN cells c USING(universe,analytic_field,publication_year,topic_id)""")
    con.execute("""CREATE OR REPLACE TEMP TABLE members AS SELECT m.*,f.family,f.cell
        FROM prepared.members m JOIN families f USING(focal_work_id)
        WHERE m.universe=(SELECT universe FROM cells LIMIT 1)""")
    stratum = "t.citing_topic_id" if openalex_topic else "t.text_cluster_id"
    assignment = ("LEFT JOIN original.citer_intellectual_metadata_six t USING(work_id)" if openalex_topic
                  else f"JOIN read_parquet('{D}/text/k2500_seed17.parquet') t USING(work_id)")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE works AS SELECT m.work_id,m.source_id,m.publication_year,{stratum} AS stratum,
        row_number() OVER(ORDER BY m.work_id)-1 AS position FROM (
          SELECT citing_work_id AS work_id,min(citing_source_id) AS source_id,min(citing_year) AS publication_year
          FROM members GROUP BY citing_work_id
        ) m {assignment}""")
    assert con.execute('SELECT count(DISTINCT citing_work_id) FROM members').fetchone()[0]==con.execute('SELECT count(*) FROM works').fetchone()[0]
    con.execute("""CREATE OR REPLACE TEMP TABLE indexed_members AS
        SELECT m.*,w.position FROM members m JOIN works w ON m.citing_work_id=w.work_id""")
    print(universe,'building every eligible opportunity',flush=True)
    later,earlier,family=integer_columns(con,"""SELECT l.position AS later,e.position AS earlier,l.family
        FROM indexed_members l JOIN indexed_members e
        ON l.family=e.family AND l.citing_date>e.citing_date""")
    tie_later,tie_earlier,tie_family=integer_columns(con,"""SELECT l.position AS later,e.position AS earlier,l.family
        FROM original.conversation_pair_horizon_six q
        JOIN indexed_members l ON q.universe=l.universe AND q.focal_work_id=l.focal_work_id AND q.later_work_id=l.citing_work_id
        JOIN indexed_members e ON q.universe=e.universe AND q.focal_work_id=e.focal_work_id AND q.earlier_work_id=e.citing_work_id
        WHERE q.horizon=3 AND l.citing_date>e.citing_date""")
    f=con.execute('SELECT * FROM families ORDER BY family').fetchdf()
    base=con.execute('SELECT * FROM cells ORDER BY cell').fetchdf()
    family_cells=f.cell.to_numpy(np.int32)
    sizes=np.bincount(family,minlength=len(f))
    family_ties=np.bincount(tie_family,minlength=len(f))
    assert (sizes>0).all() and (sizes<=190).all()
    work=con.execute('SELECT * FROM works ORDER BY position').fetchdf()
    labels=pd.factorize(work.source_id)[0].astype(np.int32)
    strata=pd.MultiIndex.from_frame(work[['stratum','publication_year']])
    codes=pd.factorize(strata)[0]
    order=np.argsort(codes,kind='stable').astype(np.int32)
    sorted_codes=codes[order]
    offsets=np.r_[0,1+np.flatnonzero(np.diff(sorted_codes)),len(work)].astype(np.int32)
    total=np.bincount(family_cells,weights=sizes,minlength=len(base)).astype(np.int64)
    total_y=np.bincount(family_cells,weights=family_ties,minlength=len(base)).astype(np.int64)
    expected=con.execute('SELECT sum(possible_pairs),sum(tie_count) FROM main_panel WHERE universe=?',[universe]).fetchone()
    assert (len(family),len(tie_family))==expected,((len(family),len(tie_family)),expected)
    center=np.median(f.log_eff_j)
    exposure=f.log_eff_j.to_numpy()-center
    keep=['analytic_field','publication_year','topic_id','log_eff_j','log_cell_n','top1_journal_share','oa_share','mean_log_authors','mean_log_sjr']
    base=base[keep].copy();base['panel_id']=np.arange(len(base));base['universe']=universe
    path=D/f'fine_permutation_{universe}.parquet'
    temporary=path.with_suffix('.partial.parquet');writer=None
    seed=20261108
    if openalex_topic:
        seed = 20260826
    for start in range(0, draw_count + 1, 10):
        result,stats=evaluate(start,min(10,draw_count + 1-start),seed,labels,order,offsets,later,earlier,family,
            tie_later,tie_earlier,tie_family,sizes,family_ties,exposure,family_cells,len(base))
        for j in range(len(result)):
            rep=start+j;nw=result[j,:,0];yw=result[j,:,1]
            if rep==0:
                observed=con.execute('SELECT possible_pairs,tie_count FROM cells ORDER BY cell').fetchnumpy()
                assert np.array_equal(nw,observed['possible_pairs']) and np.array_equal(yw,observed['tie_count'])
            if openalex_topic:
                statistics_rows.append(dict(universe=universe, exposure='openalex_log_eff_j',
                    shuffle_stratum='openalex_topic_year', permutation=rep, pairs=len(family),
                    works=len(work), families=len(f), strata=len(offsets)-1, level=stats[j,0], slope=stats[j,1]))
                continue
            within=base.copy();within['pair_type']='within';within['is_cross_journal']=0
            within['possible_pairs']=nw;within['tie_count']=yw
            cross=base.copy();cross['pair_type']='cross';cross['is_cross_journal']=1
            cross['possible_pairs']=total-nw;cross['tie_count']=total_y-yw
            output=pd.concat([within,cross],ignore_index=True);output['permutation']=rep
            batch=pa.Table.from_pandas(output,preserve_index=False)
            if writer is None:writer=pq.ParquetWriter(temporary,batch.schema,compression='zstd')
            writer.write_table(batch)
            statistics_rows.append(dict(universe=universe,draw=rep,pairs=len(family),families=len(f),
                families_with_both_boundaries=int(stats[j,2]),median_effj=np.exp(center),
                level=stats[j,0],slope=stats[j,1]))
        print(universe,'complete permutations',start+len(result),flush=True)
    if openalex_topic:
        del later,earlier,family,tie_later,tie_earlier,tie_family,f,base,work
        continue
    writer.close();temporary.replace(path)
    summaries.append(dict(universe=universe,pairs=len(family),works=len(work),strata=len(offsets)-1,
        nontrivial_strata=int((np.diff(offsets)>1).sum()),permutations=999,
        taxonomy='Title/abstract only, k=2500, seed=17',exposure='Original OpenAlex log EffJ held fixed',base_seed=seed))
    pd.DataFrame(summaries).to_csv(O/'fine_permutation_design.csv',index=False)
    pd.DataFrame(statistics_rows).to_csv(O/'fine_cluster_permutation_statistics.csv',index=False)
    del later,earlier,family,tie_later,tie_earlier,tie_family,f,base,work
con.close()

if openalex_topic:
    publish_original(statistics_rows)
