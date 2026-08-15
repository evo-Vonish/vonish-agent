import { create, type StoreApi } from 'zustand';
import type {
  Message,
  Conversation,
  Model,
  ContextProfile,
  ContextUsage,
  ExecutionSegment,
  ExecutionStep,
  ToolCall,
  MessageSegment,
  UploadedFileMeta,
  WorkflowError,
  Reference,
  ChatMode,
} from '@/types';
import { normalizeChatMode } from '@/types';
import { contextProfiles } from '@/services/mockData';
import {
  createConversation as apiCreateConversation,
  createProject as apiCreateProject,
  deleteAllConversations as apiDeleteAllConversations,
  deleteConversation as apiDeleteConversation,
  deleteConversations as apiDeleteConversations,
  deleteProject as apiDeleteProject,
  listConversations,
  listModels,
  renameConversation as apiRenameConversation,
  renameProject as apiRenameProject,
  updateConversationMode as apiUpdateConversationMode,
  streamChat,
  type StreamEvent,
  stopChat,
  getConversationMessages,
  getChatRunStatus,
  getChatRuntimeProjections,
  getChatConversationNodes,
  summarizeConversationTitle,
  subscribeChatRun,
  getContextUsage,
  editTimelineTurn,
  retryTimelineTurn,
  uploadConversationFiles,
  type DesignContextPayload,
  type RuntimeProjectionBundle,
  type ConversationNode,
} from '@/services/api';
import { generateId } from '@/lib/utils';
import { useWorkspaceStore } from './workspaceStore';
import { useUIStore } from './uiStore';
import { useDesignStore } from './designStore';
import { useModeStore } from './modeStore';
import { useToolStore } from './useToolStore';
import { useSessionDraftStore } from './sessionDraftStore';
import { useReferenceStore } from './referenceStore';
import { useContextToastStore } from './contextToastStore';
import { useWorkbenchStore, type BrowserWorkbenchPayload } from './workbenchStore';

type InteractiveToolType = 'ask_user_question' | 'request_approval';

const MAX_ATTACHMENTS = 10;
const MAX_ATTACHMENT_SIZE = 20 * 1024 * 1024;
const MAX_TOTAL_ATTACHMENT_SIZE = 50 * 1024 * 1024;
const WORKFLOW_AUTO_RESUME_PROMPT =
  '继续执行当前任务，从上一次未完成的位置恢复。不要要求用户重复需求，不要重复已经完成的工作，直接继续完成任务。';
const NO_REPORT_RESUME_PROMPT =
  '你上一轮结束时没有向我汇报任何结果，可能是中途被打断了。请从未完成的位置继续，把这项任务真正做完，并在结束时明确汇报结果。';
const MAX_WORKFLOW_AUTO_RESUMES = 3;
// 中断一律留卡等人点「继续任务」，不再自动注入 continue 消息硬续（用户明确要求）。
// 机制保留、默认关闭：如需恢复自动续跑改回 true 即可。
const AUTO_RESUME_ENABLED = false;
// 这些错误码是刻意的人工闸门（上下文超限 / 回合数熔断），必须等用户手动点「继续任务」，
// 不允许被自动恢复静默绕过。
const AUTO_RESUME_BLOCKED_ERROR_CODES = new Set(['CONTEXT_LIMIT_EXCEEDED', 'MAX_ROUNDS_EXHAUSTED']);
const ALLOWED_ATTACHMENT_EXTENSIONS = new Set([
  'txt',
  'md',
  'markdown',
  'pdf',
  'doc',
  'docx',
  'ppt',
  'pptx',
  'jpg',
  'jpeg',
  'png',
  'webp',
  'gif',
]);

interface PendingInteractionOption {
  id: string;
  label: string;
  description?: string;
}

interface PendingInteraction {
  type: InteractiveToolType;
  toolCallId: string;
  interactionId: string;
  title?: string;
  message: string;
  options?: string[];
  optionItems?: PendingInteractionOption[];
  allowCustom?: boolean;
  riskLevel?: 'low' | 'medium' | 'high';
  plan?: { id: string; title: string; description?: string; risk?: string }[];
}

interface EditingTurn {
  messageId: string;
  originalText: string;
  /** Original uploaded files from the message being edited — already in workspace, no re-upload needed. */
  files?: UploadedFileMeta[];
}

interface SendMessageOptions {
  internalContinue?: boolean;
  autoResumeDepth?: number;
  targetConversationId?: string;
  /** Pre-uploaded files from a rollback payload (retry) — merged into stream resources without re-upload. */
  restoredFiles?: UploadedFileMeta[];
}

interface ConversationRuntime {
  isStreaming: boolean;
  startedAt: number;
  assistantMessageId?: string;
  abortController?: AbortController | null;
  pendingInteraction?: PendingInteraction | null;
  durableStatus?: string;
  durableTurnId?: string | null;
  activeStepId?: string | null;
  fence?: number;
  eventCount?: number;
  endReason?: string | null;
  lastError?: string | Record<string, unknown> | null;
  projections?: RuntimeProjectionBundle;
  nodes?: ConversationNode[];
}

interface ChatState {
  conversations: Conversation[];
  currentConversationId: string | null;
  messages: Message[];
  conversationRuntimes: Record<string, ConversationRuntime>;
  models: Model[];
  selectedModelId: string;
  contextProfile: ContextProfile;
  availableProfiles: ContextProfile[];
  contextUsage: ContextUsage | null;
  isStreaming: boolean;
  /** True while a conversation's messages are being fetched on switch (shows a loader,
   *  not the welcome screen, so a slow load never looks like an empty/blank conversation). */
  isLoadingConversation: boolean;
  inputText: string;
  /**
   * Per-conversation composer drafts, keyed by conversationId. Used by SECONDARY
   * (non-center) composers so each parallel conversation keeps its own in-progress
   * text. The CENTER composer still uses the top-level `inputText` this phase and
   * does NOT read from here — see `useScopedDraft`.
   */
  drafts: Record<string, string>;
  attachments: { id: string; file: File; uploading: boolean }[];
  suggestions: string[];
  apiError: string | null;
  initialized: boolean;
  _abortController: AbortController | null;
  pendingInteraction: PendingInteraction | null;
  editingTurn: EditingTurn | null;

  initialize: () => Promise<void>;
  setInputText: (text: string) => void;
  /** Set the per-conversation draft for a secondary composer (see `drafts`). */
  setDraft: (conversationId: string, text: string) => void;
  addMessage: (msg: Message) => void;
  addMessageToConversation: (conversationId: string, msg: Message) => void;
  updateMessage: (id: string, partial: Partial<Message>) => void;
  updateMessageInConversation: (conversationId: string, id: string, partial: Partial<Message>) => void;
  isConversationStreaming: (conversationId?: string | null) => boolean;
  sendMessage: (content: string, options?: SendMessageOptions) => Promise<void>;
  resumeWorkflow: (prompt?: string, conversationId?: string | null) => Promise<void>;
  dismissWorkflowError: (messageId: string, segmentId: string, conversationId?: string | null) => void;
  stopGeneration: () => void;
  /** Stop generation for a SPECIFIC conversation (e.g. a side-panel parallel chat)
   *  without assuming it is the current one. */
  stopGenerationForConversation: (conversationId: string) => void;
  respondToInteraction: (choice: string, message?: string) => Promise<void>;
  beginEditMessage: (messageId: string) => void;
  cancelEditMessage: () => void;
  retryMessage: (messageId: string) => Promise<void>;
  selectConversation: (id: string) => Promise<void>;
  attachToRunningConversation: (conversationId: string) => Promise<void>;
  createConversation: (title?: string) => Promise<string>;
  /** Create a conversation in the BACKGROUND: it is appended to the conversation
   *  list but does NOT become the current conversation (the center panel stays put).
   *  Used by secondary surfaces (side-panel chat) that host a parallel conversation. */
  createConversationBackground: (title?: string) => Promise<string>;
  /** Fetch a conversation's messages and store them on that conversation WITHOUT
   *  switching the current conversation. Used by secondary surfaces (side-panel chat)
   *  to hydrate an existing conversation's history for scoped rendering. No-op if the
   *  conversation is the current one (its messages are already the live `messages`). */
  loadConversationMessagesBackground: (conversationId: string) => Promise<void>;
  moveConversationMode: (conversationId: string, mode: ChatMode) => Promise<void>;
  createProject: (input: { name: string; directoryPath?: string }) => Promise<string>;
  deleteConversation: (id: string) => Promise<void>;
  deleteConversations: (ids: string[]) => Promise<void>;
  renameConversation: (id: string, title: string) => Promise<void>;
  renameProject: (projectId: string, name: string) => Promise<void>;
  deleteProject: (projectId: string) => Promise<void>;
  clearAll: (confirmation: string) => Promise<void>;
  setSelectedModel: (id: string) => void;
  setContextProfile: (profile: ContextProfile) => void;
  switchContextProfile: (profileId: string) => void;
  fetchContextUsage: () => Promise<void>;
  setIsStreaming: (v: boolean) => void;
  addAttachment: (file: File) => void;
  removeAttachment: (id: string) => void;
  clearAttachments: () => void;
  setSuggestions: (suggestions: string[]) => void;
  clearApiError: () => void;
  clearMessages: () => void;
  /** Wipe ALL per-user chat state on account switch (logout / login-as-other).
   *  The store is in-memory only, so without this a second account logging in
   *  on the same tab inherits the first user's conversation list + current
   *  conversation id — then loading its messages 404s (owner-scoped). Resets
   *  `initialized` so the next initialize() re-fetches for the new user. */
  resetForAccountSwitch: () => void;
}

const fallbackModels: Model[] = [
  {
    id: 'glm-5.2',
    name: 'GLM-5.2',
    provider: 'glm',
    description: 'GLM thinking model',
    maxTokens: 8192,
    contextWindow: 256_000,
    tags: ['thinking'],
  },
  {
    id: 'kimi-k3',
    name: 'Kimi K3',
    provider: 'kimi',
    description: 'Kimi K3 · Max reasoning',
    maxTokens: 8192,
    contextWindow: 1_048_576,
    tags: ['thinking', 'vision'],
  },
  {
    id: 'deepseek-v4-pro',
    name: 'DeepSeek V4 Pro',
    provider: 'deepseek',
    description: 'DeepSeek reasoning model',
    maxTokens: 8192,
    contextWindow: 256_000,
    tags: ['thinking'],
  },
];

let createConversationPromise: Promise<string> | null = null;
let initializePromise: Promise<void> | null = null;

/**
 * Pure selector: given the loaded conversations, return the most recently
 * updated one belonging to `mode`.
 * Used by the Sidebar to land on the newest conversation when switching modes.
 */
export function latestConversationForMode(
  conversations: Conversation[],
  mode: ChatMode,
): Conversation | undefined {
  return conversations
    // Normalize per row so migrated legacy 'work' / 'code' conversations still
    // list under 'build'.
    .filter((conversation) => normalizeChatMode(conversation.mode) === mode)
    .reduce<Conversation | undefined>((latest, conversation) => {
      if (!latest || conversation.updatedAt > latest.updatedAt) return conversation;
      return latest;
    }, undefined);
}

function appendMessageToConversation(
  conversations: Conversation[],
  conversationId: string | null,
  messages: Message[],
): Conversation[] {
  if (!conversationId) return conversations;
  return conversations.map((conversation) =>
    conversation.id === conversationId
      ? {
          ...conversation,
          messages,
          messageCount: messages.length,
          updatedAt: Date.now(),
        }
      : conversation,
  );
}

function firstLineTitle(content: string): string {
  const compact = content.replace(/\s+/g, ' ').trim();
  return compact.length > 36 ? `${compact.slice(0, 36)}...` : compact || 'New chat';
}

function compactPhrase(content: string): string {
  const compact = content.replace(/\s+/g, ' ').trim();
  if (!compact) return '思考过程';
  const sentence = compact.split(/[。！？.!?]/)[0]?.trim() || compact;
  return sentence.length > 18 ? `${sentence.slice(0, 18)}...` : sentence;
}

function queuedFileMeta(attachment: { id: string; file: File; uploading: boolean }): UploadedFileMeta {
  const ext = attachment.file.name.includes('.')
    ? attachment.file.name.split('.').pop()?.toLowerCase() || ''
    : '';
  return {
    id: attachment.id,
    originalName: attachment.file.name,
    mimeType: attachment.file.type || 'application/octet-stream',
    ext,
    size: attachment.file.size,
    workspacePath: '',
    status: attachment.uploading ? 'uploading' : 'queued',
  };
}

function validateAttachment(file: File, existing: { file: File }[]): string | null {
  const ext = file.name.includes('.') ? file.name.split('.').pop()?.toLowerCase() || '' : '';
  if (!ALLOWED_ATTACHMENT_EXTENSIONS.has(ext)) {
    return `不支持的文件类型：${file.name}`;
  }
  if (file.size > MAX_ATTACHMENT_SIZE) {
    return `文件过大：${file.name}`;
  }
  if (existing.length >= MAX_ATTACHMENTS) {
    return `单次最多上传 ${MAX_ATTACHMENTS} 个文件`;
  }
  const total = existing.reduce((sum, item) => sum + item.file.size, 0) + file.size;
  if (total > MAX_TOTAL_ATTACHMENT_SIZE) {
    return '文件总大小超过 50MB';
  }
  return null;
}

function isInteractiveToolName(toolName: string): toolName is InteractiveToolType {
  return toolName === 'ask_user_question' || toolName === 'request_approval';
}

