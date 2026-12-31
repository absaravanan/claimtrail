"""Dedicated patent UI facade over Claimtrail's ordinary conversation request queue."""
import json
import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from cruds.db import get_db, MessageRequests
from cruds.research_models import PatentResearchResult
from endpoints.schemas import SendMessageRequest
from endpoints.conversations import _enqueue_conversation_message
from utils.dependencies import APIAuthenticatedUser, get_business_api_user
from services.research.workspace import Workspace
from services.research.publication import ensure_research_tables, export_csv

router = APIRouter(prefix='/patent-research', tags=['Patent Research'])


class PatentRunInput(BaseModel):
    patent: str = Field(min_length=5, max_length=50)


def _request(db, run_id, user):
    row = db.get(MessageRequests, run_id)
    if not row:
        raise HTTPException(404, 'Research run not found')
    # Never authorize using values stored in agent-authored result JSON.
    owner = (row.meta or {}).get('user_id')
    if not user.is_admin and owner != user.user_id:
        raise HTTPException(404, 'Research run not found')
    return row


def _result(db, run_id, revision=None):
    q = db.query(PatentResearchResult).filter(PatentResearchResult.request_id == run_id)
    if revision:
        q = q.filter(PatentResearchResult.revision == revision)
    return q.order_by(PatentResearchResult.created_at.desc()).first()


@router.post('/runs', status_code=202)
async def create_run(data: PatentRunInput, request: Request, db: Session = Depends(get_db), user: APIAuthenticatedUser = Depends(get_business_api_user)):
    patent = re.sub(r'[\s-]', '', data.patent.upper())
    if not re.fullmatch(r'(EP|US|WO)\d{5,15}[AB]\d?', patent):
        raise HTTPException(422, 'Enter an exact EP, US or WO publication including its kind suffix, for example US7654321B2.')
    ensure_research_tables()
    conversation_id = str(uuid.uuid4())
    queued = SendMessageRequest(conversation_id=conversation_id, agent_id='supervisor', autonomy=5, message=f'Research candidate products for patent {patent}. Use the configured research skills and file workspace. Before finalizing, have result_reporter assemble the canonical result file from the evidence and shared claims. Finalize the ranked structured report with named products and sellers, source URLs and exact excerpts, claim limitation mappings and explicit gaps. Keep the investigation bounded; publish partial findings when appropriate.')
    run_id, workspace_id, conversation_id = await _enqueue_conversation_message(workspace_id=None, data=queued, request=request, db=db, current_user=user)
    # Queue metadata is application-authored and never supplied to the agent as expected answers.
    row = db.get(MessageRequests, run_id)
    row.meta = {**(row.meta or {}), 'patent_research': True, 'patent': patent}
    db.commit()
    return dict(run_id=run_id, request_id=run_id, conversation_id=conversation_id, patent=patent, status='queued')


def _manifest(ws):
    try:
        return json.loads((ws.root/'manifest.json').read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _published_payload(ws, saved, manifest):
    if saved:
        return saved.result_json
    revision = manifest.get('revision')
    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{16}', revision):
        return None
    # Earlier chat investigations predate the result table; preserve access to
    # their existing immutable snapshots rather than hiding historical work.
    try:
        payload = json.loads(ws.path(f'snapshots/{revision}/results.json').read_text())
    except (OSError, ValueError):
        return None
    payload.setdefault('revision', revision)
    payload.setdefault('schema_version', '1.0')
    for rank, candidate in enumerate(payload.get('candidates', []), 1):
        candidate.setdefault('rank', rank)
    return payload


def _run_status(row, payload):
    state = getattr(row.status, 'value', str(row.status)).lower()
    if state in {'pending', 'processing'}:
        return {'pending': 'queued', 'processing': 'researching'}[state]
    if state == 'completed' and payload:
        return 'completed'
    if state in {'failed', 'cancelled'}:
        return state
    if payload:
        return payload.get('status', 'partial')
    return {'pending': 'queued', 'processing': 'researching', 'completed': 'failed'}.get(state, state)


@router.get('/runs')
def list_runs(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=50), db: Session = Depends(get_db), user: APIAuthenticatedUser = Depends(get_business_api_user)):
    ensure_research_tables()
    # History is personal even for admins. Direct admin access remains available
    # through the existing request inspector and the individual-run endpoint.
    rows = db.query(MessageRequests).filter(MessageRequests.meta['user_id'].astext == user.user_id).order_by(MessageRequests.created_at.desc(), MessageRequests.request_id.desc()).all()
    ids = [row.request_id for row in rows]
    saved_rows = db.query(PatentResearchResult).filter(PatentResearchResult.request_id.in_(ids)).order_by(PatentResearchResult.created_at.desc()).all() if ids else []
    latest = {}
    for saved in saved_rows:
        latest.setdefault(saved.request_id, saved)
    history = []
    for row in rows:
        ws = Workspace(row.request_id)
        manifest = _manifest(ws)
        saved = latest.get(row.request_id)
        patent = (row.meta or {}).get('patent') or manifest.get('patent') or (saved.patent if saved else None)
        if not patent:
            continue
        payload = _published_payload(ws, saved, manifest)
        history.append(dict(run_id=row.request_id, request_id=row.request_id, conversation_id=row.conversation_id,
            patent=patent, status=_run_status(row, payload), result_status=(payload or {}).get('status'), created_at=row.created_at.isoformat() if row.created_at else None,
            started_at=row.created_at.isoformat() if row.created_at else None,
            product_count=len(payload.get('candidates', [])) if payload else 0,
            comparison_reference_count=len(payload.get('comparison_references', [])) if payload else 0,
            revision=(payload or {}).get('revision'), model=(payload or {}).get('model') or manifest.get('model')))
    start = (page-1)*page_size
    return dict(data=history[start:start+page_size], total_count=len(history), page=page, page_size=page_size)


