import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { Box, Download, FileText, History, LoaderCircle, Send, Sparkles, X } from 'lucide-react';
import { resolveApiAssetUrl } from '../../api/client';
import { downloadAsset } from '../../utils/download';
import { extractUrls, getFilenameFromUrl } from '../../utils/extra';

const ThreeDModelViewer = lazy(() =>
  import('./ThreeDModelViewer').then((module) => ({ default: module.ThreeDModelViewer })),
);

export interface ArtifactItem {
  url: string;
  name: string;
}

function artifactExtension(url: string) {
  const name = getFilenameFromUrl(url).split('?')[0].toLowerCase();
  const index = name.lastIndexOf('.');
  return index >= 0 ? name.slice(index) : '';
}

function collectStrings(value: unknown, output: string[]) {
  if (typeof value === 'string') {
    output.push(...extractUrls(value));
    return;
  }
  if (Array.isArray(value)) {
    value.forEach((item) => collectStrings(item, output));
    return;
  }
  if (value && typeof value === 'object') {
    Object.values(value as Record<string, unknown>).forEach((item) => collectStrings(item, output));
  }
}

export function collectArtifacts(messages: Array<Record<string, unknown>>): ArtifactItem[] {
  const urls: string[] = [];
  messages.forEach((message) => {
    if (message.role === 'user') return;
    collectStrings(message.content, urls);
    collectStrings(
      (message.additional_kwargs as Record<string, unknown> | undefined)?.ui_components,
      urls,
    );
  });

  const seen = new Set<string>();
  return urls
    .filter((url) => url.includes('/file-stores/download/'))
    .filter((url) => {
      if (seen.has(url)) return false;
      seen.add(url);
      return true;
    })
    .map((url) => ({ url, name: getFilenameFromUrl(url) || 'Artifact' }));
}

function ArtifactPreview({ artifact }: { artifact: ArtifactItem }) {
  const extension = artifactExtension(artifact.url);
  const resolvedUrl = resolveApiAssetUrl(artifact.url);
  const isImage = ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.bmp'].includes(extension);

  if (extension === '.stl') {
    return (
      <Suspense fallback={<div className="flex h-full items-center justify-center text-sm text-white/60">Loading 3D model…</div>}>
        <ThreeDModelViewer url={artifact.url} />
      </Suspense>
    );
  }
  if (isImage) {
    return <img src={resolvedUrl} alt={artifact.name} className="h-full w-full object-contain" />;
  }
  if (extension === '.pdf') {
    return <iframe title={artifact.name} src={resolvedUrl} className="h-full w-full border-0 bg-white" />;
  }
  return (
    <div className="flex h-full flex-col items-center justify-center gap-4 px-8 text-center">
      <FileText className="h-12 w-12 text-[var(--alias-text---icons-tertiary)]" />
      <div>
        <p className="break-all text-sm font-medium text-[var(--alias-text---icons-primary)]">{artifact.name}</p>
        <p className="mt-1 text-xs text-[var(--alias-text---icons-tertiary)]">Preview is not available for this file type.</p>
      </div>
      <button
        type="button"
        onClick={() => void downloadAsset(resolvedUrl, artifact.name)}
        className="inline-flex items-center gap-2 rounded-lg border border-[var(--alias-border-subtle)] px-3 py-2 text-xs text-[var(--alias-text---icons-primary)] hover:bg-[var(--alias-surface-subtle)]"
      >
        <Download className="h-3.5 w-3.5" /> Download
      </button>
    </div>
  );
}

