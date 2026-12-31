"""Judge a saved single-patent evaluation using the configured tool-using agent."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import settings
from services.agents import ensure_seeded_agents, initialize_agent_definition_cache
from services.skills import ensure_seeded_skills, initialize_skill_definition_cache
from evaluation.infringement.scoring import load_dataset
from services.evaluation_judge import judge_result

async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('evaluation_dir')
    parser.add_argument('--dataset',default='../data/benchmark.xlsx')
    args=parser.parse_args()
    folder=Path(args.evaluation_dir)
    results=json.loads((folder/'results.json').read_text())
    if len(results)!=1: raise ValueError('Choose a single-patent evaluation directory')
    result=next(iter(results.values()))
    if result.get('status')=='missing_output': raise ValueError('A published result is required for evidence judgment')
    ensure_seeded_skills();initialize_skill_definition_cache()
    ensure_seeded_agents();initialize_agent_definition_cache()
    output=await judge_result(result,load_dataset(args.dataset),folder,user_id=settings.DEFAULT_USER_ID,workspace_id=settings.DEFAULT_USER_ID)
    print(json.dumps(output['metrics'],indent=2))

if __name__=='__main__':asyncio.run(main())
