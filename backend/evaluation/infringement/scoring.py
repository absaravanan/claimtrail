from __future__ import annotations

import hashlib
import html
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from openpyxl import load_workbook


def load_dataset(path: str | Path):
    path = Path(path)
    sheet = load_workbook(path, data_only=True)['Evidence of Use']
    rows, parent = [], {}
    for i, row in enumerate(sheet.iter_rows(min_row=5, values_only=True),5):
        if row[1]:
            parent = dict(patent=row[1], title=row[2], assignee=row[3], technology=row[4], case=row[5], outcome=row[6])
        if not row[8]:
            continue
        if not parent:
            raise ValueError('Product row has no parent patent')
        outcome = parent['outcome']
        positive = outcome.startswith('Infringed')
        if not positive and not outcome.startswith('Not infringed'):
            raise ValueError(f'Unknown outcome at row {i}')
        rows.append(dict(**parent, row_id=f'gt-{i}', sheet_row=i, positive=positive, company=row[7], product=row[8], product_url=row[9], decision_url=row[10], motivation=row[11], scope_ambiguous='eval case covers only' in (row[11] or ''), anonymized=bool(re.search('redacted|anonymized', str(row[8])+' '+str(row[7]), re.I))))
    return dict(version='supplied-v1', sha256=hashlib.sha256(path.read_bytes()).hexdigest(), rows=rows)


def normalize(value):
    text=unicodedata.normalize('NFKC', str(value)).casefold()
    text=re.sub(r'\((smartphone|tablet)\)', '', text)
    text=re.sub(r'\b(inc|ltd|gmbh|corporation)\.?\b', '', text)
    return ' '.join(re.sub(r'[^\w.]+',' ',text).split())


def identity(candidate):
    return normalize(candidate.get('company','')), normalize(candidate.get('product',''))


def score_patent(patent, rows, result, aliases=None, reviews=None):
    aliases, reviews = aliases or {}, reviews or {}
    candidates = (result or {}).get('candidates', [])
    unique, seen = [], set()
    for c in candidates:
        key=identity(c)
        if key not in seen:
            seen.add(key); unique.append(c)
    matches, pending = [], []
    used=set()
    for rank,c in enumerate(unique[:10],1):
        company, product=identity(c)
        for gt in rows:
            pair=f"{patent}:{c['candidate_id']}:{gt['row_id']}"
            decision=reviews.get(pair,{}).get('decision')
            if decision=='different_product':
                continue
            exact=(company,product)==identity(gt)
            alias_key=f'{company}|{product}'
            alias=aliases.get(patent,{}).get(alias_key)==gt['row_id']
            reviewed=decision=='same_product'
            if (exact or alias or reviewed) and gt['row_id'] not in used:
                used.add(gt['row_id'])
                matches.append(dict(candidate_id=c['candidate_id'],gt_row_id=gt['row_id'],rank=rank,positive=gt['positive'],method='reviewed' if reviewed else 'alias' if alias else 'normalized_exact'))
                break
            if company==normalize(gt['company']) and not exact:
                pending.append(dict(candidate_id=c['candidate_id'],gt_row_id=gt['row_id'],reason='Company matches; specific product identity requires review'))
    positives=[r for r in rows if r['positive']]
    negatives=[r for r in rows if not r['positive']]
    metrics={}
    for k in [1,3,5,10]:
        selected=unique[:k]
        hits=sum(m['positive'] and m['rank']<=k for m in matches)
        neg=sum(not m['positive'] and m['rank']<=k for m in matches)
        mechanical=sum(bool(c.get('mappings')) and any(m.get('support') in {'direct','inferred'} for m in c['mappings']) for c in selected)
        metrics[str(k)]=dict(hits=hits,positive_count=len(positives),recall=hits/len(positives) if positives else None,negative_hits=neg,negative_count=len(negatives),known_negative_exposure=neg/len(negatives) if negatives else None,returned=len(selected),mapping_present_count=mechanical,
            evidence_backed_recall=None,semantic_review_status='reported_separately')
    reconciliation=[dict(**r,match=next((m for m in matches if m['gt_row_id']==r['row_id']),None)) for r in rows]
    matched_pairs={(m['candidate_id'],m['gt_row_id']) for m in matches}
    pending=[p for p in pending if (p['candidate_id'],p['gt_row_id']) not in matched_pairs]
    return dict(patent=patent,status=(result or {}).get('status','missing_output'),metrics=metrics,matches=matches,pending_identity_reviews=pending,ground_truth=reconciliation,candidates=unique[:10],duplicates=len(candidates)-len(unique),sources=(result or {}).get('sources',{}),claims=(result or {}).get('claims',{}),validation_issues=(result or {}).get('validation_issues',[]))


