# Evaluating research results

Select **Run evaluation** on a published investigation to review how well the captured passages support the claim mappings. The judge can review evidence without a dataset. When a publication has no labels, identity recall is unavailable.

## Optional reference data

To compare ranked candidates with known products, create `data/benchmark.xlsx` locally. Use a sheet named `Evidence of Use` with headers on row 4 and records starting on row 5. Keep all twelve columns, including optional ones.

| Column | Contents |
| --- | --- |
| A | Optional row number |
| B | Exact publication number including kind code |
| C–F | Title, assignee, technology and case reference |
| G | Label starting with `Infringed` or `Not infringed` |
| H–I | Company and specific product or model |
| J–L | Product URL, decision URL and notes |

Use one row per product. Repeat the publication and label for each row, or leave B blank to inherit B–G from the preceding publication. Use only data you have permission to process. Evaluation can send labels and evidence to the model provider.

Run `./scripts/setup.sh` after adding the workbook to create benchmark definitions in **Evals**. Existing prompts with saved expected outputs retain their labels.

## Score saved rankings

From `backend/`, run the following command on a JSON object keyed by publication number. Each value should be a result containing a `candidates` array with `candidate_id`, `company` and `product` fields per candidate.

```sh
.venv/bin/python research_cli.py score ../evals/results.json \
  --dataset ../data/benchmark.xlsx --output ../evals/rescored
```

This command uses local matching and makes no model calls. The [scorer](../backend/evaluation/infringement/scoring.py) removes duplicate identities and matches each product at most once. It reports recall and known-negative exposure at ranks 1, 3, 5 and 10. Missing reports count as misses. Unlisted products remain unlabeled, so these metrics cannot tell you the precision of the full ranking.
