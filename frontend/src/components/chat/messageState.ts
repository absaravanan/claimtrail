import type { Message } from '../../stores/chatStore';

type MessageLike = Partial<Message> & {
  id?: string;
  message_db_id?: string;
  meta?: Record<string, unknown>;
};

export function getMessageClientMessageId(message: MessageLike | null | undefined): string | null {
  if (!message) return null;
  if (typeof message.client_message_id === 'string' && message.client_message_id) {
    return message.client_message_id;
  }
  const metaClientId = message.meta?.client_message_id;
  return typeof metaClientId === 'string' && metaClientId ? metaClientId : null;
}

export function dedupeMessagesByIdentity<T extends MessageLike>(messages: T[]): T[] {
  const seen = new Set<string>();
  return messages.filter((msg) => {
    const keys = [
      typeof msg.id === 'string' && msg.id ? `id:${msg.id}` : null,
      typeof msg.message_db_id === 'string' && msg.message_db_id
        ? `db:${msg.message_db_id}`
        : null,
      getMessageClientMessageId(msg) ? `client:${getMessageClientMessageId(msg)}` : null,
    ].filter(Boolean) as string[];

    for (const key of keys) {
      if (seen.has(key)) return false;
    }
    keys.forEach((key) => seen.add(key));
    return true;
  });
}

function mergeMessage(existing: Message, incoming: Partial<Message>, requestId?: string): Message {
  const shouldPreserveVisibleState =
    existing.hidden === false &&
    incoming.hidden === true &&
    !(
      (typeof incoming.id === 'string' && incoming.id && incoming.id === existing.id) ||
      (typeof incoming.message_db_id === 'string' &&
        incoming.message_db_id &&
        incoming.message_db_id === existing.message_db_id)
    );

  return {
    ...existing,
    ...incoming,
    hidden: shouldPreserveVisibleState ? existing.hidden : (incoming.hidden ?? existing.hidden),
    request_id: requestId ?? incoming.request_id ?? existing.request_id,
    chatId: existing.chatId ?? incoming.chatId,
    client_message_id:
      getMessageClientMessageId(incoming) ??
      getMessageClientMessageId(existing) ??
      existing.client_message_id,
  };
}

export function mergeSseUserMessage(
  prev: Message[],
  incoming: Partial<Message>,
  activeChatId: string | null,
  requestId?: string,
  additionalKwargs?: Message['additional_kwargs'],
): Message[] {
  const incomingClientMessageId = getMessageClientMessageId(incoming);
  const incomingMessageId = typeof incoming.id === 'string' ? incoming.id : null;
  const incomingDbId =
    typeof incoming.message_db_id === 'string' ? incoming.message_db_id : null;

  let matchIndex = prev.findIndex(
    (message) =>
      (incomingMessageId && message.id === incomingMessageId) ||
      (incomingDbId && message.message_db_id === incomingDbId),
  );

  if (matchIndex === -1 && incomingClientMessageId) {
    matchIndex = prev.findIndex(
      (message) =>
        message.role === 'user' &&
        getMessageClientMessageId(message) === incomingClientMessageId,
    );
  }

  if (
    matchIndex === -1 &&
    requestId &&
    !incomingMessageId &&
    !incomingDbId &&
    !incomingClientMessageId
  ) {
    matchIndex = prev.findIndex(
      (message) =>
        message.role === 'user' &&
        message.request_id === requestId &&
        !message.message_db_id &&
        (!activeChatId || !message.chatId || message.chatId === activeChatId),
    );
  }

  if (matchIndex === -1) {
    for (let i = prev.length - 1; i >= 0; i -= 1) {
      const message = prev[i];
      if (
        message.role === 'user' &&
        !message.message_db_id &&
        (!activeChatId || message.chatId === activeChatId)
      ) {
        matchIndex = i;
        break;
      }
    }
  }

  if (matchIndex !== -1) {
    const next = [...prev];
    next[matchIndex] = mergeMessage(next[matchIndex], {
      ...incoming,
      additional_kwargs: additionalKwargs,
    }, requestId);
    return dedupeMessagesByIdentity(next);
  }

  return dedupeMessagesByIdentity([
    ...prev,
    {
      ...incoming,
      request_id: requestId,
      chatId: activeChatId ?? undefined,
      client_message_id: incomingClientMessageId ?? undefined,
      additional_kwargs: additionalKwargs,
    } as Message,
  ]);
}

export function mergeHydratedMessages(
  prev: Message[],
  chatResponse: Message[],
  conversationId: string,
): Message[] {
  const hydratedMessages = chatResponse.map((message) => ({
    ...message,
    chatId: conversationId,
  }));
  const apiIds = new Set<string>();
  const apiClientIds = new Set<string>();

  for (const message of hydratedMessages) {
    if (message.id) apiIds.add(message.id);
    if (message.message_db_id) apiIds.add(message.message_db_id);
    const clientMessageId = getMessageClientMessageId(message);
    if (clientMessageId) apiClientIds.add(clientMessageId);
  }

  const sseOnly = prev.filter((message) => {
    if (message?.type === 'thinking') return false;
    if (message?.chatId && message.chatId !== conversationId) return false;

    const dbId = message?.message_db_id;
    if (dbId) {
      if (apiIds.has(dbId)) return false;
      if (message?.id && apiIds.has(message.id)) return false;
      return true;
    }

    const clientMessageId = getMessageClientMessageId(message);
    if (clientMessageId && apiClientIds.has(clientMessageId)) return false;

    return message.role === 'user' && String(message.id ?? '').startsWith('opt-');
  });

  const pendingThinking = prev.filter(
    (message) => message?.type === 'thinking' && message?.chatId === conversationId,
  );

  return dedupeMessagesByIdentity([
    ...hydratedMessages,
    ...sseOnly,
    ...pendingThinking,
  ]);
}

export function hasUserMessageForRequest(
  messages: Message[],
  conversationId: string,
  requestId: string,
): boolean {
  return messages.some(
    (message) =>
      message.role === 'user' &&
      !message.hidden &&
      message.request_id === requestId &&
      (!message.chatId || message.chatId === conversationId),
  );
}
