"""Scoring adapter invoked only by Claimtrail's evaluator after research completes."""
import json
from pathlib import Path
from services.research.workspace import Workspace
from evaluation.infringement.scoring import load_dataset, evaluate
from evaluation.infringement.expected import dataset_from_expected_outputs


def score_run(db, run):
    from cruds.db import EvalPromptRun
    if (run.meta or {}).get('benchmark')!='infringement':return
    root=Path(__file__).resolve().parents[3]
    records=db.query(EvalPromptRun).filter(EvalPromptRun.run_id==run.run_id).order_by(EvalPromptRun.position.asc()).all()
    expected = [(record.meta or {}).get('expected_output') for record in records]
    if any(value is not None for value in expected):
        if not all(isinstance(value, dict) for value in expected):
            raise ValueError('Every benchmark prompt needs expected output; mixed configured/missing expectations would silently change recall denominators')
        dataset = dataset_from_expected_outputs(expected)
        expected_source = 'frozen_prompt_run_expected_output'
    else:
        # Legacy runs created before expected outputs were exposed retain their original behavior.
        dataset=load_dataset(root/'data/benchmark.xlsx')
        expected_source = 'legacy_workbook'
    results={}
    for record in records:
        if not record.request_id:continue
        ws=Workspace(record.request_id)
        manifest=ws.root/'manifest.json'
        if not manifest.exists():continue
        m=json.loads(manifest.read_text())
        if m.get('revision'):
            results[m['patent']]=json.loads((ws.root/f"snapshots/{m['revision']}/results.json").read_text())
            record.meta={**(record.meta or {}),'research_report':f"/api/v1/research/evaluations/{run.run_id}/patents/{m['patent']}/report.html"}
    metrics=evaluate(dataset,results,root/'evals'/run.run_id)
    run.meta={**(run.meta or {}),'expected_output_source':expected_source,'expected_output_hash':dataset['sha256'],'research_metrics':metrics,'research_report':f'/api/v1/research/evaluations/{run.run_id}/index.html'}
