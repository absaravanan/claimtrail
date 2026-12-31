"""Durable post-publication evaluation, isolated from discovery agent context."""
from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path

from services.research.workspace import Workspace, atomic

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
_TASKS: dict[str, asyncio.Task] = {}
_SLOTS = asyncio.Semaphore(2)
TERMINAL = {'completed', 'failed', 'not_applicable'}


def _read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _write(path, value):
    atomic(path, json.dumps(value, indent=2, default=str))


def _state(ws, **values):
    state = {**_read(ws.root / 'evaluation.json'), **values, 'updated_at': time.time()}
    _write(ws.root / 'evaluation.json', state)
    return state


def _compatible_existing(result, dataset):
    """Reuse only the identical published content, dataset and captured sources."""
    comparable = lambda r: {k: v for k, v in r.items() if k != 'execution'}
    ws = Workspace(result['run_id'])
    for path in (ROOT / 'evals').glob('*/judge/judgment.json'):
        judgment = _read(path)
        prov = judgment.get('provenance', {})
        if (prov.get('run_id'), prov.get('revision'), prov.get('dataset_sha256')) != (result['run_id'], result['revision'], dataset['sha256']):
            continue
        case = _read(path.parent / 'case.json')
        if comparable(case.get('result', {})) != comparable(result):
            continue
        if judgment.get('metrics', {}).get('status') != 'completed':
            continue
        try:
            if any(hashlib.sha256(ws.path(f'sources/{sid}/content.txt').read_bytes()).hexdigest() != sha for sid, sha in prov.get('source_hashes', {}).items()):
                continue
        except (OSError, ValueError):
            continue
        return path.parent.parent, judgment
    return None


def _complete(ws, folder, judgment, reused=False):
    base = '/api/v1/research/evaluations/' + folder.name
    _state(ws, status='completed', stage='completed', evaluation_id=folder.name,
           judge_id=judgment['judge_id'], report_url=base + '/index.html',
           judge_report_url=base + '/judge/judgment.json', metrics=judgment['metrics'],
           reused_existing_judgment=reused, error=None)
    ws.event('evaluation_completed', evaluation_id=folder.name, judge_id=judgment['judge_id'], reused=reused)


