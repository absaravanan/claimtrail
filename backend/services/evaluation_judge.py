"""Post-publication, tool-using judge. Ground truth never enters discovery context."""
from __future__ import annotations
import hashlib
import json
import re
import secrets
import time
import asyncio
from pathlib import Path
from services.research.workspace import Workspace, atomic

_SESSIONS: dict[str, dict] = {}
MODEL = 'claude-opus-5-5'


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def session(runtime):
    ctx = runtime.context
    if ctx.current_agent_id != 'evaluation_judge':
        raise PermissionError('Only the evaluation judge can access evaluation artifacts')
    token = (ctx.current_agent_meta or {}).get('evaluation_session')
    if token not in _SESSIONS:
        raise PermissionError('No prepared evaluation session')
    return _SESSIONS[token]


def trace(s, tool, **values):
    with (s['directory'] / 'trace.jsonl').open('a') as handle:
        handle.write(json.dumps(dict(time=time.time(), actor='evaluation_judge', tool=tool, **values)) + '\n')


def source_text(s, source_id):
    if source_id not in s['case']['result'].get('sources', {}) or not re.fullmatch(r'[\w-]+', source_id):
        raise ValueError('Source ID is not in the published result')
    path = s['workspace'].path(f'sources/{source_id}/content.txt')
    # Resolve through Workspace and reject links, including parent directory links.
    expected = s['workspace'].root / 'sources' / source_id / 'content.txt'
    if path != expected or expected.is_symlink():
        raise ValueError('Linked source is not readable')
    text = path.read_text()
    s['source_hashes'][source_id] = hashlib.sha256(text.encode()).hexdigest()
    return text


def submit(s, judgment):
    from pydantic import BaseModel, ConfigDict, Field
    from typing import Literal
    class Identity(BaseModel):
        model_config = ConfigDict(extra='forbid')
        candidate_id: str
        gt_row_id: str
        explanation: str = Field(min_length=10)
    class Mapping(BaseModel):
        model_config = ConfigDict(extra='forbid')
        candidate_id: str
        claim_id: str
        limitation_id: str
        source_id: str
        outcome: Literal['supported', 'unsupported', 'uncertain']
        explanation: str = Field(min_length=10)
    class Judgment(BaseModel):
        model_config = ConfigDict(extra='forbid')
        identity_matches: list[Identity]
        mapping_judgments: list[Mapping]
        summary: str
    value = Judgment.model_validate(judgment).model_dump()
    candidates = {c['candidate_id']: c for c in s['case']['result'].get('candidates', [])}
    gt = {r['row_id']: r for r in s['case']['ground_truth']}
    used_candidates, used_gt = set(), set()
    for match in value['identity_matches']:
        cid, gid = match['candidate_id'], match['gt_row_id']
        if cid not in candidates or gid not in gt or cid in used_candidates or gid in used_gt:
            raise ValueError('Identity matches must use valid one-to-one candidate/GT IDs')
        used_candidates.add(cid); used_gt.add(gid)
    keys = ('candidate_id', 'claim_id', 'limitation_id', 'source_id')
    expected = {(c['candidate_id'], str(m['claim_id']), str(m['limitation_id']), m['source_id']) for c in candidates.values() for m in c.get('mappings', [])}
    observed = [tuple(m[k] for k in keys) for m in value['mapping_judgments']]
    if len(observed) != len(set(observed)) or set(observed) != expected:
        raise ValueError('Judge each published candidate mapping exactly once using its four IDs')
    for mapping in value['mapping_judgments']:
        if mapping['outcome'] == 'supported' and mapping['source_id'] not in s['source_hashes']:
            raise ValueError('Read or grep the captured source before judging a mapping supported')
    ranks = {c['candidate_id']: i for i, c in enumerate(candidates.values(), 1)}
    positives = {gid for gid, row in gt.items() if row['positive']}
    metrics = {'identity_recall_at_k': {str(k): (sum(m['gt_row_id'] in positives and ranks[m['candidate_id']] <= k for m in value['identity_matches']) / len(positives) if positives else None) for k in (1,5,10)},
               'positive_ground_truth_count': len(positives), 'mapping_count': len(observed),
               'supported_mapping_rate': sum(m['outcome'] == 'supported' for m in value['mapping_judgments']) / len(observed) if observed else None,
               'matched_gt_ids': sorted(used_gt), 'missed_positive_gt_ids': sorted(positives - used_gt),
               'negative_gt_hits': [m for m in value['identity_matches'] if not gt[m['gt_row_id']]['positive']],
               'method': 'tool_using_llm_judge', 'not_a_legal_verdict': True}
    metrics.update(status='completed', model=MODEL, identity_recall=metrics['identity_recall_at_k'], notes=value['summary'])
    value['identity_matches'].sort(key=lambda m: ranks[m['candidate_id']])
    value['mapping_judgments'].sort(key=lambda m: (ranks[m['candidate_id']], m['claim_id'], m['limitation_id'], m['source_id']))
    artifact = dict(**value, evaluation_id=s['directory'].parent.name, run_id=s['case']['result']['run_id'], revision=s['case']['result'].get('revision'), judge_id=s['provenance']['judge_id'], candidate_ranks=ranks, metrics=metrics, provenance={**s['provenance'], 'source_hashes': s['source_hashes']})
    atomic(s['directory'] / 'judgment.json', json.dumps(artifact, indent=2))
    atomic(s['directory'] / 'metrics.json', json.dumps(metrics, indent=2))
    trace(s, 'judge_submit', identity_matches=len(value['identity_matches']), mappings=len(observed))
    s['artifact'] = artifact
    return {'saved': True, 'artifact': 'judgment.json', 'metrics': metrics}


