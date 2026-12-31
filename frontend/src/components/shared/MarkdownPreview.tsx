import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

function stripWrappingCodeFence(text: string): string {
  const match = text.match(/^```(?:markdown)?\s*\n([\s\S]*?)\n\s*```\s*$/);
  return match ? match[1] : text;
}

const MARKDOWN_PREVIEW_CLASSNAME = [
  'max-w-none break-words',
  '[&_h1]:mb-3 [&_h1]:text-[22px] [&_h1]:font-semibold',
  '[&_h2]:mb-3 [&_h2]:mt-6 [&_h2]:text-[18px] [&_h2]:font-semibold',
  '[&_h3]:mb-2 [&_h3]:mt-5 [&_h3]:text-[15px] [&_h3]:font-semibold',
  '[&_p]:mb-3 [&_p]:whitespace-pre-wrap',
  '[&_ul]:mb-3 [&_ul]:list-disc [&_ul]:pl-5',
  '[&_ol]:mb-3 [&_ol]:list-decimal [&_ol]:pl-5',
  '[&_li]:mb-1',
  '[&_code]:rounded [&_code]:bg-[var(--alias-surface-basesubtle)] [&_code]:px-1.5 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[12px]',
  '[&_pre]:mb-3 [&_pre]:overflow-x-auto [&_pre]:rounded-[10px] [&_pre]:border [&_pre]:border-[var(--alias-border-subtle)] [&_pre]:bg-[var(--alias-surface-basesubtle)] [&_pre]:p-3',
  '[&_pre_code]:bg-transparent [&_pre_code]:p-0',
  '[&_blockquote]:mb-3 [&_blockquote]:border-l-2 [&_blockquote]:border-[var(--alias-border-subtle)] [&_blockquote]:pl-3 [&_blockquote]:text-[var(--alias-text---icons-secondary)]',
  '[&_a]:text-[var(--alias-border-focus)] [&_a]:underline',
  '[&_hr]:my-4 [&_hr]:border-[var(--alias-border-subtle)]',
].join(' ');

export function MarkdownPreview({
  content,
  emptyState = 'Preview will appear here.',
  className = '',
  emptyClassName = 'flex min-h-[60vh] items-center justify-center text-center text-[13px] text-[var(--alias-text---icons-tertiary)]',
}: {
  content: string;
  emptyState?: string;
  className?: string;
  emptyClassName?: string;
}) {
  if (!content.trim()) {
    return <div className={emptyClassName}>{emptyState}</div>;
  }

  return (
    <div className={[MARKDOWN_PREVIEW_CLASSNAME, className].filter(Boolean).join(' ')}>
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{stripWrappingCodeFence(content)}</ReactMarkdown>
    </div>
  );
}