function normalizeInteractionOptions(raw: unknown): PendingInteractionOption[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .map((option, index) => {
      if (typeof option === 'string') {
        return { id: option, label: option };
      }
      if (option && typeof option === 'object') {
        const source = option as Record<string, unknown>;
        const label = String(source.label ?? source.id ?? `Option ${index + 1}`);
        return {
          id: String(source.id ?? label),
          label,
          description: source.description ? String(source.description) : undefined,
        };
      }
      return null;
    })
    .filter((option): option is PendingInteractionOption => Boolean(option));
}

function normalizePendingInteraction(
  raw: Record<string, unknown>,
  toolCallId = '',
): PendingInteraction | null {
  const interaction =
    raw.interaction && typeof raw.interaction === 'object'
      ? (raw.interaction as Record<string, unknown>)
      : raw;
  const payload =
    interaction.payload && typeof interaction.payload === 'object'
      ? (interaction.payload as Record<string, unknown>)
      : {};
  const type = String(interaction.type ?? raw.type ?? '');
  if (!isInteractiveToolName(type)) return null;

  const optionItems = normalizeInteractionOptions(interaction.options ?? payload.options);
  const plan = Array.isArray(interaction.plan)
    ? interaction.plan
    : Array.isArray(payload.plan)
      ? payload.plan
      : undefined;
  const risk = String(interaction.risk_level ?? payload.risk_level ?? 'medium');

  return {
    type,
    toolCallId,
    interactionId: String(interaction.id ?? interaction.interaction_id ?? raw.interaction_id ?? toolCallId),
    title: interaction.title ? String(interaction.title) : undefined,
    message: String(interaction.description ?? interaction.message ?? raw.description ?? raw.message ?? ''),
    options: optionItems.map((option) => option.label),
    optionItems,
    allowCustom: Boolean(interaction.allow_custom_response ?? payload.allow_custom_response ?? true),
    riskLevel: risk === 'low' || risk === 'medium' || risk === 'high' ? risk : 'medium',
    plan: Array.isArray(plan) ? (plan as PendingInteraction['plan']) : undefined,
  };
}

function updateSegment(
  segments: MessageSegment[] | undefined,
  segmentId: string,
  updater: (segment: MessageSegment) => MessageSegment,
): MessageSegment[] {
  return (segments ?? []).map((segment) =>
    segment.id === segmentId ? updater(segment) : segment,
  );
}

function optionalNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : undefined;
  }
  return undefined;
}

function runtimeTimestamp(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value > 10_000_000_000 ? value : value * 1000;
  }
  if (typeof value === 'string' && value.trim()) {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? parsed : undefined;
  }
  return undefined;
}

function executionStatus(value: unknown): ExecutionSegment['status'] {
  const status = String(value ?? '');
  if (
    status === 'running' ||
    status === 'completed' ||
    status === 'failed' ||
    status === 'cancelled' ||
    status === 'waiting_user'
  ) {
    return status;
  }
  return 'running';
}

function executionStepStatus(value: unknown): ExecutionStep['status'] {
  const status = String(value ?? '');
  if (
    status === 'running' ||
    status === 'completed' ||
    status === 'failed' ||
    status === 'cancelled' ||
    status === 'skipped' ||
    status === 'retrying'
  ) {
    return status;
  }
  return 'running';
}

function executionStepType(value: unknown): ExecutionStep['type'] {
  const type = String(value ?? '');
  if (
    type === 'thinking' ||
    type === 'tool_call' ||
    type === 'tool_result' ||
    type === 'file_read' ||
    type === 'file_write' ||
    type === 'file_edit' ||
    type === 'command' ||
    type === 'web_search' ||
    type === 'web_fetch' ||
    type === 'research' ||
    type === 'recall' ||
    type === 'user_interaction' ||
    type === 'system_notice' ||
    type === 'error_notice'
  ) {
    return type;
  }
  return 'tool_call';
}

function numberCount(value: unknown): number {
  return optionalNumber(value) ?? 0;
}

function normalizeWorkflowError(raw: unknown, fallbackSegmentId?: string): WorkflowError {
  const source = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const actions = Array.isArray(source.actions)
    ? source.actions.reduce<WorkflowError['actions']>((items, item) => {
          const action = item && typeof item === 'object' ? (item as Record<string, unknown>) : {};
          const id = String(action.id ?? '').trim();
          const label = String(action.label ?? '').trim();
          if (!id || !label) return items;
          const rawStyle = String(action.style ?? 'secondary');
          items.push({
            id,
            label,
            style:
              rawStyle === 'primary' || rawStyle === 'secondary' || rawStyle === 'danger'
                ? rawStyle
                : 'secondary',
          });
          return items;
        }, [])
    : [];
  const severity = String(source.severity ?? 'error');
  return {
    id: String(source.id || source.errorId || `workflow-error-${generateId()}`),
    segmentId: source.segmentId ? String(source.segmentId) : fallbackSegmentId,
    stepId: source.stepId ? String(source.stepId) : undefined,
    severity:
      severity === 'info' || severity === 'warning' || severity === 'error' || severity === 'fatal'
        ? severity
        : 'error',
    errorType: String(source.errorType ?? 'workflow_error'),
    title: String(source.title ?? '工作流异常'),
    message: String(source.message ?? '处理流程异常中断。'),
    recoverable: Boolean(source.recoverable ?? true),
    actions,
    detailsRef: source.detailsRef ? String(source.detailsRef) : undefined,
  };
}

function normalizeExecutionStep(raw: unknown, segmentId: string): ExecutionStep {
  const source = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  return {
    id: String(source.id || source.stepId || `step-${generateId()}`),
    segmentId: String(source.segmentId || segmentId),
    type: executionStepType(source.type ?? source.stepType),
    status: executionStepStatus(source.status),
    title: String(source.title || '执行步骤'),
    subtitle: source.subtitle ? String(source.subtitle) : undefined,
    startedAt: source.startedAt ? String(source.startedAt) : undefined,
    endedAt: source.endedAt ? String(source.endedAt) : undefined,
    durationMs: optionalNumber(source.durationMs),
    toolName: source.toolName ? String(source.toolName) : undefined,
    toolCallId: source.toolCallId ? String(source.toolCallId) : undefined,
    inputPreview: source.inputPreview ? String(source.inputPreview) : undefined,
    outputPreview: source.outputPreview ? String(source.outputPreview) : undefined,
    content: source.content ? String(source.content) : undefined,
    error: source.error ? String(source.error) : undefined,
    metadata:
      source.metadata && typeof source.metadata === 'object'
        ? (source.metadata as Record<string, unknown>)
        : undefined,
    collapsible: Boolean(source.collapsible ?? true),
    defaultCollapsed: Boolean(source.defaultCollapsed ?? source.status !== 'running'),
    raw: source.raw,
  };
}

function normalizeExecutionSegment(raw: unknown): ExecutionSegment {
  const source = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const id = String(source.id || source.segmentId || `segment-${generateId()}`);
  const steps = Array.isArray(source.steps)
    ? source.steps.map((step) => normalizeExecutionStep(step, id))
    : [];
  const errors = Array.isArray(source.errors)
    ? source.errors.map((error) => normalizeWorkflowError(error, id))
    : [];
  return {
    id,
    status: executionStatus(source.status),
    title: source.title ? String(source.title) : '处理区间',
    goal: source.goal ? String(source.goal) : undefined,
    startedAt: source.startedAt ? String(source.startedAt) : undefined,
    endedAt: source.endedAt ? String(source.endedAt) : undefined,
    durationMs: optionalNumber(source.durationMs),
    thinkingCount: numberCount(source.thinkingCount),
    toolCallCount: numberCount(source.toolCallCount),
    commandCount: numberCount(source.commandCount),
    fileReadCount: numberCount(source.fileReadCount),
    fileWriteCount: numberCount(source.fileWriteCount),
    fileEditCount: numberCount(source.fileEditCount),
    webRequestCount: numberCount(source.webRequestCount),
    recallCount: numberCount(source.recallCount),
    errorCount: numberCount(source.errorCount),
    totalTokens: optionalNumber(source.totalTokens),
    steps,
    errors,
    summary: source.summary ? String(source.summary) : undefined,
    collapsible: Boolean(source.collapsible ?? true),
    defaultCollapsed: Boolean(source.defaultCollapsed ?? source.status !== 'running'),
  };
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : null;
}

function stringField(source: Record<string, unknown> | null | undefined, ...keys: string[]): string | undefined {
  if (!source) return undefined;
  for (const key of keys) {
    const value = source[key];
    if (typeof value === 'string' && value.trim()) return value;
  }
  return undefined;
}

function viewportField(value: unknown): { width: number; height: number } | undefined {
  const source = asRecord(value);
  const width = Number(source?.width);
  const height = Number(source?.height);
  return Number.isFinite(width) && Number.isFinite(height) ? { width, height } : undefined;
}

function isBrowserToolName(toolName: string): boolean {
  return toolName === 'browser_open' || toolName === 'browser_snapshot' || toolName === 'browser_action';
}

function browserWorkbenchPayload(
  toolName: string,
  resultValue: unknown,
  argsValue?: Record<string, unknown>,
): BrowserWorkbenchPayload | null {
  if (!isBrowserToolName(toolName)) return null;
  const result = asRecord(resultValue);
  const args = argsValue ?? {};
  if (!result) return null;
  const actionResult = toolName === 'browser_action' ? (result.result ?? result) : undefined;
  const actionRecord = asRecord(actionResult);
  const snapshot =
    asRecord(result.snapshot) ??
    asRecord(actionRecord?.snapshot) ??
    (toolName === 'browser_snapshot' ? result : undefined);
  const snapshotRecord = asRecord(snapshot);
  const sessionId = stringField(result, 'session_id', 'sessionId') ?? stringField(args, 'session_id', 'sessionId');
  const pageId = stringField(result, 'page_id', 'pageId') ?? stringField(args, 'page_id', 'pageId');
  const screenshotRef =
    stringField(result, 'somScreenshotRef', 'screenshotRef') ??
    stringField(snapshotRecord, 'somScreenshotRef', 'screenshotRef') ??
    stringField(actionRecord, 'somScreenshotRef', 'screenshotRef');
  const url =
    stringField(result, 'url') ??
    stringField(snapshotRecord, 'url') ??
    stringField(actionRecord, 'newUrl') ??
    stringField(args, 'url');
  const title =
    stringField(result, 'title') ??
    stringField(snapshotRecord, 'title') ??
    stringField(actionRecord, 'newTitle');
  return {
    sessionId,
    pageId,
    url,
    title,
    viewport: viewportField(result.viewport) ?? viewportField(snapshotRecord?.viewport),
    snapshot,
    actionResult,
    screenshotRef,
    sourceTool: toolName,
  };
}

function createWorkflowErrorSegment(
  raw: unknown,
  fallback: {
    title?: string;
    message?: string;
    errorType?: string;
    severity?: WorkflowError['severity'];
  } = {},
): Extract<MessageSegment, { type: 'workflow_error' }> {
  const error = normalizeWorkflowError(
    {
      title: fallback.title ?? '工作流已中断',
      message: fallback.message ?? '处理流程异常中断。',
      errorType: fallback.errorType ?? 'workflow_error',
      severity: fallback.severity ?? 'error',
      recoverable: true,
      actions: [
        { id: 'continue_task', label: '继续任务', style: 'primary' },
        { id: 'copy_error', label: '复制错误', style: 'secondary' },
      ],
      ...(raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}),
    },
  );
  return {
    id: `workflow-error-${error.id}`,
    type: 'workflow_error',
    error,
    retryPrompt:
      WORKFLOW_AUTO_RESUME_PROMPT,
  };
}

/** A completed turn "reported" to the user if it left any closing reply text
 *  (top-level content or a non-empty text segment) — or delivered an artifact,
 *  which IS the report for artifact-only turns (deck/doc/sheet deliverables). */
function hasFinalReport(message: Message): boolean {
  if (message.content && message.content.trim()) return true;
  return (message.segments ?? []).some(
    (segment) =>
      (segment.type === 'text' && segment.content.trim().length > 0) ||
      segment.type === 'artifact',
  );
}

/** The turn actually did work (ran tools / executed steps) — used to distinguish
 *  a genuine mid-flow interruption from a trivially empty reply. */
function didRealWork(message: Message): boolean {
  return (message.segments ?? []).some(
    (segment) => segment.type === 'tool' || segment.type === 'execution',
  );
}

function hasWorkflowErrorSegment(message: Message): boolean {
  return (message.segments ?? []).some((segment) => segment.type === 'workflow_error');
}

/** Card shown when a turn finished but never reported back to the user — usually
 *  a silent mid-flow interruption. Offers a manual 继续任务 (resume) + 误报 (dismiss). */
function createNoReportSegment(): Extract<MessageSegment, { type: 'workflow_error' }> {
  const error = normalizeWorkflowError({
    title: '本轮结束时没有向你汇报，可能中途中断了',
    message:
      '这一轮执行结束时没有产出任何面向你的回复文字，通常意味着流程在中途被打断。你可以点「继续任务」让我从未完成处接着做完；如果其实已经做完了、这是误判，点「误报」忽略即可。',
    errorType: 'no_report_completion',
    severity: 'warning',
    recoverable: true,
    actions: [
      { id: 'continue_task', label: '继续任务', style: 'primary' },
      { id: 'dismiss', label: '误报', style: 'secondary' },
    ],
  });
  return {
    id: `workflow-error-${error.id}`,
    type: 'workflow_error',
    error,
    retryPrompt: NO_REPORT_RESUME_PROMPT,
  };
}

