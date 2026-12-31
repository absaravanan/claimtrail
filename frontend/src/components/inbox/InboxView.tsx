// The Inbox: what agents, schedules and the platform want people to know.
// Messages, insights (metric tiles), alerts, digests and reports, with
// markdown bodies and structured payloads (items, tables, links).
import { useCallback, useEffect, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  Archive,
  ArchiveRestore,
  BarChart3,
  Bell,
  CheckCheck,
  ExternalLink,
  FileText,
  Mail,
  MailOpen,
  MessageSquare,
  Newspaper,
  Pin,
  RefreshCcw,
  Search,
  XCircle,
  type LucideIcon,
} from 'lucide-react';

import {
  INBOX_CHANGED_EVENT,
  listNotifications,
  markAllRead,
  updateNotification,
  type InboxNotification,
  type InboxStatus,
  type NotificationKind,
} from '../../api/notifications';

const KIND_META: Record<NotificationKind, { label: string; icon: LucideIcon }> = {
  message: { label: 'Message', icon: MessageSquare },
  insight: { label: 'Insight', icon: BarChart3 },
  alert: { label: 'Alert', icon: AlertTriangle },
  digest: { label: 'Digest', icon: Newspaper },
  report: { label: 'Report', icon: FileText },
  failure: { label: 'Failure', icon: XCircle },
};

const SEVERITY_ACCENT: Record<string, string> = {
  info: 'bg-[var(--alias-border-focus)]',
  success: 'bg-green-500',
  warning: 'bg-amber-500',
  critical: 'bg-red-500',
};

const SEVERITY_TEXT: Record<string, string> = {
  info: 'text-[var(--alias-text---icons-secondary)]',
  success: 'text-green-600 dark:text-green-400',
  warning: 'text-amber-600 dark:text-amber-400',
  critical: 'text-red-600 dark:text-red-400',
};

