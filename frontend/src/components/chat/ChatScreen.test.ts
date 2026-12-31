import { describe, expect, it } from 'vitest';

import type { PendingFile } from './PromptBar';
import {
  areAllUploadsReady,
  buildMessageWithAttachments,
  canAutoSendQueuedSubmission,
  hasFailedUploads,
  hasInProgressUploads,
} from './chatComposerSubmission';

function createPendingFile(
  id: string,
  uploadStatus: PendingFile['uploadStatus'],
  url?: string,
): PendingFile {
  return {
    id,
    file: new File(['test'], `${id}.png`, { type: 'image/png' }),
    isImage: true,
    uploadStatus,
    uploadResult: url
      ? {
          name: `${id}.png`,
          type: 'image/png',
          size: 4,
          meta: {},
          url,
        }
      : undefined,
  };
}

describe('chat composer attachment gating', () => {
  it('does not allow auto-send while any attachment is still uploading', () => {
    const files = [
      createPendingFile('ready-file', 'done', 'https://files.example/ready-file.png'),
      createPendingFile('uploading-file', 'uploading'),
    ];

    expect(hasInProgressUploads(files)).toBe(true);
    expect(canAutoSendQueuedSubmission(files)).toBe(false);
  });

  it('allows queued send only after every attachment has a completed upload URL', () => {
    const files = [
      createPendingFile('file-a', 'done', 'https://files.example/file-a.png'),
      createPendingFile('file-b', 'done', 'https://files.example/file-b.png'),
    ];

    expect(areAllUploadsReady(files)).toBe(true);
    expect(canAutoSendQueuedSubmission(files)).toBe(true);
  });

  it('keeps queued sends blocked when any attachment upload fails', () => {
    const files = [
      createPendingFile('file-a', 'done', 'https://files.example/file-a.png'),
      createPendingFile('file-b', 'error'),
    ];

    expect(hasFailedUploads(files)).toBe(true);
    expect(canAutoSendQueuedSubmission(files)).toBe(false);
  });

  it('builds the outgoing message with every uploaded attachment URL', () => {
    const files = [
      createPendingFile('file-a', 'done', 'https://files.example/file-a.png'),
      createPendingFile('file-b', 'done', 'https://files.example/file-b.png'),
    ];

    expect(buildMessageWithAttachments('Send these files', files)).toBe(
      'Send these files\n\nAttached file(s):\nhttps://files.example/file-a.png\nhttps://files.example/file-b.png',
    );
  });

  it('builds a clean attachment-only message without leading blank lines', () => {
    const files = [
      createPendingFile('file-a', 'done', 'https://files.example/file-a.png'),
    ];

    expect(buildMessageWithAttachments('   ', files)).toBe(
      'Attached file(s):\nhttps://files.example/file-a.png',
    );
  });
});
