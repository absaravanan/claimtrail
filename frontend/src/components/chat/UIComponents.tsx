import { useEffect, useMemo, useRef, useState } from 'react';
import { registry, WebComponentRenderer } from '../../registry';
import { sendMessageToAgent, sendFileToAgent } from '../../api/chat';
import { apiUrl, resolveApiAssetUrl } from '../../api/client';
import { notifyAttentionNeeded } from '../../hooks/useNotifications';
import { useAuthStore } from '../../stores/authStore';
import { useChatStore } from '../../stores/chatStore';
import { useThemeStore } from '../../stores/themeStore';
import { APP_NAME } from '../../config/appConfig';

interface UIComponentsProps {
  chatId: string;
  message: Record<string, unknown>;
  isActive?: boolean;
  embedded?: boolean;
}

const DISPLAY_ONLY = [
  'image_output_display_ui_component',
  'video_output_display_ui_component',
  'canvas_output_display_ui_component',
  'artboard_output_display_ui_component',
];

function prettifyComponentName(name: string | undefined): string {
  if (!name) return 'component';
  return name
    .replace(/[:_]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function buildAttentionNotification(title: string, description: string): { title: string; body: string } {
  if (title) {
    return {
      title,
      body: description || 'Needs your attention.',
    };
  }

  if (description) {
    return {
      title: APP_NAME,
      body: description,
    };
  }

  return {
    title: APP_NAME,
    body: 'An input form is ready for your attention.',
  };
}

function isAttentionInputComponent(
  name: string | undefined,
  hasFields: boolean,
): boolean {
  if (name === 'ask_user_input' || name === 'dynamic_form' || name === 'common:dynamic-form') {
    return true;
  }

  return hasFields;
}

function buildResumeMessage(
  values: Record<string, unknown>,
  message: string | undefined,
  name: string | undefined,
  uiProps: Record<string, unknown> | undefined,
): string {
  if (message?.trim()) {
    return message.trim();
  }

  const formTitle =
    typeof values.form_title === 'string'
      ? values.form_title
      : typeof uiProps?.title === 'string'
        ? uiProps.title
        : undefined;
  if (formTitle) {
    return `Submitted "${formTitle}".`;
  }

  const userAction =
    typeof values.user_action === 'string' ? values.user_action : undefined;
  if (userAction) {
    return `User chose "${userAction}".`;
  }

  return `Submitted ${prettifyComponentName(name)}.`;
}

function attachResumeIdentifiers(
  values: Record<string, unknown>,
  uiProps: Record<string, unknown> | undefined,
): Record<string, unknown> {
  const enrichedValues = { ...values };
  const requestId =
    typeof uiProps?.request_id === 'string' && uiProps.request_id
      ? uiProps.request_id
      : null;
  const sessionId =
    typeof uiProps?.session_id === 'string' && uiProps.session_id
      ? uiProps.session_id
      : null;

  if (requestId && typeof enrichedValues.request_id !== 'string') {
    enrichedValues.request_id = requestId;
  }
  if (sessionId && typeof enrichedValues.session_id !== 'string') {
    enrichedValues.session_id = sessionId;
  }

  return enrichedValues;
}

function DisplayOutputInterrupt({
  props,
  onContinue,
}: {
  props: Record<string, unknown>;
  onContinue: () => void;
}) {
  const imageUrls = (props.image_urls as string[]) || [];
  const videoUrls = (props.video_urls as string[]) || [];
  const resolvedImageUrls = imageUrls.map(resolveApiAssetUrl);
  const resolvedVideoUrls = videoUrls.map(resolveApiAssetUrl);
  const canvasUrls = (props.canvas_file_urls as string[]) || [];
  const artboardUrls = (props.artboard_file_urls as string[]) || [];
  const imageDescs = (props.image_descriptions as string[]) || [];
  const videoDescs = (props.video_descriptions as string[]) || [];

  const hasMedia = imageUrls.length > 0 || videoUrls.length > 0;
  const hasFiles = canvasUrls.length > 0 || artboardUrls.length > 0;

  return (
    <div className="flex flex-col gap-3 w-full">
      {resolvedImageUrls.length > 0 && (
        <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${Math.min(resolvedImageUrls.length, 3)}, 1fr)` }}>
          {resolvedImageUrls.map((url, i) => (
            <div key={url + i} className="flex flex-col gap-1">
              <div className="aspect-square rounded-lg overflow-hidden border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]">
                <img
                  src={url}
                  alt={imageDescs[i] || `Image ${i + 1}`}
                  className="w-full h-full object-cover"
                  loading="lazy"
                />
              </div>
              {imageDescs[i] && (
                <p className="text-xs text-[var(--alias-text---icons-tertiary)] px-0.5 line-clamp-2">{imageDescs[i]}</p>
              )}
            </div>
          ))}
        </div>
      )}
      {resolvedVideoUrls.length > 0 && (
        <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${Math.min(resolvedVideoUrls.length, 2)}, 1fr)` }}>
          {resolvedVideoUrls.map((url, i) => (
            <div key={url + i} className="flex flex-col gap-1">
              <div className="rounded-lg overflow-hidden border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)]">
                <video src={url} controls className="w-full" />
              </div>
              {videoDescs[i] && (
                <p className="text-xs text-[var(--alias-text---icons-tertiary)] px-0.5 line-clamp-2">{videoDescs[i]}</p>
              )}
            </div>
          ))}
        </div>
      )}
      {hasFiles && !hasMedia && (
        <div className="rounded-lg border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] p-4">
          <p className="text-sm text-[var(--alias-text---icons-secondary)]">
            {canvasUrls.length > 0 && `${canvasUrls.length} canvas file(s) generated.`}
            {artboardUrls.length > 0 && `${artboardUrls.length} artboard file(s) generated.`}
          </p>
        </div>
      )}
      <button
        onClick={onContinue}
        className="self-start rounded-lg bg-[var(--alias-fill-info-solid)] px-4 py-1.5 text-sm font-medium text-[var(--alias-text---icons-onfill)] hover:bg-[var(--alias-fill-info-solidhover)] transition-colors cursor-pointer"
      >
        Continue
      </button>
    </div>
  );
}