function normalizeToolCall(raw: unknown): ToolCall {
  const source = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const rawStatus = String(source.status ?? '');
  const status: ToolCall['status'] =
    rawStatus === 'pending' ||
    rawStatus === 'running' ||
    rawStatus === 'success' ||
    rawStatus === 'error'
      ? rawStatus
      : 'pending';
  const args =
    source.arguments && typeof source.arguments === 'object' && !Array.isArray(source.arguments)
      ? (source.arguments as Record<string, unknown>)
      : {};
  const tool: ToolCall = {
    id: String(source.id || generateId()),
    name: String(source.name || ''),
    arguments: args,
    status,
  };
  if ('result' in source) tool.result = source.result;
  if (source.error !== undefined && source.error !== null) tool.error = String(source.error);
  const duration = optionalNumber(source.duration);
  if (duration !== undefined) tool.duration = duration;
  const startTime = optionalNumber(source.startTime);
  if (startTime !== undefined) tool.startTime = startTime;
  return tool;
}

function normalizeArtifactRef(raw: unknown, fallbackWorkspaceId?: string | null) {
  const source = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const artifactSource =
    source.artifact && typeof source.artifact === 'object'
      ? (source.artifact as Record<string, unknown>)
      : source;
  const path = String(artifactSource.path ?? artifactSource.workspacePath ?? '');
  const title = String(artifactSource.title ?? artifactSource.name ?? path.split(/[\\/]/).pop() ?? 'Artifact');
  return {
    id: String(artifactSource.id ?? source.call_id ?? path ?? generateId()),
    title,
    path,
    workspaceId:
      artifactSource.workspaceId === undefined && source.workspace_id === undefined
        ? fallbackWorkspaceId ?? null
        : String(artifactSource.workspaceId ?? source.workspace_id ?? fallbackWorkspaceId ?? ''),
    mimeType: artifactSource.mimeType ? String(artifactSource.mimeType) : artifactSource.mime_type ? String(artifactSource.mime_type) : undefined,
    kind: artifactSource.kind ? String(artifactSource.kind) : undefined,
    size: optionalNumber(artifactSource.size),
    sourceToolCallId: artifactSource.sourceToolCallId ? String(artifactSource.sourceToolCallId) : source.call_id ? String(source.call_id) : undefined,
    description: artifactSource.description ? String(artifactSource.description) : undefined,
  };
}

function normalizeAssistantSegments(
  rawSegments: MessageSegment[] | null | undefined,
  thinking: string | null | undefined,
  content: string,
): MessageSegment[] {
  if (Array.isArray(rawSegments) && rawSegments.length > 0) {
    const normalized: MessageSegment[] = [];
    rawSegments.forEach((segment, index) => {
      const source = segment as unknown as Record<string, unknown>;
      if (source.type === 'thinking') {
        const text = String(source.content ?? '');
        normalized.push({
          id: String(source.id || `thinking-${index}`),
          type: 'thinking',
          content: text,
          summary: source.summary ? String(source.summary) : compactPhrase(text),
          status: 'complete',
        });
      } else if (source.type === 'text') {
        normalized.push({
          id: String(source.id || `text-${index}`),
          type: 'text',
          content: String(source.content ?? ''),
        });
      } else if (source.type === 'tool') {
        const tool = normalizeToolCall(source.tool);
        normalized.push({
          id: String(source.id || `tool-${tool.id}`),
          type: 'tool',
          tool,
        });
      } else if (source.type === 'execution') {
        const execution = normalizeExecutionSegment(source.execution ?? source);
        normalized.push({
          id: String(source.id || `execution-${execution.id}`),
          type: 'execution',
          execution,
        });
      } else if (source.type === 'workflow_error') {
        normalized.push({
          ...createWorkflowErrorSegment(source.error ?? source),
          id: String(source.id || `workflow-error-${index}`),
          retryPrompt: source.retryPrompt ? String(source.retryPrompt) : undefined,
        });
      } else if (source.type === 'artifact' && source.artifact && typeof source.artifact === 'object') {
        const artifact = source.artifact as Record<string, unknown>;
        normalized.push({
          id: String(source.id || `artifact-${index}`),
          type: 'artifact',
          artifact: {
            id: String(artifact.id || artifact.path || generateId()),
            title: String(artifact.title || artifact.path || 'Artifact'),
            path: String(artifact.path || ''),
            workspaceId: artifact.workspaceId === undefined || artifact.workspaceId === null ? null : String(artifact.workspaceId),
            mimeType: artifact.mimeType ? String(artifact.mimeType) : undefined,
            kind: artifact.kind ? String(artifact.kind) : undefined,
            size: optionalNumber(artifact.size),
            sourceToolCallId: artifact.sourceToolCallId ? String(artifact.sourceToolCallId) : undefined,
            description: artifact.description ? String(artifact.description) : undefined,
          },
        });
      }
    });
    return normalized;
  }

  return [
    ...(thinking
      ? [
          {
            id: generateId(),
            type: 'thinking' as const,
            content: thinking,
            summary: compactPhrase(thinking),
            status: 'complete' as const,
          },
        ]
      : []),
    ...(content ? [{ id: generateId(), type: 'text' as const, content }] : []),
  ];
}

function projectErrorMessage(raw: unknown, fallback: Parameters<typeof createWorkflowErrorSegment>[1]): Message {
  const segment = createWorkflowErrorSegment(raw, fallback);
  return {
    id: generateId(),
    role: 'system',
    content: segment.error.message,
    type: 'error',
    segments: [segment],
    timestamp: Date.now(),
    status: 'error',
  };
}

function visibleMessagesBeforeTurn(messages: Message[], turnId: string): Message[] {
  const index = messages.findIndex((message) => message.id === turnId);
  return index >= 0 ? messages.slice(0, index) : messages;
}

export function messagesForConversation(state: ChatState, conversationId: string): Message[] {
  if (state.currentConversationId === conversationId) return state.messages;
  return state.conversations.find((conversation) => conversation.id === conversationId)?.messages ?? [];
}

function messageForConversation(state: ChatState, conversationId: string, messageId: string): Message | undefined {
  return messagesForConversation(state, conversationId).find((message) => message.id === messageId);
}

function currentRuntimePatch(
  state: ChatState,
  runtimes: Record<string, ConversationRuntime>,
): Pick<ChatState, 'isStreaming' | '_abortController' | 'pendingInteraction'> {
  const runtime = state.currentConversationId ? runtimes[state.currentConversationId] : undefined;
  return {
    isStreaming: Boolean(runtime?.isStreaming),
    _abortController: runtime?.abortController ?? null,
    pendingInteraction: runtime?.pendingInteraction ?? null,
  };
}

function setConversationMessages(
  state: ChatState,
  conversationId: string,
  messages: Message[],
): Pick<ChatState, 'messages' | 'conversations'> {
  return {
    messages: state.currentConversationId === conversationId ? messages : state.messages,
    conversations: appendMessageToConversation(state.conversations, conversationId, messages),
  };
}

function backendMessagesToFrontend(rawMessages: any[]): Message[] {
  return rawMessages.map((m) => {
    const role = m.role as Message['role'];
    const segments =
      role === 'assistant'
        ? normalizeAssistantSegments(m.segments, m.thinking, m.content)
        : [];
    const segmentToolCalls = segments
      .filter((segment): segment is Extract<MessageSegment, { type: 'tool' }> =>
        segment.type === 'tool',
      )
      .map((segment) => segment.tool);
    const persistedToolCalls = Array.isArray(m.tool_calls)
      ? m.tool_calls.map((tool: unknown) => normalizeToolCall(tool))
      : [];
    const toolCalls = segmentToolCalls.length ? segmentToolCalls : persistedToolCalls;
    return {
      id: m.id ? String(m.id) : generateId(),
      role,
      content: m.content,
      thinkingContent: m.thinking ?? undefined,
      segments: segments.length ? segments : undefined,
      toolCalls: toolCalls.length ? toolCalls : undefined,
      files: m.files ?? undefined,
      references: m.references ?? undefined,
      modes: m.modes ?? undefined,
      type: 'text',
      timestamp: Date.parse(m.timestamp) || Date.now(),
      status: 'complete' as const,
    };
  });
}

type ChatStoreSet = StoreApi<ChatState>['setState'];
type ChatStoreGet = StoreApi<ChatState>['getState'];

interface StreamEventHandlerCtx {
  conversationId: string;
  /** The assistant message this stream writes into. */
  assistantMsgId: string;
  abort: AbortController;
  workspaceId: string;
  /** Shared with the caller — its catch/finally reads/writes the same flag. */
  flags: { shouldAutoResumeWorkflow: boolean };
  get: ChatStoreGet;
  set: ChatStoreSet;
}

