"""Deterministic result persistence and CSV exports, independent of LLM decisions."""
import csv
import io
import json
import threading
from sqlalchemy.dialects.postgresql import insert
from cruds.db import SessionLocal, MessageRequests, engine
from cruds.research_models import PatentResearchResult, PatentResearchCandidate

_TABLE_LOCK = threading.Lock()
_TABLES_READY = False
IDENTITY_FIELDS = ['#', 'Patent no.', 'Patent title', 'Assignee / inventor',
                        'Technology', 'Case / decision', 'Outcome', 'Company',
                        'Product', 'Product URL', 'Decision URL',
                        'Motivation (what was found)']


def ensure_research_tables():
    global _TABLES_READY
    if _TABLES_READY:
        return
    with _TABLE_LOCK:
        if not _TABLES_READY:
            PatentResearchResult.__table__.create(engine, checkfirst=True)
            PatentResearchCandidate.__table__.create(engine, checkfirst=True)
            _TABLES_READY = True


def request_identity(run_id):
    with SessionLocal() as db:
        request = db.get(MessageRequests, run_id)
        if request:
            return dict(conversation_id=request.conversation_id, workspace_id=request.workspace_id,
                        owner_id=(request.meta or {}).get('user_id'))
    return dict(conversation_id=None, workspace_id=None, owner_id=None)


def persist_result(payload, revision, artifact_path):
    ensure_research_tables()
    identity = request_identity(payload['run_id'])
    result_id = payload['run_id'] + ':' + revision
    with SessionLocal() as db:
        db.execute(insert(PatentResearchResult).values(
            result_id=result_id, request_id=payload['run_id'], revision=revision,
            **identity, patent=payload['patent'], schema_version=payload['schema_version'],
            status=payload['status'], model=payload.get('model'), result_json=payload,
            artifact_path=artifact_path,
        ).on_conflict_do_nothing(index_elements=['request_id', 'revision']))
        for candidate in payload['candidates']:
            db.execute(insert(PatentResearchCandidate).values(
                record_id=result_id + ':' + candidate['candidate_id'], result_id=result_id,
                candidate_id=candidate['candidate_id'], rank=candidate.get('rank'),
                company=candidate['company'], product=candidate['product'],
                product_url=candidate.get('product_url'), candidate_json=candidate,
            ).on_conflict_do_nothing(index_elements=['result_id', 'candidate_id']))
        db.commit()
    return result_id


def _cell(value):
    if value is None:
        return ''
    text = str(value)
    # Prevent spreadsheet formulas without changing canonical JSON evidence.
    if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r')):
        return "'" + text
    return text


def _export_identity(payload, candidate):
    """Build the shared identity columns for product and evidence exports."""
    motivation = [candidate.get('rationale', '')]
    if candidate.get('gaps'):
        motivation.append('Gaps: ' + '; '.join(candidate['gaps']))
    for mapping in candidate.get('mappings', []):
        source = payload.get('sources', {}).get(mapping['source_id'], {})
        motivation.append(
            f"Claim {mapping['claim_id']} / limitation {mapping['limitation_id']} "
            f"({mapping.get('support', 'unknown')}): {mapping['excerpt']} "
            f"Source: {source.get('url') or mapping.get('source_url') or ''}. "
            f"{mapping.get('explanation', '')}")
    row = {field: '' for field in IDENTITY_FIELDS}
    row.update({'#': candidate.get('rank'), 'Patent no.': payload['patent'],
                'Outcome': 'Candidate — not adjudicated',
                'Company': candidate['company'], 'Product': candidate['product'],
                'Product URL': candidate.get('product_url'),
                'Motivation (what was found)': '\n\n'.join(filter(None, motivation))})
    return row


def export_csv(payload, kind):
    output = io.StringIO(newline='')
    product_fields = ['schema_version','run_id','revision','candidate_id','status','rationale','gaps_json','semantic_review_status','role','relationship','reference_reason']
    if kind == 'products':
        fields = IDENTITY_FIELDS + product_fields
    elif kind == 'references':
        fields = ['schema_version','run_id','revision','patent_number','rank','candidate_id','company','product','product_url','status','rationale','gaps_json','semantic_review_status','role','relationship','reference_reason']
    elif kind == 'evidence':
        fields = IDENTITY_FIELDS + ['schema_version','run_id','revision','candidate_id','status','claim_id','limitation_id','limitation_text','source_id','source_url','source_title','captured_at','excerpt','support','explanation','semantic_review_status']
    else:
        raise ValueError('Unknown export kind')
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    limits = {(str(c['claim_id']), str(l['limitation_id'])): l['text'] for c in payload.get('claims',{}).get('claims',[]) for l in c.get('limitations',[])}
    rows = payload.get('comparison_references', []) if kind == 'references' else payload.get('candidates', [])
    for candidate in rows:
        identity = _export_identity(payload, candidate) if kind != 'references' else {}
        common = dict(schema_version=payload.get('schema_version','1.0'), run_id=payload['run_id'], revision=payload.get('revision'), candidate_id=candidate['candidate_id'], status=payload['status'])
        if kind in {'products', 'references'}:
            row = dict(**common, rationale=candidate['rationale'],gaps_json=json.dumps(candidate.get('gaps',[]),ensure_ascii=False),semantic_review_status='pending',role=candidate.get('role','candidate'),relationship=candidate.get('relationship','unknown'),reference_reason=candidate.get('reference_reason'))
            if kind == 'references':
                row.update(patent_number=payload['patent'], rank=candidate.get('rank'), company=candidate['company'], product=candidate['product'], product_url=candidate.get('product_url'))
            writer.writerow({k:_cell(v) for k,v in {**identity, **row}.items()})
        else:
            for mapping in candidate.get('mappings',[]):
                source = payload.get('sources',{}).get(mapping['source_id'],{})
                row = dict(**common,claim_id=mapping['claim_id'],limitation_id=mapping['limitation_id'],limitation_text=limits.get((str(mapping['claim_id']),str(mapping['limitation_id'])),''),source_id=mapping['source_id'],source_url=source.get('url'),source_title=source.get('title'),captured_at=source.get('captured_at'),excerpt=mapping['excerpt'],support=mapping['support'],explanation=mapping['explanation'],semantic_review_status=mapping.get('semantic_review','pending'))
                writer.writerow({k:_cell(v) for k,v in {**identity, **row}.items()})
    return output.getvalue()
