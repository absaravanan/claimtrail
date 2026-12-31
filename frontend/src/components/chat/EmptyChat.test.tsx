import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import EmptyChat from './EmptyChat';

describe('EmptyChat', () => {
  it('renders the quick prompt manager affordance below prompt chips', () => {
    const html = renderToStaticMarkup(
      <EmptyChat
        promptActive={false}
        setPromptActive={() => {}}
        promptText=""
        setPromptText={() => {}}
        promptFocusToken={0}
        promptSelectionMode="cursor-end"
        handleImageUpload={() => {}}
        uploadedImages={[]}
        removeImage={() => {}}
        onSubmit={() => {}}
        onViewAllImages={() => {}}
        setGalleryIsFromMessage={() => {}}
        onManageQuickPromptsClick={() => {}}
        quickPrompts={[
          { text: 'Prepare these images for Amazon listing standards', value: 'Prepare these images for Amazon listing standards' },
        ]}
      />,
    );

    expect(html).toContain('Prepare these images for Amazon listing standards');
    expect(html).toContain('More options');
  });
});