async def _evaluate_published_run(run_id, *, user_id, workspace_id):
    """Idempotent bounded worker. Evaluation errors never alter research status."""
    from evaluation.infringement.scoring import load_dataset, evaluate, score_patent, aggregate, report_html
    from services.evaluation_judge import judge_result

    ws = Workspace(run_id)
    lock = (ws.root / 'evaluation.lock').open('a')
    try:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        manifest = _read(ws.root / 'manifest.json')
        revision = manifest.get('revision')
        if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{16}', revision):
            _state(ws, status='not_applicable', stage='no_publication', error='Research did not publish a validated result.')
            return
        old = _read(ws.root / 'evaluation.json')
        if old.get('revision') == revision and old.get('status') in TERMINAL:
            return
        result = _read(ws.root / f'snapshots/{revision}/results.json')
        result.update(run_id=run_id, revision=revision)
        if not result.get('patent'):
            raise ValueError('Published result has no patent number')
        workbook = ROOT / 'data/benchmark.xlsx'
        dataset = load_dataset(workbook) if workbook.is_file() else {
            'rows': [], 'sha256': hashlib.sha256(b'').hexdigest(),
        }
        existing = _compatible_existing(result, dataset)
        if existing:
            _state(ws, revision=revision, run_id=run_id)
            _complete(ws, *existing, reused=True)
            return
        folder = ROOT / 'evals' / f'auto-{run_id}-{revision}'
        folder.mkdir(parents=True, exist_ok=True)
        _state(ws, status='running', stage='scoring', revision=revision, run_id=run_id,
               evaluation_id=folder.name, report_url='/api/v1/research/evaluations/' + folder.name + '/index.html')
        norm = lambda p: re.sub(r'[^A-Z0-9]', '', str(p).upper())
        rows = [row for row in dataset['rows'] if norm(row['patent']) == norm(result['patent'])]
        selected = {**dataset, 'rows': rows}
        # Preserve the dataset's canonical publication key for deterministic scoring.
        patent = rows[0]['patent'] if rows else result['patent']
        results = {patent: result}
        _write(folder / 'results.json', results)
        metrics = evaluate(selected, results, folder)
        alias_path = ROOT / 'data/identity-aliases.json'
        if rows and alias_path.exists():
            aliases = _read(alias_path)
            evaluate(selected, results, folder / 'reviewed', aliases)
            _write(folder / 'identity-policy.json', {'source': str(alias_path.relative_to(ROOT)),
                   'sha256': hashlib.sha256(alias_path.read_bytes()).hexdigest(),
                   'policy': 'Frozen aliases only; automated judge decisions remain separate.'})
        if not rows:
            report = score_patent(patent, [], result)
            metrics = aggregate([report])
            report_dir = folder / 'patents' / patent
            _write(report_dir / 'evaluation.json', report)
            atomic(report_dir / 'report.html', report_html(report))
            atomic(folder / 'index.html', report_html(report))
            metrics['patents'] = 1
            metrics['ground_truth_available'] = False
            metrics['notes'] = 'No supplied ground truth for this patent; identity recall is not applicable. Evidence is reviewed autonomously.'
            _write(folder / 'metrics.json', metrics)
        _write(folder / 'freeze.json', {'model': manifest.get('model'), 'source': 'automatic_post_publication', 'dataset_sha256': dataset['sha256']})
        _write(folder / 'benchmark.json', {'patents': [patent], 'run_id': run_id, 'revision': revision, 'selected_rows': [r['row_id'] for r in rows]})
        # Two attempts total, including interrupted attempts recovered at startup.
        for attempt in range(1, 3):
            archive = folder / 'judge-attempts' / f'attempt-{attempt}'
            if archive.exists():
                continue
            prior = _read(folder / 'judge/judgment.json')
            if prior.get('metrics', {}).get('status') == 'completed':
                _complete(ws, folder, prior)
                return
            if (folder / 'judge/case.json').exists():
                archive.parent.mkdir(parents=True, exist_ok=True)
                (folder / 'judge').rename(archive)
                continue
            _state(ws, status='running', stage='judging', attempt=attempt)
            try:
                judgment = await judge_result(result, selected, folder, user_id=user_id,
                                              workspace_id=workspace_id, allow_missing_ground_truth=True)
                _complete(ws, folder, judgment)
                return
            except Exception as exc:
                logger.exception('Automatic judge attempt %s failed for %s', attempt, run_id)
                if (folder / 'judge').exists():
                    archive.parent.mkdir(parents=True, exist_ok=True)
                    (folder / 'judge').rename(archive)
                _state(ws, error=str(exc), attempt=attempt)
        _state(ws, status='failed', stage='judging', error=_read(ws.root / 'evaluation.json').get('error') or 'Two judge attempts were interrupted; retry budget exhausted.')
        _write(folder / 'judge/status.json', {'status': 'failed', 'error': _read(ws.root / 'evaluation.json')['error']})
    except asyncio.CancelledError:
        _state(ws, status='queued', stage='resume_after_restart')
        raise
    except Exception as exc:
        logger.exception('Automatic evaluation failed for %s', run_id)
        _state(ws, status='failed', error=str(exc))
    finally:
        lock.close()


async def evaluate_published_run(run_id, *, user_id, workspace_id):
    async with _SLOTS:
        await _evaluate_published_run(run_id, user_id=user_id, workspace_id=workspace_id)


def enqueue_evaluation(request_data):
    run_id = request_data['request_id']
    if run_id in _TASKS and not _TASKS[run_id].done():
        return
    if not re.fullmatch(r'[\w-]{1,100}', run_id):
        return
    run_root = Path(os.getenv('RESEARCH_ROOT', str(ROOT / 'runs'))) / run_id
    if not (run_root / 'manifest.json').exists():
        return  # Ordinary non-research chat must not create an evaluation.
    ws = Workspace(run_id)
    current = _read(ws.root / 'evaluation.json')
    revision = _read(ws.root / 'manifest.json').get('revision')
    if current.get('revision') == revision and current.get('status') in TERMINAL:
        return
    meta = request_data.get('meta') or {}
    user_id = meta.get('user_id')
    workspace_id = request_data.get('workspace_id') or user_id
    if not user_id:
        _state(ws, status='failed', stage='authorization', error='Research owner is missing; evaluation was not delegated.')
        return
    _state(ws, status='queued', stage='queued', run_id=run_id, revision=revision,
           user_id=user_id, workspace_id=workspace_id)
    task = asyncio.create_task(evaluate_published_run(run_id, user_id=user_id, workspace_id=workspace_id))
    _TASKS[run_id] = task
    task.add_done_callback(lambda completed: _TASKS.pop(run_id, None))


def resume_evaluations():
    root = Path(os.getenv('RESEARCH_ROOT', str(ROOT / 'runs')))
    for path in root.glob('*/evaluation.json'):
        state = _read(path)
        if state.get('status') in {'queued', 'running'} and state.get('user_id'):
            enqueue_evaluation({'request_id': path.parent.name, 'workspace_id': state.get('workspace_id'), 'meta': {'user_id': state['user_id']}})


async def stop_evaluations():
    tasks = list(_TASKS.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
