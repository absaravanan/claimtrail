import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App'

const POSTHOG_KEY = import.meta.env.VITE_POSTHOG_KEY as string;
const POSTHOG_API_HOST = import.meta.env.VITE_POSTHOG_API_HOST as string;

if (POSTHOG_KEY && POSTHOG_API_HOST && window.posthog) {
  window.posthog.init(POSTHOG_KEY, {
    api_host: POSTHOG_API_HOST,
    person_profiles: 'identified_only',
  });
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