// Build the SSE event handler shared by a live sendMessage stream AND an
// offline-resume reattach (subscribeChatRun): the backend replays frames that
// are byte-identical to live frames, so one handler serves both paths.
// Instantiate a FRESH handler per stream — every piece of segment/composing
// state below is per-instance and must not leak across turns.
function createStreamEventHandler(ctx: StreamEventHandlerCtx) {
  const { conversationId, abort, flags, get, set } = ctx;
  const currentMsgId = ctx.assistantMsgId;
  const selectedWorkspaceId = ctx.workspaceId;
  void selectedWorkspaceId; // may be unused depending on event mix
    let activeTextSegmentId: string | null = null;
    let activeExecutionSegmentId: string | null = null;
    let structuredExecutionActive = false;
    let backgroundCompletionNotified = false;
    const browserToolArgs = new Map<string, { toolName: string; args: Record<string, unknown> }>();
    // OpenAI-style providers (DeepSeek/Kimi/GLM) send the tool call_id only on the
    // first fragment; later fragments carry only the index. Map index → call_id per
    // stream so every fragment of a call lands under the same composing-buffer key.
    const toolCallIndexToId = new Map<string, string>();

    const currentAssistantMessage = () => messageForConversation(get(), conversationId, currentMsgId);

    const setRuntimePendingInteraction = (pending: PendingInteraction | null) => {
      set((state) => {
        const previous = state.conversationRuntimes[conversationId];
        const conversationRuntimes = {
          ...state.conversationRuntimes,
          [conversationId]: {
            ...(previous ?? {}),
            isStreaming: previous?.isStreaming ?? true,
            startedAt: previous?.startedAt ?? Date.now(),
            assistantMessageId: currentMsgId,
            abortController: previous?.abortController ?? abort,
            pendingInteraction: pending,
          },
        };
        return {
          conversationRuntimes,
          ...currentRuntimePatch(state, conversationRuntimes),
        };
      });
    };

    const markRuntimeStopped = (notifyBackground = false) => {
      set((state) => {
        const previous = state.conversationRuntimes[conversationId];
        const conversationRuntimes = {
          ...state.conversationRuntimes,
          [conversationId]: {
            ...(previous ?? {}),
            isStreaming: false,
            startedAt: previous?.startedAt ?? Date.now(),
            assistantMessageId: previous?.assistantMessageId ?? currentMsgId,
            abortController: null,
            pendingInteraction: previous?.pendingInteraction ?? null,
          },
        };
        return {
          conversationRuntimes,
          ...currentRuntimePatch(state, conversationRuntimes),
        };
      });
      if (notifyBackground && !backgroundCompletionNotified && get().currentConversationId !== conversationId) {
        backgroundCompletionNotified = true;
        const title =
          get().conversations.find((conversation) => conversation.id === conversationId)?.title || '后台对话';
        useContextToastStore.getState().pushContextToast({
          phase: 'workflow_completed',
          active: false,
          mechanism: 'Conversation Runtime',
          summary: `“${title}” 的后台工作流已完成。`,
          totalTokens: 0,
          maxTokens: 256000,
          usageRatio: 0,
          components: {},
          messageCount: messagesForConversation(get(), conversationId).length,
        });
      }
    };

    const appendSegment = (segment: MessageSegment) => {
      const current = currentAssistantMessage();
      get().updateMessageInConversation(conversationId, currentMsgId, {
        segments: [...(current?.segments ?? []), segment],
      });
    };

    const updateSegments = (
      segmentId: string,
      updater: (segment: MessageSegment) => MessageSegment,
    ) => {
      const current = currentAssistantMessage();
      get().updateMessageInConversation(conversationId, currentMsgId, {
        segments: updateSegment(current?.segments, segmentId, updater),
      });
    };

    const updateExecutionSegment = (
      segmentId: string,
      updater: (segment: ExecutionSegment) => ExecutionSegment,
    ) => {
      updateSegments(`execution-${segmentId}`, (segment) =>
        segment.type === 'execution'
          ? { ...segment, execution: updater(segment.execution) }
          : segment,
      );
    };

    const upsertExecutionStep = (segmentId: string, step: ExecutionStep) => {
      updateExecutionSegment(segmentId, (segment) => {
        const index = segment.steps.findIndex((item) => item.id === step.id);
        const steps =
          index >= 0
            ? segment.steps.map((item) => (item.id === step.id ? { ...item, ...step } : item))
            : [...segment.steps, step];
        return { ...segment, steps };
      });
    };

    const appendWorkflowError = (segmentId: string, error: WorkflowError) => {
      updateExecutionSegment(segmentId, (segment) => ({
        ...segment,
        status: 'failed',
        errorCount: Math.max(segment.errorCount, (segment.errors?.length ?? 0) + 1),
        errors: [...(segment.errors ?? []), error],
        steps: [
          ...segment.steps,
          {
            id: `error-step-${error.id}`,
            segmentId,
            type: 'error_notice',
            status: 'failed',
            title: error.title,
            subtitle: error.message,
            error: error.message,
            collapsible: true,
            defaultCollapsed: false,
          },
        ],
      }));
    };

    const appendMessageWorkflowError = (raw: unknown, fallback?: Parameters<typeof createWorkflowErrorSegment>[1]) => {
      appendSegment(createWorkflowErrorSegment(raw, fallback));
    };

    const patchRuntime = (patch: Partial<ConversationRuntime>) => {
      set((state) => {
        const previous = state.conversationRuntimes[conversationId];
        const conversationRuntimes = {
          ...state.conversationRuntimes,
          [conversationId]: {
            ...(previous ?? {}),
            isStreaming: previous?.isStreaming ?? true,
            startedAt: previous?.startedAt ?? Date.now(),
            assistantMessageId: previous?.assistantMessageId ?? currentMsgId,
            abortController: previous?.abortController ?? abort,
            pendingInteraction: previous?.pendingInteraction ?? null,
            ...patch,
          },
        };
        return {
          conversationRuntimes,
          ...currentRuntimePatch(state, conversationRuntimes),
        };
      });
    };

    const applyDurableRuntimeEvent = (raw: Record<string, unknown>) => {
      const eventType = String(raw.event_type ?? raw.eventType ?? '');
      const payload =
        raw.payload && typeof raw.payload === 'object'
          ? (raw.payload as Record<string, unknown>)
          : raw;
      const turnId = raw.turn_id ? String(raw.turn_id) : undefined;
      const stepId = raw.step_id ? String(raw.step_id) : undefined;
      const fence = optionalNumber(raw.fence);
      const seq = optionalNumber(raw.seq);

      if (eventType === 'turn_started') {
        patchRuntime({
          isStreaming: true,
          durableStatus: 'running',
          durableTurnId: turnId ?? null,
          activeStepId: null,
          fence,
          eventCount: seq,
          endReason: null,
          lastError: null,
        });
        return;
      }
      if (eventType === 'model_step_started') {
        patchRuntime({
          durableStatus: 'running',
          durableTurnId: turnId ?? null,
          activeStepId: stepId ?? null,
          fence,
          eventCount: seq,
        });
        return;
      }
      if (eventType === 'model_step_ended') {
        patchRuntime({ activeStepId: null, fence, eventCount: seq });
        return;
      }
      if (eventType === 'runtime_status_changed') {
        const status = String(payload.status ?? 'running');
        patchRuntime({
          isStreaming: true,
          durableStatus: status,
          durableTurnId: turnId ?? null,
          activeStepId: stepId ?? null,
          fence,
          eventCount: seq,
        });
        if (status === 'waiting_user') {
          const pending = normalizePendingInteraction(payload);
          if (pending) setRuntimePendingInteraction(pending);
        }
        return;
      }
      if (eventType === 'turn_ended' || eventType === 'runtime_repaired') {
        patchRuntime({
          isStreaming: false,
          durableStatus: String(payload.status ?? (eventType === 'runtime_repaired' ? 'interrupted' : 'completed')),
          durableTurnId: turnId ?? null,
          activeStepId: null,
          fence,
          eventCount: seq,
          endReason: payload.end_reason ? String(payload.end_reason) : null,
          lastError:
            payload.error && typeof payload.error === 'object'
              ? (payload.error as Record<string, unknown>)
              : payload.error
                ? String(payload.error)
                : null,
        });
      }
    };

    const onEvent = ({ event, data }: StreamEvent) => {
          if (abort.signal.aborted) return;
          if (event === 'runtime_turn_start') {
            patchRuntime({
              isStreaming: true,
              durableStatus: String(data.status ?? 'running'),
              durableTurnId: data.turn_id ? String(data.turn_id) : null,
              activeStepId: null,
              fence: optionalNumber(data.fence),
              endReason: null,
              lastError: null,
            });
            return;
          }

          if (event === 'runtime_step_start') {
            patchRuntime({
              durableStatus: 'running',
              durableTurnId: data.turn_id ? String(data.turn_id) : null,
              activeStepId: data.step_id ? String(data.step_id) : null,
            });
            return;
          }

          if (event === 'runtime_event') {
            applyDurableRuntimeEvent(data);
            return;
          }

          if (event === 'runtime_status') {
            const status = String(data.status ?? 'idle');
            const running = Boolean(data.running);
            if (data.replay_gap === true) {
              // A bounded live buffer can report that an old cursor is no
              // longer replayable. Keep the durable turn identity already
              // hydrated from /status instead of clearing it with the compact
              // gap marker; subsequent frames still provide the available tail.
              patchRuntime({ isStreaming: running, durableStatus: status });
              return;
            }
            patchRuntime({
              isStreaming: running,
              durableStatus: status,
              durableTurnId: data.active_turn_id ? String(data.active_turn_id) : null,
              activeStepId: data.active_step_id ? String(data.active_step_id) : null,
              fence: optionalNumber(data.fence),
              eventCount: optionalNumber(data.event_count),
              endReason: data.end_reason ? String(data.end_reason) : null,
              lastError:
                data.error && typeof data.error === 'object'
                  ? (data.error as Record<string, unknown>)
                  : data.error
                    ? String(data.error)
                    : null,
            });
            if (!running) markRuntimeStopped(false);
            return;
          }

          if (event === 'runtime_conflict') {
            patchRuntime({
              durableStatus: 'running',
              lastError: data,
            });
            return;
          }

          if (event === 'segment_start') {
            const execution = normalizeExecutionSegment({
              ...data,
              status: data.status ?? 'running',
              steps: [],
              errors: [],
            });
            activeExecutionSegmentId = execution.id;
            structuredExecutionActive = true;
            activeTextSegmentId = null;
            appendSegment({
              id: `execution-${execution.id}`,
              type: 'execution',
              execution,
            });
            return;
          }

          if (event === 'segment_update') {
            const segmentId = String(data.id ?? activeExecutionSegmentId ?? '');
            if (!segmentId) return;
            updateExecutionSegment(segmentId, (segment) => ({
              ...segment,
              ...normalizeExecutionSegment({ ...segment, ...data, steps: segment.steps, errors: segment.errors }),
            }));
            return;
          }

          if (event === 'segment_end') {
            const segmentId = String(data.id ?? activeExecutionSegmentId ?? '');
            if (!segmentId) return;
            updateExecutionSegment(segmentId, (segment) => ({
              ...segment,
              status: executionStatus(data.status ?? 'completed'),
              endedAt: data.endedAt ? String(data.endedAt) : segment.endedAt,
              durationMs: optionalNumber(data.durationMs) ?? segment.durationMs,
              thinkingCount: numberCount(data.thinkingCount ?? segment.thinkingCount),
              toolCallCount: numberCount(data.toolCallCount ?? segment.toolCallCount),
              commandCount: numberCount(data.commandCount ?? segment.commandCount),
              fileReadCount: numberCount(data.fileReadCount ?? segment.fileReadCount),
              fileWriteCount: numberCount(data.fileWriteCount ?? segment.fileWriteCount),
              fileEditCount: numberCount(data.fileEditCount ?? segment.fileEditCount),
              webRequestCount: numberCount(data.webRequestCount ?? segment.webRequestCount),
              recallCount: numberCount(data.recallCount ?? segment.recallCount),
              errorCount: numberCount(data.errorCount ?? segment.errorCount),
              totalTokens: optionalNumber(data.totalTokens) ?? segment.totalTokens,
              defaultCollapsed: true,
            }));
            if (activeExecutionSegmentId === segmentId) activeExecutionSegmentId = null;
            structuredExecutionActive = false;
            return;
          }

          if (event === 'step_start') {
            const segmentId = String(data.segmentId ?? activeExecutionSegmentId ?? '');
            if (!segmentId) return;
            // A structured step now shows the full args — clear any matching composing preview.
            const toolCallId = String(data.toolCallId ?? '');
            if (toolCallId) {
              const current = currentAssistantMessage();
              if (current?.composingToolCalls?.[toolCallId]) {
                const next = { ...current.composingToolCalls };
                delete next[toolCallId];
                get().updateMessageInConversation(conversationId, currentMsgId, {
                  composingToolCalls: next,
                });
              }
            }
            upsertExecutionStep(segmentId, normalizeExecutionStep(data, segmentId));
            return;
          }

          if (event === 'step_delta') {
            const segmentId = String(data.segmentId ?? activeExecutionSegmentId ?? '');
            const stepId = String(data.stepId ?? data.id ?? '');
            if (!segmentId || !stepId) return;
            const delta = String(data.delta ?? data.content ?? '');
            updateExecutionSegment(segmentId, (segment) => ({
              ...segment,
              steps: segment.steps.map((step) =>
                step.id === stepId
                  ? { ...step, content: `${step.content ?? ''}${delta}` }
                  : step,
              ),
            }));
            return;
          }

          if (event === 'step_end') {
            const segmentId = String(data.segmentId ?? activeExecutionSegmentId ?? '');
            const stepId = String(data.stepId ?? data.id ?? '');
            if (!segmentId || !stepId) return;
            updateExecutionSegment(segmentId, (segment) => ({
              ...segment,
              steps: segment.steps.map((step) =>
                step.id === stepId
                  ? {
                      ...step,
                      status: executionStepStatus(data.status ?? 'completed'),
                      endedAt: data.endedAt ? String(data.endedAt) : step.endedAt,
                      durationMs: optionalNumber(data.durationMs) ?? step.durationMs,
                      outputPreview: data.outputPreview ? String(data.outputPreview) : step.outputPreview,
                      error: data.error ? String(data.error) : step.error,
                      metadata:
                        data.metadata && typeof data.metadata === 'object'
                          ? (data.metadata as Record<string, unknown>)
                          : step.metadata,
                      defaultCollapsed: true,
                    }
                  : step,
              ),
            }));
            return;
          }

          if (event === 'workflow_error') {
            const segmentId = String(data.segmentId ?? activeExecutionSegmentId ?? '');
            const error = normalizeWorkflowError(data, segmentId || undefined);
            if (segmentId) appendWorkflowError(segmentId, error);
            appendMessageWorkflowError(data, {
              title: error.title,
              message: error.message,
              errorType: error.errorType,
              severity: error.severity,
            });
            set({ apiError: `${error.title}: ${error.message}` });
            const workflowErrorCode = String(data.code ?? error.errorType ?? '');
            flags.shouldAutoResumeWorkflow =
              error.recoverable && !AUTO_RESUME_BLOCKED_ERROR_CODES.has(workflowErrorCode);
            return;
          }

          if (event === 'artifact_open') {
            const artifact = normalizeArtifactRef(data, selectedWorkspaceId);
            if (artifact.path) {
              appendSegment({ id: `artifact-${artifact.id}`, type: 'artifact', artifact });
              const wsId = artifact.workspaceId ?? selectedWorkspaceId;
              // Design surface: an announced .html deliverable is a PAGE — it
              // routes onto the canvas immediately (mid-turn) instead of a
              // Workbench tab. Same submission mechanism, different stage.
              const isHtmlPage = /\.html?$/i.test(artifact.path);
              if (isHtmlPage && useUIStore.getState().activeMode === 'design') {
                void import('@/lib/designCanvasSync').then(({ loadArtifactPageToCanvas }) =>
                  loadArtifactPageToCanvas(wsId, artifact.path, artifact.title),
                );
              } else {
                const wb = useWorkbenchStore.getState();
                void wb.openFile(wsId, artifact.path);
                // If the tab is already open (e.g. agent patched/reverted a deck),
                // openFile is a no-op for content, so signal a manifest re-fetch.
                wb.signalArtifactRefresh(wsId, artifact.path);
              }
            }
            return;
          }

          if (event === 'thinking_start') {
            activeTextSegmentId = null;
            return;
          }

          if (event === 'thinking_delta') {
            // Accumulate streamed reasoning into a transient buffer on the message so the
            // inline ThinkingIndicator can typewriter the latest thinking sentence. Not
            // rendered as a full card; not sent back to the backend.
            const delta = String(data.content ?? '');
            if (delta) {
              const current = currentAssistantMessage();
              get().updateMessageInConversation(conversationId, currentMsgId, {
                thinkingContent: `${current?.thinkingContent ?? ''}${delta}`,
              });
            }
            return;
          }

          if (event === 'thinking_end') {
            activeTextSegmentId = null;
            return;
          }

          if (event === 'text_delta' || event === 'markdown_delta') {
            const delta = String(data.content ?? '');
            const current = currentAssistantMessage();
            if (!activeTextSegmentId) {
              activeTextSegmentId = generateId();
              appendSegment({ id: activeTextSegmentId, type: 'text', content: '' });
            }
            updateSegments(activeTextSegmentId, (segment) =>
              segment.type === 'text'
                ? { ...segment, content: `${segment.content}${delta}` }
                : segment,
            );
            get().updateMessageInConversation(conversationId, currentMsgId, {
              content: `${current?.content ?? ''}${delta}`,
            });
            return;
          }

          if (event === 'tool_call_delta') {
            // Live preview of the tool-call arguments while they are still being
            // composed (before the tool executes). Buffered per call_id (falling
            // back to index when empty) on the assistant message; cleared once the
            // real tool_call_start / step_start arrives with the full args.
            const argsDelta = String(data.argsDelta ?? '');
            const toolName = String(data.tool ?? '');
            const callId = String(data.call_id ?? '');
            const indexKey =
              data.index === undefined || data.index === null ? '' : String(data.index);
            // Nothing useful in this fragment (no name, no args) — ignore it.
            if (!argsDelta && !toolName && !callId) return;
            const current = currentAssistantMessage();
            const composing = { ...(current?.composingToolCalls ?? {}) };
            let key: string;
            if (callId) {
              key = callId;
              if (indexKey && indexKey !== callId) {
                toolCallIndexToId.set(indexKey, callId);
                // Merge any fragments that were buffered under the bare index
                // before the call_id was known.
                const staged = composing[indexKey];
                if (staged) {
                  delete composing[indexKey];
                  const existing = composing[callId];
                  composing[callId] = {
                    tool: existing?.tool || staged.tool || '',
                    argsRaw: `${existing?.argsRaw ?? ''}${staged.argsRaw}`,
                  };
                }
              }
            } else {
              key = (indexKey && toolCallIndexToId.get(indexKey)) || indexKey || 'pending';
            }
            const previous = composing[key];
            composing[key] = {
              tool: toolName || previous?.tool || '',
              argsRaw: `${previous?.argsRaw ?? ''}${argsDelta}`,
            };
            get().updateMessageInConversation(conversationId, currentMsgId, {
              composingToolCalls: composing,
            });
            return;
          }

          if (event === 'tool_call_start') {
            const callId = String(data.call_id ?? '');
            const toolName = String(data.tool ?? '');
            const args =
              data.arguments && typeof data.arguments === 'object'
                ? (data.arguments as Record<string, unknown>)
                : {};
            if (callId && isBrowserToolName(toolName)) {
              browserToolArgs.set(callId, { toolName, args });
            }
            // The full args have arrived — drop this call from the composing buffer
            // so the live preview disappears and the real card takes over.
            const clearComposing = (message: Message | undefined): Record<string, { tool: string; argsRaw: string }> | undefined => {
              if (!message?.composingToolCalls) return undefined;
              const next = { ...message.composingToolCalls };
              delete next[callId];
              return next;
            };
            if (structuredExecutionActive || activeExecutionSegmentId) return;
            if (isInteractiveToolName(toolName)) {
              return;
            }
            // Preserve the assembled raw JSON (if the delta stream carried it) so the
            // ToolCard can keep the live text visible until the result lands.
            const rawFromBuffer = currentAssistantMessage()?.composingToolCalls?.[callId]?.argsRaw;
            const newCall: ToolCall = {
              id: callId,
              name: toolName,
              arguments: args,
              ...(rawFromBuffer ? { argumentsRaw: rawFromBuffer } : {}),
              status: 'running',
              startTime: Date.now(),
            };
            activeTextSegmentId = null;
            const current = currentAssistantMessage();
            const existing = current?.toolCalls ?? [];
            get().updateMessageInConversation(conversationId, currentMsgId, {
              type: 'tool_call',
              toolCalls: [...existing, newCall],
              composingToolCalls: clearComposing(current),
              segments: [
                ...(current?.segments ?? []),
                { id: `tool-${callId || generateId()}`, type: 'tool', tool: newCall },
              ],
            });
            return;
          }

          if (event === 'interaction_required') {
            const pending = normalizePendingInteraction(data);
            if (pending) setRuntimePendingInteraction(pending);
            return;
          }

          if (event === 'agent_paused') {
            // Mark the message as waiting for user
            const current = currentAssistantMessage();
            if (current?.interaction) {
              get().updateMessageInConversation(conversationId, currentMsgId, {
                interaction: { ...current.interaction, resolved: false },
              });
            }
            return;
          }

          if (event === 'agent_resumed') {
            setRuntimePendingInteraction(null);
            return;
          }

          if (event === 'tool_result') {
            const callId = String(data.call_id ?? '');
            const toolName = String(data.tool ?? '');
            const success = Boolean(data.success);
            const result = data.result ?? null;
            const browserArgs = browserToolArgs.get(callId);
            const browserPayload = browserWorkbenchPayload(toolName, result, browserArgs?.args);
            if (browserPayload) {
              useWorkbenchStore.getState().openBrowserTab(browserPayload);
              browserToolArgs.delete(callId);
            }
            if (structuredExecutionActive || activeExecutionSegmentId) return;
            if (success && isInteractiveToolName(toolName) && result && typeof result === 'object') {
              const pending = normalizePendingInteraction(result as Record<string, unknown>, callId);
              if (pending) {
                setRuntimePendingInteraction(pending);
              }
              return;
            }
            const error = data.error ? String(data.error) : undefined;
            const duration = Number(data.duration_ms ?? 0);
            const current = currentAssistantMessage();
            const toolCalls = (current?.toolCalls ?? []).map((tc) =>
              tc.id === callId
                ? {
                    ...tc,
                    status: success ? ('success' as const) : ('error' as const),
                    result,
                    error,
                    duration,
                  }
                : tc,
            );
            const updatedTool = toolCalls.find((tc) => tc.id === callId);

            // Detect todo list updates from tool results
            const updates: Partial<Message> = {
              toolCalls,
              segments: (current?.segments ?? []).map((segment) =>
                segment.type === 'tool' && segment.tool.id === callId && updatedTool
                  ? { ...segment, tool: updatedTool }
                  : segment,
              ),
            };

            if (result && typeof result === 'object' && (result as any).items) {
              const todoResult = result as { items: any[]; count: number };
              updates.todo = {
                items: todoResult.items.map((it: any) => ({
                  id: it.id || '',
                  title: it.title || '',
                  status: (it.status || 'todo') as any,
                  note: it.note,
                })),
                count: todoResult.count,
              };
            }

            get().updateMessageInConversation(conversationId, currentMsgId, updates);
            return;
          }

          if (event === 'error') {
            const detail = String(data.detail ?? 'Unknown API error');
            const errorCode = String(data.code ?? 'stream_error');
            console.error('Chat stream returned error event', data);
            const current = currentAssistantMessage();
            const errorSegment = createWorkflowErrorSegment(data, {
              title: '工作流已中断',
              message: detail,
              errorType: errorCode,
              severity: 'error',
            });
            get().updateMessageInConversation(conversationId, currentMsgId, {
              content: detail,
              type: 'error',
              status: 'error',
              segments: [
                ...(current?.segments ?? []),
                errorSegment,
              ],
            });
            set({ apiError: detail });
            markRuntimeStopped(false);
            flags.shouldAutoResumeWorkflow = !AUTO_RESUME_BLOCKED_ERROR_CODES.has(errorCode);
            return;
          }

          if (event === 'aborted') {
            const current = currentAssistantMessage();
            const reason = String(data.reason ?? 'user_request');
            get().updateMessageInConversation(conversationId, currentMsgId, {
              status: 'error',
              content: 'Generation stopped.',
              segments: [
                ...(current?.segments ?? []),
                createWorkflowErrorSegment(data, {
                  title: '工作流已停止',
                  message: reason === 'user_request' ? '用户主动停止了生成。' : `生成已停止：${reason}`,
                  errorType: 'aborted',
                  severity: 'warning',
                }),
              ],
            });
            markRuntimeStopped(false);
            return;
          }

          if (event === 'context_usage') {
            const inputTokens = Number(data.input_tokens ?? 0);
            const outputTokens = Number(data.output_tokens ?? 0);
            set((state) => {
              if (!state.contextUsage) return state;
              return {
                contextUsage: {
                  ...state.contextUsage,
                  totalTokens: inputTokens + outputTokens,
                },
              };
            });
            return;
          }

          if (event === 'context_status') {
            useContextToastStore.getState().pushContextToast(data);
            return;
          }

          if (event === 'message_end') {
            // Defensively drop any leftover composing-preview entries so no stale
            // "tool call in progress" chip survives the finished turn.
            toolCallIndexToId.clear();
            const hadComposing = Boolean(
              Object.keys(currentAssistantMessage()?.composingToolCalls ?? {}).length,
            );
            get().updateMessageInConversation(conversationId, currentMsgId, {
              status: 'complete',
              ...(hadComposing ? { composingToolCalls: {} } : {}),
            });
            markRuntimeStopped(true);
          }
        };

    return { onEvent, currentAssistantMessage, markRuntimeStopped, setRuntimePendingInteraction };
}

