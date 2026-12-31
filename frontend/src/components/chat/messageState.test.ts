import { describe, expect, it } from 'vitest';

import type { Message } from '../../stores/chatStore';
import {
  hasUserMessageForRequest,
  mergeHydratedMessages,
  mergeSseUserMessage,
} from './messageState';

describe('messageState', () => {
  it('reconciles an SSE user message with the optimistic row via client message id', () => {
    const optimistic: Message = {
      id: 'opt-1',
      client_message_id: 'client-1',
      role: 'user',
      type: 'message',
      content: 'hello',
      chatId: 'chat-1',
    };

    const result = mergeSseUserMessage(
      [optimistic],
      {
        id: 'db-1',
        message_db_id: 'db-1',
        client_message_id: 'client-1',
        role: 'user',
        content: 'hello',
      },
      'chat-1',
      'req-1',
    );

    expect(result).toEqual([
      {
        id: 'db-1',
        message_db_id: 'db-1',
        client_message_id: 'client-1',
        role: 'user',
        type: 'message',
        content: 'hello',
        chatId: 'chat-1',
        request_id: 'req-1',
        additional_kwargs: undefined,
      },
    ]);
  });

  it('drops the optimistic duplicate when hydrated messages include the persisted user row', () => {
    const optimistic: Message = {
      id: 'opt-1',
      client_message_id: 'client-1',
      role: 'user',
      type: 'message',
      content: 'first prompt',
      chatId: 'chat-1',
    };
    const thinking: Message = {
      id: 'thinking-1',
      role: 'assistant',
      type: 'thinking',
      content: null,
      chatId: 'chat-1',
      request_id: 'req-1',
    };
    const hydrated: Message = {
      id: 'db-1',
      client_message_id: 'client-1',
      role: 'user',
      type: 'message',
      content: 'first prompt',
      request_id: 'req-1',
      meta: { client_message_id: 'client-1' },
    };

    const result = mergeHydratedMessages(
      [optimistic, thinking],
      [hydrated],
      'chat-1',
    );

    expect(result).toEqual([{ ...hydrated, chatId: 'chat-1' }, thinking]);
  });

  it('appends a hidden follow-up user message instead of replacing the visible prompt', () => {
    const existing: Message = {
      id: 'msg-visible',
      message_db_id: 'msg-visible',
      client_message_id: 'client-1',
      role: 'user',
      type: 'message',
      content: 'upload in the browser',
      hidden: false,
      chatId: 'chat-1',
      request_id: 'req-1',
    };

    const result = mergeSseUserMessage(
      [existing],
      {
        id: 'msg-hidden',
        message_db_id: 'msg-hidden',
        role: 'user',
        content: 'User clicked "Continue" on form "Browser Task"',
        hidden: true,
      },
      'chat-1',
      'req-1',
    );

    expect(result).toEqual([
      existing,
      {
        id: 'msg-hidden',
        message_db_id: 'msg-hidden',
        role: 'user',
        content: 'User clicked "Continue" on form "Browser Task"',
        hidden: true,
        request_id: 'req-1',
        chatId: 'chat-1',
        client_message_id: undefined,
        additional_kwargs: undefined,
      },
    ]);
  });

  it('does not let a non-exact merge flip a visible user row to hidden', () => {
    const existing: Message = {
      id: 'opt-1',
      client_message_id: 'client-1',
      role: 'user',
      type: 'message',
      content: 'upload in the browser',
      hidden: false,
      chatId: 'chat-1',
      request_id: 'req-1',
    };

    const result = mergeSseUserMessage(
      [existing],
      {
        id: 'db-1',
        message_db_id: 'db-1',
        client_message_id: 'client-1',
        role: 'user',
      content: 'upload in the browser',
        hidden: true,
      },
      'chat-1',
      'req-1',
    );

    expect(result).toEqual([
      {
        id: 'db-1',
        message_db_id: 'db-1',
        client_message_id: 'client-1',
        role: 'user',
        type: 'message',
      content: 'upload in the browser',
        hidden: false,
        chatId: 'chat-1',
        request_id: 'req-1',
        additional_kwargs: undefined,
      },
    ]);
  });

  it('detects whether the active request already has a user message', () => {
    const messages: Message[] = [
      {
        id: 'msg-1',
        role: 'user',
        type: 'message',
        content: 'hello',
        request_id: 'req-1',
      },
      {
        id: 'msg-2',
        role: 'assistant',
        type: 'message',
        content: 'hi',
        request_id: 'req-1',
      },
    ];

    expect(hasUserMessageForRequest(messages, 'chat-1', 'req-1')).toBe(true);
    expect(hasUserMessageForRequest(messages, 'chat-1', 'req-2')).toBe(false);
  });

  it('ignores hidden user messages when checking whether a visible prompt exists', () => {
    const messages: Message[] = [
      {
        id: 'msg-hidden',
        role: 'user',
        type: 'message',
        content: 'User clicked "Continue" on form "Login Option"',
        hidden: true,
        request_id: 'req-1',
      },
      {
        id: 'msg-2',
        role: 'assistant',
        type: 'message',
        content: 'Please provide login details',
        request_id: 'req-1',
      },
    ];

    expect(hasUserMessageForRequest(messages, 'chat-1', 'req-1')).toBe(false);
  });
});
