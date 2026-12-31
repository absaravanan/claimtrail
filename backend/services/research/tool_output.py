"""Bound research tool messages while retaining full immutable output on disk."""
from __future__ import annotations

import json
from dataclasses import replace
from langchain_core.messages import ToolMessage
from langgraph.types import Command
from services.research.workspace import output_char_budget


def bound_tool_output(ws, tool_call, result):
    if isinstance(result, Command):
        # Keep routing, state mutations and UI metadata exactly as supplied.
        if isinstance(result.update, dict) and isinstance(result.update.get('messages'), list):
            return replace(result, update={**result.update, 'messages': [
                bound_tool_output(ws, tool_call, message) for message in result.update['messages']]})
        return result
    if not isinstance(result, ToolMessage): return result
    content = result.content
    if isinstance(content, str):
        raw = content
    elif isinstance(content, list) and all(isinstance(x, str) or
            (isinstance(x, dict) and x.get('type') == 'text') for x in content):
        raw = json.dumps(content, ensure_ascii=False)
    else:
        # Images/audio/tool protocol blocks must retain their native semantics.
        return result
    budget = output_char_budget()
    if (len(content) if isinstance(content, str) else len(json.dumps(content))) <= budget: return result
    stored = ws.capture_tool_output(tool_call.get('name'), result.tool_call_id, raw)
    envelope = dict(spilled=True, **stored, estimated_tokens=(len(raw)+3)//4,
                    token_estimate='characters/4; not tokenizer-exact',
                    preview=raw[:500], status=result.status,
                    read_hint='Use read_file(path, start_char=0); continue with next_char_offset. This artifact is tool output, not primary source evidence.')
    # Keep small control fields available without requiring another read.
    try: decoded = json.loads(raw)
    except (ValueError, TypeError): decoded = None
    keys = ('status', 'error', 'run_id', 'request_id', 'conversation_id', 'source_id',
            'path', 'revision', 'sha256', 'next_offset', 'truncated', 'writable_directory')
    if isinstance(decoded, dict):
        controls = {}
        for key in keys:
            if key in decoded:
                candidate = {**controls, key: decoded[key]}
                if len(json.dumps(candidate)) <= min(1500, budget//4): controls = candidate
        if controls: envelope['control'] = controls
    while len(json.dumps(envelope)) > budget and envelope['preview']:
        envelope['preview'] = envelope['preview'][:len(envelope['preview'])//2]
    return result.model_copy(update={'content': json.dumps(envelope)})
