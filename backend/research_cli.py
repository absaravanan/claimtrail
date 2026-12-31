"""Same Claimtrail supervisor/skills/tools as the UI; reproducible, GT-isolated evaluation."""
from __future__ import annotations
import argparse
import asyncio
from collections import Counter
import hashlib
import html
import json
import os
from pathlib import Path
import time
import uuid

import settings
from services.research.workspace import Workspace, atomic
from evaluation.infringement.experiments import SUITE_VARIANTS, experiment_config, experiment_prompt

BACKEND = Path(__file__).resolve().parent
_RUNTIME_READY = False
BUDGET_KEYS = ('RESEARCH_MAX_REQUESTS','RESEARCH_MAX_SECONDS','RESEARCH_MAX_TOKENS','RESEARCH_MAX_MODEL_CALLS','RESEARCH_TOOL_OUTPUT_TOKEN_LIMIT','RESEARCH_MODEL_RESPONSE_TIMEOUT_SECONDS','AGENT_GRAPH_RECURSION_LIMIT')


def dump(path: Path, value):
    atomic(path,json.dumps(value,indent=2,ensure_ascii=False))


def fingerprint() -> dict:
    """Only code/config used by discovery: UI/report edits do not invalidate a run."""
    files = set()
    for pattern in ('services/research/*.py','seed_data/agents/*.md','seed_data/skills/*.md'):
        files.update(BACKEND.glob(pattern))
    for name in ('tools/research.py','agents/supervisor.py','agents/sub_agents.py','agents/agent_middleware.py',
                 'agents/registry.py','services/message_queue.py','services/agents.py','services/skills.py','utils/models.py','settings.py',
                 'evaluation/infringement/experiments.py','research_cli.py','uv.lock'):
        files.add(BACKEND/name)
    hashes = {str(p.relative_to(BACKEND)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files) if p.exists()}
    config = {'model':os.getenv('DEFAULT_MODEL') or settings.DEFAULT_AGENT_MODEL,
              'subagent_model':settings.DEFAULT_AGENT_MODEL,
              'budgets':{k:os.getenv(k) for k in BUDGET_KEYS},'runtime_files':hashes}
    if config['model'] != 'claude-opus-5-5' or config['subagent_model'] != 'claude-opus-5-5':
        raise ValueError('This benchmark requires the user-selected claude-opus-5-5 for supervisor and subagents')
    config['hash'] = hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    return config


def require_frozen(frozen: dict):
    current = fingerprint()
    if current['hash'] != frozen['hash']:
        changed = [p for p,h in current['runtime_files'].items() if frozen['runtime_files'].get(p) != h]
        raise RuntimeError('Frozen discovery configuration changed; refusing a mixed-version benchmark. Changed: '+', '.join(changed))


def save_runtime_snapshot(output: Path, frozen: dict):
    """Retain the actual core sources behind the fingerprint, not only hashes."""
    target = output / 'runtime-snapshot'
    for name, expected in frozen['runtime_files'].items():
        source = (BACKEND / name).resolve()
        if not source.is_relative_to(BACKEND):
            raise ValueError('Runtime snapshot source outside backend')
        content = source.read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise RuntimeError(f'Runtime changed while snapshotting: {name}')
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and destination.read_bytes() != content:
            raise ValueError(f'Refusing to overwrite a different runtime snapshot: {name}')
        destination.write_bytes(content)
    dump(target / 'snapshot-manifest.json', {'configuration_hash': frozen['hash'],
        'files': frozen['runtime_files'],
        'scope': 'Core discovery files recorded by fingerprint(); supporting application checkout and dependencies are still required. No credentials or environment files are copied.'})
    require_frozen(frozen)


def initialize_runtime():
    global _RUNTIME_READY
    if _RUNTIME_READY: return
    from services.agents import ensure_seeded_agents, initialize_agent_definition_cache
    from services.skills import ensure_seeded_skills, initialize_skill_definition_cache
    ensure_seeded_skills(); initialize_skill_definition_cache()
    ensure_seeded_agents(); initialize_agent_definition_cache()
    _RUNTIME_READY = True


