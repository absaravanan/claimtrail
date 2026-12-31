+++
skill_id = "product-discovery"
name = "Product Discovery"
slug = "product-discovery"
summary = "Find named products and technical documentation."
scope_type = "global"
workspace_id = ""
user_id = ""
is_public = false
is_active = true
allowed_agent_ids = ["supervisor", "patent_researcher", "product_researcher", "evidence_analyst"]
default_agent_ids = ["product_researcher"]
[meta]
seeded = true
+++

Start with technical concepts from claims. Use search_web and scrape selected product pages/manuals. Identify seller, model and configuration; don't equate all products of a company. Record citations and exact excerpts. Independently discovered court decisions must be labeled adjudication evidence. Search result summaries are not quotations from product documentation.
Resolve names autonomously from public evidence: distinguish legal seller, trading brand, product family and exact model/version. Search alternative language/name forms found in sources and verify relationships using manufacturer material or the original decision. A family-level decision does not establish that a newly marketed variant is the same accused embodiment. Save verified aliases and their source excerpts in task files; never use evaluator GT or tailor wording to expected answers. Investigate identity gaps before handing off findings, and explicitly retain uncertainty when sources cannot resolve them.

For recall, maintain a compact query-and-lead ledger in your task files. Cover distinct search angles as useful: (1) uncommon combinations of claim mechanisms, (2) plain-language function and commercial category, (3) terminology from manuals and the relevant local language, and (4) company-seeded searches only after those companies appear in independently retrieved sources. Use tools to revise queries after observing results; do not repeat near-identical queries or assume the first product family is the only lead. Preserve query, source IDs, candidate names and rejection reasons so the supervisor can identify unexplored angles with grep.

Pursue multiple independent sellers and product lines when evidence supports them. Extract alternative names and manufacturers from technical documents, competitor comparisons and related-product pages, then verify each lead on its own merits. A narrow exact-name search is useful for confirming a lead but should not replace initial discovery. Search within a promising manufacturer's domain for manuals, datasheets, installation instructions, drawings and model/version tables. Follow relevant links when they can resolve a specific identity or claim-feature question; broad crawling is not a substitute for purposeful retrieval.
