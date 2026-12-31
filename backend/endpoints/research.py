"""Read-only research/evaluation artifacts in the existing admin console."""
from pathlib import Path
import json
import re
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
import html
from utils.dependencies import require_permission
from services.research.workspace import Workspace

router=APIRouter(prefix='/research',dependencies=[Depends(require_permission('console','manage_evals'))])


@router.get('/runs/{run_id}/{path:path}')
def artifact(run_id: str,path: str):
    try:
        ws=Workspace(run_id)
        target=ws.path(path) if path!='trace.jsonl' else ws.root/'trace.jsonl'
        if not target.is_file(): raise ValueError('Missing artifact')
    except ValueError as exc: raise HTTPException(404,str(exc))
    return FileResponse(target)


@router.get('/evaluations/{eval_run_id}/{path:path}')
def evaluation_artifact(eval_run_id: str,path: str):
    if not re.fullmatch(r'[\w-]{1,100}',eval_run_id):raise HTTPException(404)
    root=(Path(__file__).resolve().parents[2]/'evals'/eval_run_id).resolve()
    target=(root/path).resolve()
    if not target.is_relative_to(root) or not target.is_file():raise HTTPException(404)
    return FileResponse(target)


@router.get('/evaluations', response_class=HTMLResponse)
def evaluation_index():
    root = Path(__file__).resolve().parents[2]/'evals'
    items = []
    for folder in sorted(root.glob('*')):
        if folder.is_dir() and (folder/'benchmark.json').exists() and (folder/'index.html').exists() and not (folder/'metrics.json').exists():
            label = html.escape(folder.name)
            items.append(f'<li><a href="evaluations/{label}/index.html">{label}</a> — multi-strategy comparison; open for per-patent scores and failures</li>')
    for p in sorted(root.glob('*/metrics.json')):
        metrics = json.loads(p.read_text())
        label = html.escape(p.parent.name)
        values = metrics.get('cutoffs', {}).get('5', {})
        items.append(f'<li><a href="evaluations/{label}/index.html">{label}</a> — recall@5 {values.get("pooled_recall", "pending")}; missing outputs {metrics.get("missing_outputs", "pending")}</li>')
    return '<!doctype html><meta charset="utf-8"><title>Research evaluations</title><style>body{font:16px system-ui;max-width:1000px;margin:40px auto}li{margin:16px}</style><h1>Research evaluations</h1><p>Identity matching uses local benchmark data when available. Semantic evidence review is reported separately.</p><ul>'+''.join(items)+'</ul>'


def _load_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


@router.get('/evaluation-summaries')
def evaluation_summaries():
    root = Path(__file__).resolve().parents[2]/'evals'
    paths = list(root.glob('*/metrics.json')) + list(root.glob('*/*/metrics.json'))
    data = []
    for path in sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True):
        folder = path.parent
        if folder.name in {'reviewed','reviewed-v2','judge','strict'}:
            continue
        metrics = _load_json(path)
        if 'cutoffs' not in metrics:
            continue
        relative = folder.relative_to(root).as_posix()
        freeze = _load_json(folder/'freeze.json') or _load_json(folder.parent/'freeze.json')
        reviewed_dir = folder/('reviewed-v2' if (folder/'reviewed-v2/metrics.json').exists() else 'reviewed')
        reviewed = _load_json(reviewed_dir/'metrics.json')
        judge = _load_json(folder/'judge/metrics.json')
        judge_status = _load_json(folder/'judge/status.json')
        manifest = _load_json(folder/'manifest.json')
        judge_provenance = _load_json(folder/'judge/provenance.json')
        base = '/api/v1/research/evaluations/' + relative
        data.append(dict(id=relative,evaluation_id=relative,run_ids=manifest.get('run_ids',{}),judge_id=judge_provenance.get('judge_id') or (relative+'/judge' if judge else None),name=relative,model=freeze.get('model'),updated_at=path.stat().st_mtime,
            patents=metrics.get('patents'),missing_outputs=metrics.get('missing_outputs'),metrics=metrics['cutoffs'],
            reviewed_metrics=reviewed.get('cutoffs'),review_policy=reviewed_dir.name if reviewed else None,
            pending_identity_reviews=metrics.get('pending_identity_reviews'),evidence_review=metrics.get('evidence_review'),
            report_url=base+'/index.html',reviewed_report_url=base+'/'+reviewed_dir.name+'/index.html' if reviewed else None,
            judge=judge or judge_status or None,judge_report_url=base+'/judge/judgment.json' if judge else None))
    return dict(data=data)
