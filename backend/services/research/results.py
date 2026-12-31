from __future__ import annotations

import html
import json
import re
import os
from typing import Literal
from pydantic import BaseModel, Field
from services.research.workspace import Workspace, atomic, digest


class Mapping(BaseModel):
    claim_id: str
    limitation_id: str
    source_id: str
    excerpt: str = Field(min_length=15)
    support: Literal['direct', 'inferred', 'contradicted', 'unknown']
    explanation: str


class Candidate(BaseModel):
    candidate_id: str
    company: str = Field(min_length=1)
    product: str = Field(min_length=1)
    identity_source_ids: list[str] = Field(min_length=1)
    mappings: list[Mapping] = Field(min_length=1)
    rationale: str
    gaps: list[str] = Field(default_factory=list)
    role: Literal['candidate', 'comparison_reference'] = 'candidate'
    relationship: Literal['patent_holder', 'licensed', 'reference_only', 'unknown'] = 'unknown'
    reference_reason: str | None = None
    accused_product_basis: str | None = None


class ComparisonReference(Candidate):
    role: Literal['comparison_reference'] = 'comparison_reference'
    mappings: list[Mapping] = Field(default_factory=list)


class Result(BaseModel):
    patent: str
    status: Literal['completed', 'partial']
    candidates: list[Candidate] = Field(max_length=10)
    comparison_references: list[ComparisonReference] = Field(default_factory=list, max_length=20)
    summary: str
    validation_issues: list[str] = Field(default_factory=list)


def normalize(text):
    text = re.sub(r'\\([\\`*_{}\[\]().!<>#|+-])', r'\1', text)
    text = re.sub(r'!?\[([^\]]+)\]\([^\s)]+\)', r'\1', text)
    text = text.replace('**', '').replace('__', '').replace('`', '')
    return ' '.join(re.findall(r'\w+|[^\w\s]', text))


def validate_result(ws: Workspace, data: dict):
    data = dict(data)
    if 'candidate_paths' in data:
        if 'candidates' in data:
            raise ValueError('Use candidates or candidate_paths, not both')
        data['candidates'] = [json.loads(ws.path(p).read_text()) for p in data.pop('candidate_paths')]
    if 'comparison_reference_paths' in data:
        if 'comparison_references' in data:
            raise ValueError('Use comparison_references or comparison_reference_paths, not both')
        data['comparison_references'] = [json.loads(ws.path(p).read_text()) for p in data.pop('comparison_reference_paths')]
    result = Result.model_validate(data)
    manifest = json.loads((ws.root / 'manifest.json').read_text())
    if result.patent != manifest['patent']:
        raise ValueError('Result publication differs from run publication')
    claims = json.loads(ws.path('workspace/patent/claims.json').read_text())
    if claims['patent'] != result.patent:
        raise ValueError('Claims publication differs from run')
    if not claims.get('claims'):
        raise ValueError('At least one sourced claim is required')
    limitations = {}
    issues = []
    for claim in claims['claims']:
        if not claim.get('text', '').strip() or not claim.get('limitations'):
            raise ValueError('Claim text and limitations are required')
        source = ws.path(f"sources/{claim['source_id']}/content.txt").read_text()
        if normalize(claim['text']) not in normalize(source):
            raise ValueError(f"Claim {claim['claim_id']} text not found in captured source")
        for limitation in claim['limitations']:
            if normalize(limitation['text']) not in normalize(claim['text']):
                issues.append(f"Claim {claim['claim_id']}: omitted limitation {limitation['limitation_id']} because its text is not an exact claim excerpt")
                continue
            limitations[(claim['claim_id'], limitation['limitation_id'])] = limitation['text']
    for claim in claims['claims']:
        claim['limitations'] = [l for l in claim['limitations'] if (claim['claim_id'], l['limitation_id']) in limitations]
    seen = set()
    valid_candidates = []
    valid_references = []
    # This is explicit role enforcement, not a semantic infringement classifier.
    # Older files remain readable; only clearly declared reference-only rows move.
    for candidate in [*result.candidates, *result.comparison_references]:
        declared = ' '.join([candidate.rationale, *candidate.gaps, candidate.reference_reason or ''])
        reference_only = (candidate.role == 'comparison_reference'
            or candidate.relationship in {'licensed', 'reference_only'}
            or (candidate.relationship == 'patent_holder' and not candidate.accused_product_basis)
            or bool(re.search(r'\b(?:comparison reference only|included as a comparison reference|not an accused product|not accused products|reference-only)\b', declared, re.I)))
        if reference_only and candidate.role != 'comparison_reference':
            issues.append(f'{candidate.candidate_id}: moved explicitly declared comparison reference out of ranked candidates')
            candidate = ComparisonReference.model_validate({**candidate.model_dump(), 'role':'comparison_reference', 'reference_reason': candidate.reference_reason or 'Explicitly declared comparison/reference-only product in the submitted findings.'})
        if re.search(r'\b(unknown|unidentified|undisclosed|unspecified)\b', candidate.company, re.I):
            issues.append(f'{candidate.candidate_id}: omitted candidate without a named seller')
            continue
        if candidate.candidate_id in seen:
            raise ValueError('Duplicate candidate ID')
        seen.add(candidate.candidate_id)
        for sid in candidate.identity_source_ids:
            ws.path(f'sources/{sid}/meta.json').read_text()
        valid_mappings = []
        for mapping in candidate.mappings:
            if (mapping.claim_id, mapping.limitation_id) not in limitations:
                issues.append(f'{candidate.candidate_id}: omitted mapping to unknown limitation {mapping.limitation_id}')
                continue
            source = ws.path(f'sources/{mapping.source_id}/content.txt').read_text()
            if normalize(mapping.excerpt) not in normalize(source):
                issues.append(f'{candidate.candidate_id}: omitted quotation not found in source {mapping.source_id}')
                continue
            valid_mappings.append(mapping)
        if reference_only:
            candidate.mappings = valid_mappings
            valid_references.append(candidate)
        elif valid_mappings:
            candidate.mappings = valid_mappings
            valid_candidates.append(candidate)
        else:
            issues.append(f'{candidate.candidate_id}: omitted candidate with no validated evidence mappings')
    result.candidates = valid_candidates
    result.comparison_references = valid_references
    if issues:
        result.status = 'partial'
        result.validation_issues.extend(issues)
    return result, claims


