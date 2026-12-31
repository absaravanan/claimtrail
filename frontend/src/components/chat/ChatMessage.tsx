import type { ReactNode } from 'react';
import { getInitials } from '../../utils/extra';
import claimtrailIcon from '../../assets/claimtrail-icon.svg';

const cx = (...classes: Array<string | undefined | false | null>) => classes.filter(Boolean).join(' ');

interface ChatMessageProps {
  type: 'user' | 'ai';
  children: ReactNode;
  userData?: { name?: string; email?: string; imageUrl?: string; avatarUrl?: string };
  showAvatar?: boolean;
}

interface AssistantStatusRowProps {
  children: ReactNode;
  showAvatar?: boolean;
  className?: string;
}

export function AiAvatar({ thinking = false }: { thinking?: boolean } = {}) {
  return (
    <div className="relative shrink-0 size-[32px] overflow-visible">
      <span
        aria-hidden="true"
        className="relative inline-block size-full bg-[var(--alias-text---icons-primary)]"
        style={{
          maskImage: `url("${claimtrailIcon}")`,
          WebkitMaskImage: `url("${claimtrailIcon}")`,
          maskSize: 'contain',
          WebkitMaskSize: 'contain',
          maskRepeat: 'no-repeat',
          WebkitMaskRepeat: 'no-repeat',
          maskPosition: 'center',
          WebkitMaskPosition: 'center',
          animation: thinking ? 'avatar-glow-pulse 1.6s ease-in-out infinite' : undefined,
        }}
      />
    </div>
  );
}

function UserAvatar({ userData }: { userData?: ChatMessageProps['userData'] }) {
  const imgUrl = userData?.imageUrl || userData?.avatarUrl;
  return (
    <div className="pointer-events-none relative rounded-full shrink-0 size-[32px]">
      {imgUrl ? (
        <img
          className="h-[32px] rounded-full shrink-0 w-[32px] object-cover"
          src={imgUrl}
          alt="user"
        />
      ) : (
        <div className="h-[32px] rounded-full shrink-0 w-[32px] bg-[var(--alias-surface-subtle)] flex items-center justify-center text-xs font-medium text-[var(--alias-text---icons-secondary)]">
          {getInitials(userData?.name || userData?.email)}
        </div>
      )}
      <div aria-hidden="true" className="absolute border border-[var(--alias-border-subtle)] inset-0 rounded-full" />
    </div>
  );
}

export function AssistantStatusRow({ children, showAvatar = false, className }: AssistantStatusRowProps) {
  if (!showAvatar) {
    return <div className={cx('w-full min-w-0', className)}>{children}</div>;
  }
  return (
    <div className={cx('flex w-full min-w-0 flex-col items-start gap-3', className)}>
      <div className="w-full min-w-0">
        {children}
      </div>
      <div className="shrink-0">
        <AiAvatar />
      </div>
    </div>
  );
}

export function ChatMessage({ type, children, userData, showAvatar = true }: ChatMessageProps) {
  if (type === 'user') {
    return (
      <div className="relative shrink-0 w-full">
        <div className="size-full">
          <div className="box-border content-stretch flex flex-col gap-[8px] items-start pl-0 sm:pl-[120px] pr-0 py-0 relative w-full">
            <div className="content-stretch flex flex-col gap-[8px] items-end justify-center relative shrink-0 w-full">
              <div className="content-stretch flex gap-[8px] items-start relative shrink-0 w-full">
                <div className="basis-0 content-stretch flex flex-col gap-[8px] grow items-end min-h-px min-w-px relative shrink-0" style={{ wordBreak: 'break-all' }}>
                  {children}
                </div>
                {userData && (showAvatar ? <UserAvatar userData={userData} /> : <div className="shrink-0 size-[32px]" />)}
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="relative shrink-0 w-full">
      <div className="size-full">
        <div className="box-border content-stretch flex flex-col gap-[8px] items-start pl-0 pr-0 sm:pr-[120px] py-0 relative w-full">
          <div className="content-stretch flex flex-col gap-[8px] items-end justify-center relative shrink-0 w-full">
            <div className="content-stretch flex flex-col gap-[8px] items-start relative shrink-0 w-full min-w-0 overflow-x-visible">
              {children}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
