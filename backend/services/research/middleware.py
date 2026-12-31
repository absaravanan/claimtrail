from __future__ import annotations
import json
import os
import time
import asyncio
import uuid
from langchain.agents.middleware import AgentMiddleware
from services.research.workspace import Workspace, LOCK, atomic


class ResearchTraceMiddleware(AgentMiddleware):
    """Shared parent/child model accounting and trace with hard call/time ceilings."""
    name='ResearchTrace'

    def _workspace(self, runtime):
        ctx=runtime.context
        if not ctx or getattr(ctx,'current_agent_id',None) not in {'supervisor','patent_researcher','product_researcher','evidence_analyst','result_reporter'}:
            return None
        return Workspace(ctx.request_id or ctx.conversation_id,ctx.current_agent_id)

    def _bound_tool_output(self, request, result):
        from services.research.tool_output import bound_tool_output
        runtime = getattr(request, 'runtime', None)
        ws = self._workspace(runtime) if runtime is not None else None
        if not ws or not (ws.root/'manifest.json').exists(): return result
        return bound_tool_output(ws, request.tool_call, result)

    def wrap_tool_call(self, request, handler):
        return self._bound_tool_output(request, handler(request))

    async def awrap_tool_call(self, request, handler):
        return self._bound_tool_output(request, await handler(request))

    def before_model(self,state,runtime):
        ws=self._workspace(runtime)
        if not ws or not (ws.root/'manifest.json').exists(): return None
        with LOCK:
            p=ws.root/'manifest.json';m=json.loads(p.read_text())
            max_calls = m.get('max_model_calls', int(os.getenv('RESEARCH_MAX_MODEL_CALLS','65')))
            max_tokens = m.get('max_tokens', int(os.getenv('RESEARCH_MAX_TOKENS','180000')))
            elapsed = time.time() - m['started']
            if m.get('model_calls',0)>=max_calls or m.get('tokens',0)>=max_tokens:
                raise RuntimeError('Shared research model budget exhausted')
            if time.time()-m['started']>m['max_seconds']+45:
                raise RuntimeError('Research time budget exhausted')
            m['model_calls']=m.get('model_calls',0)+1;atomic(p,json.dumps(m,indent=2))
            near_limit = m.get('finalization_warning') or m.get('tokens',0)>max_tokens*.90 or m['model_calls']>=max_calls*.90 or elapsed>m['max_seconds']*.90
            warned_actors = m.get('finalization_warned_actors', [])
            if near_limit and ws.actor not in warned_actors:
                from langchain_core.messages import HumanMessage
                m['finalization_warning']=True
                m['finalization_warned_actors'] = [*warned_actors, ws.actor]
                atomic(p,json.dumps(m,indent=2))
                return {'messages':[HumanMessage(content='Runtime budget notice: stop new broad research now. Save concise available findings. Supervisor must finalize a partial result using candidate_paths; subagents return their saved findings immediately. Do not pad results.') ]}
        return None

    async def abefore_model(self,state,runtime): return self.before_model(state,runtime)

    def _bounded_request(self, request):
        ws = self._workspace(request.runtime)
        if ws and (ws.root/'manifest.json').exists():
            m = json.loads((ws.root/'manifest.json').read_text())
            if m.get('finalization_warning'):
                allowed = {'read_file','write_file','apply_diff','grep_files','list_files','finalize_results','read_skill','result_reporter'}
                request = request.override(tools=[t for t in request.tools if getattr(t, 'name', None) in allowed])
        return request

    def wrap_model_call(self, request, handler):
        return handler(self._bounded_request(request))

    async def awrap_model_call(self, request, handler):
        ws = self._workspace(request.runtime)
        if not ws or not (ws.root/'manifest.json').exists():
            return await handler(self._bounded_request(request))
        manifest = json.loads((ws.root/'manifest.json').read_text())
        remaining = manifest['max_seconds'] - (time.time() - manifest['started'])
        timeout = min(float(os.getenv('RESEARCH_MODEL_RESPONSE_TIMEOUT_SECONDS', '120')), remaining)
        if timeout <= 0:
            raise RuntimeError('Research wall-clock budget exhausted before model call')
        call_id = str(uuid.uuid4())
        started = time.monotonic()
        ws.event('model_call_started', call_id=call_id, timeout_seconds=timeout,
                 message_count=len(request.messages),
                 estimated_message_tokens=sum(len(str(m.content)) for m in request.messages)//4)
        try:
            response = await asyncio.wait_for(handler(self._bounded_request(request)), timeout=timeout)
            ws.event('model_call_finished', call_id=call_id, elapsed_seconds=time.monotonic()-started)
            return response
        except asyncio.TimeoutError as exc:
            ws.event('model_call_timeout', call_id=call_id, elapsed_seconds=time.monotonic()-started)
            raise RuntimeError(f'Model response exceeded {timeout:.0f}s. Saved findings remain available; recover from files or finalize partial findings.') from exc
        except Exception as exc:
            ws.event('model_call_error', call_id=call_id, elapsed_seconds=time.monotonic()-started, error=str(exc)[:500])
            raise

    def after_model(self,state,runtime):
        ws=self._workspace(runtime)
        if not ws: return None
        message=state['messages'][-1]
        usage=getattr(message,'usage_metadata',None) or {}
        ws.event('model_response',usage=usage,tool_calls=getattr(message,'tool_calls',[]))
        p=ws.root/'manifest.json'
        if p.exists():
            with LOCK:
                m=json.loads(p.read_text());m['tokens']=m.get('tokens',0)+usage.get('total_tokens',0);atomic(p,json.dumps(m,indent=2))
        return None

    async def aafter_model(self,state,runtime): return self.after_model(state,runtime)