def run_accounting(ws: Workspace, finished: float) -> dict:
    manifest=json.loads((ws.root/'manifest.json').read_text())
    tools=Counter(); proposed=Counter(); errors=[]; input_tokens=0; output_tokens=0; responses=0
    trace=ws.root/'trace.jsonl'
    for line in trace.read_text().splitlines() if trace.exists() else []:
        try: event=json.loads(line)
        except json.JSONDecodeError: continue
        if event.get('event')=='tool_start': tools[event.get('tool') or 'unknown']+=1
        if event.get('event')=='tool_error': errors.append(str(event.get('error',''))[:500])
        if event.get('event')=='model_response':
            responses+=1; usage=event.get('usage') or {}
            input_tokens+=usage.get('input_tokens',0); output_tokens+=usage.get('output_tokens',0)
            for call in event.get('tool_calls',[]): proposed[call.get('name','unknown')]+=1
    return {'model':manifest.get('model'),'experiment':manifest.get('experiment'),
            'elapsed_seconds':round(finished-manifest['started'],3),'retrieval_requests':manifest.get('requests',0),
            'model_calls':manifest.get('model_calls',responses),'model_responses':responses,
            'input_tokens':input_tokens,'output_tokens':output_tokens,'total_tokens':input_tokens+output_tokens,
            'tool_calls':dict(tools),'proposed_tool_calls':dict(proposed),'tool_errors':errors,
            'completion_method':manifest.get('completion_method','agent_finalized' if manifest.get('revision') else 'missing_output'),
            'cost_usd':None,'cost_note':'Token usage measured; dollar cost omitted because no verified price schedule is configured.'}


async def discover(patent, experiment='baseline', run_id=None, frozen=None):
    """Discovery receives only a publication and policy, never GT rows or aliases."""
    initialize_runtime()
    frozen=frozen or fingerprint()
    require_frozen(frozen)
    from services.skills import resolve_agent_skill_definitions
    from agents.supervisor import create_supervisor
    from endpoints.schemas import ContextSchema
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.messages import HumanMessage
    from cruds.db import SessionLocal, Conversations
    run_id=run_id or str(uuid.uuid4());ws=Workspace(run_id);manifest=ws.start(patent)
    policy=experiment_config(experiment);prompt=experiment_prompt(patent,experiment)
    manifest.update(experiment=experiment,model=frozen['model'],implementation_hash=frozen['hash'],
                    policy=policy,prompt_hash=hashlib.sha256(prompt.encode()).hexdigest())
    dump(ws.root/'manifest.json',manifest)
    dump(ws.root/'workspace/run-config.json',{'configuration_hash':frozen['hash'],'model':frozen['model'],'policy':policy,'budgets':frozen['budgets']})
    with SessionLocal() as db:
        if db.get(Conversations,run_id) is None:
            db.add(Conversations(conversation_id=run_id,workspace_id='default',title=patent));db.commit()
    definitions,defaults=resolve_agent_skill_definitions(workspace_id='default',user_id=settings.DEFAULT_USER_ID,agent_id='supervisor')
    class Trace(BaseCallbackHandler):
        def on_tool_start(self,serialized,input_str,**kwargs): ws.event('tool_start',tool=(serialized or {}).get('name'),arguments=input_str[:12000])
        def on_tool_end(self,output,**kwargs): ws.event('tool_end',result=str(output)[:5000])
        def on_tool_error(self,error,**kwargs): ws.event('tool_error',error=str(error))
    ctx=ContextSchema(user_id=settings.DEFAULT_USER_ID,workspace_id='default',user_email=settings.DEFAULT_USER_EMAIL,
                      request_id=run_id,conversation_id=run_id,autonomy=5,current_agent_id='supervisor',
                      skill_definitions=definitions,default_skill_ids=defaults)
    agent=create_supervisor(ctx.user_id,ctx.workspace_id,llm_model=frozen['model'],skill_definitions=definitions,
                            default_skill_ids=defaults,request_id=run_id,conversation_id=run_id,autonomy=5)
    ws.event('configuration',configuration_hash=frozen['hash'],experiment=policy,model=frozen['model'],skills={d.skill_id:d.summary for d in definitions})
    error=None
    try:
        await asyncio.wait_for(agent.ainvoke({'messages':[HumanMessage(content=prompt)]},context=ctx,
            config={'recursion_limit':int(os.getenv('AGENT_GRAPH_RECURSION_LIMIT','3000')),'callbacks':[Trace()]}),timeout=int(os.getenv('RESEARCH_MAX_SECONDS','300'))+60)
    except Exception as exc:
        error=f'{type(exc).__name__}: {exc}';ws.event('run_error',error=error);dump(ws.root/'error.json',{'error':error})
    finished=time.time();manifest=json.loads((ws.root/'manifest.json').read_text())
    if not manifest.get('revision'): manifest['status']='failed' if error else 'missing_output'
    manifest['finished_at']=finished;manifest['error']=error;dump(ws.root/'manifest.json',manifest)
    accounting=run_accounting(ws,finished);dump(ws.root/'execution.json',accounting)
    if manifest.get('revision'):
        result=json.loads((ws.root/f"snapshots/{manifest['revision']}/results.json").read_text())
        result.update(execution=accounting,revision=manifest['revision'])
        return result
    return {'patent':patent,'status':'missing_output','run_id':run_id,'candidates':[],'error':error,'execution':accounting}


