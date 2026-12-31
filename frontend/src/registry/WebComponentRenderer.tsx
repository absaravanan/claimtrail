import React, { useEffect, useLayoutEffect, useRef } from 'react';
import type { CSSProperties } from 'react';
import type { ChatHostContext } from 'chat-component-types';

interface WebComponentRendererProps {
  tagName: string;
  hostContext: ChatHostContext & Record<string, unknown>;
  colorMode?: 'light' | 'dark';
  onSubmit?: (values: Record<string, unknown>, message?: string) => void;
  onCancel?: () => void;
  containerStyle?: CSSProperties;
}

export function WebComponentRenderer({
  tagName,
  hostContext,
  colorMode = 'light',
  onSubmit,
  onCancel,
  containerStyle,
}: WebComponentRendererProps) {
  const ref = useRef<HTMLElement>(null);

  useLayoutEffect(() => {
    if (!ref.current) return;
    ref.current.setAttribute('data-theme', 'Mode 1');
    ref.current.setAttribute('data-color-mode', colorMode);
    ref.current.classList.toggle('dark', colorMode === 'dark');
    Object.assign(ref.current, hostContext);
    if (typeof (ref.current as any).update === 'function') {
      (ref.current as any).update();
    }
  }, [hostContext, colorMode]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const handleSubmit = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      onSubmit?.(detail.values, detail.message);
    };
    const handleCancel = () => onCancel?.();

    el.addEventListener('component:submit', handleSubmit);
    el.addEventListener('component:cancel', handleCancel);
    return () => {
      el.removeEventListener('component:submit', handleSubmit);
      el.removeEventListener('component:cancel', handleCancel);
    };
  }, [onSubmit, onCancel]);

  return React.createElement(tagName, {
    ref,
    style: { width: '100%', height: '100%', ...containerStyle },
  });
}