function ago(iso: string): string {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (Number.isNaN(s)) return '';
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 7) return `${Math.round(s / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

function notifyChanged() {
  window.dispatchEvent(new Event(INBOX_CHANGED_EVENT));
}

function Metrics({ n }: { n: InboxNotification }) {
  const metrics = n.data?.metrics ?? [];
  if (!metrics.length) return null;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
      {metrics.map((m, i) => {
        const delta = m.delta ?? '';
        const tone = delta.startsWith('-') ? 'text-red-600 dark:text-red-400' : delta ? 'text-green-600 dark:text-green-400' : '';
        return (
          <div key={i} className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2">
            <div className="truncate text-[11px] text-[var(--alias-text---icons-tertiary)]">{m.label}</div>
            <div className="mt-0.5 flex items-baseline gap-1.5">
              <span className="text-[18px] font-semibold tabular-nums text-[var(--alias-text---icons-primary)]">
                {typeof m.value === 'number' ? m.value.toLocaleString() : m.value}
              </span>
              {m.unit ? <span className="text-[11px] text-[var(--alias-text---icons-tertiary)]">{m.unit}</span> : null}
              {delta ? <span className={`text-[11px] font-medium ${tone}`}>{delta}</span> : null}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function Detail({ n }: { n: InboxNotification }) {
  const { items, table, links, tags } = n.data ?? {};
  return (
    <div className="space-y-3">
      <Metrics n={n} />
      {n.body ? (
        <div className="max-w-none text-[13px] leading-6 text-[var(--alias-text---icons-primary)] [&_a]:text-[var(--alias-border-focus)] [&_a]:underline [&_p]:my-1.5 [&_ul]:my-1.5 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:my-1.5 [&_ol]:list-decimal [&_ol]:pl-5 [&_h1]:text-[15px] [&_h1]:font-semibold [&_h2]:text-[14px] [&_h2]:font-semibold [&_h3]:font-semibold [&_strong]:font-semibold [&_code]:rounded [&_code]:bg-[var(--alias-surface-subtle)] [&_code]:px-1 [&_code]:text-[12px] [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-[var(--alias-surface-basesubtle)] [&_pre]:p-2 [&_pre]:text-[11px] [&_table]:text-[12px] [&_td]:border [&_td]:border-[var(--alias-border-subtle)] [&_td]:px-2 [&_th]:border [&_th]:border-[var(--alias-border-subtle)] [&_th]:px-2">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{n.body}</ReactMarkdown>
        </div>
      ) : null}
      {items?.length ? (
        <ul className="divide-y divide-[var(--alias-border-subtle)] rounded-[10px] border border-[var(--alias-border-subtle)]">
          {items.map((it, i) => (
            <li key={i} className="px-3 py-2">
              {it.url ? (
                <a href={it.url} target="_blank" rel="noreferrer" className="text-[13px] font-medium text-[var(--alias-text---icons-primary)] hover:underline">
                  {it.title}
                </a>
              ) : (
                <span className="text-[13px] font-medium text-[var(--alias-text---icons-primary)]">{it.title}</span>
              )}
              {it.note ? <p className="text-[12px] text-[var(--alias-text---icons-secondary)]">{it.note}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {table?.columns?.length ? (
        <div className="overflow-x-auto rounded-[10px] border border-[var(--alias-border-subtle)]">
          <table className="w-full text-left text-[12px]">
            <thead className="bg-[var(--alias-surface-basesubtle)] text-[11px] text-[var(--alias-text---icons-tertiary)]">
              <tr>
                {table.columns.map((c) => (
                  <th key={c} className="px-3 py-1.5 font-medium">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((r, i) => (
                <tr key={i} className="border-t border-[var(--alias-border-subtle)]">
                  {r.map((cell, j) => (
                    <td key={j} className="px-3 py-1.5 tabular-nums">
                      {cell === null ? '—' : String(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {links?.length ? (
        <div className="flex flex-wrap gap-2">
          {links.map((l, i) => (
            <a
              key={i}
              href={l.url}
              target={l.url.startsWith('#') ? undefined : '_blank'}
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-[var(--alias-border-subtle)] px-2 py-1 text-[12px] text-[var(--alias-text---icons-primary)] hover:bg-[var(--alias-surface-subtle)]"
            >
              {l.label} <ExternalLink className="size-3" />
            </a>
          ))}
        </div>
      ) : null}
      {tags?.length ? (
        <div className="flex flex-wrap gap-1">
          {tags.map((t) => (
            <span key={t} className="rounded-full bg-[var(--alias-surface-subtle)] px-2 py-0.5 text-[10px] text-[var(--alias-text---icons-secondary)]">
              {t}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function Row({
  n,
  open,
  onToggle,
  onChange,
}: {
  n: InboxNotification;
  open: boolean;
  onToggle: () => void;
  onChange: (next: InboxNotification | null) => void;
}) {
  const meta = KIND_META[n.kind] ?? KIND_META.message;
  const Icon = meta.icon;
  const unread = !n.read_at;
  const patch = async (body: Parameters<typeof updateNotification>[1], remove = false) => {
    const next = await updateNotification(n.notification_id, body);
    onChange(remove ? null : next);
    notifyChanged();
  };
  const preview = n.body.replace(/[#*_`>[\]()-]/g, ' ').replace(/\s+/g, ' ').trim();
  return (
    <li className={`relative rounded-[12px] border transition-colors ${open ? 'border-[var(--alias-border-focus)]' : 'border-[var(--alias-border-subtle)]'} bg-[var(--alias-surface-base)]`}>
      <span className={`absolute left-0 top-3 bottom-3 w-[3px] rounded-r ${SEVERITY_ACCENT[n.severity] ?? SEVERITY_ACCENT.info}`} />
      <button
        type="button"
        className="flex w-full items-start gap-3 px-4 py-3 text-left"
        onClick={() => {
          onToggle();
          if (unread) void patch({ read: true });
        }}
      >
        <Icon className={`mt-0.5 size-4 shrink-0 ${SEVERITY_TEXT[n.severity] ?? ''}`} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {unread ? <span className="size-2 shrink-0 rounded-full bg-blue-500" aria-label="unread" /> : null}
            {n.pinned ? <Pin className="size-3 shrink-0 text-[var(--alias-text---icons-tertiary)]" /> : null}
            <span className={`truncate text-[13px] ${unread ? 'font-semibold' : 'font-medium'} text-[var(--alias-text---icons-primary)]`}>{n.title}</span>
          </div>
          <div className="mt-0.5 flex flex-wrap gap-x-2 text-[11px] text-[var(--alias-text---icons-tertiary)]">
            <span>{meta.label}</span>
            {n.source_name ? <span>· {n.source_name}</span> : null}
            {n.audience && n.audience !== 'all' ? <span>· to {n.audience}</span> : null}
            <span title={new Date(n.created_at).toLocaleString()}>· {ago(n.created_at)}</span>
          </div>
          {!open && (n.data?.metrics?.length || preview) ? (
            <p className="mt-1 line-clamp-2 text-[12px] text-[var(--alias-text---icons-secondary)]">
              {n.data?.metrics?.length
                ? n.data.metrics.slice(0, 3).map((m) => `${m.label}: ${m.value}${m.delta ? ` (${m.delta})` : ''}`).join(' · ')
                : preview}
            </p>
          ) : null}
        </div>
      </button>
      {open ? (
        <div className="space-y-3 px-4 pb-4 pl-11">
          <Detail n={n} />
          <div className="flex flex-wrap gap-3 pt-1 text-[12px] text-[var(--alias-text---icons-secondary)]">
            <button className="inline-flex items-center gap-1 hover:underline" onClick={() => patch({ read: !n.read_at })}>
              {n.read_at ? <Mail className="size-3.5" /> : <MailOpen className="size-3.5" />}
              {n.read_at ? 'Mark unread' : 'Mark read'}
            </button>
            <button className="inline-flex items-center gap-1 hover:underline" onClick={() => patch({ pinned: !n.pinned })}>
              <Pin className="size-3.5" /> {n.pinned ? 'Unpin' : 'Pin'}
            </button>
            <button className="inline-flex items-center gap-1 hover:underline" onClick={() => patch({ archived: !n.archived_at }, true)}>
              {n.archived_at ? <ArchiveRestore className="size-3.5" /> : <Archive className="size-3.5" />}
              {n.archived_at ? 'Move to inbox' : 'Archive'}
            </button>
          </div>
        </div>
      ) : null}
    </li>
  );
}

