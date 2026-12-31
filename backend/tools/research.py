"""Claimtrail-registered research tools; all durable analysis is run-scoped."""
from __future__ import annotations

import json
import os
import re
import uuid
from typing import Annotated
import httpx
from langchain_core.tools import tool, InjectedToolArg, InjectedToolCallId
from langchain.tools import ToolRuntime
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command
from services.research.workspace import Workspace
from services.research.results import finalize


def workspace(runtime):
    ctx = runtime.context
    return Workspace(ctx.request_id or ctx.conversation_id, getattr(ctx, 'current_agent_id', 'supervisor') or 'supervisor')


@tool
def research_start(patent: str, runtime: Annotated[ToolRuntime, InjectedToolArg]):
    """Start this request's isolated research workspace for an exact patent publication."""
    ws = workspace(runtime)
    result = ws.start(patent)
    result = dict(result)
    result['required_skill'] = 'Read research-workspace BEFORE writing claims or results. It defines the exact JSON contract. Read current file hash before replacement.'
    result['result_schema'] = {'patent': patent, 'status': 'partial', 'summary': 'summary', 'candidates': [{'candidate_id':'model-slug', 'company':'seller', 'product':'model', 'identity_source_ids':['source-id'], 'mappings':[{'claim_id':'1','limitation_id':'1.a','source_id':'source-id','excerpt':'exact captured quotation','support':'direct','explanation':'why this maps'}], 'rationale':'rank reason','gaps':['unknown limitations']}]}
    result['result_schema']['comparison_references'] = []
    result['reference_policy'] = 'Rank only accused-product candidates. Put patent-holder, licensed, and explicitly reference-only products in comparison_references (same shape, role=comparison_reference, relationship=patent_holder/licensed/reference_only, reference_reason). References have no rank and do not count in eval.'
    result['source_file_template'] = 'sources/<source_id>/content.txt; metadata: sources/<source_id>/meta.json. Read these captured files directly. grep_files(path="sources") searches source text.'
    result['claims_schema'] = {'patent':patent,'claims':[{'claim_id':'1','text':'exact claim text','source_id':'source-id','dependencies':[],'limitations':[{'limitation_id':'1.a','text':'exact substring'}]}]}
    result['writable_directory'] = 'workspace' if ws.actor == 'supervisor' else f'workspace/tasks/{ws.actor}'
    return result


@tool
def read_file(path: str, start_line: int = 1, line_count: int = 100, runtime: Annotated[ToolRuntime, InjectedToolArg] = None, start_char: int | None = None, char_count: int = 6000):
    """Read a bounded run-relative file page and its hash.

    Line mode is the default. To continue without losing long-line tails, pass
    next_char_offset as start_char; character mode returns raw text (no numbers).
    char_count is capped by the shared output budget. Use sha256 to detect changes.
    """
    return workspace(runtime).read(path, start_line, line_count, start_char, char_count)


