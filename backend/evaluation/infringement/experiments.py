"""One-factor research policies for the same generic harness, not a workflow graph."""
from __future__ import annotations
from copy import deepcopy

BASELINE = {
    'query_generation': 'Derive concise technical queries from the analyzed claim limitations. Use the terminology in the claim as the initial vocabulary.',
    'source_routing': 'Use Exa to discover relevant pages and Firecrawl to retrieve selected product documentation. Treat snippets as leads and cite saved source text.',
    'crawl_policy': 'Use directly returned search-result pages (depth 0). Do not follow links from those pages to other pages in this variant.',
    'mapping_policy': 'Map exact quotations to the shared claim limitation IDs. Distinguish direct support, inference, contradictions and unknowns.',
    'ranking_policy': 'Rank named, specific candidate products by the strength of their evidence; remove exact product duplicates, preserve distinct model variants, and explain the ordering.',
}

VARIANTS = {
    'baseline': {},
    'query-expansion': {'query_generation': 'Expand claim-derived queries with technical synonyms, alternative terminology and independently discovered company-seeded queries. Keep a short file listing query families, their rationale and discovered companies; never use evaluator/ground-truth identities.'},
    'patent-signal': {'query_generation': 'Keep claim-derived technical searches and add a complementary patent-signal search path. Search the exact publication number and its public number/title variants; investigate independently retrieved citation, assignee and classification signals for candidate companies. Search public disputes and decisions using the patent number and independently found parties, including local-language terms where useful. These are identity leads, not proof of a product implementing a claim. Verify the named product, seller and version using captured sources, and distinguish technical documentation from adjudication evidence. Save each query, originating patent signal, discovered company/product, source IDs and unresolved identity questions in a task-file ledger. Fuse the two search paths without duplicating product variants. Never read evaluator files, expected product lists or ground-truth labels; a public decision found independently is allowed but must be explicitly labeled.'},
    'source-routing': {'source_routing': 'Route discovery toward manufacturers, product manuals, technical datasheets, standards with a verified product/version connection, and primary patent records. Use Exa for discovery and Firecrawl for selected originals. Fuse findings by canonical URL and exact product model; distinguish independent sources from syndicated copies. Prefer first-party technical evidence over reseller or court-summary assertions, and save a source-selection/provenance rationale.'},
    'crawl-depth': {'crawl_policy': 'Permit up to depth 2 from an initial search-result page: follow relevant product-specific manual, datasheet, specification or support links when they can resolve a missing claim limitation. Skip generic navigation, unrelated marketing and already-captured canonical pages. Save the parent URL, depth, selection reason and resolved gap for each followed page. Stay within the same total retrieval/time budget as baseline.'},
    'mapping-review': {'mapping_policy': 'Before reporting, explicitly review every candidate mapping against the exact shared claim text: quotation fidelity, correct limitation ID, product/version applicability, contradictory evidence and missing limitations. Use the evidence analyst when useful. Save a concise review file. Downgrade inference to unknown where the source cannot establish the feature; a mention of the same technology is not proof of implementation. Model remains Opus 5.5.'},
    'ranking-review': {'ranking_policy': 'Review ranking and dedup explicitly before reporting. Resolve seller/product aliases using source-backed identity; merge only the same model/configuration, not a company or product family. Rank using named product identity, supported limitation coverage, source specificity, independent corroboration, contradiction severity and unresolved gaps. Penalize generic standards/library-only and weak inferred matches. Save the ranking factors and merge decisions; do not pad the top ten.'},
}

SUITE_VARIANTS = tuple(VARIANTS)


def experiment_config(name: str) -> dict:
    if name == 'combined':
        policies = deepcopy(BASELINE)
        for changes in VARIANTS.values(): policies.update(changes)
        return {'name':name,'changed_lever':'all','policies':policies,'model':'claude-opus-5-5'}
    if name not in VARIANTS:
        raise ValueError(f'Unknown experiment {name}; choose from {", ".join(SUITE_VARIANTS)}')
    policies = deepcopy(BASELINE)
    policies.update(VARIANTS[name])
    return {'name':name,'changed_lever':next(iter(VARIANTS[name]),'none'),'policies':policies,'model':'claude-opus-5-5'}


def experiment_prompt(patent: str, name: str) -> str:
    config = experiment_config(name)
    policies = '\n'.join(f'- {key}: {value}' for key,value in config['policies'].items())
    return (f'Research candidate products for patent {patent}.\n'
            f'Apply this research policy within the configured shared budget:\n{policies}\n'
            'Choose your own decomposition and delegation. Persist concise findings using the file tools. '
            'Produce a ranked structured result and call finalize_results. Keep unresolved limitations explicit; '
            'finalize a partial report when necessary. Ground truth is unavailable to discovery and must not be requested.')
