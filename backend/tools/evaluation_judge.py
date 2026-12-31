"""Evaluator-only bounded tools; no network, shell, or unrestricted file access."""
import json
from typing import Annotated
from langchain_core.tools import tool, InjectedToolArg
from langchain.tools import ToolRuntime
from services.evaluation_judge import session, source_text, submit, trace


def _page(text, start_char, char_count):
    start = max(0, start_char)
    end = min(len(text), start + min(10000, max(1, char_count)))
    return {'text': text[start:end], 'next_char_offset': end if end < len(text) else None, 'total_chars': len(text)}


@tool
def judge_read_case(start_char: int = 0, char_count: int = 8000, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Read one bounded page of the prepared publication and same-patent GT rows."""
    s = session(runtime)
    trace(s, 'judge_read_case', start_char=start_char, char_count=char_count)
    return _page(json.dumps(s['case'], indent=2), start_char, char_count)


@tool
def judge_read_source(source_id: str, start_char: int = 0, char_count: int = 8000, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Read a bounded page of one source ID listed in the published result."""
    s = session(runtime)
    text = source_text(s, source_id)
    trace(s, 'judge_read_source', source_id=source_id, start_char=start_char, char_count=char_count)
    return _page(text, start_char, char_count)


@tool
def judge_grep_source(source_id: str, query: str, offset: int = 0, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Find literal text in an allowed captured source; returns 10 bounded line hits."""
    s = session(runtime)
    if not query or len(query) > 500:
        raise ValueError('Supply a literal query of 1–500 characters')
    text = source_text(s, source_id)
    hits = [{'line': i, 'text': line[max(0,line.casefold().find(query.casefold())-200):max(0,line.casefold().find(query.casefold())-200)+700]} for i,line in enumerate(text.splitlines(),1) if query.casefold() in line.casefold()]
    offset = max(0,offset)
    trace(s, 'judge_grep_source', source_id=source_id, query=query, offset=offset)
    return {'hits': hits[offset:offset+10], 'total_hits':len(hits), 'next_offset':offset+10 if offset+10<len(hits) else None}


@tool
def judge_submit(judgment: dict, runtime: Annotated[ToolRuntime, InjectedToolArg] = None):
    """Validate and save identity_matches, complete mapping_judgments, and summary.

    identity_matches: [{candidate_id,gt_row_id,explanation}].
    mapping_judgments: [{candidate_id,claim_id,limitation_id,source_id,
    outcome: supported|unsupported|uncertain,explanation}].
    Matching is one-to-one; every published candidate mapping must be judged.
    """
    return submit(session(runtime), judgment)
