import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { apiFetch, withRbacHeaders } from '../../api/client';

type Identity = { candidate_id: string; gt_row_id: string; explanation: string };
type Mapping = { candidate_id: string; claim_id: string; limitation_id: string; source_id: string; outcome: string; explanation: string };
type Judgment = { summary?: string; identity_matches?: Identity[]; mapping_judgments?: Mapping[]; candidate_ranks?: Record<string, number>; provenance?: { run_id?: string; revision?: string }; metrics?: { missed_positive_gt_ids?: string[]; negative_gt_hits?: Identity[] } };
const natural = (left: string, right: string) => left.localeCompare(right, undefined, { numeric: true });

export function JudgeDecisions({ url }: { url: string }) {
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<Judgment | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    let disposed = false;
    setError(null); setResult(null);
    void (async () => {
      try {
        const path = new URL(url, window.location.origin).pathname;
        const index = path.indexOf('/research/evaluations/');
        if (index < 0) throw new Error('Judge report URL is not a research artifact.');
        const response = await apiFetch(path.slice(index), { signal: controller.signal, headers: withRbacHeaders() });
        if (!response.ok) throw new Error(`Could not load judge decisions (${response.status}).`);
        const data = await response.json();
        if (!disposed) setResult(data);
      } catch (err) { if (!disposed) setError(err instanceof Error ? err.message : 'Could not load judge decisions.'); }
    })();
    return () => { disposed = true; controller.abort(); };
  }, [open, url, retry]);
  const rank = (id: string) => result?.candidate_ranks?.[id] ?? Number.MAX_SAFE_INTEGER;
  const compare = (a: { candidate_id: string }, b: { candidate_id: string }) => rank(a.candidate_id) - rank(b.candidate_id) || natural(a.candidate_id, b.candidate_id);
  const identities = [...(result?.identity_matches || [])].sort(compare);
  const mappings = [...(result?.mapping_judgments || [])].sort((a, b) => compare(a, b) || natural(a.claim_id, b.claim_id) || natural(a.limitation_id, b.limitation_id) || natural(a.source_id, b.source_id));
  const candidate = (id: string) => `${result?.candidate_ranks?.[id] != null ? `#${result.candidate_ranks[id]} · ` : ''}${id}`;
  return <details className="mt-3 text-sm" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer font-medium">Inspect judge identity and evidence decisions</summary>
    {open && <div className="mt-3 space-y-4">
      {error && <p role="alert">{error} <button className="underline" onClick={() => setRetry(value => value + 1)}>Retry</button></p>}
      {!result && !error && <p className="flex gap-2"><Loader2 size={15} className="animate-spin" />Loading decisions…</p>}
      {result && <>
        {result.summary && <p className="whitespace-pre-wrap">{result.summary}</p>}
        {result.provenance && <p className="break-all text-xs">Research run: {result.provenance.run_id || '—'} · Revision: {result.provenance.revision || '—'}</p>}
        <section><h4 className="font-medium">Product identity matches ({identities.length})</h4>{identities.length ? <ol className="mt-2 space-y-2">{identities.map(match => <li key={`${match.candidate_id}:${match.gt_row_id}`} className="rounded border border-[var(--alias-border-subtle)] p-3"><p className="break-words font-medium">{candidate(match.candidate_id)} → GT {match.gt_row_id}</p><p className="mt-1">{match.explanation}</p></li>)}</ol> : <p className="mt-1">No product identities matched ground truth.</p>}</section>
        <section><h4 className="font-medium">Evidence mappings ({mappings.length})</h4><p className="mt-1 text-xs">Ordered by {result.candidate_ranks ? 'candidate rank' : 'candidate ID'}, claim, limitation and source.</p>{mappings.map((mapping, index) => <details key={`${mapping.candidate_id}:${mapping.claim_id}:${mapping.limitation_id}:${mapping.source_id}:${index}`} className="mt-2 rounded border border-[var(--alias-border-subtle)] p-3"><summary className="cursor-pointer break-words"><strong>{mapping.outcome.replaceAll('_', ' ')}</strong> · {candidate(mapping.candidate_id)} · Claim {mapping.claim_id} / {mapping.limitation_id}</summary><p className="mt-2 whitespace-pre-wrap">{mapping.explanation}</p><p className="mt-2 break-all text-xs">Source ID: {mapping.source_id}</p></details>)}{!mappings.length && <p className="mt-1">No published mappings to judge.</p>}</section>
        <p>Missed positive ground truth: {result.metrics?.missed_positive_gt_ids?.join(', ') || 'None recorded'}</p>
        {!!result.metrics?.negative_gt_hits?.length && <p>Known-negative identity matches: {result.metrics.negative_gt_hits.map(hit => `${hit.candidate_id} → ${hit.gt_row_id}`).join('; ')}</p>}
      </>}
    </div>}
  </details>;
}
