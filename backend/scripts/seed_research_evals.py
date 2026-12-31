"""Seed evaluator definitions. Only publication numbers enter discovery prompts."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import settings
from cruds.db import SessionLocal, EvalDefinition, EvalPrompt
from evaluation.infringement.scoring import load_dataset
from evaluation.infringement.expected import expected_output_for_patent
from services.agents import ensure_seeded_agents
from services.skills import ensure_seeded_skills
ensure_seeded_skills(); ensure_seeded_agents()
root = Path(__file__).resolve().parents[2]
workbook = root / 'data/benchmark.xlsx'
if not workbook.is_file():
    print('Research agents and skills ready. No local benchmark configured.')
    sys.exit(0)
dataset = load_dataset(workbook)
patents = list(dict.fromkeys(r['patent'] for r in dataset['rows']))
levers = {
    'baseline': 'Use claim-derived technical searches and basic evidence review.',
    'query-expansion': 'Expand claim-derived searches with technical synonyms, alternate terminology, and independently discovered company-seeded queries. Save each query rationale.',
    'mapping-review': 'Use claim-derived searches. Before ranking, explicitly review every candidate for unsupported limitations and contradictions. Prefer direct specific evidence and retain unknowns.',
}
with SessionLocal() as db:
    for name, instruction in levers.items():
        eid = f'infringement-{name}'
        existing = db.get(EvalDefinition, eid)
        if existing:
            for prompt in db.query(EvalPrompt).filter(EvalPrompt.eval_id == eid).all():
                patent = (prompt.meta or {}).get('patent') or prompt.name
                if patent in patents and not (prompt.meta or {}).get('expected_output'):
                    prompt.meta = {**(prompt.meta or {}), 'patent': patent, 'expected_output': expected_output_for_patent(dataset, patent)}
            continue
        db.add(EvalDefinition(eval_id=eid,name=f'Patent research — {name}',description='Local patent benchmark. Discovery receives no ground-truth products. Recall and evidence reports are scored after completion.',agent_id='supervisor',workspace_id=None,created_by=settings.DEFAULT_USER_ID,is_active=True,meta={'benchmark':'infringement','experiment':name}))
        db.flush()
        for i, patent in enumerate(patents):
            db.add(EvalPrompt(prompt_id=f'{eid}-{i}',eval_id=eid,position=i,name=patent,prompt_text=f'Research candidate products for patent {patent}. {instruction} Produce files and finalize_results. Work within the configured request budget. Keep research focused.',meta={'patent':patent,'expected_output':expected_output_for_patent(dataset,patent)}))
    db.commit()
print('Research agents, skills and three benchmark definitions with evaluator-only expected outputs available.')
