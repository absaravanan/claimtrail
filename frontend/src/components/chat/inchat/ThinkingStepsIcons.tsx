import React from "react";

export type ThinkingStepsIconsState = "default" | "working" | "completed" | "error";

export interface ThinkingStepsIconsProps {
  state?: ThinkingStepsIconsState;
  size?: number;
  className?: string;
  style?: React.CSSProperties;
}

export default function ThinkingStepsIcons({
  state = "default",
  size = 12,
  className,
  style,
}: ThinkingStepsIconsProps) {
  const iconStyle: React.CSSProperties = {
    width: size,
    height: size,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    flexShrink: 0,
    ...style,
  };

  return (
    <div className={className} style={iconStyle}>
      {state === "default" && <DefaultIcon size={size} />}
      {state === "working" && <WorkingIcon size={size} />}
      {state === "completed" && <CompletedIcon size={size} />}
      {state === "error" && <ErrorIcon size={size} />}
    </div>
  );
}

function DefaultIcon({ size }: { size: number }) {
  const dotSize = size * 0.5;
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none">
      <circle cx="6" cy="6" r={dotSize} fill="#4D9EFF" />
    </svg>
  );
}

function WorkingIcon({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none">
      <style>{`@keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }`}</style>
      <g style={{ transformOrigin: "6px 6px", animation: "spin 1s linear infinite" }}>
        <path
          d="M6 1.5C3.51 1.5 1.5 3.51 1.5 6"
          stroke="#9E9E9E"
          strokeWidth="1.5"
          strokeLinecap="round"
        />
        <path
          d="M6 1.5C8.49 1.5 10.5 3.51 10.5 6C10.5 8.49 8.49 10.5 6 10.5C3.51 10.5 1.5 8.49 1.5 6"
          stroke="#9E9E9E"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeOpacity="0.3"
        />
      </g>
    </svg>
  );
}

function CompletedIcon({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none">
      <circle cx="6" cy="6" r="5" fill="none" stroke="#4CAF50" strokeWidth="1.2" />
      <path
        d="M3.5 6L5.25 7.75L8.5 4.5"
        stroke="#4CAF50"
        strokeWidth="1.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function ErrorIcon({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" fill="none">
      <circle cx="6" cy="6" r="5" fill="none" stroke="#F44336" strokeWidth="1.2" />
      <path
        d="M4.25 4.25L7.75 7.75M7.75 4.25L4.25 7.75"
        stroke="#F44336"
        strokeWidth="1.2"
        strokeLinecap="round"
      />
    </svg>
  );
}
