"""Evaluator-owned expected outputs. Never attach these objects to agent requests."""
from __future__ import annotations
import hashlib
import json


def expected_output_for_patent(dataset: dict, patent: str) -> dict:
    return {
        'schema_version': 'infringement-expected-v1',
        'patent': patent,
        'dataset_hash': dataset['sha256'],
        'products': [dict(row) for row in dataset['rows'] if row['patent'] == patent],
        'required_candidate_fields': ['company', 'product', 'mappings'],
        'required_evidence_fields': ['claim_id', 'limitation_id', 'source_id', 'excerpt', 'support', 'explanation'],
        'policy': 'Positive rows are recall targets; negative rows are known-negative exposure targets. GT is not exhaustive. Evidence quality is reviewed separately.',
    }


def dataset_from_expected_outputs(expected_outputs: list[dict]) -> dict:
    rows = []
    seen_patents = set()
    for expected in expected_outputs:
        patent = expected.get('patent')
        products = expected.get('products')
        if not isinstance(patent, str) or not patent.strip() or not isinstance(products, list):
            raise ValueError('Expected output requires patent and products array')
        if patent in seen_patents:
            raise ValueError(f'Duplicate expected patent {patent}; use separate eval runs for repeated trials')
        seen_patents.add(patent)
        seen_rows = set()
        for index, product in enumerate(products, 1):
            if not isinstance(product, dict) or not product.get('company') or not product.get('product') or not isinstance(product.get('positive'), bool):
                raise ValueError(f'{patent}: each expected product requires company, product and boolean positive')
            row_id = product.get('row_id') or f'{patent}-expected-{index}'
            if row_id in seen_rows:
                raise ValueError(f'{patent}: duplicate expected row ID {row_id}')
            seen_rows.add(row_id)
            rows.append({
                'patent': patent, 'row_id': row_id, 'company': product['company'], 'product': product['product'],
                'positive': product['positive'],
                'outcome': product.get('outcome') or ('Infringed (expected)' if product['positive'] else 'Not infringed (expected)'),
                'product_url': product.get('product_url'), 'decision_url': product.get('decision_url'),
                'motivation': product.get('motivation'), 'scope_ambiguous': product.get('scope_ambiguous', False),
                'anonymized': product.get('anonymized', False),
                **{k:v for k,v in product.items() if k not in {'patent','row_id','company','product','positive','outcome'}},
            })
    if not rows:
        raise ValueError('No expected product rows configured for this benchmark')
    digest = hashlib.sha256(json.dumps(expected_outputs,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'version':'eval-expected-snapshot-v1','sha256':digest,'rows':rows}
