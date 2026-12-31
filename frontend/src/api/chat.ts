import { apiFetch, apiUrl, getEncTokenValue, withRbacHeaders } from './client';

export type MessageReaction = 'like' | 'dislike' | null;

export interface MessageFeedback {
  feedback_id?: string | null;
  workspace_id?: string | null;
  conversation_id: string;
  message_id: string;
  user_id?: string | null;
  user_name?: string | null;
  reaction?: MessageReaction;
  comment?: string | null;
  bug_report?: string | null;
  meta?: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface MessageFeedbackUpsertPayload {
  reaction?: MessageReaction;
  comment?: string | null;
  bug_report?: string | null;
  meta?: Record<string, unknown>;
}

export interface ListWorkspaceFeedbackQuery {
  reaction?: 'like' | 'dislike';
  has_comment?: boolean;
  has_bug_report?: boolean;
  conversation_id?: string;
  start_date?: string;
  end_date?: string;
  page?: number;
  page_size?: number;
}

function withWorkspaceQuery(path: string, workspaceId?: string): string {
  if (!workspaceId) return path;
  const separator = path.includes('?') ? '&' : '?';
  return `${path}${separator}workspace_id=${encodeURIComponent(workspaceId)}`;
}

export async function loadChat(workspaceId: string, chatId: string) {
  try {
    const res = await apiFetch(withWorkspaceQuery(`/conversations/${chatId}/messages`, workspaceId));
    const json = await res.json();
    return json?.data?.messages ?? [];
  } catch (error) {
    console.error('Error fetching chat messages:', error);
    return [];
  }
}

export async function loadChatStatus(workspaceId: string, chatId: string) {
  try {
    const res = await apiFetch(withWorkspaceQuery(`/conversations/${chatId}/status`, workspaceId));
    const json = await res.json();
    return json?.data ?? {};
  } catch (error) {
    console.error('Error fetching chat status:', error);
    return {};
  }
}

export async function cancelConversationRequest(
  workspaceId: string,
  chatId: string,
  requestId: string,
) {
  return apiFetch(
    withWorkspaceQuery(`/conversations/${chatId}/requests/${requestId}/cancel`, workspaceId),
    { method: 'POST' },
  );
}

export async function loadChats(workspaceId: string) {
  if (!workspaceId) return [];
  try {
    const res = await apiFetch(withWorkspaceQuery('/conversations', workspaceId));
    const json = await res.json();
    return json?.data?.conversations ?? [];
  } catch (error) {
    console.error('Error fetching conversations:', error);
    return [];
  }
}

export interface ConversationSearchResult {
  conversation_id: string;
  workspace_id?: string | null;
  message_id?: string | null;
  conversation_title?: string | null;
  snippet: string;
  role?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  matched_on: 'message' | 'title';
  rank: number;
}

export interface ConversationSearchResponse {
  results: ConversationSearchResult[];
  query: string;
  total_count: number;
}

export async function searchConversations(
  workspaceId: string,
  query: string,
  limit = 20,
): Promise<ConversationSearchResult[]> {
  const normalizedQuery = query.trim();
  if (!workspaceId || !normalizedQuery) return [];

  try {
    const params = new URLSearchParams({
      q: normalizedQuery,
      limit: String(limit),
    });
    params.set('workspace_id', workspaceId);
    const res = await apiFetch(
      `/conversations-search?${params.toString()}`,
    );
    const json = await res.json();
    return json?.data?.results ?? [];
  } catch (error) {
    console.error('Error searching conversations:', error);
    return [];
  }
}

export async function searchAdminConversations(
  query: string,
  options: {
    workspaceId?: string;
    limit?: number;
  } = {},
): Promise<ConversationSearchResult[]> {
  const normalizedQuery = query.trim();
  if (!normalizedQuery) return [];

  try {
    const params = new URLSearchParams({
      q: normalizedQuery,
      limit: String(options.limit ?? 20),
    });
    if (options.workspaceId?.trim()) {
      params.set('workspace_id', options.workspaceId.trim());
    }

    const res = await apiFetch(`/admin/conversations-search?${params.toString()}`, {
      headers: withRbacHeaders(),
    });
    const json = await res.json();
    return json?.data?.results ?? [];
  } catch (error) {
    console.error('Error searching admin conversations:', error);
    return [];
  }
}

export interface ConversationStatusEntry {
  isProcessing: boolean;
  hasUnreadResponse: boolean;
  pendingAttentionInput?: {
    messageId?: string;
    requestId?: string;
    componentName?: string;
    title?: string;
    body?: string;
  };
}

export async function loadChatsStatus(workspaceId: string): Promise<Record<string, ConversationStatusEntry>> {
  if (!workspaceId) return {};
  try {
    const res = await apiFetch(withWorkspaceQuery('/conversations-status', workspaceId));
    const json = await res.json();
    const conversations = json?.data?.conversations ?? [];
    return conversations.reduce(
      (acc: Record<string, ConversationStatusEntry>, curr: {
        conversation_id: string;
        is_processing: boolean;
        has_unread_response?: boolean;
        pending_attention_input?: {
          message_id?: string;
          request_id?: string;
          component_name?: string;
          title?: string;
          body?: string;
        } | null;
      }) => {
        acc[curr.conversation_id] = {
          isProcessing: curr.is_processing,
          hasUnreadResponse: !!curr.has_unread_response,
          pendingAttentionInput: curr.pending_attention_input
            ? {
                messageId: curr.pending_attention_input.message_id,
                requestId: curr.pending_attention_input.request_id,
                componentName: curr.pending_attention_input.component_name,
                title: curr.pending_attention_input.title,
                body: curr.pending_attention_input.body,
              }
            : undefined,
        };
        return acc;
      },
      {} as Record<string, ConversationStatusEntry>,
    );
  } catch (error) {
    console.error('Error fetching conversations status:', error);
    return {};
  }
}

export async function markConversationRead(workspaceId: string, chatId: string) {
  try {
    await apiFetch(withWorkspaceQuery(`/conversations/${chatId}/mark-read`, workspaceId), {
      method: 'POST',
    });
  } catch (error) {
    console.error('Error marking conversation as read:', error);
  }
}

export interface AvailableModel {
  id: string;
  provider: string;
  label: string;
}

export interface AvailableModelsResponse {
  models: AvailableModel[];
  default: string;
}

export async function fetchAvailableModels(workspaceId: string): Promise<AvailableModelsResponse> {
  void workspaceId;
  try {
    const res = await apiFetch(`/models/available`);
    const json = await res.json();
    return json ?? { models: [], default: '' };
  } catch (error) {
    console.error('Error fetching available models:', error);
    return { models: [], default: '' };
  }
}

export async function sendMessageToAgent(
  workspaceId: string,
  userId: string | null | undefined,
  email: string | null | undefined,
  chatId: string,
  text: string,
  hidden = false,
  options: {
    clientMessageId?: string;
    resumeValues?: unknown;
    resume_values?: unknown;
    autonomy?: number;
    llmModel?: string | null;
    agentId?: string | null;
  } = {},
) {
  const payload: Record<string, unknown> = {
    message: text,
    conversation_id: chatId,
    workspace_id: workspaceId,
    is_hidden: hidden,
    enc_token: getEncTokenValue(),
  };

  if (userId) {
    payload.user_id = userId;
  }

  if (email) {
    payload.email = email;
  }

  if (options.clientMessageId) {
    payload.client_message_id = options.clientMessageId;
  }

  if (options.resumeValues !== undefined) {
    payload.resume_values = options.resumeValues;
    payload.resume_message = text;
  } else if (options.resume_values !== undefined) {
    payload.resume_values = options.resume_values;
    payload.resume_message = text;
  }

  if (options.autonomy !== undefined) {
    payload.autonomy = options.autonomy;
  }

  if (options.llmModel) {
    payload.llm_model = options.llmModel;
  }

  if (options.agentId) {
    payload.agent_id = options.agentId;
  }

  const res = await apiFetch('/conversations/send', {
    method: 'POST',
    body: JSON.stringify(payload),
  });

  return res;
}

export async function sendFileToAgent(
  workspaceId: string,
  formData: FormData,
  onProgress?: (percent: number) => void,
  conversationId?: string,
) {
  let uploadUrl = `/file-stores/upload/?workspace_id=${workspaceId}&allow_duplicates=true`;
  if (conversationId) {
    uploadUrl += `&conversation_id=${conversationId}`;
  }
  const url = apiUrl(uploadUrl);

  return new Promise<{ status: string; data?: { download_url: string; meta?: Record<string, unknown> } }>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.withCredentials = true;
    xhr.setRequestHeader('accept', 'application/json');

    if (onProgress) {
      xhr.upload.addEventListener('progress', (e) => {
        if (e.lengthComputable) {
          onProgress(Math.round((e.loaded / e.total) * 100));
        }
      });
    }

    xhr.addEventListener('load', () => {
      try {
        const json = JSON.parse(xhr.responseText);
        resolve(json);
      } catch {
        reject(new Error('Invalid JSON response'));
      }
    });

    xhr.addEventListener('error', () => reject(new Error('Upload failed')));
    xhr.addEventListener('abort', () => reject(new Error('Upload aborted')));

    xhr.send(formData);
  });
}