@router.get('/runs/{run_id}')
def get_run(run_id: str, db: Session = Depends(get_db), user: APIAuthenticatedUser = Depends(get_business_api_user)):
    row = _request(db, run_id, user)
    ensure_research_tables()
    saved = _result(db, run_id)
    ws = Workspace(run_id)
    manifest = _manifest(ws)
    payload = _published_payload(ws, saved, manifest)
    status = _run_status(row, payload)
    activity = []
    trace = ws.root/'trace.jsonl'
    if trace.exists():
        for line in trace.read_text().splitlines()[-150:]:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get('event')
            if kind == 'model_response':
                for tool in event.get('tool_calls', []):
                    activity.append(dict(time=event.get('time'), actor=event.get('actor'), event='tool_call', tool=tool.get('name'), message=tool.get('name')))
            elif kind in {'file_written','file_diff','source_captured','tool_output_spilled','finalized','run_error','draft_recovered'}:
                activity.append(dict(time=event.get('time'), actor=event.get('actor'), event=kind, message=event.get('path') or event.get('url') or kind, path=event.get('path'), url=event.get('url')))
    error = row.error_message
    if status == 'failed' and not error:
        error = 'The investigation ended without publishing a validated result.'
    try:
        evaluation = json.loads((ws.root / 'evaluation.json').read_text())
    except (OSError, ValueError):
        evaluation = None
    return dict(evaluation=evaluation, run_id=run_id, request_id=run_id, conversation_id=row.conversation_id, patent=manifest.get('patent') or (row.meta or {}).get('patent'), status=status, result_status=(payload or {}).get('status'), result=payload, revision=(payload or {}).get('revision'), error=error, activity=activity[-80:], model=(saved.model if saved else manifest.get('model')), requests=manifest.get('requests',0), model_calls=manifest.get('model_calls',0))


@router.post('/runs/{run_id}/evaluation', status_code=202)
async def start_evaluation(run_id: str, db: Session = Depends(get_db), user: APIAuthenticatedUser = Depends(get_business_api_user)):
    """Start an autonomous evaluator only after an explicit UI/API request."""
    row = _request(db, run_id, user)
    state = getattr(row.status, 'value', str(row.status)).lower()
    if state not in {'completed', 'failed', 'cancelled'}:
        raise HTTPException(409, 'Wait for the research run to finish before evaluating it.')
    ensure_research_tables()
    ws = Workspace(run_id)
    manifest = _manifest(ws)
    payload = _published_payload(ws, _result(db, run_id), manifest)
    revision = manifest.get('revision')
    if not payload or not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{16}', revision):
        raise HTTPException(409, 'A published research result is required for evaluation.')
    if not (ws.root / 'snapshots' / revision / 'results.json').is_file():
        raise HTTPException(409, 'The immutable published result is unavailable for evaluation.')
    owner = (row.meta or {}).get('user_id')
    if not owner:
        raise HTTPException(409, 'Research owner is missing; evaluation cannot be delegated.')
    from services.autonomous_evaluation import enqueue_evaluation
    enqueue_evaluation({'request_id': run_id, 'workspace_id': row.workspace_id,
                        'meta': {'user_id': owner}})
    try:
        return json.loads((ws.root / 'evaluation.json').read_text())
    except (OSError, ValueError):
        raise HTTPException(503, 'Evaluation could not be queued.')


@router.get('/runs/{run_id}/exports/{filename}')
def export_result(run_id: str, filename: str, revision: str | None = Query(None, pattern=r'^[0-9a-f]{16}$'), db: Session = Depends(get_db), user: APIAuthenticatedUser = Depends(get_business_api_user)):
    _request(db, run_id, user)
    ensure_research_tables()
    saved = _result(db, run_id, revision)
    ws = Workspace(run_id)
    manifest = _manifest(ws)
    if revision:
        manifest['revision'] = revision
    payload = _published_payload(ws, saved, manifest)
    if not payload:
        raise HTTPException(404, 'No published research result')
    if filename == 'results.json':
        content = json.dumps(payload, indent=2)
        media = 'application/json'
    elif filename in {'products.csv','evidence.csv','references.csv'}:
        content = export_csv(payload, filename.removesuffix('.csv'))
        media = 'text/csv'
    else:
        raise HTTPException(404, 'Unknown export')
    return Response(content, media_type=media, headers={'Content-Disposition': f"attachment; filename=\"{payload['patent']}-{filename}\""})