def markdown(ws: Workspace, result: Result, claims: dict):
    esc = lambda s: re.sub(r'([\\`*_{}\[\]<>|])', r'\\\1', str(s))
    text = [f'# {esc(result.patent)} — candidate products', esc(result.summary), f'Status: {result.status}. These are research leads; gaps remain explicit.']
    limits = {(c['claim_id'], l['limitation_id']): l['text'] for c in claims['claims'] for l in c['limitations']}
    if result.validation_issues:
        text.append('**Validation omissions:** ' + '; '.join(esc(x) for x in result.validation_issues))
    rows = [(f'{rank}.', c) for rank, c in enumerate(result.candidates, 1)] + [('Comparison reference —', c) for c in result.comparison_references]
    for label, c in rows:
        text.extend([f'## {label} {esc(c.product)}', f'**Company:** {esc(c.company)}', esc(c.rationale)])
        if c.role == 'comparison_reference':
            text.append('**Reference only — excluded from ranked candidates and recall:** ' + esc(c.reference_reason or c.relationship))
        for m in c.mappings:
            meta = json.loads(ws.path(f'sources/{m.source_id}/meta.json').read_text())
            url = meta['url'].replace(')', '%29').replace(' ', '%20')
            text.extend([f'**{esc(m.claim_id)} / {esc(m.limitation_id)} — {m.support}**', esc(limits[(m.claim_id,m.limitation_id)]), '> ' + esc(m.excerpt).replace('\n', '\n> '), f'[Source]({url}) · `{m.source_id}`', esc(m.explanation)])
        text.append('**Gaps:** ' + '; '.join(esc(x) for x in c.gaps or ['No additional gaps recorded; see mapping statuses.']))
    return '\n\n'.join(text)


def finalize(ws: Workspace, data: dict):
    if ws.actor != 'supervisor':
        raise ValueError('Only supervisor can finalize shared results')
    result, claims = validate_result(ws, data)
    payload = result.model_dump()
    payload['schema_version'] = '1.1'
    payload['run_id'] = ws.run_id
    manifest = json.loads((ws.root/'manifest.json').read_text())
    payload['model'] = manifest.get('model')
    payload['semantic_review_status'] = 'pending'
    payload['claims'] = claims
    payload['sources'] = {p.parent.name: json.loads(p.read_text()) for p in (ws.root/'sources').glob('*/meta.json')}
    limits = {(c['claim_id'], l['limitation_id']): l['text'] for c in claims['claims'] for l in c['limitations']}
    for rank, candidate in enumerate(payload['candidates'], 1):
        candidate['rank'] = rank
    for candidate in [*payload['candidates'], *payload['comparison_references']]:
        candidate['product_url'] = next((payload['sources'][sid]['url'] for sid in candidate['identity_source_ids'] if sid in payload['sources']), None)
        for mapping in candidate['mappings']:
            mapping['limitation_text'] = limits[(mapping['claim_id'], mapping['limitation_id'])]
            mapping['source_url'] = payload['sources'][mapping['source_id']]['url']
            mapping['semantic_review_status'] = 'pending'
    revision = digest(json.dumps(payload, sort_keys=True))[:16]
    payload['revision'] = revision
    body = json.dumps(payload, indent=2)
    md = markdown(ws, result, claims)
    with __import__('services.research.workspace', fromlist=['LOCK']).LOCK:
        atomic(ws.root/f'snapshots/{revision}/results.json', body)
        atomic(ws.root/f'snapshots/{revision}/report.md', md)
        atomic(ws.root/f'snapshots/{revision}/report.html', '<!doctype html><meta charset="utf-8"><title>Research report</title><style>body{max-width:1000px;margin:40px auto;font:16px system-ui}pre{white-space:pre-wrap}</style><pre>'+html.escape(md)+'</pre>')
        from services.research.publication import export_csv, persist_result
        for kind in ['products', 'evidence', 'references']:
            atomic(ws.root/f'snapshots/{revision}/{kind}.csv', export_csv(payload, kind))
        result_id = persist_result(payload, revision, f'snapshots/{revision}/results.json')
        manifest = json.loads((ws.root/'manifest.json').read_text())
        manifest['result_id'] = result_id
        manifest.update(status=result.status, revision=revision)
        atomic(ws.root/'manifest.json', json.dumps(manifest,indent=2))
    ws.event('finalized', revision=revision, candidates=len(result.candidates))
    return dict(run_id=ws.run_id, revision=revision, markdown=md, result_path=f'snapshots/{revision}/results.json')


def recover_draft(ws: Workspace, reason: str):
    """Validate an agent-authored final draft after interrupted orchestration; never infer missing fields."""
    p = ws.path('workspace/evidence/results.json')
    if not p.is_file():
        return None
    data = json.loads(p.read_text())
    data['status'] = 'partial'
    result = finalize(ws, data)
    m = json.loads((ws.root/'manifest.json').read_text())
    m.update(completion_method='validated_draft_recovery', interruption=reason)
    atomic(ws.root/'manifest.json', json.dumps(m, indent=2))
    ws.event('draft_recovered', reason=reason, revision=result['revision'])
    return result
