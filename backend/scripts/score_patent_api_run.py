"""Score one saved, terminal Patent Research API response; never launches research."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation.infringement.scoring import load_dataset
from research_cli import dump, fingerprint, run_accounting, score_variant
from services.research.workspace import Workspace

parser = argparse.ArgumentParser()
parser.add_argument('response', help='JSON saved from GET /patent-research/runs/{id}')
parser.add_argument('--output', required=True)
parser.add_argument('--dataset', default='../data/benchmark.xlsx')
parser.add_argument('--aliases', required=True)
args = parser.parse_args()
response = json.loads(Path(args.response).read_text())
if response.get('status') in ('pending', 'queued', 'processing', 'running', 'researching'):
    raise ValueError('Wait for a terminal API response before scoring')
patent = response['patent']
dataset = load_dataset(args.dataset)
dataset = {**dataset, 'rows': [r for r in dataset['rows'] if r['patent'] == patent]}
if not dataset['rows']:
    raise ValueError(f'No GT rows for {patent}')
output = Path(args.output)
output.mkdir(parents=True, exist_ok=True)
run_id = response['run_id']
ws = Workspace(run_id)
manifest = json.loads((ws.root / 'manifest.json').read_text())
events = [json.loads(line) for line in (ws.root / 'trace.jsonl').read_text().splitlines()]
finished = manifest.get('finished_at') or max((event.get('time', manifest['started']) for event in events), default=manifest['started'])
execution = run_accounting(ws, finished)
execution['elapsed_basis'] = 'Manifest finish timestamp or last trace event; excludes evaluator polling delay'
execution['budget_accounted_tokens'] = manifest.get('tokens')
result = response.get('result') or {'patent': patent, 'run_id': run_id, 'status': 'missing_output', 'candidates': [], 'error': response.get('error')}
result = {**result, 'execution': execution}
results = {patent: result}
aliases = json.loads(Path(args.aliases).read_text())
dump(output / 'api-response.json', response)
dump(output / 'results.json', results)
dump(output / 'identity-aliases.json', aliases)
dump(output / 'identity-policy.json', {'source': str(Path(args.aliases)), 'sha256': hashlib.sha256(Path(args.aliases).read_bytes()).hexdigest(), 'policy': 'Strict and supplied frozen identity aliases reported separately; no automatic new post-run aliases.'})
dump(output / 'freeze.json', fingerprint())
dump(output / 'benchmark.json', {'patents': [patent], 'dataset_hash': dataset['sha256'], 'selected_rows': [r['row_id'] for r in dataset['rows']], 'run_id': run_id, 'model': manifest.get('model'), 'source': 'Published Patent Research API result', 'comparison_caveat': 'Application default prompt differs from frozen CLI baseline. Diagnostic E2E comparison, not a one-factor policy ablation.'})
summary = score_variant(dataset, results, output, aliases, {})
dump(output / 'summary.json', summary)
print(json.dumps(summary, indent=2))