def score_variant(dataset,results,output:Path,aliases,reviews):
    from evaluation.infringement.scoring import evaluate
    strict=evaluate(dataset,results,output)
    reviewed=evaluate(dataset,results,output/'reviewed',aliases,reviews)
    execution={'patents':len(results),'elapsed_seconds_sum':sum((r.get('execution') or {}).get('elapsed_seconds',0) for r in results.values()),
               'input_tokens':sum((r.get('execution') or {}).get('input_tokens',0) for r in results.values()),
               'output_tokens':sum((r.get('execution') or {}).get('output_tokens',0) for r in results.values()),
               'retrieval_requests':sum((r.get('execution') or {}).get('retrieval_requests',0) for r in results.values()),
               'completion_methods':dict(Counter((r.get('execution') or {}).get('completion_method','unknown') for r in results.values())),
               'cost_usd':None}
    dump(output/'execution-summary.json',execution)
    return {'strict':strict,'reviewed_identity':reviewed,'execution':execution}


def recover_results(results,output:Path):
    """Separate derivative; original agent outputs are never replaced."""
    from services.research.results import recover_draft
    recovered=dict(results);audit=[]
    for patent,result in results.items():
        if result.get('status')!='missing_output' or not result.get('run_id'): continue
        ws=Workspace(result['run_id'])
        try:
            report=recover_draft(ws,'Explicit post-run draft revalidation; original benchmark outputs retained')
            if report:
                value=json.loads(ws.path(report['result_path']).read_text());value['execution']={**(result.get('execution') or {}),'completion_method':'validated_draft_recovery'}
                value['revision']=report['revision'];recovered[patent]=value
                audit.append({'patent':patent,'run_id':ws.run_id,'status':'recovered'})
            else: audit.append({'patent':patent,'status':'no_final_draft'})
        except Exception as exc: audit.append({'patent':patent,'status':'invalid_draft','error':str(exc)[:1500]})
    dump(output/'recovered-results.json',recovered);dump(output/'recovery-audit.json',audit)
    return recovered


