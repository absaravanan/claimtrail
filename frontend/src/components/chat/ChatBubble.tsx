import type { ReactNode } from 'react';

const cx = (...classes: unknown[]) => classes.filter(Boolean).join(' ');

export function ChatBubble({ role, children }: { role: string; children: ReactNode }) {
  const isUser = role === 'user';
  return (
    <div className={cx('w-full flex', isUser ? 'justify-end' : 'justify-start')}>
      <div className="w-full">
        {children}
      </div>
    </div>
  );
}
