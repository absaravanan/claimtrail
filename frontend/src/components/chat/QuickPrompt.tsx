interface QuickPromptProps {
  icon?: React.ReactNode;
  text: string;
  value?: string;
  onClick?: (text: string) => void;
  className?: string;
}

function QuickPromptIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path
        d="M8 14H16M8 10H10M8 18H12M10 3H6C4.89543 3 4 3.89543 4 5V20C4 21.1046 4.89543 22 6 22H18C19.1046 22 20 21.1046 20 20V5C20 3.89543 19.1046 3 18 3H14.5M10 3V1M10 3V5"
        stroke="var(--alias-text---icons-primary)"
        strokeWidth="1.25"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function QuickPrompt({ icon, text, value, onClick, className = '' }: QuickPromptProps) {
  return (
    <button
      type="button"
      className={
        'bg-[var(--alias-surface-base)] rounded-full ' +
        'border border-[var(--alias-border-subtle)] ' +
        'py-[6px] pr-[12px] pl-[6px] flex items-center cursor-pointer ' +
        'hover:bg-[var(--alias-surface-subtle)] hover:border-[var(--alias-border-default)] transition-colors ' +
        'shadow-[0_1px_2px_0_rgba(0,0,0,0.03)] ' +
        className
      }
      onClick={() => onClick?.(value ?? text)}
    >
      <div className="flex items-center gap-[8px]">
        <div className="bg-[var(--alias-surface-subtle)] rounded-full size-[22px] flex items-center justify-center shrink-0">
          {icon ?? <QuickPromptIcon />}
        </div>
        <span
          className="text-[13px] font-medium leading-[18px] text-left text-[var(--alias-text---icons-secondary)]"
        >
          {text}
        </span>
      </div>
    </button>
  );
}
