import type { ComponentProps } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useChatStore } from '../stores/chatStore';
import { AgentSettingsDialog } from './chat/AgentSettingsDialog';

/** Shared modal host for chat, patent workbench and other authenticated app routes. */
export function AgentSettingsHost() {
  const open = useChatStore(state => state.agentSettingsOpen);
  const section = useChatStore(state => state.agentSettingsSection);
  const autonomy = useChatStore(state => state.autonomy);
  const setAutonomy = useChatStore(state => state.setAutonomy);
  const close = useChatStore(state => state.closeAgentSettings);
  const setPrompt = useChatStore(state => state.setAgentSettingsPromptText);
  const navigate = useNavigate();
  const location = useLocation();
  if (!open) return null;
  return <AgentSettingsDialog
    autonomy={autonomy}
    setAutonomy={setAutonomy}
    initialSection={section as ComponentProps<typeof AgentSettingsDialog>['initialSection']}
    onClose={close}
    onUseQuickPrompt={text => {
      setPrompt(text);
      close();
      if (location.pathname !== '/' && !location.pathname.startsWith('/chat/')) navigate('/');
    }}
  />;
}
