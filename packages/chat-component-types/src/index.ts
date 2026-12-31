import type { ComponentType, CSSProperties } from "react";

// ---------------------------------------------------------------------------
// Host context — passed by the chat host to every component
// ---------------------------------------------------------------------------

export interface ChatHostContext {
  workspaceId: string;
  userId: string;
  email: string;
  conversationId: string;
  isActive: boolean;
}

// ---------------------------------------------------------------------------
// Standard component props (Tier 1 — React components with matching peer dep)
// ---------------------------------------------------------------------------

export interface ChatComponentProps extends ChatHostContext {
  submitted?: boolean;
  submittedValues?: Record<string, unknown>;
  uiProps: Record<string, unknown>;
  meta?: Record<string, unknown>;
  onSubmit: (values: Record<string, unknown>, message?: string) => void;
  onCancel?: () => void;
}

// ---------------------------------------------------------------------------
// Event protocol (Tier 2 — Web Components with bundled React)
// ---------------------------------------------------------------------------

export const COMPONENT_EVENTS = {
  READY: "component:ready",
  SUBMIT: "component:submit",
  CANCEL: "component:cancel",
  RESIZE: "component:resize",
} as const;

export interface ComponentReadyEventDetail {}

export interface ComponentSubmitEventDetail {
  values: Record<string, unknown>;
  message?: string;
}

export interface ComponentCancelEventDetail {}

export interface ComponentResizeEventDetail {
  height: number;
  width?: number;
}

// ---------------------------------------------------------------------------
// Registry entry — describes a registered component in the host registry
// ---------------------------------------------------------------------------

export interface ComponentRegistryEntry {
  name: string;
  aliases?: string[];
  service: string;
  /** How the host should render this entry */
  type: "react" | "webcomponent";
  /** The React component (Tier 1 only) */
  component?: ComponentType<ChatComponentProps>;
  /** Custom-element tag name (Tier 2 only) */
  tagName?: string;
  /** Optional wrapper styles applied by the host */
  containerStyle?: CSSProperties;
}

// ---------------------------------------------------------------------------
// Manifest helpers — each package exports these so the host can register them
// ---------------------------------------------------------------------------

export interface ComponentManifestEntry {
  name: string;
  aliases?: string[];
  service: string;
  description?: string;
  containerStyle?: CSSProperties;
}