@tool
def write_file(path: str, text: str, expected_hash: str | None = None, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Create analysis Markdown/JSON; replacing a file requires its current hash. Subagents write workspace/tasks/<agent_id>/."""
    return workspace(runtime).write(path, text, expected_hash)


@tool
def apply_diff(path: str, old_text: str, new_text: str, expected_hash: str, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Apply one exact-match replacement to an analysis file, returning a unified diff. Read first."""
    return workspace(runtime).edit(path, old_text, new_text, expected_hash)


@tool
def grep_files(pattern: str, path: str = 'workspace', runtime: Annotated[ToolRuntime, InjectedToolArg] = None, offset: int = 0):
    """Bounded literal grep with path/line hits. Continue with offset=next_offset
    over unchanged files. Prefer narrow paths; read_file retrieves clipped lines.
    """
    return workspace(runtime).search(pattern, path, offset)


@tool
def list_files(path: str = 'workspace', runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """List research files beneath a run-relative directory."""
    ws = workspace(runtime)
    roots = [ws.root/'workspace', ws.root/'sources', ws.root/'tool_outputs'] if path in {'.', ''} else [ws.path(path)]
    return [str(p.relative_to(ws.root)) for root in roots for p in root.rglob('*') if p.is_file() and not p.is_symlink()][:250]


@tool
async def search_web(query: str, limit: int = 5, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Search Exa; save returned text as sources and return bounded previews. Search snippets are leads, not proof."""
    ws = workspace(runtime)
    ws.reserve_request()
    async with httpx.AsyncClient(timeout=35) as client:
        response = await client.post('https://api.exa.ai/search', headers={'x-api-key': os.getenv('EXA_API_KEY') or os.getenv('Exa', '')}, json={'query': query, 'type': 'auto', 'numResults': min(max(limit,1),8), 'contents': {'text': {'maxCharacters': 18000}}})
        response.raise_for_status()
    results = []
    for r in response.json().get('results', []):
        source = ws.capture(r['url'], r.get('text') or '\n'.join(r.get('highlights', [])), provider='exa', query=query, title=r.get('title'), truncated=True)
        results.append(source)
    ws.event('search', query=query, source_ids=[x['source_id'] for x in results])
    return results


@tool
async def scrape_page(url: str, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Fetch a selected public page or PDF through Firecrawl and persist its text."""
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.hostname in {'localhost','127.0.0.1','::1'}:
        raise ValueError('Public HTTP(S) URL required')
    ws = workspace(runtime)
    ws.reserve_request()
    async with httpx.AsyncClient(timeout=70) as client:
        response = await client.post('https://api.firecrawl.dev/v2/scrape', headers={'Authorization': 'Bearer ' + (os.getenv('FIRECRAWL_API_KEY') or os.getenv('Firecrawl',''))}, json={'url': url, 'formats': ['markdown'], 'onlyMainContent': True})
        response.raise_for_status()
    data = response.json()
    if not data.get('success') or not data.get('data',{}).get('markdown'):
        raise ValueError('Source extraction unavailable: ' + str(data.get('error', 'empty content')))
    content = data['data']['markdown']
    return ws.capture(url, content[:400000], provider='firecrawl', truncated=len(content)>400000)


@tool
async def fetch_patent(patent: str, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Fetch the exact EP/US/WO patent publication from Google Patents via extraction. Verify claims in saved source."""
    patent = re.sub(r'[\s-]', '', patent.upper())
    if not re.fullmatch(r'(EP|US|WO)\d{5,15}[AB]\d?', patent):
        raise ValueError('Exact patent publication ID required')
    result = await scrape_page.coroutine(f'https://patents.google.com/patent/{patent}/en', runtime=runtime)
    lines = workspace(runtime).path(result['path']).read_text().splitlines()
    locations = [i for i, line in enumerate(lines, 1) if re.match(r'^#{1,6}\s+Claims\b', line, re.I)]
    result['claims_start_lines'] = locations
    if locations:
        result['claims_preview'] = '\n'.join(lines[locations[0]-1:locations[0]+8])[:9000]
    return result


@tool
def finalize_results(path: str, tool_call_id: Annotated[str, InjectedToolCallId], runtime: Annotated[ToolRuntime, InjectedToolArg]):
    """Validate result JSON and claim/source excerpts, persist immutable report, and display it using dynamic_form without interrupting."""
    ws = workspace(runtime)
    try:
        result = finalize(ws, json.loads(ws.path(path).read_text()))
    except Exception as exc:
        return 'Validation failed: ' + str(exc)[:3000] + '\nRead research-workspace for the exact schemas; read_file to get the current hash before repair. Then retry finalize_results.'
    component = {'id': str(uuid.uuid4()), 'name': 'dynamic_form', 'props': {'mode': 'display', 'title': 'Patent research results', 'description': result['markdown'], 'fields': []}}
    ws.event('result_displayed', revision=result['revision'])
    return Command(update={'messages': [ToolMessage(content=json.dumps({k:v for k,v in result.items() if k != 'markdown'}), tool_call_id=tool_call_id, additional_kwargs={'ui_components': component})]})


TOOL_NAMES = ['research_start', 'read_file', 'write_file', 'apply_diff', 'grep_files', 'list_files', 'search_web', 'scrape_page', 'fetch_patent', 'finalize_results']
