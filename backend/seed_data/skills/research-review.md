+++
skill_id = "research-review"
name = "Research Review"
slug = "research-review"
summary = "Review, rank and consolidate product findings."
scope_type = "global"
workspace_id = ""
user_id = ""
is_public = false
is_active = true
allowed_agent_ids = ["supervisor", "patent_researcher", "product_researcher", "evidence_analyst"]
default_agent_ids = ["supervisor"]
[meta]
seeded = true
+++

Read task files; avoid repeated source requests. Rank specific products with stronger identity and relevant evidence first; retain contradictions and gaps. Deduplicate exact models without collapsing distinct sizes or variants. Finalize at most ten products. Stop when budget is exhausted or further work has low expected value. Never pad the ranking.
Before finalizing, reconcile every limitation ID against the shared claims.json. Subagent-local IDs may differ. Re-map quotations to the actual shared limitation text, not just a matching ID string. A named seller is mandatory; unknown OEM leads belong in findings, not the ranked output. Keep patent-holder products as comparison references unless there is evidence supporting an accused-product interpretation.

Autonomous completion: do not leave identity checks, source reading, claim reconciliation or ranking as tasks for the user. While budget remains, choose the most important unresolved question for the leading candidates, delegate or use tools to investigate it, and save the outcome in the task files. Prioritize identity/version linkage and claim features that could change a candidate's rank. Use targeted manufacturer manuals, technical sections, installation drawings or independently discovered decisions rather than repeating broad searches.

Before publishing, classify each investigated gap as resolved, contradicted, or unresolved after bounded investigation, with source IDs or a brief record of unsuccessful searches. If an exact variant cannot be established, use the most specific product/family identity the sources actually establish; do not replace family-level evidence with a guessed current model. Keep source-supported variant names in the rationale and retain uncertainty. Exhausting available evidence is a legitimate final outcome; do not fabricate completeness or instruct the user to finish research. Publication triggers a separate automated evaluator; its private GT and scores must never guide discovery or ranking.

Before treating discovery as exhausted, inspect the query ledger for concentration on a single company, wording or source type. If important claim-derived search angles or independently discovered competitors remain unexplored, use or delegate targeted searches. Rank genuinely distinct candidates using identity confidence and relevant claim evidence, preserving contradictory findings. Do not inflate recall by naming a broad company portfolio or by splitting one unsupported family into many variants. The evaluator must score the final independent ranking without feeding GT back into research.
