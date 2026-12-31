import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowRight, Download, Loader2, MessageSquare, RefreshCw, Search } from 'lucide-react';
import { downloadBlob, downloadResearchExport, getPatentRun, startPatentResearch, startPatentEvaluation } from '../../api/patentResearch';
import type { PatentRun } from '../../api/patentResearch';
import { PatentRunHistory } from './PatentRunHistory';
import { PatentResults } from './PatentResults';
import { PatentEvaluationStatus } from './PatentEvaluationStatus';

const terminal = new Set(['completed', 'partial', 'failed', 'cancelled', 'missing_output']);
const button = 'inline-flex items-center justify-center gap-2 rounded-lg border border-[var(--alias-border-subtle)] px-3 py-2 text-sm font-medium transition-colors hover:bg-[var(--alias-surface-subtle)] disabled:cursor-not-allowed disabled:opacity-50';
const statusLabels: Record<string, string> = { queued: 'Queued', running: 'Investigating', researching: 'Investigating', reviewing: 'Reviewing evidence', completed: 'Completed', partial: 'Partial findings', failed: 'Investigation failed', cancelled: 'Cancelled', missing_output: 'No published result' };

export function PatentWorkbench() {
  const { runId } = useParams();
  const navigate = useNavigate();
  const [patent, setPatent] = useState('');
  const [run, setRun] = useState<PatentRun | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<Set<string>>(new Set());
  const [exportError, setExportError] = useState<{ runId: string; message: string } | null>(null);
  const [evaluatingRun, setEvaluatingRun] = useState<string | null>(null);
  const [evaluationError, setEvaluationError] = useState<{ runId: string; message: string } | null>(null);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    setRun(null); setError(null);
    if (!runId) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const next = await getPatentRun(runId, controller.signal);
        if (disposed) return;
        setRun(next); setError(null);
        if (next.patent) setPatent(next.patent);
        if (!terminal.has(next.status) || ['queued', 'running'].includes(next.evaluation?.status || '')) timer = setTimeout(poll, 2500);
      } catch (err) {
        if (!disposed) {
          setError(err instanceof Error ? err.message : 'Could not load this investigation.');
          timer = setTimeout(poll, 6000);
        }
      }
    };
    void poll();
    return () => { disposed = true; controller.abort(); if (timer) clearTimeout(timer); };
  }, [runId, refresh]);

  const active = !!runId && (!run || !terminal.has(run.status));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const normalized = patent.toUpperCase().replace(/[\s-]/g, '');
    if (!/^(EP|US|WO)\d{5,15}[AB]\d?$/.test(normalized)) {
      setError('Enter an exact EP, US or WO publication, including its suffix—for example US7654321B2.'); return;
    }
    setError(null); setSubmitting(true);
    try {
      const created = await startPatentResearch(normalized);
      setRun(created); navigate(`/patents/${encodeURIComponent(created.run_id)}`);
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not start research.'); }
    finally { setSubmitting(false); }
  };
  const evaluate = async () => {
    if (!runId || !run?.result || active || run.evaluation || evaluatingRun === runId) return;
    const selectedRunId = runId;
    setEvaluatingRun(selectedRunId); setEvaluationError(null);
    try {
      const evaluation = await startPatentEvaluation(selectedRunId);
      setRun(current => current?.run_id === selectedRunId ? { ...current, evaluation } : current);
      setRefresh(value => value + 1);
    } catch (err) {
      setEvaluationError({ runId: selectedRunId, message: err instanceof Error ? err.message : 'Could not start evaluation.' });
    } finally { setEvaluatingRun(current => current === selectedRunId ? null : current); }
  };
  const exportFile = async (name: 'results.json' | 'products.csv' | 'evidence.csv') => {
    if (!runId) return;
    const key = `${runId}:${name}`;
    if (exporting.has(key)) return;
    setExportError(null);
    setExporting(current => new Set(current).add(key));
    try {
      if (name === 'results.json') {
        // Paint the pending state before serializing a potentially large result.
        await new Promise<void>(resolve => requestAnimationFrame(() => setTimeout(resolve, 0)));
        downloadBlob(new Blob([JSON.stringify(run?.result, null, 2)], { type: 'application/json' }), `${run?.result?.patent || 'patent'}-results.json`);
      } else {
        await downloadResearchExport(runId, name);
      }
    } catch (err) {
      setExportError({ runId, message: err instanceof Error ? err.message : 'Export failed. Please try again.' });
    } finally {
      setExporting(current => { const next = new Set(current); next.delete(key); return next; });
    }
  };

  return <main className="min-h-0 flex-1 overflow-y-auto themed-scrollbar">
    <div className="mx-auto max-w-5xl space-y-6 px-5 py-8 sm:px-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div><p className="mb-2 text-xs font-semibold uppercase tracking-widest text-[var(--alias-text---icons-secondary)]">Patent research</p><h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">From patent claims to product evidence</h1><p className="mt-3 max-w-2xl text-sm leading-6 text-[var(--alias-text---icons-secondary)]">Enter a patent publication to find ranked candidate products, inspect their sources, and review evidence against the patent’s claim limitations.</p></div>
        <Link to="/" className={button}><MessageSquare size={16} />Chat</Link>
      </header>
      <form onSubmit={submit} className="rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-5">
        <label htmlFor="patent-publication" className="mb-2 block text-sm font-semibold">Patent publication number</label>
        <div className="flex flex-col gap-3 sm:flex-row">
          <input id="patent-publication" value={patent} onChange={e => setPatent(e.target.value)} placeholder="US7654321B2" autoComplete="off" spellCheck={false} disabled={submitting || active} className="min-w-0 flex-1 rounded-lg border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-canvas)] px-4 py-3 font-mono text-base outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-60" />
          <button type="submit" disabled={submitting || active || !patent.trim()} className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50">{submitting ? <Loader2 className="animate-spin" size={16} /> : <Search size={16} />}Investigate patent</button>
        </div>
        <p className="mt-3 text-xs text-[var(--alias-text---icons-secondary)]">Use the complete publication identifier, including A1, B1 or B2. Research uses the same agent harness as chat.</p>
        {runId && <Link to="/patents" onClick={() => setPatent('')} className="mt-3 inline-flex items-center gap-1 text-sm text-blue-600 underline">Start another investigation<ArrowRight size={14} /></Link>}
      </form>
      <PatentRunHistory currentRunId={runId} refreshKey={`${runId || ""}:${run?.status || ""}:${refresh}`} isActive={active} />
      {error && <div role="alert" className="flex items-start justify-between gap-4 rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-950 dark:bg-red-950/30 dark:text-red-100"><p>{error}</p>{runId && <button className="shrink-0 underline" onClick={() => setRefresh(v => v + 1)}>Retry</button>}</div>}
      {runId && <section aria-live="polite" className="rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-3">{active && <Loader2 size={18} className="animate-spin text-blue-600" />}<h2 className="font-semibold">{run ? statusLabels[run.status] || run.status : 'Loading investigation'}</h2>{run?.patent && <span className="font-mono text-sm">{run.patent}</span>}</div><div className="flex flex-wrap gap-2"><button onClick={() => setRefresh(v => v + 1)} className={button}><RefreshCw size={14} />Refresh</button>{run?.conversation_id && <Link to={`/chat/${run.conversation_id}`} className={button}><MessageSquare size={14} />Open in chat</Link>}</div></div>
        <p className="mt-3 break-all font-mono text-xs text-[var(--alias-text---icons-secondary)]">Run {runId}{run?.revision ? ` · Revision ${run.revision}` : ''}</p>
        {(run?.result?.status === 'partial' || run?.status === 'partial') && <p className="mt-3 text-sm text-amber-700 dark:text-amber-300">{active ? 'Evidence collection is still in progress. Current findings retain their documented gaps.' : 'Research completed with evidence gaps. The report records unresolved limitations explicitly; these are not manual tasks awaiting completion.'}</p>}
        {run?.error && <p className="mt-3 text-sm text-red-700 dark:text-red-300">{run.error}</p>}
        {run?.status === 'failed' && !run.error && <p className="mt-3 text-sm">The investigation did not finish successfully. Open its chat to inspect the failure.</p>}
        {!!run?.activity?.length && <details className="mt-4 border-t border-[var(--alias-border-subtle)] pt-3"><summary className="cursor-pointer text-sm font-medium">Agent activity ({run.activity.length} events)</summary><ol className="mt-3 max-h-72 space-y-2 overflow-y-auto text-xs">{run.activity.map((entry, i) => <li key={i} className="rounded bg-[var(--alias-surface-subtle)] p-2"><span className="font-semibold">{entry.actor || 'Research agent'}</span> · {entry.message || entry.event || 'Activity'}{entry.tool ? ` · ${entry.tool}` : ''}{entry.path ? ` · ${entry.path}` : ''}</li>)}</ol></details>}
      </section>}
      {run?.result && !active && !run.evaluation && <section className="rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] p-5">
        <h2 className="font-semibold">Evaluation judge</h2>
        <p className="mt-2 text-sm text-[var(--alias-text---icons-secondary)]">Once started, scoring and judge review run automatically against this saved result. Research is not rerun.</p>
        <button className={`${button} mt-3`} disabled={evaluatingRun === runId} aria-busy={evaluatingRun === runId} onClick={() => void evaluate()}>{evaluatingRun === runId && <Loader2 size={15} className="animate-spin" />}{evaluatingRun === runId ? 'Starting evaluation…' : 'Run evaluation'}</button>
        {evaluationError?.runId === runId && <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-300">{evaluationError?.message}</p>}
      </section>}
      {run?.evaluation && <PatentEvaluationStatus evaluation={run.evaluation} />}
      {run?.result && <>
        <div className="flex flex-wrap items-center gap-2">
          <span className="mr-2 text-sm font-medium">Export results</span>
          {(['results.json', 'products.csv', 'evidence.csv'] as const).map(name => {
            const pending = exporting.has(`${runId}:${name}`);
            const label = name === 'results.json' ? 'JSON' : name === 'products.csv' ? 'Products CSV' : 'Evidence CSV';
            return <button key={name} className={button} disabled={pending} aria-busy={pending} aria-label={pending ? `Downloading ${label}` : `Download ${label}`} onClick={() => void exportFile(name)}>
              {pending ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <Download size={14} aria-hidden="true" />}
              {pending ? `Downloading ${label}…` : label}
            </button>;
          })}
        </div>
        {exportError?.runId === runId && <p role="alert" className="text-sm text-red-700 dark:text-red-300">{exportError?.message}</p>}
        <PatentResults result={run.result} />
      </>}
    </div>
  </main>;
}
