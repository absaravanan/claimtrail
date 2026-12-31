+++
skill_id = "research-workspace"
name = "Research Workspace"
slug = "research-workspace"
summary = "All research agents use searchable files and targeted edits."
scope_type = "global"
workspace_id = ""
user_id = ""
is_public = false
is_active = true
allowed_agent_ids = ["supervisor", "patent_researcher", "product_researcher", "evidence_analyst", "result_reporter"]
default_agent_ids = ["supervisor", "patent_researcher", "product_researcher", "evidence_analyst", "result_reporter"]
[meta]
seeded = true
+++

Read/write paths relative to the run. Source files are immutable. Only the supervisor writes shared workspace files; subagents write workspace/tasks/<agent_id>/.
Use write_file for new files; read_file returns the hash required to replace/edit an existing file. apply_diff takes exact old_text/new_text, not a unified patch. Use grep_files to find relevant lines. Save concise findings, uncertainty, source IDs and next actions, not hidden reasoning transcripts.
Claims JSON schema: {"patent":"EP...B1","claims":[{"claim_id":"1","text":"exact entire claim","source_id":"captured source ID","dependencies":[],"limitations":[{"limitation_id":"1.a","text":"exact substring of claim"}]}]}. Preserve publication suffix and dependent claims.
Result JSON schema: {"patent":"EP...B1","status":"completed","summary":"research summary","candidates":[{"candidate_id":"stable-slug","company":"seller","product":"specific model","identity_source_ids":["source ID"],"mappings":[{"claim_id":"1","limitation_id":"1.a","source_id":"source ID","excerpt":"exact source excerpt of at least 15 characters","support":"direct","explanation":"why relevant"}],"rationale":"ranking explanation","gaps":["missing limitations"]}]}.
Allowed status: completed or partial. Allowed support: direct, inferred, contradicted, unknown. Never invent source IDs. Empty candidate list is valid when nothing supported was found. Supervisor must save claims at workspace/patent/claims.json and pass a result file path to finalize_results.
Write each candidate as a separate JSON file under workspace/candidates/ (or your task directory). Keep each write under 3000 words. The final result file may use "candidate_paths": ["workspace/candidates/model.json", ...] instead of "candidates". The finalizer loads and validates those files in order. This avoids large monolithic JSON writes.

Result schema 1.1 separates ranked candidates from unranked comparison_references. A comparison reference uses the same product/identity/mapping fields plus role="comparison_reference", relationship="patent_holder"|"licensed"|"reference_only"|"unknown", and reference_reason. Its mappings may be empty if only identity is established. Use comparison_reference_paths for separate reference JSON files. Only candidates count in recall and products.csv; references are separately exported as references.csv. Empty candidates with useful references is valid and must not be padded with patent-holder products.
Captured sources live at sources/<source_id>/content.txt, with metadata at sources/<source_id>/meta.json. Source IDs in candidate files are sufficient to construct these paths. read_file can read them directly; grep_files(path="sources") searches all captured sources. grep_files(path=".") safely searches workspace plus sources. A failed root-path lookup does not mean captured source files are unavailable.
