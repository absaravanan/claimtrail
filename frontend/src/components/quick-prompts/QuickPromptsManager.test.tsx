import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { QuickPromptListItem, QuickPromptsEditorPane } from './QuickPromptsManager';

const SAMPLE_PROMPT = {
  quick_prompt_id: 'prompt-1',
  title: 'Launch listing cleanup',
  text: 'Clean up my listing data and flag missing attributes.',
  icon: null,
  scope_type: 'global' as const,
  user_id: null,
  sort_order: 2,
  is_active: true,
  show_in_empty_chat: true,
  created_at: null,
  updated_at: null,
  meta: {},
};

describe('QuickPromptsEditorPane', () => {
  it('renders an empty state when nothing is selected', () => {
    const html = renderToStaticMarkup(
      <QuickPromptsEditorPane
        mode="list"
        prompt={null}
        saving={false}
        managerMode="settings"
        onSave={() => {}}
        onCancel={() => {}}
      />,
    );

    expect(html).toContain('Select a prompt template');
    expect(html).toContain('personal prompt samples');
  });

  it('renders the edit form for an existing prompt', () => {
    const html = renderToStaticMarkup(
      <QuickPromptsEditorPane
        mode="edit"
        prompt={SAMPLE_PROMPT}
        saving={false}
        managerMode="admin"
        onSave={() => {}}
        onCancel={() => {}}
      />,
    );

    expect(html).toContain('Edit: Launch listing cleanup');
    expect(html).toContain('Global prompts appear for everyone');
    expect(html).toContain('Clean up my listing data and flag missing attributes.');
    expect(html).toContain('Update Prompt');
    expect(html).toContain('Show in empty chat');
  });

  it('renders a blank create form instead of reusing edited values', () => {
    const html = renderToStaticMarkup(
      <QuickPromptsEditorPane
        mode="create"
        prompt={SAMPLE_PROMPT}
        saving={false}
        managerMode="admin"
        onSave={() => {}}
        onCancel={() => {}}
      />,
    );

    expect(html).toContain('Create Prompt Template');
    expect(html).toContain('Create Prompt');
    expect(html).not.toContain('value="Launch listing cleanup"');
    expect(html).not.toContain('Clean up my listing data and flag missing attributes.');
  });

  it('renders a settings list item with a Use button and without metadata chips', () => {
    const html = renderToStaticMarkup(
      <QuickPromptListItem
        prompt={SAMPLE_PROMPT}
        isSelected={false}
        confirmDelete={null}
        mode="settings"
        onEdit={() => {}}
        onUse={() => {}}
        onDelete={() => {}}
        setConfirmDelete={() => {}}
      />,
    );

    expect(html).toContain('Use');
    expect(html).not.toContain('Order 2');
    expect(html).not.toContain('inactive');
  });
});
