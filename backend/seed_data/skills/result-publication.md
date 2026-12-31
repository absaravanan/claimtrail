+++
skill_id = "result-publication"
name = "Result Publication"
slug = "result-publication"
summary = "Assemble ranked product, evidence and limitation records for deterministic JSON/CSV/database publication."
scope_type = "global"
workspace_id = ""
user_id = ""
is_public = false
is_active = true
allowed_agent_ids = ["supervisor", "result_reporter"]
default_agent_ids = ["result_reporter"]
[meta]
seeded = true
+++

Read research-workspace for the exact JSON fields. Return patent, status, summary and ordered candidates (or candidate_paths). Candidate records require candidate_id, company, product, identity_source_ids, rationale, gaps and mappings. Mappings require claim_id, limitation_id, source_id, excerpt, support and explanation. Do not add expected outputs, court outcome labels from GT, recall, or evaluator judgments to predictions.

Read the shared claim text before assigning IDs. For each mapping verify that the explanation and quotation address that actual limitation, not a different limitation with the same child-local ID. Direct support requires explicit support in the quoted product evidence. Keep inferences labeled inferred, contradictions visible and unknown limitations in gaps. Exact quotation presence is necessary but does not establish semantic support.

Rank specific products with named sellers first, deduplicate exact models without merging distinct variants and never pad the list. Unknown sellers and standards without product/version linkage belong in excluded findings. Do not claim that a single feature proves the entire claim or that the patent holder's own product infringes without an independently supported reason.

The publisher supplies schema_version, stable rank, revision, source URLs and resolved limitation text, then produces products.csv and evidence.csv from validated JSON. You write only the proposed JSON file in your own task directory. Preserve source text; do not write CSV formulas or SQL. The deterministic export layer neutralizes spreadsheet-formula prefixes while retaining canonical evidence in JSON and the database.

Mandatory output distinction: write actual accused-product leads under candidates/candidate_paths; write patent-holder, licensed, or expressly reference-only products under comparison_references/comparison_reference_paths, with role="comparison_reference", relationship and reference_reason. Never put a row into candidates while explaining that it is "not an accused product" or "comparison reference only". References remain inspectable but are excluded from ranked candidates, products CSV and recall.
Before relying on each source, read sources/<source_id>/content.txt (use grep_files on path="sources" to locate the exact excerpt, then targeted read_file). Read source metadata to verify product identity. Do not conclude source documents are inaccessible after searching only workspace or receiving an error for a directory path. If a source genuinely cannot be read, name the exact path and tool error, preserve review as pending, and do not claim its semantic support is verified.