export function ArtifactWorkspaceDrawer({
  artifacts,
  open,
  onClose,
  isAgentWorking,
  editDisabled,
  onRequestEdit,
}: {
  artifacts: ArtifactItem[];
  open: boolean;
  onClose: () => void;
  isAgentWorking: boolean;
  editDisabled: boolean;
  onRequestEdit: (artifact: ArtifactItem, instruction: string) => Promise<void>;
}) {
  const [selectedUrl, setSelectedUrl] = useState('');
  const [instruction, setInstruction] = useState('');
  const previousCountRef = useRef(artifacts.length);
  const selected = artifacts.find((item) => item.url === selectedUrl) ?? artifacts.at(-1);

  useEffect(() => {
    if (!selectedUrl && artifacts.length > 0) setSelectedUrl(artifacts.at(-1)?.url ?? '');
  }, [artifacts, selectedUrl]);

  useEffect(() => {
    if (open && artifacts.length > previousCountRef.current) {
      setSelectedUrl(artifacts.at(-1)?.url ?? '');
    }
    previousCountRef.current = artifacts.length;
  }, [artifacts, open]);

  const versions = useMemo(() => {
    const counts = new Map<string, number>();
    return artifacts.map((artifact) => {
      const version = (counts.get(artifact.name) ?? 0) + 1;
      counts.set(artifact.name, version);
      return { ...artifact, version };
    });
  }, [artifacts]);

  if (!open) return null;

  const submitEdit = async () => {
    const trimmed = instruction.trim();
    if (!selected || !trimmed || editDisabled) return;
    await onRequestEdit(selected, trimmed);
    setInstruction('');
  };

  return (
    <aside className="flex h-full w-full shrink-0 flex-col border-l border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] shadow-2xl sm:w-[460px] xl:w-[560px]" data-id="artifact-workspace-drawer">
      <div className="flex h-14 items-center justify-between border-b border-[var(--alias-border-subtle)] px-4">
        <div className="flex min-w-0 items-center gap-2">
          <Box className="h-4 w-4 text-sky-500" />
          <div className="min-w-0">
            <p className="text-sm font-semibold text-[var(--alias-text---icons-primary)]">Artifact workspace</p>
            <p className="truncate text-[10px] text-[var(--alias-text---icons-tertiary)]">{selected?.name ?? 'Generated files'}</p>
          </div>
        </div>
        <button type="button" onClick={onClose} className="rounded-lg p-2 text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]" aria-label="Close artifact workspace">
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 p-3">
        <div className="h-full min-h-64 overflow-hidden rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]">
          {selected ? <ArtifactPreview key={selected.url} artifact={selected} /> : <div className="flex h-full items-center justify-center text-sm text-[var(--alias-text---icons-tertiary)]">No artifact selected</div>}
        </div>
      </div>

      <div className="border-t border-[var(--alias-border-subtle)] px-3 py-3">
        <div className="mb-2 flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-xs font-medium text-[var(--alias-text---icons-secondary)]"><History className="h-3.5 w-3.5" /> Versions</span>
          {isAgentWorking && <span className="flex items-center gap-1.5 text-[10px] font-medium text-sky-500"><LoaderCircle className="h-3 w-3 animate-spin" /> Agent editing…</span>}
        </div>
        <div className="flex max-h-20 gap-2 overflow-x-auto pb-1 themed-scrollbar">
          {versions.map((artifact) => (
            <button
              key={artifact.url}
              type="button"
              onClick={() => setSelectedUrl(artifact.url)}
              className={`min-w-28 max-w-40 rounded-lg border px-2.5 py-2 text-left ${selected?.url === artifact.url ? 'border-sky-500 bg-sky-500/10' : 'border-[var(--alias-border-subtle)] hover:bg-[var(--alias-surface-subtle)]'}`}
            >
              <span className="block truncate text-[10px] font-medium text-[var(--alias-text---icons-primary)]">{artifact.name}</span>
              <span className="text-[9px] text-[var(--alias-text---icons-tertiary)]">Version {artifact.version}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="border-t border-[var(--alias-border-subtle)] p-3">
        <div className="rounded-xl border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-2.5">
          <label className="mb-2 flex items-center gap-1.5 text-xs font-medium text-[var(--alias-text---icons-secondary)]"><Sparkles className="h-3.5 w-3.5 text-sky-500" /> Ask agent to edit this artifact</label>
          <textarea
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                void submitEdit();
              }
            }}
            placeholder="Example: increase the mounting holes to 8 mm and rerun FEA"
            rows={2}
            className="w-full resize-none bg-transparent text-sm text-[var(--alias-text---icons-primary)] outline-none placeholder:text-[var(--alias-text---icons-tertiary)]"
          />
          <div className="mt-2 flex items-center justify-between gap-2">
            <span className="text-[9px] text-[var(--alias-text---icons-tertiary)]">The agent creates a new version; the original is preserved.</span>
            <button
              type="button"
              disabled={!instruction.trim() || !selected || editDisabled}
              onClick={() => void submitEdit()}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-sky-500 px-3 py-2 text-xs font-medium text-white hover:bg-sky-600 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" /> Edit
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}
