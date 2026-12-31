import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  cancelConversationRequest,
  searchAdminConversations,
  searchConversations,
  sendMessageToAgent,
} from './chat';
import { apiFetch, getEncTokenValue, withRbacHeaders } from './client';

vi.mock('./client', () => ({
  apiFetch: vi.fn(),
  apiUrl: vi.fn(),
  getEncTokenValue: vi.fn(() => null),
  withRbacHeaders: vi.fn(() => ({ 'X-Workspace-Id': 'rbac-ws-1' })),
}));

const mockedApiFetch = vi.mocked(apiFetch);
const mockedGetEncTokenValue = vi.mocked(getEncTokenValue);
const mockedWithRbacHeaders = vi.mocked(withRbacHeaders);

function okResponse(data: unknown = {}) {
  return {
    ok: true,
    json: async () => ({ data }),
  } as Response;
}

describe('searchConversations', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
  });

  it('calls the conversation search endpoint with a trimmed query', async () => {
    mockedApiFetch.mockResolvedValue(
      okResponse({
        results: [
          {
            conversation_id: 'conv-1',
            message_id: 'msg-1',
            conversation_title: 'Budget review',
            snippet: 'Budget review discussion',
            matched_on: 'message',
            rank: 0.9,
          },
        ],
      }),
    );

    const result = await searchConversations('ws-1', '  budget review  ', 15);

    expect(mockedApiFetch).toHaveBeenCalledWith(
      '/conversations-search?q=budget+review&limit=15&workspace_id=ws-1',
    );
    expect(result).toHaveLength(1);
    expect(result[0].conversation_id).toBe('conv-1');
  });

  it('short-circuits empty queries without hitting the network', async () => {
    const result = await searchConversations('ws-1', '   ');

    expect(mockedApiFetch).not.toHaveBeenCalled();
    expect(result).toEqual([]);
  });
});

describe('searchAdminConversations', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
    mockedWithRbacHeaders.mockClear();
  });

  it('calls the admin conversation search endpoint with RBAC headers', async () => {
    mockedApiFetch.mockResolvedValue(
      okResponse({
        results: [
          {
            conversation_id: 'conv-2',
            workspace_id: 'ws-9',
            message_id: 'msg-5',
            conversation_title: 'Ops review',
            snippet: 'Backlog aged beyond SLA',
            matched_on: 'message',
            rank: 0.95,
          },
        ],
      }),
    );

    const result = await searchAdminConversations('  ops review  ', {
      workspaceId: 'ws-9',
      limit: 15,
    });

    expect(mockedWithRbacHeaders).toHaveBeenCalled();
    expect(mockedApiFetch).toHaveBeenCalledWith(
      '/admin/conversations-search?q=ops+review&limit=15&workspace_id=ws-9',
      { headers: { 'X-Workspace-Id': 'rbac-ws-1' } },
    );
    expect(result).toHaveLength(1);
    expect(result[0].workspace_id).toBe('ws-9');
  });

  it('short-circuits empty admin queries without hitting the network', async () => {
    const result = await searchAdminConversations('   ');

    expect(mockedApiFetch).not.toHaveBeenCalled();
    expect(result).toEqual([]);
  });
});

describe('cancelConversationRequest', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
  });

  it('calls the request cancellation endpoint', async () => {
    mockedApiFetch.mockResolvedValue(okResponse());

    await cancelConversationRequest('ws-1', 'conv-1', 'req-1');

    expect(mockedApiFetch).toHaveBeenCalledWith(
      '/conversations/conv-1/requests/req-1/cancel?workspace_id=ws-1',
      { method: 'POST' },
    );
  });
});

describe('sendMessageToAgent', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
    mockedGetEncTokenValue.mockReset();
    mockedGetEncTokenValue.mockReturnValue(null);
  });

  it('does not require email or userId to enqueue a message', async () => {
    mockedApiFetch.mockResolvedValue(okResponse());

    await sendMessageToAgent('ws-1', '', '', 'conv-1', 'hello');

    expect(mockedApiFetch).toHaveBeenCalledWith('/conversations/send', {
      method: 'POST',
      body: JSON.stringify({
        message: 'hello',
        conversation_id: 'conv-1',
        workspace_id: 'ws-1',
        is_hidden: false,
        enc_token: null,
      }),
    });
  });
});
