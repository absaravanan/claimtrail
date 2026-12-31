import { lazy, Suspense } from 'react';
import type { ChatComponentProps } from 'chat-component-types';

const ThreeDModelViewer = lazy(() =>
  import('./ThreeDModelViewer').then((module) => ({ default: module.ThreeDModelViewer })),
);

export function ThreeDDisplayComponent({ uiProps }: ChatComponentProps) {
  const urls = Array.isArray(uiProps.model_urls)
    ? uiProps.model_urls.filter((value): value is string => typeof value === 'string' && value.length > 0)
    : [];
  const labels = Array.isArray(uiProps.labels) ? uiProps.labels : [];
  const title = typeof uiProps.title === 'string' ? uiProps.title : '3D artifacts';

  if (urls.length === 0) return null;

  return (
    <section className="w-full space-y-3" data-id="display-3d-ui-component">
      <div>
        <h3 className="text-sm font-semibold text-[var(--alias-text---icons-primary)]">{title}</h3>
        <p className="mt-0.5 text-xs text-[var(--alias-text---icons-tertiary)]">
          Drag to orbit, scroll to zoom, or open fullscreen.
        </p>
      </div>
      {urls.map((url, index) => (
        <div key={`${url}-${index}`} className="space-y-1.5">
          {typeof labels[index] === 'string' && labels[index] && (
            <p className="text-xs font-medium text-[var(--alias-text---icons-secondary)]">{labels[index]}</p>
          )}
          <div className="h-72 overflow-hidden rounded-xl sm:h-96">
            <Suspense fallback={<div className="flex h-full items-center justify-center rounded-xl bg-[#09101f] text-xs text-white/60">Loading 3D viewer…</div>}>
              <ThreeDModelViewer url={url} />
            </Suspense>
          </div>
        </div>
      ))}
    </section>
  );
}