def aggregate(reports):
    metrics={}
    for k in ['1','3','5','10']:
        values=[r['metrics'][k] for r in reports]
        ps=[v for v in values if v['positive_count']]
        positives=sum(v['positive_count'] for v in values)
        negatives=sum(v['negative_count'] for v in values)
        metrics[k]=dict(macro_recall=sum(v['recall'] for v in ps)/len(ps) if ps else None,pooled_recall=sum(v['hits'] for v in values)/positives if positives else None,hits=sum(v['hits'] for v in values),positive_count=positives,negative_hits=sum(v['negative_hits'] for v in values),negative_count=negatives,known_negative_exposure=sum(v['negative_hits'] for v in values)/negatives if negatives else None,returned=sum(v['returned'] for v in values))
    return dict(cutoffs=metrics,patents=len(reports),missing_outputs=sum(r['status']=='missing_output' for r in reports),pending_identity_reviews=sum(len(r['pending_identity_reviews']) for r in reports),evidence_review='Name-matching baseline only. Automated semantic evidence judgments and completion status are reported separately.')


def report_html(report):
    esc=lambda x:html.escape(str(x))
    claim_data = report.get('claims') or {}
    claim_rows = claim_data.get('claims', []) if isinstance(claim_data, dict) else claim_data
    limitations = {(str(c.get('claim_id')), str(l.get('limitation_id'))): l.get('text', '') for c in claim_rows for l in c.get('limitations', [])}
    out=['<!doctype html><meta charset="utf-8"><style>body{font:15px system-ui;max-width:1100px;margin:40px auto;padding:20px}table{border-collapse:collapse;width:100%}td,th{padding:8px;border-bottom:1px solid #ddd;text-align:left}pre{white-space:pre-wrap}blockquote{border-left:3px solid #888;padding:10px}</style>',f"<h1>{esc(report['patent'])}</h1>",f"<p>Status: {esc(report['status'])}. This is the name-matching baseline. Automated evidence judgments are reported separately.</p>",'<h2>Metrics</h2><pre>'+esc(json.dumps(report['metrics'],indent=2))+'</pre>','<h2>Ground truth reconciliation</h2><table><tr><th>Product</th><th>Company</th><th>Label</th><th>Found</th></tr>']
    for gt in report['ground_truth']:
        match=gt['match']
        out.append(f"<tr><td>{esc(gt['product'])}</td><td>{esc(gt['company'])}</td><td>{esc(gt['outcome'])}</td><td>{'Rank '+str(match['rank']) if match else 'Not matched'}</td></tr>")
    out.append('</table><h2>Validation omissions</h2><pre>'+esc(json.dumps(report.get('validation_issues',[]),indent=2))+'</pre><h2>Ranked candidates and evidence</h2>')
    for i,c in enumerate(report['candidates'],1):
        out.append(f"<h3>{i}. {esc(c['product'])} — {esc(c['company'])}</h3><p>{esc(c.get('rationale',''))}</p>")
        for m in c.get('mappings',[]):
            source=report['sources'].get(m['source_id'],{})
            url=source.get('url','')
            link=f'<a href="{esc(url)}">Source</a>' if url.startswith(('https://','http://')) else 'Source unavailable'
            limitation = limitations.get((str(m['claim_id']), str(m['limitation_id'])), 'Limitation text unavailable in this report')
            out.append(f"<p><strong>Claim {esc(m['claim_id'])} / {esc(m['limitation_id'])}</strong> — {esc(m['support'])}</p><p><strong>Exact limitation:</strong> {esc(limitation)}</p><blockquote>{esc(m['excerpt'])}</blockquote>{link}<p>{esc(m['explanation'])}</p>")
        out.append('<p>Gaps: '+esc('; '.join(c.get('gaps',[])))+'</p>')
    out.append('<h2>Identity pairs flagged by the name baseline</h2><p>These saved flags are not unfinished judge tasks. See the separate automated judge decisions.</p><pre>'+esc(json.dumps(report['pending_identity_reviews'],indent=2))+'</pre>')
    return '\n'.join(out)


def evaluate(dataset, results, output, aliases=None, reviews=None):
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    grouped=defaultdict(list)
    for row in dataset['rows']:
        grouped[row['patent']].append(row)
    reports=[]
    for patent,rows in grouped.items():
        report=score_patent(patent,rows,results.get(patent),aliases,reviews)
        reports.append(report)
        folder=output/'patents'/patent;folder.mkdir(parents=True,exist_ok=True)
        (folder/'evaluation.json').write_text(json.dumps(report,indent=2))
        (folder/'report.html').write_text(report_html(report))
    metrics=aggregate(reports)
    (output/'metrics.json').write_text(json.dumps(metrics,indent=2))
    (output/'manifest.json').write_text(json.dumps(dict(dataset_hash=dataset['sha256'],matcher='strict-v1',aliases=aliases or {},reviews=reviews or {},policy='Name-based identity recall and automated semantic evidence review are reported separately',run_ids={p:r.get('run_id') for p,r in results.items()}),indent=2))
    (output/'index.html').write_text('<!doctype html><meta charset="utf-8"><h1>Claimtrail evaluation</h1><pre>'+html.escape(json.dumps(metrics,indent=2))+'</pre>'+''.join(f'<p><a href="patents/{p}/report.html">{p}</a></p>' for p in grouped))
    return metrics