export async function renameChatTitle(workspaceId: string, chatId: string, title: string) {
  try {
    const res = await apiFetch(withWorkspaceQuery(`/conversations/${chatId}`, workspaceId), {
      method: 'PUT',
      body: JSON.stringify({ title }),
    });
    const json = await res.json();
    return json?.data;
  } catch (error) {
    console.error('Error updating chat title:', error);
    return {};
  }
}

export async function deleteChat(workspaceId: string, chatId: string) {
  try {
    const res = await apiFetch(withWorkspaceQuery(`/conversations/${chatId}`, workspaceId), {
      method: 'DELETE',
    });
    const json = await res.json();
    return json?.data;
  } catch (error) {
    console.error('Error deleting chat:', error);
    return {};
  }
}

export async function addMetadataToChat(
  workspaceId: string,
  chatId: string,
  metadata: Record<string, unknown>,
) {
  try {
    const res = await apiFetch(withWorkspaceQuery(`/conversations/${chatId}`, workspaceId), {
      method: 'PUT',
      body: JSON.stringify({ meta: metadata }),
    });
    const json = await res.json();
    return json?.data;
  } catch (error) {
    console.error('Error adding metadata to chat:', error);
    return {};
  }
}

export function getSSEUrl(workspaceId: string, chatId: string): string {
  return apiUrl(withWorkspaceQuery(`/conversations/${chatId}/stream`, workspaceId));
}

