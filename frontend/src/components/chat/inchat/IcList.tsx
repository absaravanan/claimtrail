import React from "react";
import ThinkingStepsIcons, { type ThinkingStepsIconsState } from "./ThinkingStepsIcons";

export const IC_LIST_LEADING_OFFSET_PX = 20;

export type DescriptionVisibility = "no" | "hidden" | "visible";

export interface IcListProps {
  title?: string;
  description?: string;
  descriptionVisibility?: DescriptionVisibility;
  leadingIndicator?: boolean;
  iconState?: ThinkingStepsIconsState;
  showSteps?: boolean;
  stepCount?: string;
  showTool?: boolean;
  toolUsing?: string;
  onToggle?: () => void;
  className?: string;
  style?: React.CSSProperties;
}

export default function IcList({
  title = "Infrastructure that helps modern brands scale",
  description = "Description",
  descriptionVisibility = "no",
  leadingIndicator = true,
  iconState = "default",
  showSteps = false,
  stepCount = "Step 01:",
  showTool = true,
  toolUsing = "Using tool...",
  onToggle,
  className,
  style,
}: IcListProps) {
  const isExpandable = descriptionVisibility === "hidden" || descriptionVisibility === "visible";
  const isExpanded = descriptionVisibility === "visible";

  return (
    <div className={className} style={{ ...styles.container, ...style }}>
      {leadingIndicator && (
        <div style={styles.indicatorWrapper}>
          <ThinkingStepsIcons state={iconState} size={12} />
        </div>
      )}

      <div style={styles.content}>
        <div style={styles.headerArea}>
          {showSteps && (
            <p style={styles.stepCount}>{stepCount}</p>
          )}

          <div
            style={{
              ...styles.titleRow,
              cursor: isExpandable ? "pointer" : "default",
            }}
            onClick={isExpandable ? onToggle : undefined}
          >
            <p style={styles.title}>{title}</p>
            {isExpandable && (
              <div style={styles.chevronWrapper}>
                <ChevronIcon direction={isExpanded ? "up" : "down"} />
              </div>
            )}
          </div>

          {isExpanded && (
            <div style={styles.descriptionRow}>
              <div style={styles.descriptionIcon}>
                <DescriptionDotIcon />
              </div>
              <p style={styles.descriptionText}>{description}</p>
            </div>
          )}
        </div>

        {showTool && (
          <div style={styles.toolPill}>
            <p style={styles.toolText}>{toolUsing}</p>
          </div>
        )}
      </div>
    </div>
  );
}

function ChevronIcon({ direction }: { direction: "up" | "down" }) {
  const rotation = direction === "up" ? 180 : 0;
  return (
    <svg
      width={12}
      height={12}
      viewBox="0 0 12 12"
      fill="none"
      style={{ transform: `rotate(${rotation}deg)` }}
    >
      <path
        d="M3 4.5L6 7.5L9 4.5"
        stroke="#9E9E9E"
        strokeWidth="1.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function DescriptionDotIcon() {
  return (
    <svg width={20} height={20} viewBox="0 0 20 20" fill="none">
      <circle cx="10" cy="10" r="3" fill="#9E9E9E" opacity="0.5" />
    </svg>
  );
}

const styles: Record<string, React.CSSProperties> = {
  container: {
    display: "flex",
    alignItems: "flex-start",
    maxWidth: 600,
    width: "100%",
  },
  indicatorWrapper: {
    width: IC_LIST_LEADING_OFFSET_PX,
    height: 26,
    display: "flex",
    alignItems: "center",
    justifyContent: "flex-start",
    flexShrink: 0,
  },
  content: {
    flex: 1,
    minWidth: 0,
    display: "flex",
    flexDirection: "column",
    gap: 8,
  },
  headerArea: {
    display: "flex",
    flexDirection: "column",
    width: "100%",
  },
  stepCount: {
    fontFamily: "'Inter', sans-serif",
    fontWeight: 400,
    fontSize: 12,
    lineHeight: "18px",
    letterSpacing: 0,
    color: "#9E9E9E",
    margin: 0,
    padding: "4px 0 0 0",
  },
  titleRow: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    padding: "4px 0",
    width: "100%",
  },
  title: {
    fontFamily: "'Inter', sans-serif",
    fontWeight: 400,
    fontSize: 12,
    lineHeight: "18px",
    letterSpacing: 0,
    color: "#9E9E9E",
    margin: 0,
    whiteSpace: "nowrap",
    overflow: "hidden",
    textOverflow: "ellipsis",
    maxWidth: 560,
  },
  chevronWrapper: {
    display: "flex",
    alignItems: "center",
    height: 18,
    flexShrink: 0,
  },
  descriptionRow: {
    display: "flex",
    alignItems: "center",
    gap: 4,
    width: "100%",
  },
  descriptionIcon: {
    width: 20,
    height: 20,
    flexShrink: 0,
  },
  descriptionText: {
    fontFamily: "'Inter', sans-serif",
    fontWeight: 400,
    fontSize: 12,
    lineHeight: "18px",
    letterSpacing: 0,
    color: "#9E9E9E",
    margin: 0,
    flex: 1,
    minWidth: 0,
  },
  toolPill: {
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    padding: "4px 8px",
    backgroundColor: "#1F1F1F",
    borderRadius: 8,
    alignSelf: "flex-start",
  },
  toolText: {
    fontFamily: "'Inter', sans-serif",
    fontWeight: 400,
    fontSize: 12,
    lineHeight: "18px",
    letterSpacing: 0,
    color: "#F5F5F5",
    margin: 0,
    whiteSpace: "nowrap",
  },
};
