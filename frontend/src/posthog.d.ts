interface Window {
  posthog?: {
    init: (apiKey: string, config?: Record<string, unknown>) => void;
    identify: (distinctId: string, properties?: Record<string, unknown>) => void;
    reset: () => void;
    capture: (event: string, properties?: Record<string, unknown>) => void;
  };
}