export function UIComponents({ chatId, message, isActive, embedded }: UIComponentsProps) {
  const { workspaceId, userId, email, lockedAgentId } = useAuthStore();
  const refreshBrowserSession = useChatStore((state) => state.refreshBrowserSession);
  const colorMode = useThemeStore((s) => s.colorMode);
  const [submitted, setSubmitted] = useState(false);
  const lastAttentionNotificationKeyRef = useRef<string | null>(null);
  const messageId =
    String(
      (message as Record<string, unknown>).message_db_id ??
        (message as Record<string, unknown>).id ??
        '',
    ) || '';

  const ui = (message.additional_kwargs as Record<string, unknown>)?.ui_components as Record<string, unknown> | undefined;
  const name = ui?.name as string | undefined;
  const uiProps = (ui?.props || {}) as Record<string, unknown>;
  const isSpreadsheetComponent =
    name === 'spreadsheet_editor' || name === 'common:spreadsheet-editor';
  const isPersistentDisplay = uiProps.mode === 'display' || name === 'display_3d' || name === 'display_3d_ui_component';
  const isSubmittedState = !!(ui?.submitted || ui?.submitted_values);
  const attentionTitle = typeof uiProps.title === 'string' ? uiProps.title.trim() : '';
  const attentionDescription =
    typeof uiProps.description === 'string' ? uiProps.description.trim() : '';
  const hasAttentionFields = Array.isArray(uiProps.fields) && uiProps.fields.length > 0;
  const requestId =
    typeof uiProps.request_id === 'string' && uiProps.request_id
      ? uiProps.request_id
      : '';
  const attentionNotificationKey = useMemo(() => {
    const keyBase = messageId || requestId || `${name || 'component'}:${chatId}`;
    return `${chatId}:${keyBase}:attention-input`;
  }, [chatId, messageId, name, requestId]);

  useEffect(() => {
    if (uiProps.mode === 'display' || !isAttentionInputComponent(name, hasAttentionFields) || !isActive || isSubmittedState) {
      return;
    }
    if (lastAttentionNotificationKeyRef.current === attentionNotificationKey) {
      return;
    }

    lastAttentionNotificationKeyRef.current = attentionNotificationKey;
    notifyAttentionNeeded(buildAttentionNotification(attentionTitle, attentionDescription));
  }, [
    attentionDescription,
    hasAttentionFields,
    attentionNotificationKey,
    attentionTitle,
    isActive,
    isSubmittedState,
    name,
  ]);

  if (!name) return null;

  const handleSubmit = async (values: Record<string, unknown>, msg?: string) => {
    if (!workspaceId) return;
    const resumeValues = attachResumeIdentifiers(values, uiProps);
    const response = await sendMessageToAgent(
      workspaceId, userId, email, chatId,
      buildResumeMessage(resumeValues, msg, name, uiProps),
      true,
      { resumeValues, agentId: lockedAgentId },
    );
    const sessionId =
      typeof resumeValues.session_id === 'string' ? resumeValues.session_id : null;
    if (response.ok && sessionId) {
      refreshBrowserSession(sessionId);
    }
  };

  if (DISPLAY_ONLY.includes(name)) {
    const props = uiProps;
    const isResume = props.resume === true;
    if (!isResume) return null;
    if (!isActive) return null;
    if (ui?.submitted || submitted) return null;

    return (
      <DisplayOutputInterrupt
        props={props}
        onContinue={() => {
          setSubmitted(true);
          handleSubmit({ acknowledged: true }, 'Output reviewed.');
        }}
      />
    );
  }

  const entry = registry.lookup(name);
  if (!entry) {
    console.warn('[UIComponents] No registry entry for:', name);
    return null;
  }

  if (!isPersistentDisplay && !isActive && !ui?.submitted && !ui?.submitted_values) return null;

  const handleFileUpload = async (formData: FormData, onProgress?: (percent: number) => void) => {
    if (!workspaceId) return { status: 'ERROR' };
    return sendFileToAgent(workspaceId, formData, onProgress, chatId);
  };

  const hostContext = {
    workspaceId: workspaceId || '',
    userId: userId || '',
    email: email || '',
    conversationId: chatId,
    messageId,
    isActive: !!isActive,
    embedded: !!embedded,
    submitted: ui?.submitted as boolean | undefined,
    submittedValues: ui?.submitted_values as Record<string, unknown> | undefined,
    uiProps: {
      ...((ui?.props || {}) as Record<string, unknown>),
      _componentName: name,
      theme: 'Mode 1',
      colorMode,
    },
    meta: (message?.meta ?? {}) as Record<string, unknown>,
    onSubmit: handleSubmit,
    onFileUpload: handleFileUpload,
    apiUrl,
  };

  if (entry.type === 'webcomponent' && entry.tagName) {
    return (
      <div
        className={`min-w-0 max-w-full ${isSpreadsheetComponent ? 'overflow-x-visible overflow-y-hidden' : 'overflow-hidden'}`}
        data-theme="Mode 1"
        data-color-mode={colorMode}
        style={isSubmittedState ? undefined : entry.containerStyle}
      >
        <WebComponentRenderer
          tagName={entry.tagName}
          hostContext={hostContext}
          colorMode={colorMode}
          onSubmit={handleSubmit}
        />
      </div>
    );
  }

  const Component = entry.component;
  if (!Component) return null;

  return (
    <div
      className={embedded
        ? "min-w-0 max-w-full w-full"
        : `min-w-0 max-w-full [&_*]:min-w-0 ${isSpreadsheetComponent ? 'overflow-x-visible overflow-y-hidden' : 'overflow-hidden'}`
      }
      data-theme="Mode 1"
      data-color-mode={colorMode}
      style={embedded || isSubmittedState ? undefined : entry.containerStyle}
    >
      <Component {...hostContext} />
    </div>
  );
}
