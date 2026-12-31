+++
skill_id = "patent-analysis"
name = "Patent Analysis"
slug = "patent-analysis"
summary = "Verify patent publication and decompose claims."
scope_type = "global"
workspace_id = ""
user_id = ""
is_public = false
is_active = true
allowed_agent_ids = ["supervisor", "patent_researcher", "product_researcher", "evidence_analyst"]
default_agent_ids = ["patent_researcher"]
[meta]
seeded = true
+++

Use fetch_patent for the exact publication. Search captured sources for Claims. Preserve exact text, dependencies and limitation excerpts. Specifications help interpret technology but do not replace claims. Search/citation links are leads, not product evidence. Capture claims in the proposed JSON format.