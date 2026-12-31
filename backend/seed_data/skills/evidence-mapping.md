+++
skill_id = "evidence-mapping"
name = "Evidence Mapping"
slug = "evidence-mapping"
summary = "Map actual product excerpts to claim limitations."
scope_type = "global"
workspace_id = ""
user_id = ""
is_public = false
is_active = true
allowed_agent_ids = ["supervisor", "patent_researcher", "product_researcher", "evidence_analyst"]
default_agent_ids = ["evidence_analyst"]
[meta]
seeded = true
+++

Quote exact captured source text. Map each quote to an existing claim/limitation ID. Explain whether direct, inferred, contradicted or unknown. Show missing limitations. Standards require a product/version connection. Preserve variants and separate literal support from equivalence arguments. A single supported feature does not prove the entire claim.