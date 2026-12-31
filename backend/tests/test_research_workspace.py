import json
import pytest
from services.research.workspace import Workspace
from services.research.results import finalize, validate_result
from evaluation.infringement.scoring import score_patent, aggregate, load_dataset


@pytest.fixture
def ws(tmp_path,monkeypatch):
    monkeypatch.setenv('RESEARCH_ROOT',str(tmp_path))
    w=Workspace('test');w.start('US7654321B2');return w


def test_scope_and_conflict(ws,tmp_path):
    with pytest.raises(ValueError): ws.read('../../.env')
    with pytest.raises(ValueError): ws.write('sources/fake/content.txt','fabricated')
    child=Workspace('test','product_researcher')
    with pytest.raises(ValueError): child.write('workspace/patent/claims.json','{}')
    r=child.write('workspace/tasks/product_researcher/findings.md','abc abc')
    with pytest.raises(ValueError): child.edit(r['path'],'abc','x',r['sha256'])
    with pytest.raises(ValueError): child.write(r['path'],'new','wrong')
    child.edit(r['path'],'abc abc','supported finding',r['sha256'])
    assert child.search('finding')['hits']
    (ws.root/'workspace'/'escape').symlink_to(tmp_path.parent)
    with pytest.raises(ValueError): ws.read('workspace/escape/secret')


def test_validation_rejects_fabricated_quotes(ws):
    source=ws.capture('https://example.com/patent','An instrument comprising a shaft and a cutting head.')
    claims={'patent':'US7654321B2','claims':[{'claim_id':'1','text':'An instrument comprising a shaft and a cutting head.','source_id':source['source_id'],'limitations':[{'limitation_id':'1.a','text':'a shaft and a cutting head'}]}]}
    ws.write('workspace/patent/claims.json',json.dumps(claims))
    c={'candidate_id':'one','company':'Example','product':'Instrument 5','identity_source_ids':[source['source_id']],'mappings':[{'claim_id':'1','limitation_id':'1.a','source_id':source['source_id'],'excerpt':'This invented quote does not exist.','support':'direct','explanation':'test'}],'rationale':'test','gaps':[]}
    data={'patent':'US7654321B2','status':'partial','summary':'test','candidates':[c]}
    rejected, _ = validate_result(ws, data)
    assert not rejected.candidates
    assert any('omitted quotation' in issue for issue in rejected.validation_issues)
    c['mappings'][0]['excerpt']='An instrument comprising a shaft and a cutting head.'
    result=finalize(ws,data)
    published = json.loads(ws.path(result['result_path']).read_text())
    assert published['candidates'][0]['mappings'][0]['excerpt'] == c['mappings'][0]['excerpt']


def test_matching_does_not_inflate_variants():
    rows=[dict(row_id='a',patent='EP1',company='Example',product='Widget A',positive=True),dict(row_id='b',patent='EP1',company='Example',product='Widget B',positive=True)]
    result={'status':'completed','candidates':[dict(candidate_id='1',company='Example',product='Widget A',mappings=[]),dict(candidate_id='2',company='Example',product='Widget A',mappings=[])]}
    score=score_patent('EP1',rows,result)
    assert score['metrics']['10']['recall']==.5
    assert score['duplicates']==1
    assert aggregate([score])['cutoffs']['10']['pooled_recall']==.5


def test_workbook_labels(tmp_path):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Evidence of Use'
    for i, outcome in enumerate(['Infringed', 'Not infringed'], start=5):
        sheet.cell(i, 2, f'US{i}A1')
        sheet.cell(i, 7, outcome)
        sheet.cell(i, 8, 'Example')
        sheet.cell(i, 9, f'Model {i}')
    sheet.cell(4, 12, 'Notes')
    path = tmp_path / 'benchmark.xlsx'
    workbook.save(path)
    rows = load_dataset(path)['rows']
    assert [(r['patent'], r['positive']) for r in rows] == [('US5A1', True), ('US6A1', False)]


def test_zero_positive_and_missing():
    score=score_patent('EP1',[dict(row_id='n',patent='EP1',company='X',product='Y',positive=False)],None)
    assert score['metrics']['10']['recall'] is None
    assert score['status']=='missing_output'


async def test_evidence_review_without_workbook(ws, tmp_path, monkeypatch):
    from services import autonomous_evaluation, evaluation_judge

    monkeypatch.setattr(autonomous_evaluation, 'ROOT', tmp_path)
    revision = '0123456789abcdef'
    (ws.root / 'manifest.json').write_text(json.dumps({'revision': revision}))
    snapshot = ws.root / 'snapshots' / revision
    snapshot.mkdir(parents=True)
    (snapshot / 'results.json').write_text(json.dumps({
        'patent': 'US7654321B2', 'status': 'partial', 'candidates': [],
    }))

    async def judge(result, dataset, folder, **kwargs):
        assert dataset['rows'] == []
        assert kwargs['allow_missing_ground_truth']
        return {'judge_id': 'example', 'metrics': {'status': 'completed'}}

    monkeypatch.setattr(evaluation_judge, 'judge_result', judge)
    await autonomous_evaluation.evaluate_published_run(ws.run_id, user_id='test', workspace_id='test')
    state = json.loads((ws.root / 'evaluation.json').read_text())
    assert state['status'] == 'completed'
    metrics = tmp_path / 'evals' / state['evaluation_id'] / 'metrics.json'
    assert json.loads(metrics.read_text())['ground_truth_available'] is False
