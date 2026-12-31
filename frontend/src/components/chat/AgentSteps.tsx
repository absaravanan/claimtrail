import { useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import { ChevronDown } from 'lucide-react';
import IcList, { IC_LIST_LEADING_OFFSET_PX } from './inchat/IcList';
import type { ThinkingStepsIconsState } from './inchat/ThinkingStepsIcons';

interface ToolStep {
  message: string;
  status: 'pending' | 'completed';
  description?: string;
  toolName?: string;
  key?: string;
}

interface SubAgentItem {
  kind: 'subAgent';
  label: string;
  agentName?: string;
  key: string;
}

interface ConversationPlanStepItem {
  id: string;
  content: string;
  status: string;
}

interface ConversationPlanPayload {
  planId: string;
  agentId: string;
  sourceSummary: string;
  summary: string;
  status: string;
  planningMode: string;
  notes: string;
  createdAt: string;
  lastUpdatedAt: string;
  counts: Record<string, number>;
  items: ConversationPlanStepItem[];
}

interface StepPlanData {
  label: string;
  plan: ConversationPlanPayload | null;
}

interface StepItem extends ToolStep {
  kind: 'step';
  planData?: StepPlanData;
}

interface PlanItem {
  kind: 'plan';
  label: string;
  plan: ConversationPlanPayload | null;
  key: string;
}

type ReasoningItem = StepItem | SubAgentItem | PlanItem;

function formatSubAgentLabel(agentName?: string) {
  const normalized = (agentName ?? '').trim();

  if (!normalized) return 'Using sub-agent...';
  return `Using ${normalized.replace(/\b\w/g, (char) => char.toUpperCase())}...`;
}

function formatAgentDisplayName(agentName?: string) {
  const normalized = (agentName ?? '').trim();
  if (!normalized) return '';
  return normalized
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function formatPlanLabel(options: {
  planLabel?: string;
  agentLabel?: string;
  plan?: ConversationPlanPayload | null;
  fallbackMessage?: string;
}) {
  const { planLabel, agentLabel, plan, fallbackMessage } = options;
  const explicitPlanLabel = (planLabel ?? '').trim();
  if (explicitPlanLabel) return explicitPlanLabel;

  const explicitAgentLabel = (agentLabel ?? '').trim();
  if (explicitAgentLabel) return `${explicitAgentLabel} plan`;

  const planAgentLabel = formatAgentDisplayName(plan?.agentId);
  if (planAgentLabel) return `${planAgentLabel} plan`;

  const planSummary = (plan?.summary ?? '').trim();
  if (planSummary) return planSummary;

  const sourceSummary = (plan?.sourceSummary ?? '').trim();
  if (sourceSummary) return sourceSummary;

  const message = (fallbackMessage ?? '').trim();
  return message || 'Plan updated';
}

function normalizePlanPayload(rawPlan: unknown): ConversationPlanPayload | null {
  if (!rawPlan || typeof rawPlan !== 'object') return null;
  const plan = rawPlan as Record<string, unknown>;
  const rawItems = Array.isArray(plan.items) ? plan.items : [];
  const items = rawItems
    .filter((item): item is Record<string, unknown> => !!item && typeof item === 'object')
    .map((item) => ({
      id: String(item.id ?? '').trim(),
      content: String(item.content ?? '').trim(),
      status: String(item.status ?? 'pending').trim().toLowerCase(),
    }))
    .filter((item) => item.id && item.content);

  const counts: Record<string, number> = {};
  const rawCounts = plan.counts;
  if (rawCounts && typeof rawCounts === 'object') {
    for (const [status, count] of Object.entries(rawCounts as Record<string, unknown>)) {
      if (typeof count === 'number' && Number.isFinite(count)) {
        counts[status] = count;
      }
    }
  }

  return {
    planId: String(plan.plan_id ?? '').trim(),
    agentId: String(plan.agent_id ?? '').trim(),
    sourceSummary: String(plan.source_summary ?? '').trim(),
    summary: String(plan.summary ?? '').trim(),
    status: String(plan.status ?? '').trim().toLowerCase(),
    planningMode: String(plan.planning_mode ?? '').trim().toLowerCase(),
    notes: String(plan.notes ?? '').trim(),
    createdAt: String(plan.created_at ?? '').trim(),
    lastUpdatedAt: String(plan.last_updated_at ?? '').trim(),
    counts,
    items,
  };
}

function titleCase(value: string) {
  return value
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function formatPlanCounts(counts: Record<string, number>) {
  const preferredOrder = ['in_progress', 'pending', 'completed', 'blocked', 'failed', 'cancelled', 'skipped'];
  const orderedEntries = [
    ...preferredOrder
      .filter((status) => typeof counts[status] === 'number' && counts[status] > 0)
      .map((status) => [status, counts[status]] as const),
    ...Object.entries(counts)
      .filter(([status, count]) => !preferredOrder.includes(status) && typeof count === 'number' && count > 0)
      .map(([status, count]) => [status, count] as const),
  ];

  if (orderedEntries.length === 0) return 'No steps yet';
  return orderedEntries
    .map(([status, count]) => `${count} ${titleCase(status)}`)
    .join(' • ');
}

function getStatusClasses(status: string) {
  switch (status) {
    case 'completed':
      return 'border-[var(--alias-border-success)] bg-[var(--alias-surface-success)] text-[var(--alias-text---icons-successcont)] dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200';
    case 'in_progress':
      return 'border-[var(--alias-border-info)] bg-[var(--alias-surface-info)] text-[var(--alias-text---icons-infocont)] dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-200';
    case 'blocked':
    case 'failed':
      return 'border-[var(--alias-border-error)] bg-[var(--alias-surface-error)] text-[var(--alias-text---icons-errorcont)] dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200';
    case 'cancelled':
    case 'skipped':
      return 'border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] text-[var(--alias-text---icons-tertiary)] dark:border-white/10 dark:bg-white/5 dark:text-white/60';
    default:
      return 'border-[var(--alias-border-warning)] bg-[var(--alias-surface-warning)] text-[var(--alias-text---icons-warningcont)] dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100';
  }
}

function parseSteps(content: string, previouslyStartedIds?: Set<string>): ReasoningItem[] {
  if (!content) return [];
  const lines = content.split('\n').filter((line) => line.trim());
  const steps: ReasoningItem[] = [];
  const stepIndexMap = new Map<string, number>();
  const baseMessages = new Map<number, string>();
  let activeStepIdx: number | null = null;

  for (const line of lines) {
    try {
      const parsed = JSON.parse(line);
      if (parsed?.event === 'sub_agent') {
        const key = parsed.id ?? parsed.agent_name ?? parsed.label ?? line;
        steps.push({
          kind: 'subAgent',
          label: parsed.label ?? formatSubAgentLabel(parsed.display_name ?? parsed.agent_name),
          agentName: parsed.agent_name,
          key: `sub-agent-${key}`,
        });
        continue;
      }
      if (parsed?.event === 'browser_action' && parsed?.action) {
        steps.push({ kind: 'step', message: parsed.action, status: 'completed' });
        continue;
      }
      if (parsed?.event === 'browser_session_started' && parsed?.message) {
        steps.push({ kind: 'step', message: parsed.message, status: 'completed' });
        continue;
      }
      if (parsed?.event === 'browser_session_ended') {
        continue;
      }
      if (parsed?.event === 'plan_update') {
        const plan = normalizePlanPayload(parsed.plan);
        const label = formatPlanLabel({
          planLabel: typeof parsed.plan_label === 'string' ? parsed.plan_label : undefined,
          agentLabel: typeof parsed.agent_label === 'string' ? parsed.agent_label : undefined,
          plan,
          fallbackMessage: typeof parsed.message === 'string' ? parsed.message : undefined,
        });

        const parentStepId = typeof parsed.step_id === 'string' ? parsed.step_id : undefined;
        const parentIdx = parentStepId ? stepIndexMap.get(parentStepId) : undefined;
        if (parentIdx !== undefined && steps[parentIdx]?.kind === 'step') {
          (steps[parentIdx] as StepItem).planData = { label, plan };
        } else {
          const key = String(
            parsed.plan?.plan_id
              ?? parsed.id
              ?? `${parsed.action ?? 'update'}-${steps.length}`,
          );
          steps.push({
            kind: 'plan',
            label,
            plan,
            key: `plan-${key}-${steps.length}`,
          });
        }
        continue;
      }
      if (parsed?.event && parsed?.message) {
        const key = parsed.id ?? parsed.message;
        if (parsed.event === 'START') {
          if (previouslyStartedIds?.has(key)) continue;
          if (!stepIndexMap.has(key)) {
            const idx = steps.length;
            steps.push({
              kind: 'step',
              message: parsed.message,
              status: 'pending',
              toolName: parsed.tool_name,
              key,
            });
            stepIndexMap.set(key, idx);
            baseMessages.set(idx, parsed.message);
            activeStepIdx = idx;
          }
        } else if (parsed.event === 'END') {
          const idx = stepIndexMap.get(key);
          if (idx !== undefined && steps[idx]?.kind === 'step') {
            steps[idx].status = 'completed';
            if (activeStepIdx === idx) activeStepIdx = null;
          } else {
            continue;
          }
        } else if (parsed.event === 'PROGRESS') {
          const progressKey = parsed.step_id ?? parsed.step;
          const parentIdx = progressKey
            ? stepIndexMap.get(progressKey)
            : activeStepIdx;
          if (parentIdx !== undefined && parentIdx !== null && steps[parentIdx]?.kind === 'step') {
            const parentStep = steps[parentIdx];
            const base = baseMessages.get(parentIdx) ?? parentStep.message;
            parentStep.description = parsed.message;
            parentStep.message = base;
          }
        }
      } else {
        steps.push({ kind: 'step', message: line, status: 'completed' });
      }
    } catch {
      steps.push({ kind: 'step', message: line, status: 'completed' });
    }
  }
  return steps;
}

function mapIconState(status: 'pending' | 'completed'): ThinkingStepsIconsState {
  return status === 'pending' ? 'working' : 'completed';
}

const stepsTransition = {
  duration: 0.24,
  ease: [0.22, 1, 0.36, 1],
} as const;

function getStableStepKey(step: ReasoningItem, index: number) {
  if (step.kind === 'subAgent') return step.key;
  if (step.kind === 'plan') return step.key;
  if (step.key) return `step-${step.key}`;
  return `step-${index}-${step.message}-${step.toolName ?? ''}`;
}

function SubAgentBadge({ label }: { label: string }) {
  return (
    <div className="inline-flex w-fit items-center rounded-[8px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-2 py-1 dark:border-white/10 dark:bg-[#1F1F1F]">
      <p className="m-0 whitespace-nowrap text-[12px] leading-[18px] text-[var(--alias-text---icons-primary)] dark:text-[#F5F5F5]">
        {label}
      </p>
    </div>
  );
}

function PlanPreviewCard({ label, plan }: { label: string; plan: ConversationPlanPayload | null }) {
  const [expanded, setExpanded] = useState(false);
  const countsText = plan ? formatPlanCounts(plan.counts) : 'No stored plan';

  return (
    <div
      className="ml-[20px] w-fit overflow-hidden rounded-[8px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-base)] dark:border-white/10 dark:bg-white/[0.03]"
      style={{ marginLeft: IC_LIST_LEADING_OFFSET_PX }}
    >
      <button
        type="button"
        onClick={() => setExpanded((current) => !current)}
        className="flex w-full items-start gap-2 px-3 py-2 text-left transition-colors hover:bg-[var(--alias-surface-subtle)] dark:hover:bg-white/[0.03]"
        aria-label={label}
      >
        <div className="min-w-0 flex-1">
          <p className="m-0 truncate text-[12px] leading-[18px] text-[var(--alias-text---icons-primary)] dark:text-[#E6E6E6]">{label}</p>
          <p className="m-0 text-[10px] leading-[14px] text-[var(--alias-text---icons-tertiary)] dark:text-[#9E9E9E]">{countsText}</p>
        </div>
        <ChevronDown
          className={`mt-0.5 size-3 shrink-0 text-[var(--alias-text---icons-tertiary)] transition-transform dark:text-[#9E9E9E] ${expanded ? 'rotate-180' : ''}`}
        />
      </button>

      {expanded && (
        <div className="border-t border-[var(--alias-border-subtle)] px-3 py-3 dark:border-white/10">
          {plan ? (
            <div className="flex flex-col gap-3">
              {plan.items.length > 0 ? (
                <div className="flex flex-col gap-2">
                  {plan.items.map((item) => (
                    <div key={item.id} className="flex items-start gap-2">
                      <span className={`inline-flex shrink-0 rounded-full border px-2 py-0.5 text-[10px] leading-[14px] ${getStatusClasses(item.status)}`}>
                        {titleCase(item.status)}
                      </span>
                      <p className="m-0 pt-[1px] text-[12px] leading-[18px] text-[var(--alias-text---icons-secondary)] dark:text-[#D0D0D0]">{item.content}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="m-0 text-[12px] leading-[18px] text-[var(--alias-text---icons-tertiary)] dark:text-[#9E9E9E]">No plan steps are stored yet.</p>
              )}

              {plan.notes && (
                <div className="rounded-[10px] border border-[var(--alias-border-subtle)] bg-[var(--alias-surface-basesubtle)] px-3 py-2 dark:border-white/10 dark:bg-black/20">
                  <p className="m-0 text-[11px] leading-[16px] text-[var(--alias-text---icons-tertiary)] dark:text-[#7D7D7D]">Notes</p>
                  <p className="m-0 mt-1 whitespace-pre-wrap text-[12px] leading-[18px] text-[var(--alias-text---icons-secondary)] dark:text-[#C7C7C7]">{plan.notes}</p>
                </div>
              )}
            </div>
          ) : (
            <p className="m-0 text-[12px] leading-[18px] text-[var(--alias-text---icons-tertiary)] dark:text-[#9E9E9E]">The plan tool did not return any stored plan details for this update.</p>
          )}
        </div>
      )}
    </div>
  );
}

export function AgentSteps({ content, isLoading = false, completedStepIds, previouslyStartedIds }: { content: string; isLoading?: boolean; completedStepIds?: Set<string>; previouslyStartedIds?: Set<string> }) {
  const steps = useMemo(() => {
    const parsed = parseSteps(content, previouslyStartedIds);
    if (completedStepIds) {
      for (const s of parsed) {
        if (s.kind === 'step' && s.status === 'pending' && s.key && completedStepIds.has(s.key)) {
          s.status = 'completed';
        }
      }
    }
    if (!isLoading) {
      parsed.forEach((s) => {
        if (s.kind === 'step' && s.status === 'pending') s.status = 'completed';
      });
    }
    return parsed;
  }, [content, isLoading, completedStepIds, previouslyStartedIds]);

  const allCompleted = steps.length > 0 && steps.every((s) => s.kind !== 'step' || s.status === 'completed');

  if (steps.length === 0) return null;

  return (
    <motion.div layout className="max-w-full mt-[4px]" transition={stepsTransition}>
      <motion.div layout className="flex flex-col gap-1" transition={stepsTransition}>
        {steps.map((step, i) => (
          <motion.div
            key={getStableStepKey(step, i)}
            layout="position"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={stepsTransition}
          >
            {step.kind === 'subAgent' ? (
              <SubAgentBadge label={step.label} />
            ) : step.kind === 'plan' ? (
              <PlanPreviewCard label={step.label} plan={step.plan} />
            ) : (
              <>
                <IcList
                  title={step.message}
                  iconState={mapIconState(step.status)}
                  showSteps={false}
                  descriptionVisibility={step.description ? 'visible' : 'no'}
                  description={step.description}
                  showTool={!!step.toolName}
                  toolUsing={step.toolName ? `Using ${step.toolName}...` : undefined}
                  leadingIndicator
                />
                {step.planData && (
                  <PlanPreviewCard label={step.planData.label} plan={step.planData.plan} />
                )}
              </>
            )}
          </motion.div>
        ))}
        {isLoading && allCompleted && (
          <motion.div
            key="planning-next-steps"
            layout
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={stepsTransition}
          >
            <IcList
              title="Planning next steps"
              iconState="working"
              showSteps={false}
              descriptionVisibility="no"
              showTool={false}
              leadingIndicator
            />
          </motion.div>
        )}
      </motion.div>
    </motion.div>
  );
}
