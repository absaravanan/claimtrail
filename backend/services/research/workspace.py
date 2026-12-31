from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

LOCK = threading.RLock()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def atomic(path: Path, data: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(data)
    temp.replace(path)


def output_char_budget():
    """Configured estimated token limit; chars/4 is an estimate, not a tokenizer."""
    return max(512, int(os.getenv('RESEARCH_TOOL_OUTPUT_TOKEN_LIMIT', '2000'))) * 4


class Workspace:
    def __init__(self, run_id: str, actor: str = 'supervisor'):
        if not re.fullmatch(r'[\w-]{1,100}', run_id) or not re.fullmatch(r'[\w-]{1,100}', actor):
            raise ValueError('Invalid run or actor ID')
        self.run_id, self.actor = run_id, actor
        self.root = Path(os.environ.get('RESEARCH_ROOT', str(Path(__file__).resolve().parents[3] / 'runs'))).resolve() / run_id
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, name: str, write=False) -> Path:
        p = (self.root / name).resolve()
        if not p.is_relative_to(self.root) or p == self.root:
            raise ValueError('Path outside research workspace')
        rel = p.relative_to(self.root).parts
        if write:
            allowed = ('workspace',) if self.actor == 'supervisor' else ('workspace', 'tasks', self.actor)
            if rel[:len(allowed)] != allowed:
                raise ValueError('Write outside assigned analysis directory')
        elif rel[0] not in {'workspace', 'sources', 'snapshots', 'tool_outputs', 'manifest.json'}:
            raise ValueError('Not a readable research artifact')
        return p

    def event(self, kind: str, **payload):
        with LOCK:
            with (self.root / 'trace.jsonl').open('a') as f:
                f.write(json.dumps(dict(time=time.time(), actor=self.actor, event=kind, **payload), default=str) + '\n')

    def start(self, patent: str):
        patent = re.sub(r'[\s-]', '', patent.upper())
        if not re.fullmatch(r'(EP|US|WO)\d{5,15}[AB]\d?', patent):
            raise ValueError('Supply the exact publication, e.g. US7654321B2')
        with LOCK:
            p = self.root / 'manifest.json'
            if p.exists():
                m = json.loads(p.read_text())
                if m['patent'] != patent:
                    raise ValueError('This run is already bound to a different patent')
                return m
            m = dict(run_id=self.run_id, patent=patent, started=time.time(), status='running', requests=0,
                     max_requests=int(os.getenv('RESEARCH_MAX_REQUESTS', '35')), max_seconds=int(os.getenv('RESEARCH_MAX_SECONDS', '360')),
                     max_tokens=int(os.getenv('RESEARCH_MAX_TOKENS', '180000')),
                     max_model_calls=int(os.getenv('RESEARCH_MAX_MODEL_CALLS', '65')),
                     tool_output_token_limit=int(os.getenv('RESEARCH_TOOL_OUTPUT_TOKEN_LIMIT', '2000')),
                     experiment=os.getenv('RESEARCH_EXPERIMENT', 'baseline'), model=os.getenv('DEFAULT_MODEL'))
            atomic(p, json.dumps(m, indent=2))
            atomic(self.root / 'workspace/index.md', f'# {patent}\n\nResearch findings and open questions.\n')
            self.event('run_started', patent=patent)
            return m

    def reserve_request(self):
        with LOCK:
            p = self.root / 'manifest.json'
            m = json.loads(p.read_text())
            if m['requests'] >= m['max_requests'] or time.time() - m['started'] > m['max_seconds']:
                raise ValueError('Research budget exhausted. Finalize available findings with status partial.')
            m['requests'] += 1
            atomic(p, json.dumps(m, indent=2))

    def capture_tool_output(self, tool_name, tool_call_id, text):
        # Server-owned immutable artifacts are readable, never writable by agents.
        sha = digest(text)
        path = f'tool_outputs/{sha}/content.txt'
        with LOCK:
            target = self.path(path)
            if not target.exists():
                atomic(target, text)
                atomic(target.with_name('meta.json'), json.dumps(dict(
                    sha256=sha, tool=tool_name, tool_call_id=tool_call_id,
                    actor=self.actor, characters=len(text), captured_at=time.time())))
        self.event('tool_output_spilled', tool=tool_name, tool_call_id=tool_call_id,
                   path=path, sha256=sha, characters=len(text))
        return dict(path=path, sha256=sha, characters=len(text))

    def read(self, path: str, start: int = 1, count: int = 120,
             start_char: int | None = None, char_count: int = 6000):
        text = self.path(path).read_text()
        lines = text.splitlines(keepends=True)
        start = max(1, start)
        if start_char is None:
            offset = sum(map(len, lines[:start-1]))
            end = offset + sum(map(len, lines[start-1:start-1+min(max(count, 1), 250)]))
        else:
            offset = min(max(0, start_char), len(text))
            end = min(len(text), offset + min(max(1, char_count), output_char_budget()))
        def page(stop):
            chunk = text[offset:stop]
            rendered = ('\n'.join(f'{start+i}: {line}' for i, line in enumerate(chunk.splitlines()))
                        if start_char is None else chunk)
            return dict(path=path, sha256=digest(text), total_lines=len(lines),
                        total_characters=len(text), start_char=offset, text=rendered,
                        truncated=stop < len(text), next_char_offset=stop if stop < len(text) else None)
        # Include JSON escaping and metadata in the aggregate response budget.
        lo, hi = offset, end
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if len(json.dumps(page(mid))) <= output_char_budget(): lo = mid
            else: hi = mid - 1
        result = page(lo)
        if len(json.dumps(result)) > output_char_budget() or (lo == offset and end > offset):
            raise ValueError('File metadata exceeds read budget; use a shorter relative path')
        self.event('file_read', path=path, start_char=offset, end_char=lo)
        return result

    def write(self, path: str, text: str, expected_hash: str | None = None):
        if len(text) > 250000:
            raise ValueError('File exceeds 250k characters')
        with LOCK:
            p = self.path(path, write=True)
            before = p.read_text() if p.exists() else None
            if before is not None and digest(before) != expected_hash:
                raise ValueError('Existing file requires its current expected_hash; read again before editing')
            atomic(p, text)
            self.event('file_written', path=path, before_hash=digest(before) if before is not None else None, after_hash=digest(text))
            return dict(path=path, sha256=digest(text))

    def edit(self, path: str, old: str, new: str, expected_hash: str):
        import difflib
        with LOCK:
            text = self.path(path, write=True).read_text()
            if not old or text.count(old) != 1:
                raise ValueError('old_text must match exactly once')
            after = text.replace(old, new, 1)
            result = self.write(path, after, expected_hash)
            result['diff'] = '\n'.join(difflib.unified_diff(text.splitlines(), after.splitlines(), fromfile=path, tofile=path))
            self.event('file_diff', **result)
            return result

    def search(self, pattern: str, path: str = 'workspace', offset: int = 0):
        # Literal grep, stable ordering and bounded aggregate serialized pages.
        hits, skipped = [], 0
        offset = max(0, offset)
        def page(more=False):
            return dict(hits=hits, truncated=more, offset=offset,
                        next_offset=offset + len(hits) if more else None)
        if path in {'.', ''}:
            files = sorted(p for directory in ('workspace', 'sources', 'tool_outputs')
                           for p in (self.root/directory).rglob('*'))
        else:
            target = self.path(path)
            files = [target] if target.is_file() else sorted(target.rglob('*'))
        for p in files:
            if not p.is_file(): continue
            safe = self.path(str(p.relative_to(self.root)))
            for i, line in enumerate(safe.read_text(errors='replace').splitlines(), 1):
                if pattern.casefold() not in line.casefold(): continue
                if skipped < offset:
                    skipped += 1
                    continue
                if len(hits) >= 80: return page(True)
                hit = dict(path=str(p.relative_to(self.root)), line=i, text=line[:1000])
                if len(line) > 1000: hit['text_truncated'] = True
                hits.append(hit)
                if max(len(json.dumps(page(True))), len(json.dumps(page()))) > output_char_budget():
                    hits.pop()
                    if not hits: raise ValueError('Matching path/line exceeds grep budget; use read_file')
                    return page(True)
        return page()

    def capture(self, url: str, text: str, **metadata):
        if urlparse(url).scheme not in {'http', 'https'}:
            raise ValueError('Invalid source URL')
        sid = digest(url + '\n' + text)[:20]
        with LOCK:
            root = self.root / 'sources' / sid
            if not root.exists():
                atomic(root / 'content.txt', text)
                atomic(root / 'meta.json', json.dumps(dict(source_id=sid, url=url, captured_at=time.time(), sha256=digest(text), **metadata), indent=2))
        self.event('source_captured', source_id=sid, url=url)
        return dict(source_id=sid, path=f'sources/{sid}/content.txt', preview=text[:500], characters=len(text))