async def run_variant(dataset,patents,experiment,output,concurrency,frozen,aliases,reviews,resume=False,recover=False):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    path=output/'results.json';old_config=output/'experiment.json'
    if path.exists() and not resume: raise ValueError(f'{path} exists; choose a new output or explicitly --resume')
    if resume and old_config.exists():
        prior=json.loads(old_config.read_text())
        if prior.get('configuration_hash')!=frozen['hash'] or prior.get('dataset_hash')!=dataset['sha256']:
            raise ValueError('Resume requires identical frozen configuration and dataset')
    config={'configuration_hash':frozen['hash'],'dataset_hash':dataset['sha256'],'selected_patents':patents,
            'experiment':experiment_config(experiment),'started_at':time.time(),'concurrency':concurrency,
            'alias_hash':hashlib.sha256(json.dumps(aliases,sort_keys=True).encode()).hexdigest(),
            'review_hash':hashlib.sha256(json.dumps(reviews,sort_keys=True).encode()).hexdigest()}
    dump(old_config,config);results=json.loads(path.read_text()) if path.exists() else {}
    semaphore=asyncio.Semaphore(concurrency)
    async def one(patent):
        if patent in results:return
        async with semaphore:
            try: result=await discover(patent,experiment,frozen=frozen)
            except Exception as exc: result={'patent':patent,'status':'missing_output','candidates':[],'error':f'{type(exc).__name__}: {exc}'}
            results[patent]=result;dump(path,results)
            print(json.dumps({'experiment':experiment,'patent':patent,'status':result['status'],'run_id':result.get('run_id'),'finished':len(results),'total':len(patents)}),flush=True)
    await asyncio.gather(*(one(p) for p in patents))
    config.update(finished_at=time.time(),wall_seconds=round(time.time()-config['started_at'],3));dump(old_config,config)
    summary=score_variant(dataset,results,output,aliases,reviews)
    if recover: summary['revalidated_drafts']=score_variant(dataset,recover_results(results,output),output/'revalidated',aliases,reviews)
    return summary


