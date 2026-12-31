import { describe, expect, it } from 'vitest';

import { extractClipboardImageFiles } from './clipboard';

function createClipboardItem({
  kind,
  type,
  file,
}: {
  kind: string;
  type: string;
  file: File | null;
}) {
  return {
    kind,
    type,
    getAsFile: () => file,
  };
}

describe('extractClipboardImageFiles', () => {
  it('returns only image files from clipboard items', () => {
    const imageFile = { name: 'screenshot.png', type: 'image/png' } as File;
    const textFile = { name: 'notes.txt', type: 'text/plain' } as File;

    const files = extractClipboardImageFiles({
      items: [
        createClipboardItem({ kind: 'file', type: 'image/png', file: imageFile }),
        createClipboardItem({ kind: 'string', type: 'text/plain', file: null }),
        createClipboardItem({ kind: 'file', type: 'text/plain', file: textFile }),
      ],
    });

    expect(files).toEqual([imageFile]);
  });

  it('returns an empty array when clipboard data is missing', () => {
    expect(extractClipboardImageFiles(null)).toEqual([]);
  });

  it('ignores image clipboard items that do not expose a file', () => {
    const files = extractClipboardImageFiles({
      items: [
        createClipboardItem({ kind: 'file', type: 'image/png', file: null }),
      ],
    });

    expect(files).toEqual([]);
  });
});
