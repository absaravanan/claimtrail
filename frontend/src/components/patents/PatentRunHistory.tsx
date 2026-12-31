import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronLeft, ChevronRight, Loader2, MessageSquare, RefreshCw } from 'lucide-react';
import { listPatentRuns } from '../../api/patentResearch';
import type { PatentRun } from '../../api/patentResearch';

const labels: Record<string, string> = { queued: 'Queued', running: 'Investigating', researching: 'Investigating', reviewing: 'Reviewing', completed: 'Completed', partial: 'Partial', failed: 'Failed', cancelled: 'Cancelled', missing_output: 'No result' };
function dateLabel(value?: string | number) {
  if (!value) return 'Date unavailable';
  const date = new Date(typeof value === 'number' && value < 1e12 ? value * 1000 : value);
  return Number.isNaN(date.getTime()) ? 'Date unavailable' : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export function PatentRunHistory({ currentRunId, refreshKey, isActive }: { currentRunId?: string; refreshKey: string; isActive: boolean }) {
  const [items, setItems] = useState<PatentRun[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const pageSize = 5;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  useEffect(() => {
    let cancelled = false;
    let inFlight = false;
    let shouldPoll = isActive;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const activeStatuses = new Set(['queued', 'pending', 'running', 'processing', 'researching', 'reviewing']);
    setLoading(true);
    const load = async () => {
      if (cancelled || inFlight) return;
      if (timer) clearTimeout(timer);
      inFlight = true;
      try {
        const result = await listPatentRuns(page, pageSize, controller.signal);
        if (cancelled) return;
        const lastPage = Math.max(1, Math.ceil(result.total_count / pageSize));
        setTotal(result.total_count);
        if (page > lastPage) { setPage(lastPage); return; }
        setItems(result.data);
        setError(null);
        shouldPoll = isActive || result.data.some(item => activeStatuses.has(item.status));
      } catch (err) { if (!cancelled) setError(err instanceof Error ? err.message : 'Could not load investigations.'); }
      finally {
        inFlight = false;
        if (!cancelled) {
          setLoading(false);
          if (shouldPoll) timer = setTimeout(() => void load(), 10000);
        }
      }
    };
    const onVisible = () => { if (document.visibilityState === 'visible') void load(); };
    void load();
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      cancelled = true;
      controller.abort();
      if (timer) clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [page, refresh, refreshKey, isActive]);
  return <section aria-labelledby="research-history-title" className="overflow-hidden rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)]">
    <div className="flex items-center justify-between gap-3 px-5 py-4"><div><h2 id="research-history-title" className="font-semibold">Previous investigations</h2><p className="mt-1 text-xs text-[var(--alias-text---icons-secondary)]">Reopen saved results or continue their conversation.</p></div><button type="button" onClick={() => setRefresh(v => v + 1)} aria-label="Refresh investigation history" className="rounded-lg p-2 hover:bg-[var(--alias-surface-subtle)]"><RefreshCw size={16} className={loading ? 'animate-spin' : ''} /></button></div>
    {error ? <div role="alert" className="px-5 pb-4 text-sm text-red-700 dark:text-red-300">{error}<button className="ml-3 underline" onClick={() => setRefresh(v => v + 1)}>Retry</button></div> : loading && !items.length ? <p className="flex items-center gap-2 px-5 pb-4 text-sm"><Loader2 size={14} className="animate-spin" />Loading previous investigations…</p> : !items.length ? <p className="px-5 pb-5 text-sm text-[var(--alias-text---icons-secondary)]">No previous investigations yet. Start one above; its result will stay available here.</p> : <>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="border-y border-[var(--alias-border-subtle)] bg-[var(--alias-surface-subtle)] text-xs text-[var(--alias-text---icons-secondary)]"><tr><th className="px-5 py-2 font-medium">Patent</th><th className="px-3 py-2 font-medium">Started</th><th className="px-3 py-2 font-medium">Status</th><th className="px-3 py-2 font-medium">Products</th><th className="px-5 py-2 font-medium">Open</th></tr></thead><tbody>{items.map(item => <tr key={item.run_id} className={`border-b border-[var(--alias-border-subtle)] last:border-0 ${item.run_id === currentRunId ? 'bg-blue-50/60 dark:bg-blue-950/20' : ''}`}><td className="px-5 py-3"><Link className="font-mono font-medium text-blue-600 underline" to={`/patents/${item.run_id}`}>{item.patent || 'Patent research'}</Link>{item.run_id === currentRunId && <span className="ml-2 rounded bg-[var(--alias-surface-subtle)] px-1.5 py-0.5 text-[10px]">Current</span>}</td><td className="whitespace-nowrap px-3 py-3 text-xs text-[var(--alias-text---icons-secondary)]">{dateLabel(item.started_at ?? item.created_at)}</td><td className="px-3 py-3"><span className={`whitespace-nowrap rounded-full px-2 py-1 text-xs ${item.status === 'failed' ? 'bg-red-50 text-red-700 dark:bg-red-950/30 dark:text-red-300' : item.status === 'partial' ? 'bg-amber-50 text-amber-800 dark:bg-amber-950/30 dark:text-amber-200' : 'bg-[var(--alias-surface-subtle)]'}`}>{labels[item.status] || item.status}</span></td><td className="px-3 py-3">{item.product_count ?? item.candidate_count ?? '—'}</td><td className="px-5 py-3"><div className="flex items-center gap-3"><Link to={`/patents/${item.run_id}`} className="text-blue-600 underline">Results</Link>{item.conversation_id && <Link to={`/chat/${item.conversation_id}`} className="inline-flex items-center gap-1 text-[var(--alias-text---icons-secondary)] underline"><MessageSquare size={12} />Chat</Link>}</div></td></tr>)}</tbody></table></div>
      <div className="flex items-center justify-between gap-3 border-t border-[var(--alias-border-subtle)] px-5 py-3 text-xs"><span>{total} investigations · Page {page} of {pageCount}</span><div className="flex gap-2"><button className="inline-flex items-center gap-1 rounded border border-[var(--alias-border-subtle)] px-2 py-1 disabled:opacity-40" disabled={page <= 1 || loading} onClick={() => setPage(v => v - 1)}><ChevronLeft size={12} />Previous</button><button className="inline-flex items-center gap-1 rounded border border-[var(--alias-border-subtle)] px-2 py-1 disabled:opacity-40" disabled={page >= pageCount || loading} onClick={() => setPage(v => v + 1)}>Next<ChevronRight size={12} /></button></div></div>
    </>}
  </section>;
}