def suite_report(output:Path,summaries:dict):
    baseline=summaries.get('baseline');comparison={}
    for name,summary in summaries.items():
        item={'metrics':summary}
        if baseline:
            item['delta_vs_baseline']={mode:{k:{metric:(summary[mode]['cutoffs'][k][metric]-baseline[mode]['cutoffs'][k][metric]) if summary[mode]['cutoffs'][k][metric] is not None and baseline[mode]['cutoffs'][k][metric] is not None else None for metric in ('macro_recall','pooled_recall','known_negative_exposure')} for k in ('1','3','5','10')} for mode in ('strict','reviewed_identity')}
        comparison[name]=item
    dump(output/'comparison.json',comparison)
    rows=[]
    for name,summary in summaries.items():
        strict=summary['strict'];reviewed=summary['reviewed_identity'];cost=summary['execution']
        pct=lambda x: 'n/a' if x is None else f'{100*x:.1f}%'
        rows.append(f'<tr><td><a href="{html.escape(name)}/index.html">{html.escape(name)}</a></td><td>{strict["missing_outputs"]}</td><td>{pct(strict["cutoffs"]["5"]["pooled_recall"])}</td><td><a href="{html.escape(name)}/reviewed/index.html">{pct(reviewed["cutoffs"]["5"]["pooled_recall"])}</a></td><td>{pct(reviewed["cutoffs"]["10"]["pooled_recall"])}</td><td>{cost["input_tokens"]+cost["output_tokens"]:,}</td></tr>')
    (output/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>Opus research ablations</title><style>body{font:15px system-ui;max-width:1100px;margin:40px auto}td,th{padding:12px;text-align:left;border-bottom:1px solid #ddd}table{border-collapse:collapse}</style><h1>Opus 5.5 research ablations</h1><p>Same patent set, frozen discovery code/config and shared budgets. One policy factor changes per variant. Identity recall is not infringement accuracy. GT is incomplete: unlisted products are unlabeled, precision and semantic evidence-backed recall remain unestablished.</p><table><tr><th>Variant</th><th>Missing</th><th>Strict recall@5</th><th>Reviewed identity recall@5</th><th>Reviewed recall@10</th><th>Tokens</th></tr>'+''.join(rows)+'</table><p>Original results are primary. Optional draft-revalidated results are separately labeled and never overwrite original outcomes. Dollar costs are not estimated without verified prices.</p>')


async def main():
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
    def run_options(command):
        command.add_argument('--dataset',default='../data/benchmark.xlsx');command.add_argument('--output',required=True)
        command.add_argument('--concurrency',type=int,default=2,choices=range(1,11));command.add_argument('--seconds',type=int)
        command.add_argument('--aliases');command.add_argument('--reviews');command.add_argument('--resume',action='store_true')
        command.add_argument('--recover-drafts',action='store_true');command.add_argument('--freeze-only',action='store_true')
    d=sub.add_parser('discover');d.add_argument('patent');d.add_argument('--experiment',default='baseline');d.add_argument('--output',default='../evals/single.json')
    e=sub.add_parser('evaluate');run_options(e);e.add_argument('--experiment',choices=(*SUITE_VARIANTS,'combined'),default='baseline');e.add_argument('--limit',type=int)
    q=sub.add_parser('suite');run_options(q);q.add_argument('--variants',nargs='+',choices=SUITE_VARIANTS,default=list(SUITE_VARIANTS));q.add_argument('--parallel-variants',type=int,default=2,choices=range(1,4))
    s=sub.add_parser('score');s.add_argument('results');s.add_argument('--dataset',default='../data/benchmark.xlsx');s.add_argument('--output',default='../evals/rescored');s.add_argument('--aliases');s.add_argument('--reviews')
    c=sub.add_parser('compare');c.add_argument('before');c.add_argument('after')
    args=parser.parse_args()
    if args.command=='discover':
        result=await discover(args.patent,args.experiment);dump(Path(args.output),result);print(json.dumps({k:result[k] for k in ('patent','status','run_id')}));return
    if args.command=='compare':
        b=json.loads(Path(args.before).read_text());a=json.loads(Path(args.after).read_text())
        print(json.dumps({k:{m:{'before':b['cutoffs'][k][m],'after':a['cutoffs'][k][m],'delta':a['cutoffs'][k][m]-b['cutoffs'][k][m] if a['cutoffs'][k][m] is not None and b['cutoffs'][k][m] is not None else None} for m in ('macro_recall','pooled_recall','known_negative_exposure')} for k in ('5','10')},indent=2));return
    from evaluation.infringement.scoring import load_dataset,evaluate
    dataset=load_dataset(args.dataset);aliases=json.loads(Path(args.aliases).read_text()) if args.aliases else {};reviews=json.loads(Path(args.reviews).read_text()) if args.reviews else {}
    if args.command=='score':
        print(json.dumps(evaluate(dataset,json.loads(Path(args.results).read_text()),args.output,aliases,reviews),indent=2));return
    if args.seconds is not None:
        if not 60<=args.seconds<=900:raise ValueError('--seconds must be between 60 and 900')
        os.environ['RESEARCH_MAX_SECONDS']=str(args.seconds)
    output=Path(args.output);output.mkdir(parents=True,exist_ok=True)
    frozen=fingerprint();freeze_path=output/'freeze.json'
    if args.resume and freeze_path.exists():
        frozen=json.loads(freeze_path.read_text());require_frozen(frozen)
    else:dump(freeze_path,frozen)
    save_runtime_snapshot(output, frozen)
    dump(output/'identity-aliases.json',aliases);dump(output/'identity-reviews.json',reviews)
    patents=list(dict.fromkeys(r['patent'] for r in dataset['rows']))
    if args.command=='evaluate' and args.limit:
        patents=patents[:args.limit];dataset={**dataset,'rows':[r for r in dataset['rows'] if r['patent'] in patents]}
    dump(output/'benchmark.json',{'dataset_hash':dataset['sha256'],'patents':patents,'variants':getattr(args,'variants',[getattr(args,'experiment','baseline')]),'model':frozen['model'],'configuration_hash':frozen['hash'],'created_at':time.time(),'concurrency_per_variant':args.concurrency,'parallel_variants':getattr(args,'parallel_variants',1)})
    if args.freeze_only: print(json.dumps({'configuration_hash':frozen['hash'],'patents':len(patents),'output':str(output),'paid_calls_started':False}));return
    if args.command=='evaluate':
        summary=await run_variant(dataset,patents,args.experiment,output,args.concurrency,frozen,aliases,reviews,args.resume,args.recover_drafts);print(json.dumps(summary,indent=2));return
    limiter=asyncio.Semaphore(args.parallel_variants);summaries={}
    async def variant(name):
        async with limiter:
            summaries[name]=await run_variant(dataset,patents,name,output/name,args.concurrency,frozen,aliases,reviews,args.resume,args.recover_drafts)
            suite_report(output,summaries)
    await asyncio.gather(*(variant(name) for name in args.variants));suite_report(output,summaries)
    print(json.dumps({'completed_variants':list(summaries),'report':str(output/'index.html'),'configuration_hash':frozen['hash']}))

if __name__=='__main__':asyncio.run(main())