async def judge_result(result, dataset, output_dir, *, user_id='dev-user-default', workspace_id='dev-user-default', allow_missing_ground_truth=False):
    from agents.sub_agents import create_configured_direct_agent
    from endpoints.schemas import ContextSchema
    from langchain_core.messages import HumanMessage
    directory = Path(output_dir).resolve() / 'judge'
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / 'case.json').exists():
        raise ValueError('Judge artifacts already exist; use a new output directory to preserve provenance')
    patent = result['patent']
    norm = lambda x: re.sub(r'[^A-Z0-9]', '', str(x).upper())
    rows = [r for r in dataset['rows'] if norm(r['patent']) == norm(patent)]
    if not rows and not allow_missing_ground_truth:
        raise ValueError('No ground truth rows for this exact publication')
    case = {'patent': patent, 'result': result, 'ground_truth': rows}
    if not rows:
        case['evaluation_scope'] = 'Evidence-only: no supplied ground truth for this publication. Submit empty identity_matches; assess every mapping. Identity recall is unavailable, not zero.'
    prompt = (Path(__file__).resolve().parents[1] / 'seed_data/agents/evaluation_judge.md').read_text()
    provenance = {'judge_id': 'judge-' + secrets.token_hex(8), 'model': MODEL, 'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(), 'input_sha256': _hash(case), 'dataset_sha256': dataset.get('sha256'), 'run_id': result['run_id'], 'revision': result.get('revision')}
    provenance['evaluation_id'] = directory.parent.name
    provenance['code_sha256'] = {str(p.name): hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__), Path(__file__).resolve().parents[1] / 'tools/evaluation_judge.py']}
    atomic(directory / 'case.json', json.dumps(case, indent=2))
    atomic(directory / 'provenance.json', json.dumps(provenance, indent=2))
    token = secrets.token_urlsafe(32)
    s = {'case': case, 'directory': directory, 'workspace': Workspace(result['run_id']), 'provenance': provenance, 'source_hashes': {}}
    _SESSIONS[token] = s
    atomic(directory / 'status.json', json.dumps({'status':'running','model':MODEL}))
    try:
        agent = await create_configured_direct_agent(agent_id='evaluation_judge', user_id=user_id, workspace_id=workspace_id, llm_model=MODEL)
        context = ContextSchema(user_id=user_id, workspace_id=workspace_id, current_agent_id='evaluation_judge', current_agent_meta={'evaluation_session': token})
        response = await asyncio.wait_for(agent.ainvoke({'messages':[HumanMessage(content='Evaluate the prepared published patent case. Read case pages, inspect captured sources, and submit your complete structured judgment with judge_submit.')]}, context=context, config={'recursion_limit': 240}), timeout=240)
        atomic(directory / 'messages.json', json.dumps([m.model_dump(mode='json') for m in response['messages']], indent=2, default=str))
        if 'artifact' not in s:
            raise ValueError('Judge finished without a validated judge_submit artifact')
        atomic(directory / 'status.json', json.dumps({'status':'completed','model':MODEL}))
        return s['artifact']
    except Exception as exc:
        atomic(directory / 'status.json', json.dumps({'status':'failed','model':MODEL,'error':str(exc)}))
        atomic(directory / 'error.json', json.dumps({'error': str(exc), 'provenance': provenance}, indent=2))
        raise
    finally:
        _SESSIONS.pop(token, None)