export const useChatStore = create<ChatState>((set, get) => ({
  conversations: [],
  currentConversationId: null,
  messages: [],
  conversationRuntimes: {},
  models: fallbackModels,
  selectedModelId: fallbackModels.find((model) => model.id === 'deepseek-v4-pro')?.id ?? fallbackModels[0].id,
  contextProfile: contextProfiles.find((p) => p.id === 'balanced') ?? contextProfiles[0],
  availableProfiles: contextProfiles,
  contextUsage: null,
  isStreaming: false,
  isLoadingConversation: false,
  inputText: '',
  drafts: {},
  attachments: [],
  suggestions: [],
  apiError: null,
  initialized: false,
  _abortController: null,
  pendingInteraction: null,
  editingTurn: null,

  initialize: async () => {
    if (get().initialized) return;
    if (initializePromise) return initializePromise;
    initializePromise = (async () => {
      let models = get().models;
      let conversations: Conversation[] = [];
      let initWarning = '';

      try {
        models = await listModels();
      } catch (error) {
        initWarning = `Failed to load models: ${error instanceof Error ? error.message : String(error)}`;
      }

      try {
        conversations = await listConversations();
      } catch (error) {
        const detail = error instanceof Error ? error.message : String(error);
        set((state) => ({
          initialized: false,
          apiError: detail,
          messages: state.currentConversationId
            ? state.messages
            : [
                projectErrorMessage(error, {
                  title: '对话列表加载失败',
                  message: detail,
                  errorType: 'conversation_index_error',
                  severity: 'error',
                }),
              ],
        }));
        return;
      }

      set((state) => {
        const selectedModelId =
          models.find((model) => model.id === state.selectedModelId)?.id ??
          models[0]?.id ??
          state.selectedModelId;
        const activeMode = useUIStore.getState().activeMode;
        const currentCandidate = state.currentConversationId
          ? conversations.find((conversation) => conversation.id === state.currentConversationId)
          : undefined;
        const currentConversationId =
          currentCandidate && normalizeChatMode(currentCandidate.mode) === activeMode
            ? currentCandidate.id
            : latestConversationForMode(conversations, activeMode)?.id ?? null;
        return {
          models: models.length ? models : state.models,
          selectedModelId,
          conversations,
          currentConversationId,
          messages: [],
          // Loading gate: while the initial conversation's messages are being
          // fetched below, show the loader — NEVER a typeable WelcomeScreen
          // that suddenly reflows once messages land (owner rule: don't render
          // conversation content before the load is confirmed complete).
          isLoadingConversation: Boolean(currentConversationId),
          initialized: true,
          apiError: initWarning || null,
        };
      });
      // Load messages and workspace for initial conversation
      const cid = get().currentConversationId;
      if (cid) {
        // Load actual messages from DB
        try {
          const result = await getConversationMessages(cid);
          const msgs: Message[] = result.messages.map((m) => {
            const role = m.role as Message['role'];
            const segments =
              role === 'assistant'
                ? normalizeAssistantSegments(m.segments, m.thinking, m.content)
                : [];
            const segmentToolCalls = segments
              .filter((segment): segment is Extract<MessageSegment, { type: 'tool' }> =>
                segment.type === 'tool',
              )
              .map((segment) => segment.tool);
            const persistedToolCalls = Array.isArray(m.tool_calls)
              ? m.tool_calls.map((tool) => normalizeToolCall(tool))
              : [];
            const toolCalls = segmentToolCalls.length ? segmentToolCalls : persistedToolCalls;
            return {
              id: m.id ? String(m.id) : generateId(),
              role,
              content: m.content,
              thinkingContent: m.thinking ?? undefined,
              segments: segments.length ? segments : undefined,
              toolCalls: toolCalls.length ? toolCalls : undefined,
              files: m.files ?? undefined,
              references: m.references ?? undefined,
              modes: m.modes ?? undefined,
              type: 'text',
              timestamp: Date.parse(m.timestamp) || Date.now(),
              status: 'complete' as const,
            };
          });
          set({ messages: msgs, isLoadingConversation: false });
        } catch {
          set({ messages: [], isLoadingConversation: false });
        }
        useWorkspaceStore.getState().loadWorkspace(cid);
        void get().fetchContextUsage();
        void get().attachToRunningConversation(cid);
      }
      // Load tools from backend
      void useToolStore.getState().loadToolsFromBackend();
    })();
    try {
      await initializePromise;
    } finally {
      initializePromise = null;
    }
  },

  setInputText: (text) => set({ inputText: text }),

  setDraft: (conversationId, text) =>
    set((state) => ({
      drafts: { ...state.drafts, [conversationId]: text },
    })),

  addMessage: (msg) =>
    set((state) => {
      if (!state.currentConversationId) return state;
      const messages = [...state.messages, msg];
      return setConversationMessages(state, state.currentConversationId, messages);
    }),

  addMessageToConversation: (conversationId, msg) =>
    set((state) => {
      const messages = [...messagesForConversation(state, conversationId), msg];
      return setConversationMessages(state, conversationId, messages);
    }),

  updateMessage: (id, partial) =>
    set((state) => {
      if (!state.currentConversationId) return state;
      const messages = state.messages.map((message) =>
        message.id === id ? { ...message, ...partial } : message,
      );
      return setConversationMessages(state, state.currentConversationId, messages);
    }),

  updateMessageInConversation: (conversationId, id, partial) =>
    set((state) => {
      const messages = messagesForConversation(state, conversationId).map((message) =>
        message.id === id ? { ...message, ...partial } : message,
      );
      return setConversationMessages(state, conversationId, messages);
    }),

  isConversationStreaming: (conversationId) => {
    const id = conversationId ?? get().currentConversationId;
    return Boolean(id && get().conversationRuntimes[id]?.isStreaming);
  },

  sendMessage: async (content, options = {}) => {
    const requestedConversationId = options.targetConversationId ?? get().currentConversationId;
    if (requestedConversationId && get().isConversationStreaming(requestedConversationId)) return;
    const usage = requestedConversationId === get().currentConversationId ? get().contextUsage : null;
    if (usage && usage.totalTokens >= usage.maxTokens) {
      set({ apiError: '上下文已达到固定 256K 限制，请新建对话后继续。' });
      return;
    }
    const internalContinue = Boolean(options.internalContinue);
    const attachmentSnapshot = internalContinue ? [] : get().attachments;
    const hasAttachments = attachmentSnapshot.length > 0;
    const referenceList = internalContinue ? [] : useReferenceStore.getState().references;
    const isCenterSend = !options.targetConversationId || options.targetConversationId === get().currentConversationId;
    const pendingModes = !internalContinue && isCenterSend
      ? [...useModeStore.getState().pendingModes]
      : [];
    const trimmedContent = content.trim();
    if (!trimmedContent && !hasAttachments && referenceList.length === 0 && pendingModes.length === 0) return;

    // Capability cards are one-shot composer attachments. Consume them before
    // the first await so the UI clears immediately when Send is pressed.
    if (pendingModes.length > 0) useModeStore.getState().clearModes();

    let conversationId = requestedConversationId;
    if (!conversationId) {
      conversationId = await get().createConversation(
        firstLineTitle(trimmedContent || attachmentSnapshot[0]?.file.name || pendingModes[0] || 'New chat'),
      );
    }
    if (get().isConversationStreaming(conversationId)) return;

    const currentConversationForRequest = get().conversations.find((conversation) => conversation.id === conversationId);
    const selectedWorkspaceIdForRequest = String(
      currentConversationForRequest?.metadata?.workspace_id ||
      currentConversationForRequest?.metadata?.project_id ||
      conversationId,
    );
    const editingTurn = !internalContinue ? get().editingTurn : null;
    if (editingTurn) {
      let rollbackWarning = '';
      try {
        const replay = await editTimelineTurn(
          selectedWorkspaceIdForRequest,
          conversationId,
          editingTurn.messageId,
          trimmedContent,
        );
        if (!replay.success) rollbackWarning = replay.error || 'Workspace rollback unavailable; continuing with chat history only.';
      } catch (error) {
        rollbackWarning = error instanceof Error ? error.message : String(error);
      }
      set((state) => ({
        ...setConversationMessages(
          state,
          conversationId,
          visibleMessagesBeforeTurn(messagesForConversation(state, conversationId), editingTurn.messageId),
        ),
        editingTurn: null,
        inputText: '',
        apiError: rollbackWarning || state.apiError,
      }));
    }

    let userMsg: Message | null = null;
    if (!internalContinue) {
      userMsg = {
        id: generateId(),
        role: 'user',
        content: trimmedContent,
        type: 'text',
        files: attachmentSnapshot.map(queuedFileMeta),
        references: referenceList,
        modes: pendingModes,
        timestamp: Date.now(),
        status: 'complete',
      };
      get().addMessageToConversation(conversationId, userMsg);
      set({ attachments: [] });
      useReferenceStore.getState().clearReferences();
    }

    const assistantMsg: Message = {
      id: generateId(),
      role: 'assistant',
      content: '',
      type: 'text',
      timestamp: Date.now(),
      status: 'streaming',
    };
    get().addMessageToConversation(conversationId, assistantMsg);
    const abort = new AbortController();
    set((state) => {
      const conversationRuntimes = {
        ...state.conversationRuntimes,
        [conversationId]: {
          isStreaming: true,
          startedAt: Date.now(),
          assistantMessageId: assistantMsg.id,
          abortController: abort,
          pendingInteraction: null,
        },
      };
      return {
        conversationRuntimes,
        apiError: null,
        ...currentRuntimePatch(state, conversationRuntimes),
      };
    });

    const currentMsgId = assistantMsg.id;
    const selectedModelForRequest = get().selectedModelId;
    const sessionDraft = useSessionDraftStore.getState();
    const currentConversation = get().conversations.find((conversation) => conversation.id === conversationId);
    const selectedWorkspaceId = String(
      currentConversation?.metadata?.workspace_id ||
      currentConversation?.metadata?.project_id ||
      conversationId,
    );
    const flags = { shouldAutoResumeWorkflow: false };
    const handler = createStreamEventHandler({
      conversationId,
      assistantMsgId: currentMsgId,
      abort,
      workspaceId: selectedWorkspaceId,
      flags,
      get,
      set,
    });
    const { currentAssistantMessage, markRuntimeStopped } = handler;

    try {
      // Files already in the workspace from a prior edit/retry rollback — no re-upload needed.
      const preUploadedFiles: UploadedFileMeta[] = [
        ...(options.restoredFiles ?? []),
        ...(!internalContinue && editingTurn?.files ? editingTurn.files : []),
      ];

      let uploadedFiles: UploadedFileMeta[] = [...preUploadedFiles];
      if (selectedWorkspaceId) {
        await useWorkspaceStore.getState().selectWorkspace(selectedWorkspaceId);
      }
      if (hasAttachments) {
        const uploadResult = await uploadConversationFiles(
          conversationId,
          attachmentSnapshot.map((attachment) => attachment.file),
          selectedWorkspaceId,
        );
        uploadedFiles = [
          ...preUploadedFiles,
          ...uploadResult.uploaded,
          ...(uploadResult.failed ?? []).map((file) => ({ ...file, status: 'failed' as const })),
        ];
        if (userMsg) get().updateMessageInConversation(conversationId, userMsg.id, { files: uploadedFiles });
        useWorkspaceStore.getState().loadWorkspace(conversationId);
      } else if (preUploadedFiles.length > 0 && userMsg) {
        // No new attachments, but we have pre-uploaded files from rollback — update the user bubble.
        get().updateMessageInConversation(conversationId, userMsg.id, { files: preUploadedFiles });
      }

      // Capture the active mode at send time so the backend can tune the reply
      // habit for this turn (Chat = result-first, Build = process-first) and, on
      // the Design surface, receive the workspace inventory + turn events.
      const chatModeForRequest = useUIStore.getState().activeMode;
      let designContext: DesignContextPayload | undefined;
      if (chatModeForRequest === 'design') {
        // Drain first (clears the queues even on failure paths below), then
        // upload each queued import into THIS conversation's workspace so the
        // agent can read the real source, composing one event line per import.
        const drained = useDesignStore.getState().drainDesignTurnContext();
        const importEventLines: string[] = [];
        for (const imp of drained.imports) {
          const page = useDesignStore.getState().pages.find((p) => p.id === imp.pageId);
          // Page deleted before send, or blank scaffold — nothing to upload.
          if (!page || !page.html) continue;
          const sizeKB = (page.html.length / 1024).toFixed(1);
          try {
            const file = new File([page.html], imp.fileName, { type: 'text/html' });
            const uploadResult = await uploadConversationFiles(conversationId, [file], selectedWorkspaceId);
            const savedPath = uploadResult.uploaded[0]?.workspacePath || `uploads/${imp.fileName}`;
            importEventLines.push(
              `用户导入了 HTML 文件「${imp.fileName}」→ 页面「${page.title}」(${sizeKB}KB)，源文件已保存到会话工作区 ${savedPath} —— 请先读取该文件了解内容再响应相关请求。`,
            );
          } catch {
            // An upload failure must never block or fail the send — degrade to a note.
            importEventLines.push(
              `用户导入了 HTML 文件「${imp.fileName}」→ 页面「${page.title}」，但源文件上传失败，如需其内容请让用户重新提供。`,
            );
          }
        }
        designContext = {
          pages: drained.pages,
          active_page_id: drained.active_page_id,
          active: drained.active,
          events: [...drained.events, ...importEventLines],
        };
      }

      await streamChat(
        conversationId,
        trimmedContent,
        selectedModelForRequest,
        get().contextProfile.id,
        uploadedFiles,
        handler.onEvent,
        abort.signal,
        {
          internalContinue,
          workspaceId: selectedWorkspaceId,
          permissionMode: sessionDraft.permissionMode,
          directoryAccessMode: sessionDraft.directoryAccessMode,
          chatMode: chatModeForRequest,
          designContext,
          modes: pendingModes,
          references: referenceList.map((ref) => ({
            sourceType: ref.sourceType,
            sourceId: ref.sourceId,
            title: ref.title,
            preview: ref.preview,
            instruction: ref.instruction,
            location: ref.location,
            payload: ref.payload,
          })),
        },
      );

      const latest = currentAssistantMessage();
      if (latest?.status === 'streaming') {
        get().updateMessageInConversation(conversationId, currentMsgId, { status: 'complete' });
      }
      // Silent no-report guard: the turn ended cleanly (no error/abort) but never
      // reported back to the user after doing real work — usually a mid-flow
      // interruption. Surface a card so the user can resume manually; never
      // auto-continue on the agent's behalf. Applies to manual-resume turns too:
      // if a resumed turn dies silently again, the user must get a fresh card.
      if (!abort.signal.aborted) {
        const finished = currentAssistantMessage();
        const waitingForUser = Boolean(
          get().conversationRuntimes[conversationId]?.pendingInteraction,
        );
        if (
          finished &&
          finished.status === 'complete' &&
          !waitingForUser &&
          !hasWorkflowErrorSegment(finished) &&
          !hasFinalReport(finished) &&
          didRealWork(finished)
        ) {
          get().updateMessageInConversation(conversationId, currentMsgId, {
            segments: [...(finished.segments ?? []), createNoReportSegment()],
          });
        }
      }
      // Refresh context usage after streaming completes
      if (get().currentConversationId === conversationId) void get().fetchContextUsage();
      const conversationMessages = messagesForConversation(get(), conversationId);
      const finalAssistant = conversationMessages.find((m) => m.id === currentMsgId);
      const turnCount = conversationMessages.filter((message) => message.role === 'user').length;
      if (!internalContinue && finalAssistant?.status === 'complete' && turnCount > 0 && turnCount <= 2) {
        void summarizeConversationTitle(conversationId, selectedModelForRequest)
          .then((title) => {
            if (!title.trim()) return;
            set((state) => ({
              conversations: state.conversations.map((conversation) =>
                conversation.id === conversationId
                  ? { ...conversation, title: title.trim(), updatedAt: Date.now() }
                  : conversation,
              ),
            }));
          })
          .catch(() => {});
      }
      // Completed successfully; attachments/references were already hidden from
      // the composer when the user sent the message.
    } catch (error) {
      // AbortError is expected on user-triggered stop — not a real error
      if (error instanceof DOMException && error.name === 'AbortError') {
        get().updateMessageInConversation(conversationId, currentMsgId, {
          status: 'complete',
          content: currentAssistantMessage()?.content || '',
        });
      } else {
        const detail = error instanceof Error ? error.message : String(error);
        console.error('Chat stream failed', error);
        const current = currentAssistantMessage();
        get().updateMessageInConversation(conversationId, currentMsgId, {
          content: detail,
          type: 'error',
          status: 'error',
          segments: [
            ...(current?.segments ?? []),
            createWorkflowErrorSegment(error, {
              title: '工作流异常中断',
              message: detail,
              errorType: 'client_stream_error',
              severity: 'error',
            }),
          ],
        });
        set({ apiError: detail });
        flags.shouldAutoResumeWorkflow = true;
      }
    } finally {
      const willAutoResume =
        AUTO_RESUME_ENABLED &&
        flags.shouldAutoResumeWorkflow &&
        !abort.signal.aborted &&
        (options.autoResumeDepth ?? 0) < MAX_WORKFLOW_AUTO_RESUMES;
      markRuntimeStopped(!abort.signal.aborted && !willAutoResume);
      set((state) => ({
        attachments: state.attachments.map((attachment) => ({ ...attachment, uploading: false })),
      }));
      if (willAutoResume) {
        window.setTimeout(() => {
          if (get().isConversationStreaming(conversationId)) return;
          void get().sendMessage(WORKFLOW_AUTO_RESUME_PROMPT, {
            internalContinue: true,
            autoResumeDepth: (options.autoResumeDepth ?? 0) + 1,
            targetConversationId: conversationId,
          });
        }, 250);
      }
    }
  },

  resumeWorkflow: async (prompt, conversationId) => {
    // Explicit id targets a scoped (side-panel) conversation; default = center.
    conversationId = conversationId ?? get().currentConversationId;
    if (!conversationId) return;
    await get().sendMessage(prompt || WORKFLOW_AUTO_RESUME_PROMPT, {
      internalContinue: true,
      autoResumeDepth: 0,
      targetConversationId: conversationId,
    });
  },

  dismissWorkflowError: (messageId, segmentId, conversationId) => {
    conversationId = conversationId ?? get().currentConversationId;
    if (!conversationId) return;
    const message = messagesForConversation(get(), conversationId).find((m) => m.id === messageId);
    if (!message) return;
    const segments = (message.segments ?? []).filter((segment) => segment.id !== segmentId);
    const stillHasError = segments.some((segment) => segment.type === 'workflow_error');
    get().updateMessageInConversation(conversationId, messageId, {
      segments,
      // Dismissing the last error card clears the message's error flag so it no
      // longer reads as a failed turn.
      ...(message.type === 'error' && !stillHasError
        ? { type: 'text' as const, status: 'complete' as const }
        : {}),
    });
  },

  stopGeneration: () => {
    const conversationId = get().currentConversationId;
    if (conversationId) get().stopGenerationForConversation(conversationId);
  },

  stopGenerationForConversation: (conversationId) => {
    if (!conversationId) return;
    const ctrl = get().conversationRuntimes[conversationId]?.abortController;
    if (ctrl) {
      ctrl.abort();
      set((state) => {
        const previous = state.conversationRuntimes[conversationId];
        const conversationRuntimes = {
          ...state.conversationRuntimes,
          [conversationId]: {
            ...(previous ?? {}),
            isStreaming: false,
            startedAt: previous?.startedAt ?? Date.now(),
            assistantMessageId: previous?.assistantMessageId,
            abortController: null,
            pendingInteraction: previous?.pendingInteraction ?? null,
          },
        };
        return {
          conversationRuntimes,
          ...currentRuntimePatch(state, conversationRuntimes),
        };
      });
    }
    stopChat(conversationId).catch(() => {});
  },

  respondToInteraction: async (choice, message) => {
    const conversationId = get().currentConversationId;
    const pending = conversationId
      ? get().conversationRuntimes[conversationId]?.pendingInteraction ?? get().pendingInteraction
      : null;
    if (!conversationId || !pending) return;

    const interactionId = pending.interactionId || pending.toolCallId;
    try {
      const response = await fetch(`/api/agent-runs/${conversationId}/interactions/${interactionId}/resume`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ choice, message: message || null }),
      });
      if (!response.ok) {
        const detail = await response.text().catch(() => '');
        throw new Error(detail || `Failed to submit interaction: HTTP ${response.status}`);
      }
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      console.error('Interaction response failed', error);
      get().addMessage(
        projectErrorMessage(error, {
          title: '交互响应提交失败',
          message: detail,
          errorType: 'interaction_response_error',
          severity: 'error',
        }),
      );
      set({ apiError: detail });
      throw error;
    }
  },

  beginEditMessage: (messageId) => {
    const conversationId = get().currentConversationId;
    if (!conversationId || get().isConversationStreaming(conversationId)) return;
    const message = messagesForConversation(get(), conversationId).find(
      (item) => item.id === messageId && item.role === 'user',
    );
    if (!message) return;
    // Restore references from the original message into the composer reference bar.
    const refs = message.references ?? [];
    if (refs.length > 0) {
      useReferenceStore.getState().setReferences(refs);
    } else {
      useReferenceStore.getState().clearReferences();
    }
    set({
      editingTurn: { messageId, originalText: message.content, files: message.files },
      inputText: message.content,
    });
  },

  cancelEditMessage: () => set({ editingTurn: null, inputText: '' }),

  retryMessage: async (messageId) => {
    const conversationId = get().currentConversationId;
    if (!conversationId || get().isConversationStreaming(conversationId)) return;
    const conversation = get().conversations.find((item) => item.id === conversationId);
    const workspaceId = String(conversation?.metadata?.workspace_id || conversation?.metadata?.project_id || conversationId);
    const originalMessage =
      messagesForConversation(get(), conversationId).find((item) => item.id === messageId)?.content || '';

    // Attempt a workspace rollback to before this turn. It can legitimately be
    // unavailable (e.g. a turn sent in the current session whose id is not yet a DB
    // UUID, or a turn with no checkpoint) — in that case we still resend from chat
    // history, which is the core "retry". Only a truly empty turn is an error.
    let replay: Awaited<ReturnType<typeof retryTimelineTurn>> | null = null;
    try {
      replay = await retryTimelineTurn(workspaceId, conversationId, messageId);
    } catch {
      replay = null;
    }
    const rolledBack = replay?.success === true;
    const message = (rolledBack ? replay?.payload?.message : originalMessage) || originalMessage;

    if (!message.trim()) {
      const detail = replay?.error || 'Retry failed: nothing to resend.';
      set({ apiError: detail });
      get().addMessage(
        projectErrorMessage(new Error(detail), {
          title: '重试失败',
          message: detail,
          errorType: 'timeline_retry_error',
          severity: 'error',
        }),
      );
      return;
    }

    // Restore references from the rollback payload when available, else clear them.
    const restoredRefs = (rolledBack ? (replay?.payload?.references ?? []) : []) as Reference[];
    if (restoredRefs.length > 0) {
      useReferenceStore.getState().setReferences(restoredRefs);
    } else {
      useReferenceStore.getState().clearReferences();
    }

    set((state) => ({
      ...setConversationMessages(
        state,
        conversationId,
        visibleMessagesBeforeTurn(messagesForConversation(state, conversationId), messageId),
      ),
      editingTurn: null,
      inputText: '',
      apiError: null,
    }));
    await get().sendMessage(message, {
      restoredFiles: (rolledBack ? (replay?.payload?.resources as UploadedFileMeta[] | undefined) : undefined) ?? [],
      targetConversationId: conversationId,
    });
  },

  attachToRunningConversation: async (conversationId) => {
    if (get().conversationRuntimes[conversationId]?.isStreaming) return;
    let status: Awaited<ReturnType<typeof getChatRunStatus>>;
    try {
      status = await getChatRunStatus(conversationId);
    } catch {
      return;
    }

    const [projections, nodeBundle] = await Promise.all([
      getChatRuntimeProjections(conversationId).catch(() => undefined),
      getChatConversationNodes(conversationId).catch(() => undefined),
    ]);
    const pendingValue = projections?.views['interaction.pending']?.value?.pending;
    const durablePending =
      pendingValue && typeof pendingValue === 'object'
        ? normalizePendingInteraction(pendingValue as Record<string, unknown>)
        : null;

    // Hydrate the durable read model even when the worker is no longer active.
    // Completed/interrupted work must survive a refresh and remain inspectable
    // in Background Tasks; only the SSE subscription is conditional on running.
    set((state) => {
      const previous = state.conversationRuntimes[conversationId];
      const conversationRuntimes = {
        ...state.conversationRuntimes,
        [conversationId]: {
          ...(previous ?? {}),
          isStreaming: Boolean(status.running),
          startedAt: previous?.startedAt ?? runtimeTimestamp(status.started_at) ?? Date.now(),
          assistantMessageId: previous?.assistantMessageId,
          abortController: previous?.abortController ?? null,
          pendingInteraction: previous?.pendingInteraction ?? durablePending,
          durableStatus: status.status,
          durableTurnId: status.active_turn_id ?? null,
          activeStepId: status.active_step_id ?? null,
          fence: status.fence,
          eventCount: status.event_count,
          endReason: status.end_reason ?? null,
          lastError: status.error ?? null,
          projections,
          nodes: nodeBundle?.nodes ?? previous?.nodes,
        },
      };
      return {
        conversationRuntimes,
        ...currentRuntimePatch(state, conversationRuntimes),
      };
    });
    if (!status.running) return;

    // Target the existing streaming assistant bubble if one is already on
    // screen, otherwise mint an EMPTY streaming bubble. The run's events are
    // replayed from the start (?after=0) and reconstruct the whole in-progress
    // turn live — no static "正在同步…" placeholder, no wait-then-dump.
    const existingMessages = messagesForConversation(get(), conversationId);
    const streamingAssistant = existingMessages.find(
      (message) => message.role === 'assistant' && message.status === 'streaming',
    );
    const assistantMessageId = streamingAssistant?.id ?? generateId();
    if (!streamingAssistant) {
      get().addMessageToConversation(conversationId, {
        id: assistantMessageId,
        role: 'assistant',
        content: '',
        type: 'text',
        segments: [],
        timestamp: Date.now(),
        status: 'streaming',
      });
    } else {
      // Replay rebuilds the turn from event 0 — clear any partial content so
      // replayed segments don't double up on top of it.
      get().updateMessageInConversation(conversationId, assistantMessageId, {
        content: '',
        segments: [],
        composingToolCalls: {},
      });
    }

    const abort = new AbortController();
    set((state) => {
      const previous = state.conversationRuntimes[conversationId];
      const conversationRuntimes = {
        ...state.conversationRuntimes,
        [conversationId]: {
          ...(previous ?? {}),
          isStreaming: true,
          startedAt: previous?.startedAt ?? runtimeTimestamp(status.started_at) ?? Date.now(),
          assistantMessageId,
          abortController: abort,
          pendingInteraction: previous?.pendingInteraction ?? durablePending,
          durableStatus: status.status,
          durableTurnId: status.active_turn_id ?? null,
          activeStepId: status.active_step_id ?? null,
          fence: status.fence,
          eventCount: status.event_count,
          endReason: status.end_reason ?? null,
          lastError: status.error ?? null,
          projections,
          nodes: nodeBundle?.nodes ?? previous?.nodes,
        },
      };
      return {
        conversationRuntimes,
        ...currentRuntimePatch(state, conversationRuntimes),
      };
    });

    // Same handler as a live sendMessage stream — replay frames are identical.
    const conversation = get().conversations.find((c) => c.id === conversationId);
    const handler = createStreamEventHandler({
      conversationId,
      assistantMsgId: assistantMessageId,
      abort,
      workspaceId: String(
        conversation?.metadata?.workspace_id || conversation?.metadata?.project_id || conversationId,
      ),
      flags: { shouldAutoResumeWorkflow: false }, // attach never auto-resumes
      get,
      set,
    });

    subscribeChatRun(conversationId, handler.onEvent, abort.signal)
      .catch((error) => {
        if (abort.signal.aborted) return;
        const detail = error instanceof Error ? error.message : String(error);
        set({ apiError: detail });
      })
      .finally(() => {
        if (abort.signal.aborted) return;
        // If the handler already saw a terminal event (message_end/error/aborted)
        // it marked the runtime stopped AND fired the background toast — the
        // reconcile below must not toast a second time.
        const handlerAlreadyStopped = !get().conversationRuntimes[conversationId]?.isStreaming;
        void getConversationMessages(conversationId)
          .then((result) => {
            const messages = backendMessagesToFrontend(result.messages);
            set((state) => ({
              ...setConversationMessages(state, conversationId, messages),
              conversationRuntimes: {
                ...state.conversationRuntimes,
                [conversationId]: {
                  ...(state.conversationRuntimes[conversationId] ?? {
                    startedAt: Date.now(),
                  }),
                  isStreaming: false,
                  abortController: null,
                  pendingInteraction: null,
                },
              },
            }));
            set((state) => currentRuntimePatch(state, state.conversationRuntimes));
            if (get().currentConversationId === conversationId) void get().fetchContextUsage();
            if (!handlerAlreadyStopped && get().currentConversationId !== conversationId) {
              const title =
                get().conversations.find((c) => c.id === conversationId)?.title ||
                '后台对话';
              useContextToastStore.getState().pushContextToast({
                phase: 'workflow_completed',
                active: false,
                mechanism: 'Conversation Runtime',
                summary: `“${title}” 的后台工作流已完成，结果已同步。`,
                totalTokens: 0,
                maxTokens: 256000,
                usageRatio: 0,
                components: {},
                messageCount: messages.length,
              });
            }
          })
          .catch(() => {
            set((state) => {
              const previous = state.conversationRuntimes[conversationId];
              const conversationRuntimes = {
                ...state.conversationRuntimes,
                [conversationId]: {
                  ...(previous ?? {}),
                  isStreaming: false,
                  startedAt: previous?.startedAt ?? Date.now(),
                  assistantMessageId: previous?.assistantMessageId,
                  abortController: null,
                  pendingInteraction: previous?.pendingInteraction ?? null,
                },
              };
              return {
                conversationRuntimes,
                ...currentRuntimePatch(state, conversationRuntimes),
              };
            });
          });
      });
  },

  selectConversation: async (id) => {
    const conversation = get().conversations.find((c) => c.id === id);
    if (!conversation) return;

    // The next conversation inherits the selected conversation's project.
    // A loose conversation has no project metadata and intentionally clears it.
    useSessionDraftStore.getState().setWorkspaceId(
      String(conversation.metadata?.project_id || conversation.metadata?.workspace_id || '') || null,
    );

    // Keep the UI mode in sync with the selected conversation's mode
    // (legacy 'work' / 'code' rows resolve to 'build').
    const conversationMode = normalizeChatMode(conversation.mode);
    if (useUIStore.getState().activeMode !== conversationMode) {
      useUIStore.getState().setActiveMode(conversationMode);
    }

    set((state) => {
      const runtime = state.conversationRuntimes[id];
      const localMessages = conversation.messages ?? [];
      return {
        currentConversationId: id,
        messages: localMessages,
        // Fetching from the server below — show a loader, not the welcome screen.
        isLoadingConversation: localMessages.length === 0,
        ...currentRuntimePatch({ ...state, currentConversationId: id }, state.conversationRuntimes),
      };
    });

    const runtime = get().conversationRuntimes[id];
    if (runtime?.isStreaming && (get().conversations.find((c) => c.id === id)?.messages?.length ?? 0) > 0) {
      useWorkspaceStore.getState().loadWorkspace(String(conversation.metadata?.workspace_id || id));
      void get().fetchContextUsage();
      return;
    }

    try {
      const result = await getConversationMessages(id);
      const messages: Message[] = result.messages.map((m) => {
        const role = m.role as Message['role'];
        const segments =
          role === 'assistant'
            ? normalizeAssistantSegments(m.segments, m.thinking, m.content)
            : [];
        const segmentToolCalls = segments
          .filter((segment): segment is Extract<MessageSegment, { type: 'tool' }> =>
            segment.type === 'tool',
          )
          .map((segment) => segment.tool);
        const persistedToolCalls = Array.isArray(m.tool_calls)
          ? m.tool_calls.map((tool) => normalizeToolCall(tool))
          : [];
        const toolCalls = segmentToolCalls.length ? segmentToolCalls : persistedToolCalls;
        return {
          id: m.id ? String(m.id) : generateId(),
          role,
          content: m.content,
          thinkingContent: m.thinking ?? undefined,
          segments: segments.length ? segments : undefined,
          toolCalls: toolCalls.length ? toolCalls : undefined,
          files: m.files ?? undefined,
          references: m.references ?? undefined,
          modes: m.modes ?? undefined,
          type: 'text',
          timestamp: Date.parse(m.timestamp) || Date.now(),
          status: 'complete' as const,
        };
      });
      set((state) => {
        if (state.currentConversationId !== id) return state;
        return setConversationMessages(state, id, messages);
      });
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      set((state) => ({
        ...setConversationMessages(state, id, [
          projectErrorMessage(error, {
            title: '加载对话失败',
            message: detail,
            errorType: 'conversation_load_error',
            severity: 'error',
          }),
        ]),
        apiError: detail,
      }));
    }

    set((state) => {
      if (state.currentConversationId !== id) return state;
      return {
        isLoadingConversation: false,
        ...currentRuntimePatch(state, state.conversationRuntimes),
      };
    });

    // Load workspace file tree for this conversation. Project conversations share project workspace.
    useWorkspaceStore.getState().loadWorkspace(String(conversation.metadata?.workspace_id || id));
    // Refresh context usage for the selected conversation
    void get().fetchContextUsage();
    void get().attachToRunningConversation(id);
  },

  createConversation: async (title = 'New chat') => {
    if (createConversationPromise) return createConversationPromise;
    // NOTE: do NOT clear messages here. The switch to the new (empty) conversation happens
    // atomically below once the backend returns the id — clearing early would wipe the
    // CURRENT conversation's bubbles while still showing it, which looked like the old
    // conversation lost its content and didn't switch. The create is fast now.
    createConversationPromise = (async () => {
      const mode = useUIStore.getState().activeMode;
      const projectId = useSessionDraftStore.getState().workspaceId;
      const projectConversation = projectId
        ? get().conversations.find((conversation) => conversation.metadata?.project_id === projectId)
        : undefined;
      const projectName = projectId
        ? projectConversation?.metadata?.project_name || projectId
        : undefined;
      const workspaceId = projectId
        ? projectConversation?.metadata?.workspace_id || projectId
        : undefined;
      const metadata = projectId
        ? { project_id: projectId, project_name: String(projectName), workspace_id: String(workspaceId) }
        : {};
      const conversation = await apiCreateConversation(title, get().selectedModelId, metadata, mode);
      set((state) => ({
        conversations: [conversation, ...state.conversations.filter((item) => item.id !== conversation.id)],
        currentConversationId: conversation.id,
        messages: [],
        isStreaming: false,
        contextUsage: null,
        apiError: null,
        pendingInteraction: null,
        editingTurn: null,
        inputText: '',
        _abortController: null,
      }));
      void useWorkspaceStore
        .getState()
        .loadWorkspace(String(conversation.metadata?.workspace_id || conversation.id));
      return conversation.id;
    })();
    try {
      return await createConversationPromise;
    } catch (error) {
      set({ apiError: error instanceof Error ? error.message : String(error) });
      throw error;
    } finally {
      createConversationPromise = null;
    }
  },

  createConversationBackground: async (title = '侧边会话') => {
    // Background create: mints a conversation and appends it to the list WITHOUT
    // touching currentConversationId / messages / inputText — the center panel is
    // left exactly as it was. Deliberately does NOT share createConversationPromise
    // (that guard is for the foreground create-and-switch path) and does NOT switch
    // the active workspace.
    const mode = useUIStore.getState().activeMode;
    const projectId = useSessionDraftStore.getState().workspaceId;
    const projectConversation = projectId
      ? get().conversations.find((conversation) => conversation.metadata?.project_id === projectId)
      : undefined;
    const projectName = projectId
      ? projectConversation?.metadata?.project_name || projectId
      : undefined;
    const workspaceId = projectId
      ? projectConversation?.metadata?.workspace_id || projectId
      : undefined;
    const metadata = projectId
      ? { project_id: projectId, project_name: String(projectName), workspace_id: String(workspaceId) }
      : {};
    try {
      const conversation = await apiCreateConversation(title, get().selectedModelId, metadata, mode);
      set((state) => ({
        conversations: [conversation, ...state.conversations.filter((item) => item.id !== conversation.id)],
      }));
      return conversation.id;
    } catch (error) {
      set({ apiError: error instanceof Error ? error.message : String(error) });
      throw error;
    }
  },

  loadConversationMessagesBackground: async (conversationId) => {
    if (!conversationId || get().currentConversationId === conversationId) return;
    // Skip if already hydrated (avoid clobbering an actively streaming side conv).
    const existing = get().conversations.find((c) => c.id === conversationId);
    if (existing && existing.messages.length > 0) return;
    try {
      const result = await getConversationMessages(conversationId);
      const messages = backendMessagesToFrontend(result.messages);
      // Guard again: currentConversationId must not have changed to this id meanwhile.
      if (get().currentConversationId === conversationId) return;
      set((state) => setConversationMessages(state, conversationId, messages));
    } catch {
      // Non-fatal: the side view simply shows no history.
    }
  },

  moveConversationMode: async (conversationId, mode) => {
    // Optimistically flip local mode so the row leaves the current list immediately.
    const previousMode = normalizeChatMode(get().conversations.find((c) => c.id === conversationId)?.mode);
    set((state) => ({
      conversations: state.conversations.map((c) =>
        c.id === conversationId ? { ...c, mode } : c,
      ),
    }));
    try {
      const updated = await apiUpdateConversationMode(conversationId, mode);
      set((state) => ({
        conversations: state.conversations.map((c) =>
          c.id === conversationId ? { ...c, mode: updated.mode ?? mode } : c,
        ),
      }));
      // If we just moved the conversation currently open, realign the UI mode to it
      // so it stays visible (and the main area matches its new mode).
      if (get().currentConversationId === conversationId) {
        useUIStore.getState().setActiveMode(updated.mode ?? mode);
      }
    } catch (error) {
      // Roll back the optimistic change on failure.
      set((state) => ({
        conversations: state.conversations.map((c) =>
          c.id === conversationId ? { ...c, mode: previousMode } : c,
        ),
        apiError: error instanceof Error ? error.message : String(error),
      }));
      throw error;
    }
  },

  createProject: async ({ name, directoryPath }) => {
    const { project, firstConversation } = await apiCreateProject({
      name,
      directoryPath,
      model: get().selectedModelId,
      firstConversationTitle: '新对话',
      mode: useUIStore.getState().activeMode,
    });
    useSessionDraftStore.getState().setWorkspaceId(project.id);
    set((state) => ({
      conversations: [firstConversation, ...state.conversations],
      currentConversationId: firstConversation.id,
      messages: [],
      isStreaming: false,
      contextUsage: null,
      apiError: null,
      pendingInteraction: null,
      _abortController: null,
    }));
    useWorkspaceStore.getState().loadWorkspace(project.workspaceId || project.id);
    void useWorkspaceStore.getState().loadWorkspaceList();
    return project.id;
  },

  deleteConversation: async (id) => {
    await apiDeleteConversation(id);
    set((state) => {
      const conversations = state.conversations.filter((c) => c.id !== id);
      const { [id]: removedRuntime, ...conversationRuntimes } = state.conversationRuntimes;
      if (state.currentConversationId === id) {
        const first = conversations[0];
        const newId = first?.id ?? null;
        if (newId) {
          const nextConversation = conversations.find((conversation) => conversation.id === newId);
          useWorkspaceStore.getState().loadWorkspace(String(nextConversation?.metadata?.workspace_id || newId));
        }
        else useWorkspaceStore.getState().loadWorkspace(null);
        return {
          conversations,
          conversationRuntimes,
          currentConversationId: newId,
          messages: first?.messages ?? [],
          ...currentRuntimePatch({ ...state, currentConversationId: newId }, conversationRuntimes),
        };
      }
      return { conversations, conversationRuntimes };
    });
  },

  deleteConversations: async (ids) => {
    const uniqueIds = Array.from(new Set(ids)).filter(Boolean);
    if (uniqueIds.length === 0) return;
    await apiDeleteConversations(uniqueIds);
    set((state) => {
      const removed = new Set(uniqueIds);
      const conversations = state.conversations.filter((conversation) => !removed.has(conversation.id));
      const conversationRuntimes = Object.fromEntries(
        Object.entries(state.conversationRuntimes).filter(([conversationId]) => !removed.has(conversationId)),
      );
      if (state.currentConversationId && !removed.has(state.currentConversationId)) {
        return { conversations, conversationRuntimes };
      }
      const activeMode = useUIStore.getState().activeMode;
      const next = latestConversationForMode(conversations, activeMode) ?? null;
      const nextId = next?.id ?? null;
      if (nextId) useWorkspaceStore.getState().loadWorkspace(String(next?.metadata?.workspace_id || nextId));
      else useWorkspaceStore.getState().loadWorkspace(null);
      return {
        conversations,
        conversationRuntimes,
        currentConversationId: nextId,
        messages: next?.messages ?? [],
        ...currentRuntimePatch({ ...state, currentConversationId: nextId }, conversationRuntimes),
      };
    });
  },

  renameConversation: async (id, title) => {
    const cleanTitle = title.trim();
    if (!cleanTitle) return;
    const updated = await apiRenameConversation(id, cleanTitle);
    set((state) => ({
      conversations: state.conversations.map((conversation) =>
        conversation.id === id
          ? {
              ...conversation,
              title: updated.title,
              updatedAt: updated.updatedAt,
            }
          : conversation,
      ),
    }));
  },

  renameProject: async (projectId, name) => {
    const project = await apiRenameProject(projectId, name);
    set((state) => ({
      conversations: state.conversations.map((conversation) =>
        conversation.metadata?.project_id === projectId
          ? {
              ...conversation,
              metadata: {
                ...(conversation.metadata ?? {}),
                project_id: projectId,
                project_name: project.name,
              },
            }
          : conversation,
      ),
    }));
  },

  deleteProject: async (projectId) => {
    await apiDeleteProject(projectId);
    set((state) => {
      const conversations = state.conversations.filter(
        (conversation) => conversation.metadata?.project_id !== projectId,
      );
      const currentStillExists = conversations.some((conversation) => conversation.id === state.currentConversationId);
      const next = currentStillExists ? state.currentConversationId : null;
      if (next) {
        const nextConversation = conversations.find((conversation) => conversation.id === next);
        useWorkspaceStore.getState().loadWorkspace(String(nextConversation?.metadata?.workspace_id || next));
      }
      else useWorkspaceStore.getState().loadWorkspace(null);
      return {
        conversations,
        conversationRuntimes: Object.fromEntries(
          Object.entries(state.conversationRuntimes).filter(([conversationId]) =>
            conversations.some((conversation) => conversation.id === conversationId),
          ),
        ),
        currentConversationId: next,
        messages: currentStillExists ? state.messages : [],
        ...currentRuntimePatch(
          { ...state, currentConversationId: next },
          Object.fromEntries(
            Object.entries(state.conversationRuntimes).filter(([conversationId]) =>
              conversations.some((conversation) => conversation.id === conversationId),
            ),
          ),
        ),
      };
    });
  },

  clearAll: async (confirmation: string) => {
    await apiDeleteAllConversations(confirmation);
    useWorkspaceStore.getState().loadWorkspace(null);
    set({
      conversations: [],
      conversationRuntimes: {},
      currentConversationId: null,
      messages: [],
      isStreaming: false,
      contextUsage: null,
      pendingInteraction: null,
      _abortController: null,
      apiError: null,
    });
  },

  setSelectedModel: (id) => set({ selectedModelId: id }),
  setContextProfile: (profile) => set({ contextProfile: profile }),

  switchContextProfile: (profileId) => {
    const profile = get().availableProfiles.find((p) => p.id === profileId);
    if (profile) {
      set({ contextProfile: profile });
    }
  },

  fetchContextUsage: async () => {
    const conversationId = get().currentConversationId;
    if (!conversationId) return;
    try {
      const modelId = get().selectedModelId;
      const profile = get().contextProfile.id;
      const data = await getContextUsage(conversationId, modelId, profile);
      const usage: ContextUsage = {
        conversationId: data.conversation_id,
        totalTokens: data.total_tokens,
        maxTokens: data.max_tokens,
        availableBudget: data.available_budget,
        outputReserved: data.output_reserved,
        safetyMargin: data.safety_margin,
        profile: data.profile,
        model: data.model,
        usageRatio: data.usage_ratio,
        compressionLevel: data.compression_level,
        budgetHealthy: data.budget_healthy,
        components: data.components,
        messageCount: data.message_count,
        userMessageCount: data.user_message_count,
        toolCallCount: data.tool_call_count,
        workspaceFileCount: data.workspace_file_count,
        memoryItemCount: data.memory_item_count,
      };
      set({ contextUsage: usage });
    } catch {
      // Silently fail — context usage is non-critical UI
    }
  },

  setIsStreaming: (v) =>
    set((state) => {
      if (!state.currentConversationId) return { isStreaming: v };
      const previous = state.conversationRuntimes[state.currentConversationId];
      const conversationRuntimes = {
        ...state.conversationRuntimes,
        [state.currentConversationId]: {
          isStreaming: v,
          startedAt: previous?.startedAt ?? Date.now(),
          assistantMessageId: previous?.assistantMessageId,
          abortController: v ? previous?.abortController ?? null : null,
          pendingInteraction: previous?.pendingInteraction ?? null,
        },
      };
      return {
        conversationRuntimes,
        ...currentRuntimePatch(state, conversationRuntimes),
      };
    }),

  addAttachment: (file) =>
    set((state) => {
      const error = validateAttachment(file, state.attachments);
      if (error) {
        return { apiError: error };
      }
      return {
        attachments: [...state.attachments, { id: generateId(), file, uploading: false }],
        apiError: null,
      };
    }),

  removeAttachment: (id) =>
    set((state) => ({
      attachments: state.attachments.filter((a) => a.id !== id),
    })),

  clearAttachments: () => set({ attachments: [] }),
  setSuggestions: (suggestions) => set({ suggestions }),
  clearApiError: () => set({ apiError: null }),
  clearMessages: () => set({ messages: [] }),

  resetForAccountSwitch: () => {
    // Abort any in-flight streams from the previous account before wiping.
    const runtimes = get().conversationRuntimes;
    for (const runtime of Object.values(runtimes)) {
      try {
        runtime.abortController?.abort();
      } catch {
        // ignore — best-effort teardown
      }
    }
    // Reset the module-level single-flight guards so the next user re-initializes.
    initializePromise = null;
    createConversationPromise = null;
    set({
      conversations: [],
      currentConversationId: null,
      messages: [],
      conversationRuntimes: {},
      contextUsage: null,
      isStreaming: false,
      isLoadingConversation: false,
      inputText: '',
      drafts: {},
      attachments: [],
      suggestions: [],
      apiError: null,
      initialized: false,
      _abortController: null,
      pendingInteraction: null,
      editingTurn: null,
    });
  },
}));