export async function getMessageFeedback(
  workspaceId: string,
  conversationId: string,
  messageId: string,
): Promise<MessageFeedback | null> {
  try {
    const res = await apiFetch(
      withWorkspaceQuery(`/conversations/${conversationId}/messages/${messageId}/feedback`, workspaceId),
    );
    const json = await res.json();
    return json?.data ?? null;
  } catch (error) {
    console.error('Error fetching message feedback:', error);
    return null;
  }
}

export async function upsertMessageFeedback(
  workspaceId: string,
  conversationId: string,
  messageId: string,
  payload: MessageFeedbackUpsertPayload,
): Promise<MessageFeedback | null> {
  try {
    const res = await apiFetch(
      withWorkspaceQuery(`/conversations/${conversationId}/messages/${messageId}/feedback`, workspaceId),
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
    const json = await res.json();
    return json?.data ?? null;
  } catch (error) {
    console.error('Error saving message feedback:', error);
    return null;
  }
}

export interface AdminConversation {
  conversation_id: string;
  workspace_id?: string | null;
  title?: string | null;
  is_hidden?: boolean;
  created_at?: string | null;
  updated_at?: string | null;
  message_count: number;
  user_id?: string | null;
  user_name?: string | null;
  user_email?: string | null;
}

export interface AdminConversationsQuery {
  workspace_id?: string;
  user_name?: string;
  start_date?: string;
  end_date?: string;
  sort_by?: string;
  sort_order?: string;
  page?: number;
  page_size?: number;
}

export async function loadAdminConversations(
  query: AdminConversationsQuery = {},
): Promise<{
  conversations: AdminConversation[];
  total_count: number;
  page: number;
  page_size: number;
}> {
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      params.set(key, String(value));
    }
  });

  const suffix = params.toString();
  const path = suffix ? `/admin/conversations?${suffix}` : '/admin/conversations';

  try {
    const res = await apiFetch(path, {
      headers: withRbacHeaders(),
    });
    const json = await res.json();
    return (
      json?.data ?? {
        conversations: [],
        total_count: 0,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
      }
    );
  } catch (error) {
    console.error('Error loading admin conversations:', error);
    return {
      conversations: [],
      total_count: 0,
      page: query.page ?? 1,
      page_size: query.page_size ?? 20,
    };
  }
}

export async function listWorkspaceFeedback(
  workspaceId: string,
  query: ListWorkspaceFeedbackQuery = {},
): Promise<{
  feedback: MessageFeedback[];
  total_count: number;
  page: number;
  page_size: number;
}> {
  const params = new URLSearchParams();
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined && value !== null) {
      params.set(key, String(value));
    }
  });

  params.set('workspace_id', workspaceId);
  const path = `/feedback?${params.toString()}`;

  try {
    const res = await apiFetch(path);
    const json = await res.json();
    return (
      json?.data ?? {
        feedback: [],
        total_count: 0,
        page: query.page ?? 1,
        page_size: query.page_size ?? 20,
      }
    );
  } catch (error) {
    console.error('Error listing workspace feedback:', error);
    return {
      feedback: [],
      total_count: 0,
      page: query.page ?? 1,
      page_size: query.page_size ?? 20,
    };
  }
}
