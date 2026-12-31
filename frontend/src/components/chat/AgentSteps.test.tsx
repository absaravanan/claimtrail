import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { AgentSteps } from './AgentSteps';

describe('AgentSteps plan labels', () => {
  it('renders distinct visible labels for plans from different agents', () => {
    const content = [
      JSON.stringify({
        event: 'plan_update',
        message: 'Updated plan.',
        action: 'update',
        plan_label: 'Bug Report Agent plan',
        agent_label: 'Bug Report Agent',
        plan: {
          plan_id: 'plan-1',
          agent_id: 'bug_report_agent',
          counts: { in_progress: 1, pending: 1 },
          items: [],
        },
      }),
      JSON.stringify({
        event: 'plan_update',
        message: 'Updated plan.',
        action: 'update',
        plan_label: 'Browser Agent plan',
        agent_label: 'Browser Agent',
        plan: {
          plan_id: 'plan-2',
          agent_id: 'browser_agent',
          counts: { completed: 1, pending: 2 },
          items: [],
        },
      }),
    ].join('\n');

    const html = renderToStaticMarkup(<AgentSteps content={content} />);

    expect(html).toContain('Bug Report Agent plan');
    expect(html).toContain('Browser Agent plan');
    expect(html).toContain('1 In Progress • 1 Pending');
    expect(html).toContain('2 Pending • 1 Completed');
  });

  it('falls back to plan summary when explicit labels are missing', () => {
    const content = JSON.stringify({
      event: 'plan_update',
      message: 'Updated plan.',
      action: 'update',
      plan: {
        plan_id: 'plan-legacy',
        summary: 'Investigate duplicate issue flow',
        source_summary: 'Legacy summary',
        counts: { pending: 2 },
        items: [],
      },
    });

    const html = renderToStaticMarkup(<AgentSteps content={content} />);

    expect(html).toContain('Investigate duplicate issue flow');
    expect(html).toContain('2 Pending');
  });
});
