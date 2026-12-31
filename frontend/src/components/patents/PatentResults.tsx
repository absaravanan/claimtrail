import { ExternalLink } from 'lucide-react';
import type { ResearchCandidate, ResearchResult, ResearchSource } from '../../api/patentResearch';

function safeUrl(url?: string) {
  try { const parsed = new URL(url || ''); return ['http:', 'https:'].includes(parsed.protocol) ? parsed.href : undefined; }
  catch { return undefined; }
}
function SourceLink({ source }: { source?: ResearchSource }) {
  const url = safeUrl(source?.url);
  return url ? <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 break-all text-blue-600 underline">{source?.title || new URL(url).hostname}<ExternalLink size={12} className="shrink-0" /></a> : <span>Source unavailable</span>;
}
const panel = 'rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)]';

export function PatentResults({ result }: { result: ResearchResult }) {
  const claims = result.claims?.claims ?? [];
  const limitationText = (claimId: string, limitationId: string) => claims.find(c => c.claim_id === claimId)?.limitations.find(l => l.limitation_id === limitationId)?.text || 'Limitation text unavailable';
  const renderProduct = (candidate: ResearchCandidate, rank?: number) => {
      const mapped = new Set(candidate.mappings.map(m => `${m.claim_id}:${m.limitation_id}`)).size;
      return <details key={candidate.candidate_id} className={panel} open={rank === 0}>
        <summary className="cursor-pointer p-5">
          {rank !== undefined ? <span className="mr-3 inline-flex size-7 items-center justify-center rounded-full bg-[var(--alias-surface-subtle)] text-sm font-semibold">{rank + 1}</span> : <span className="mr-3 rounded-full bg-[var(--alias-surface-subtle)] px-2 py-1 text-xs">Reference</span>}
          <span className="font-semibold">{candidate.product}</span>
          <span className="mt-2 block pl-10 text-sm text-[var(--alias-text---icons-secondary)]">{candidate.company} · {candidate.mappings.length} evidence excerpts · {mapped} mapped limitations</span>
        </summary>
        <div className="space-y-4 border-t border-[var(--alias-border-subtle)] p-5">
          {rank === undefined && <p className="rounded-lg bg-[var(--alias-surface-subtle)] p-3 text-sm">{candidate.reference_reason || "Comparison reference; excluded from the ranked candidate list."}{candidate.relationship ? ` Relationship: ${candidate.relationship.replaceAll("_", " ")}.` : ""}</p>}
          <p className="text-sm leading-6">{candidate.rationale}</p>
          {!!candidate.gaps?.length && <div className="rounded-lg bg-amber-50 p-4 text-sm text-amber-950 dark:bg-amber-950/30 dark:text-amber-100"><h3 className="font-semibold">Unresolved limitations and gaps</h3><ul className="mt-2 list-disc space-y-1 pl-5">{candidate.gaps.map((gap, i) => <li key={i}>{gap}</li>)}</ul></div>}
          <h3 className="font-semibold">Evidence → claim limitations</h3>
          {candidate.mappings.map((mapping, index) => <article key={index} className="rounded-lg border border-[var(--alias-border-subtle)] p-4 text-sm">
            <div className="flex flex-wrap items-center gap-2"><span className="font-semibold">Claim {mapping.claim_id} · {mapping.limitation_id}</span><span className="rounded-full bg-[var(--alias-surface-subtle)] px-2 py-1 text-xs">{mapping.support}</span>{mapping.semantic_review && mapping.semantic_review !== 'pending' && <span className="text-xs text-[var(--alias-text---icons-secondary)]">Semantic review: {mapping.semantic_review}</span>}</div>
            <p className="mt-3 leading-6">{limitationText(mapping.claim_id, mapping.limitation_id)}</p>
            <blockquote className="my-3 whitespace-pre-wrap border-l-2 border-blue-400 pl-4 leading-6">“{mapping.excerpt}”</blockquote>
            <SourceLink source={result.sources?.[mapping.source_id]} />
            <p className="mt-3 leading-6 text-[var(--alias-text---icons-secondary)]">{mapping.explanation}</p>
          </article>)}
        </div>
      </details>;
  };
  return <div className="space-y-5">
    <div className={`${panel} p-5`}>
      <h2 className="text-lg font-semibold">Research findings</h2>
      <p className="mt-2 whitespace-pre-wrap text-sm leading-6">{result.summary}</p>
      <p className="mt-3 text-xs text-[var(--alias-text---icons-secondary)]">Candidate products for investigation. Direct evidence, inference and missing support remain distinct; a matched feature does not establish infringement.</p>
    </div>
    {!!result.validation_issues?.length && <details className={`${panel} p-4`}><summary className="cursor-pointer text-sm font-medium">Validation omissions ({result.validation_issues.length})</summary><ul className="mt-3 list-disc space-y-2 pl-5 text-sm">{result.validation_issues.map((issue, i) => <li key={i}>{issue}</li>)}</ul></details>}
    <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">Ranked candidates</h2><span className="text-sm text-[var(--alias-text---icons-secondary)]">{result.candidates.length} products</span></div>
    {!result.candidates.length && <div className={`${panel} p-5 text-sm`}>No candidate products were published in this investigation. Comparison references, if any, are shown separately. Review the run status and evidence gaps before treating this as a negative finding.</div>}
    {result.candidates.map((candidate, rank) => renderProduct(candidate, rank))}
    {!!result.comparison_references?.length && <section className="space-y-4">
      <div><h2 className="text-lg font-semibold">Comparison references</h2><p className="mt-1 text-sm text-[var(--alias-text---icons-secondary)]">These products provide technical context. They are not ranked as accused candidates and are excluded from candidate recall.</p></div>
      {result.comparison_references.map(candidate => renderProduct(candidate))}
    </section>}
    <details className={`${panel} p-5`}><summary className="cursor-pointer font-semibold">Analyzed claims ({claims.length})</summary><div className="mt-4 space-y-5">{claims.map(claim => <article key={claim.claim_id}><h3 className="font-semibold">Claim {claim.claim_id}</h3><p className="my-3 whitespace-pre-wrap text-sm leading-6">{claim.text}</p><SourceLink source={result.sources?.[claim.source_id]} /></article>)}</div></details>
    <details className={`${panel} p-5`}><summary className="cursor-pointer font-semibold">Captured sources ({Object.keys(result.sources ?? {}).length})</summary><div className="mt-4 space-y-4">{Object.entries(result.sources ?? {}).map(([id, source]) => <article key={id} className="break-words text-sm"><SourceLink source={source} /><p className="mt-1 text-xs text-[var(--alias-text---icons-secondary)]">{source.provider || 'Captured source'} · {source.captured_at ? new Date(typeof source.captured_at === 'number' ? source.captured_at * 1000 : source.captured_at).toLocaleString() : 'Time unavailable'}</p><p className="mt-1 break-all font-mono text-[10px]">{id} · SHA256 {source.sha256 || 'unavailable'}</p></article>)}</div></details>
  </div>;
}
