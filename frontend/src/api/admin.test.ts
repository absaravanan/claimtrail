import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  allowSkillForAgent,
  assignDefaultSkillToAgent,
  createEval,
  listAdminEvals,
  listEvalPromptRuns,
  runEval,
  listAgentSkills,
  removeSkillAssignmentsForAgent,
} from './admin';
import { apiFetch } from './client';

vi.mock('./client', () => ({
  apiFetch: vi.fn(),
  apiUrl: vi.fn(),
  withRbacHeaders: vi.fn((headers?: HeadersInit) => headers ?? {}),
}));

const mockedApiFetch = vi.mocked(apiFetch);

function okResponse(data: unknown = {}) {
  return {
    ok: true,
    json: async () => ({ data }),
  } as Response;
}

describe('admin skill assignment helpers', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
  });

  it('lists agent skills through the existing assignment endpoint', async () => {
    mockedApiFetch.mockResolvedValue(
      okResponse({
        agent_id: 'browser_agent',
        default_skill_ids: ['generic_browser_skill'],
        skills: [],
      }),
    );

    const result = await listAgentSkills('browser_agent', { workspace_id: 'ws-1' });

    expect(mockedApiFetch).toHaveBeenCalledWith(
      '/agents/browser_agent/skills?workspace_id=ws-1',
    );
    expect(result.agent_id).toBe('browser_agent');
    expect(result.default_skill_ids).toEqual(['generic_browser_skill']);
  });

  it('assigns default-loaded skills to an agent', async () => {
    mockedApiFetch.mockResolvedValue(okResponse({}));

    await assignDefaultSkillToAgent(
      'browser_agent',
      'generic_browser_skill',
      { source: 'test' },
    );

    expect(mockedApiFetch).toHaveBeenCalledWith(
      '/agents/browser_agent/skills/generic_browser_skill',
      {
        method: 'PUT',
        body: JSON.stringify({ meta: { source: 'test' } }),
      },
    );
  });

  it('assigns allowed skills to an agent', async () => {
    mockedApiFetch.mockResolvedValue(okResponse({}));

    await allowSkillForAgent(
      'browser_agent',
      'generic_browser_template_skill',
      { source: 'test' },
    );

    expect(mockedApiFetch).toHaveBeenCalledWith(
      '/agents/browser_agent/skills/generic_browser_template_skill/allow',
      {
        method: 'PUT',
        body: JSON.stringify({ meta: { source: 'test' } }),
      },
    );
  });

  it('removes all assignments for one agent-skill pair', async () => {
    mockedApiFetch.mockResolvedValue(okResponse({}));

    await removeSkillAssignmentsForAgent(
      'browser_agent',
      'generic_browser_skill',
    );

    expect(mockedApiFetch).toHaveBeenCalledWith(
      '/agents/browser_agent/skills/generic_browser_skill',
      {
        method: 'DELETE',
      },
    );
  });
});

describe('eval api helpers', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
  });

  it('parses paginated evals from response meta', async () => {
    mockedApiFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        data: [
          {
            eval_id: 'eval-1',
            name: 'Regression suite',
            description: 'Covers top-level agent flows',
            agent_id: 'browser_agent',
            workspace_id: 'ws-1',
            created_by: 'user-1',
            is_active: true,
            prompt_count: 3,
            meta: {},
          },
        ],
        meta: {
          total_count: 1,
          page: 1,
          page_size: 20,
        },
      }),
    } as Response);

    const result = await listAdminEvals({ page: 1, page_size: 20, q: 'regression' });

    expect(mockedApiFetch).toHaveBeenCalledWith('/admin/evals?page=1&page_size=20&q=regression', expect.any(Object));
    expect(result.total_count).toBe(1);
    expect(result.data[0].eval_id).toBe('eval-1');
  });

  it('creates evals through the admin endpoint', async () => {
    mockedApiFetch.mockResolvedValue(
      okResponse({
        eval_id: 'eval-1',
        name: 'Regression suite',
        description: 'Covers top-level agent flows',
        agent_id: 'browser_agent',
        workspace_id: 'ws-1',
        created_by: 'user-1',
        is_active: true,
        prompt_count: 1,
        prompts: [
          {
            prompt_id: 'prompt-1',
            position: 0,
            name: 'Smoke test',
            prompt_text: 'Open the app and summarize the page.',
            meta: {},
          },
        ],
        meta: {},
      }),
    );

    await createEval({
      name: 'Regression suite',
      description: 'Covers top-level agent flows',
      agent_id: 'browser_agent',
      workspace_id: 'ws-1',
      prompts: [
        {
          name: 'Smoke test',
          prompt_text: 'Open the app and summarize the page.',
        },
      ],
    });

    expect(mockedApiFetch).toHaveBeenCalledWith('/admin/evals', {
      method: 'POST',
      body: JSON.stringify({
        name: 'Regression suite',
        description: 'Covers top-level agent flows',
        agent_id: 'browser_agent',
        workspace_id: 'ws-1',
        prompts: [
          {
            name: 'Smoke test',
            prompt_text: 'Open the app and summarize the page.',
          },
        ],
      }),
      headers: {},
    });
  });

  it('runs an eval with a worker count', async () => {
    mockedApiFetch.mockResolvedValue(
      okResponse({
        run_id: 'run-1',
        eval_id: 'eval-1',
        workspace_id: 'ws-1',
        started_by: 'user-1',
        agent_id: 'browser_agent',
        status: 'pending',
        worker_count: 4,
        total_prompts: 12,
        pending_prompt_count: 12,
        completed_prompt_count: 0,
        failed_prompt_count: 0,
        meta: {},
      }),
    );

    const result = await runEval('eval-1', 4);

    expect(mockedApiFetch).toHaveBeenCalledWith('/admin/evals/eval-1/runs', {
      method: 'POST',
      body: JSON.stringify({ worker_count: 4 }),
      headers: {},
    });
    expect(result.worker_count).toBe(4);
  });

  it('lists prompt runs for a run detail view', async () => {
    mockedApiFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        data: [
          {
            prompt_run_id: 'prompt-run-1',
            run_id: 'run-1',
            prompt_id: 'prompt-1',
            conversation_id: 'chat-1',
            request_id: 'req-1',
            position: 0,
            prompt_name: 'Smoke test',
            prompt_text: 'Open the app and summarize the page.',
            status: 'completed',
            final_output: 'The app loaded successfully.',
            meta: {},
          },
        ],
        meta: {
          total_count: 1,
          page: 1,
          page_size: 20,
        },
      }),
    } as Response);

    const result = await listEvalPromptRuns('run-1', { page: 1, page_size: 20 });

    expect(mockedApiFetch).toHaveBeenCalledWith('/admin/eval-runs/run-1/prompt-runs?page=1&page_size=20', expect.any(Object));
    expect(result.data[0].conversation_id).toBe('chat-1');
    expect(result.data[0].final_output).toBe('The app loaded successfully.');
  });
});