const FILTERS: { id: '' | NotificationKind; label: string }[] = [
  { id: '', label: 'All' },
  { id: 'insight', label: 'Insights' },
  { id: 'message', label: 'Messages' },
  { id: 'digest', label: 'Digests' },
  { id: 'report', label: 'Reports' },
  { id: 'alert', label: 'Alerts' },
  { id: 'failure', label: 'Failures' },
];

export function InboxView({ compact = false }: { compact?: boolean }) {
  const [status, setStatus] = useState<InboxStatus>('inbox');
  const [kind, setKind] = useState<'' | NotificationKind>('');
  const [q, setQ] = useState('');
  const [rows, setRows] = useState<InboxNotification[]>([]);
  const [unread, setUnread] = useState(0);
  const [total, setTotal] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  const reload = useCallback(() => setReloadKey((k) => k + 1), []);

  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(() => {
      listNotifications({ status, kind: kind || undefined, q: q || undefined, page_size: 100 })
        .then((res) => {
          if (cancelled) return;
          setRows(res.data);
          setTotal(res.total_count);
          setUnread(res.unread_count);
          setError(null);
        })
        .catch((e: Error) => {
          if (!cancelled) setError(e.message);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, q ? 250 : 0);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [status, kind, q, reloadKey]);

  useEffect(() => {
    const t = setInterval(reload, 30000);
    window.addEventListener(INBOX_CHANGED_EVENT, reload);
    return () => {
      clearInterval(t);
      window.removeEventListener(INBOX_CHANGED_EVENT, reload);
    };
  }, [reload]);

  const empty = useMemo(() => {
    if (status === 'archived') return 'Nothing archived.';
    if (status === 'unread') return 'You are all caught up.';
    return 'No notifications yet. Agents and schedules post insights, digests and alerts here.';
  }, [status]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className={`shrink-0 space-y-3 ${compact ? 'pb-3' : 'border-b border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] px-4 py-4 md:px-6'}`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className={`${compact ? 'text-[16px]' : 'text-[18px]'} flex items-center gap-2 font-medium text-[var(--alias-text---icons-primary)]`}>
              <Bell className="size-4" /> Inbox
              {unread ? (
                <span className="rounded-full bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">{unread}</span>
              ) : null}
            </h2>
            <p className="mt-0.5 text-[12px] text-[var(--alias-text---icons-tertiary)]">
              Messages, insights and alerts from your agents and schedules.
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={reload}
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--alias-border-subtle)] px-2.5 py-1.5 text-[12px] hover:bg-[var(--alias-surface-subtle)]"
            >
              <RefreshCcw className="size-3.5" /> Refresh
            </button>
            <button
              disabled={!unread}
              onClick={async () => {
                await markAllRead();
                notifyChanged();
              }}
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--alias-border-subtle)] px-2.5 py-1.5 text-[12px] hover:bg-[var(--alias-surface-subtle)] disabled:opacity-50"
            >
              <CheckCheck className="size-3.5" /> Mark all read
            </button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-md border border-[var(--alias-border-subtle)] p-0.5">
            {(['inbox', 'unread', 'archived'] as InboxStatus[]).map((s) => (
              <button
                key={s}
                onClick={() => setStatus(s)}
                className={`rounded px-2.5 py-1 text-[12px] capitalize ${status === s ? 'bg-[var(--alias-fill-info-soft)] font-medium text-[var(--alias-border-focus)]' : 'text-[var(--alias-text---icons-secondary)]'}`}
              >
                {s}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap gap-1">
            {FILTERS.map((f) => (
              <button
                key={f.id || 'all'}
                onClick={() => setKind(f.id)}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] ${kind === f.id ? 'border-[var(--alias-border-focus)] text-[var(--alias-border-focus)]' : 'border-[var(--alias-border-subtle)] text-[var(--alias-text---icons-secondary)] hover:bg-[var(--alias-surface-subtle)]'}`}
              >
                {f.label}
              </button>
            ))}
          </div>
          <div className="relative ml-auto w-full sm:w-56">
            <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--alias-text---icons-tertiary)]" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search"
              className="w-full rounded-md border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] py-1.5 pl-8 pr-2 text-[12px] outline-none focus:border-[var(--alias-border-focus)]"
            />
          </div>
        </div>
        {error ? <p className="text-[12px] text-red-600">{error}</p> : null}
      </div>
      <div className={`themed-scrollbar min-h-0 flex-1 overflow-y-auto ${compact ? '' : 'px-4 py-4 md:px-6'}`}>
        {loading ? (
          <p className="py-8 text-center text-[13px] text-[var(--alias-text---icons-tertiary)]">Loading…</p>
        ) : rows.length ? (
          <>
            <ul className="space-y-2">
              {rows.map((n) => (
                <Row
                  key={n.notification_id}
                  n={n}
                  open={openId === n.notification_id}
                  onToggle={() => setOpenId(openId === n.notification_id ? null : n.notification_id)}
                  onChange={(next) =>
                    setRows((cur) =>
                      next === null
                        ? cur.filter((r) => r.notification_id !== n.notification_id)
                        : cur.map((r) => (r.notification_id === n.notification_id ? next : r)),
                    )
                  }
                />
              ))}
            </ul>
            {total > rows.length ? (
              <p className="py-3 text-center text-[11px] text-[var(--alias-text---icons-tertiary)]">
                Showing {rows.length} of {total}. Search or filter to narrow down.
              </p>
            ) : null}
          </>
        ) : (
          <p className="py-10 text-center text-[13px] text-[var(--alias-text---icons-tertiary)]">{empty}</p>
        )}
      </div>
    </div>
  );
}
