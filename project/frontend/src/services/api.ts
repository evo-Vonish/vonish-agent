import { normalizeChatMode } from '@/types';
import type {
  Conversation,
  GitDiffResult,
  GitHistoryResult,
  GitStatus,
  MessageSegment,
  Model,
  ProjectSummary,
  Reference,
  ToolCall,
  UploadedFileMeta,
  WorkspaceFilePreview,
  WorkspaceSummary,
} from '@/types';

interface BackendConversation {
  id: string;
  title: string;
  model: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  // Raw backend value: may still be a legacy 'work' / 'code' surface for old rows.
  mode?: string;
  metadata?: Record<string, unknown>;
}

type ConversationMode = NonNullable<Conversation['mode']>;

interface BackendProject {
  id: string;
  name: string;
  conversation_count: number;
  updated_at?: string;
  workspace_id?: string;
  workspace_path?: string;
  directory_path?: string;
  first_conversation?: BackendConversation;
}

interface BackendModel {
  id: string;
  provider: string;
  context_window: number;
  max_output_tokens: number;
  supports_vision: boolean;
  supports_json_mode: boolean;
  supports_thinking: boolean;
  supports_context_cache: boolean;
  default_thinking_effort: string;
}

export interface StreamEvent {
  event: string;
  data: Record<string, unknown>;
  id?: number;
}

/**
 * Design-surface workspace snapshot sent as an ephemeral message-tail note.
 * Field names are the on-the-wire contract the backend renders verbatim; only
 * sent when the turn originates from the design surface. `events` are already
 * human-readable Chinese lines composed by the caller.
 */
export interface DesignContextPayload {
  pages: {
    id: string;
    title: string;
    updated_at: number;
    has_html: boolean;
    html_bytes: number;
    revision: number;
  }[];
  active_page_id: string | null;
  /** Replaceable singleton "current work location" block (rebuilt every send). */
  active: {
    page_id: string | null;
    title: string | null;
    revision: number | null;
    design_mode: string;
    selection: {
      design_id: string | null;
      tag: string;
      dom_path: string;
      text: string;
    } | null;
  };
  events: string[];
}

const STREAM_IDLE_TIMEOUT_MS = 45_000;

export interface ApiConfig {
  id: string;
  provider: 'deepseek' | 'kimi' | 'glm';
  name: string;
  apiBase: string;
  keyPreview: string;
  isDefault: boolean;
  createdAt: number;
  updatedAt: number;
}

interface BackendApiConfig {
  id: string;
  provider: 'deepseek' | 'kimi' | 'glm';
  name: string;
  api_base: string;
  key_preview: string;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

function toTimestamp(value: string): number {
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? Date.now() : parsed;
}

function modelName(model: BackendModel): string {
  if (model.id === 'deepseek-v4-pro') return 'DeepSeek V4 Pro';
  if (model.id === 'kimi-k3') return 'Kimi K3';
  if (model.id === 'glm-5.2') return 'GLM-5.2';
  return model.id;
}

function modelDescription(model: BackendModel): string {
  const features = [
    model.supports_thinking ? 'thinking' : '',
    model.supports_vision ? 'vision' : '',
    model.supports_json_mode ? 'JSON' : '',
  ].filter(Boolean);
  return `${model.provider}${features.length ? ` · ${features.join(' · ')}` : ''}`;
}

function toConversation(conversation: BackendConversation): Conversation {
  // Read-boundary normalization: legacy 'work' / 'code' rows fold into 'build'.
  const mode = normalizeChatMode(conversation.mode);
  return {
    id: conversation.id,
    title: conversation.title,
    messages: [],
    model: conversation.model,
    createdAt: toTimestamp(conversation.created_at),
    updatedAt: toTimestamp(conversation.updated_at),
    messageCount: conversation.message_count,
    mode,
    metadata: conversation.metadata ?? {},
  };
}

function toProject(project: BackendProject): ProjectSummary {
  return {
    id: project.id,
    name: project.name,
    conversationCount: project.conversation_count,
    updatedAt: project.updated_at ? toTimestamp(project.updated_at) : undefined,
    workspaceId: project.workspace_id,
    workspacePath: project.workspace_path,
    directoryPath: project.directory_path,
  };
}

function normalizeUploadedFile(raw: any): UploadedFileMeta {
  const originalName = String(raw.originalName ?? raw.file_name ?? raw.fileName ?? 'unknown');
  const ext = String(raw.ext ?? (originalName.includes('.') ? originalName.split('.').pop() : '') ?? '').toLowerCase();
  return {
    id: String(raw.id ?? raw.file_id ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`),
    originalName,
    safeName: raw.safeName ?? raw.safe_name,
    mimeType: String(raw.mimeType ?? raw.mime_type ?? 'application/octet-stream'),
    ext,
    size: Number(raw.size ?? raw.file_size ?? 0),
    workspacePath: String(raw.workspacePath ?? raw.workspace_path ?? ''),
    createdAt: raw.createdAt ?? raw.created_at,
    status: (raw.status ?? 'failed') as UploadedFileMeta['status'],
    textExtracted: Boolean(raw.textExtracted ?? raw.text_extracted ?? false),
    textLength: Number(raw.textLength ?? raw.text_length ?? 0),
    textPreview: raw.textPreview ?? raw.text_preview,
    contextPolicy: raw.contextPolicy ?? raw.context_policy,
    contextText: raw.contextText ?? raw.context_text,
    resourceUri: raw.resourceUri ?? raw.resource_uri,
    error: raw.error,
  };
}

export async function listModels(): Promise<Model[]> {
  const response = await fetch('/api/models');
  if (!response.ok) {
    throw new Error(`Failed to load models: HTTP ${response.status}`);
  }
  const body = (await response.json()) as { models: BackendModel[] };
  return body.models.map((model) => ({
    id: model.id,
    name: modelName(model),
    provider: model.provider,
    description: modelDescription(model),
    maxTokens: model.max_output_tokens,
    contextWindow: model.context_window,
    tags: [
      model.supports_thinking ? 'thinking' : '',
      model.supports_vision ? 'vision' : '',
    ].filter(Boolean),
  }));
}

export async function listConversations(mode?: ConversationMode): Promise<Conversation[]> {
  const url = mode ? `/api/conversations?mode=${encodeURIComponent(mode)}` : '/api/conversations';
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`Failed to load conversations: HTTP ${response.status}`);
  }
  const body = (await response.json()) as {
    conversations: BackendConversation[];
  };
  return body.conversations.map(toConversation);
}

export interface SearchMatch {
  message_id: string;
  role: string;
  snippet: string;
  highlight_ranges: [number, number][];
}

export interface ConversationSearchResult {
  conversation_id: string;
  title: string;
  mode?: ConversationMode;
  updated_at: string;
  message_count?: number;
  matches: SearchMatch[];
}

export async function searchConversations(
  query: string,
  mode?: ConversationMode,
  options?: { glob?: boolean; limit?: number },
): Promise<{ results: ConversationSearchResult[]; total: number }> {
  const params = new URLSearchParams({ q: query });
  if (mode) params.set('mode', mode);
  if (options?.glob) params.set('glob', 'true');
  if (options?.limit) params.set('limit', String(options.limit));
  const response = await fetch(`/api/conversation-search?${params.toString()}`);
  if (!response.ok) throw new Error(`Search failed: HTTP ${response.status}`);
  return (await response.json()) as { results: ConversationSearchResult[]; total: number };
}

export async function createConversation(
  title: string,
  model: string,
  metadata: Record<string, unknown> = {},
  mode: ConversationMode = 'chat',
): Promise<Conversation> {
  const response = await fetch('/api/conversations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title,
      model,
      context_profile: 'balanced',
      mode,
      metadata,
    }),
  });
  if (!response.ok) {
    throw new Error(`Failed to create conversation: HTTP ${response.status}`);
  }
  const conversation = (await response.json()) as BackendConversation;
  return toConversation(conversation);
}

export async function updateConversationMode(
  conversationId: string,
  mode: ConversationMode,
): Promise<Conversation> {
  const response = await fetch(`/api/conversations/${conversationId}/mode`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  });
  if (!response.ok) {
    throw new Error(`Failed to update conversation mode: HTTP ${response.status}`);
  }
  const conversation = (await response.json()) as BackendConversation;
  return toConversation(conversation);
}

export async function renameConversation(
  conversationId: string,
  title: string,
): Promise<Conversation> {
  const response = await fetch(`/api/conversations/${conversationId}/title`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  if (!response.ok) {
    throw new Error(`Failed to rename conversation: HTTP ${response.status}`);
  }
  return toConversation((await response.json()) as BackendConversation);
}

export async function deleteConversation(id: string): Promise<void> {
  const response = await fetch(`/api/conversations/${id}`, { method: 'DELETE' });
  if (!response.ok && response.status !== 404) {
    throw new Error(`Failed to delete conversation: HTTP ${response.status}`);
  }
}

export async function deleteConversations(ids: string[]): Promise<void> {
  if (ids.length === 0) return;
  const response = await fetch('/api/conversations/bulk', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  });
  if (!response.ok) {
    throw new Error(`Failed to delete conversations: HTTP ${response.status}`);
  }
}

export async function listProjects(): Promise<ProjectSummary[]> {
  const response = await fetch('/api/projects');
  if (!response.ok) throw new Error(`Failed to load projects: HTTP ${response.status}`);
  const body = (await response.json()) as BackendProject[];
  return body.map(toProject);
}

export async function createProject(input: {
  name: string;
  directoryPath?: string;
  model: string;
  firstConversationTitle?: string;
  mode?: ConversationMode;
}): Promise<{ project: ProjectSummary; firstConversation: Conversation }> {
  const response = await fetch('/api/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: input.name,
      directory_path: input.directoryPath || undefined,
      model: input.model,
      first_conversation_title: input.firstConversationTitle || '新对话',
      mode: input.mode || 'chat',
    }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `Failed to create project: HTTP ${response.status}`);
  }
  const body = (await response.json()) as BackendProject;
  if (!body.first_conversation) throw new Error('Project created without first conversation.');
  return {
    project: toProject(body),
    firstConversation: toConversation(body.first_conversation),
  };
}

export async function renameProject(projectId: string, name: string): Promise<ProjectSummary> {
  const response = await fetch(`/api/projects/${encodeURIComponent(projectId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  });
  if (!response.ok) throw new Error(`Failed to rename project: HTTP ${response.status}`);
  return toProject((await response.json()) as BackendProject);
}

export async function deleteProject(projectId: string): Promise<void> {
  const response = await fetch(`/api/projects/${encodeURIComponent(projectId)}`, { method: 'DELETE' });
  if (!response.ok && response.status !== 404) throw new Error(`Failed to delete project: HTTP ${response.status}`);
}

export async function deleteAllConversations(confirmation: string): Promise<void> {
  const response = await fetch('/api/conversations-all', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmation }),
  });
  if (!response.ok) throw new Error(`Failed to clear conversations: HTTP ${response.status}`);
}

export interface ExportConversationOptions {
  format: 'md' | 'html' | 'txt';
  anonymize: boolean;
  includeBasicInfo: boolean;
  includeModelName: boolean;
  modelNameMode: 'actual' | 'generic' | 'custom' | 'hidden';
  customModelName?: string;
  includeUserMessages: boolean;
  includeAssistantMessages: boolean;
  includeFinalText: boolean;
  includeThinking: boolean;
  includeExecution: boolean;
  includeToolCalls: boolean;
  includeToolPayload: boolean;
  includeToolResult: boolean;
  includeToolErrors: boolean;
  includeAttachments: boolean;
  includeWorkspace: boolean;
  includeSystemEvents: boolean;
  customTitle?: string;
}

export async function exportConversation(
  conversationId: string,
  options: ExportConversationOptions,
): Promise<{ blob: Blob; filename: string }> {
  const response = await fetch(`/api/conversations/${conversationId}/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(options),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `Export failed: HTTP ${response.status}`);
  }
  const blob = await response.blob();
  const disposition = response.headers.get('Content-Disposition') || '';
  const filename = disposition.match(/filename="(.+)"/)?.[1] || `conversation.${options.format}`;
  return { blob, filename };
}

export async function summarizeConversationTitle(
  conversationId: string,
  _model?: string,
): Promise<string> {
  const response = await fetch(`/api/conversations/${conversationId}/summarize-title`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
  if (!response.ok) {
    throw new Error(`Failed to summarize conversation title: HTTP ${response.status}`);
  }
  const body = (await response.json()) as { title: string };
  return body.title;
}

export async function summarizeThinking(
  content: string,
  _model?: string,
): Promise<string> {
  const response = await fetch('/api/chat/thinking-summary', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content }),
  });
  if (!response.ok) {
    throw new Error(`Failed to summarize thinking: HTTP ${response.status}`);
  }
  const body = (await response.json()) as { summary: string };
  return body.summary;
}

export async function polishText(
  text: string,
  _model?: string,
): Promise<string> {
  const response = await fetch('/api/chat/polish', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
  if (!response.ok) {
    throw new Error(`Failed to polish text: HTTP ${response.status}`);
  }
  const body = (await response.json()) as { polished: string; original: string };
  return body.polished;
}

interface BackendMessage {
  id: string;
  role: string;
  content: string;
  thinking?: string | null;
  segments?: MessageSegment[] | null;
  tool_calls?: ToolCall[] | null;
  files?: UploadedFileMeta[] | null;
  references?: Reference[] | null;
  modes?: string[] | null;
  timestamp: string;
}

export async function getConversationMessages(
  conversationId: string,
): Promise<{ messages: BackendMessage[]; conversation_id: string }> {
  const response = await fetch(`/api/conversations/${conversationId}/messages`);
  if (!response.ok) {
    throw new Error(`Failed to load messages: HTTP ${response.status}`);
  }
  return (await response.json()) as {
    messages: BackendMessage[];
    conversation_id: string;
  };
}

/** Backend workspace file entry */
export interface WorkspaceFileItem {
  name: string;
  path: string;
  type: 'file' | 'folder';
  size?: number;
  modified_at?: string;
  mime_type?: string;
  git_status?: string;
}

export async function listWorkspaces(): Promise<{ workspaces: WorkspaceSummary[]; total: number }> {
  const response = await fetch('/api/workspaces');
  if (!response.ok) throw new Error(`Failed to load workspaces: HTTP ${response.status}`);
  return (await response.json()) as { workspaces: WorkspaceSummary[]; total: number };
}

/**
 * List files in a conversation's workspace.
 * Returns a flat list — frontend builds the tree.
 */
export async function listWorkspaceFiles(
  conversationId: string,
  subdir?: string,
): Promise<WorkspaceFileItem[]> {
  const params = new URLSearchParams();
  if (subdir) params.set('path', subdir);
  params.set('recursive', 'true');
  const qs = params.toString();
  const url = `/api/workspaces/${conversationId}/files${qs ? `?${qs}` : ''}`;
  const response = await fetch(url);
  if (!response.ok) {
    // Workspace may not exist yet — return empty
    return [];
  }
  const body = (await response.json()) as { files: WorkspaceFileItem[] };
  return body.files;
}

export async function getWorkspaceGitStatus(workspaceId: string): Promise<GitStatus> {
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/git/status`);
  if (!response.ok) throw new Error(`Failed to load git status: HTTP ${response.status}`);
  return (await response.json()) as GitStatus;
}

export async function openWorkspace(workspaceId: string): Promise<{ opened: boolean; path: string; error?: string }> {
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/open`, { method: 'POST' });
  if (!response.ok) throw new Error(`Failed to open workspace: HTTP ${response.status}`);
  return (await response.json()) as { opened: boolean; path: string; error?: string };
}

/** Open a single workspace file with the OS default app (Office / PDF viewer / etc.). */
export async function openWorkspaceFileInOffice(
  workspaceId: string,
  path: string,
): Promise<{ opened: boolean; path: string; error?: string }> {
  const params = new URLSearchParams({ path });
  const response = await fetch(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/open-file?${params}`,
    { method: 'POST' },
  );
  if (!response.ok) throw new Error(`Failed to open file: HTTP ${response.status}`);
  return (await response.json()) as { opened: boolean; path: string; error?: string };
}

export async function refreshWorkspace(workspaceId: string): Promise<{ files: WorkspaceFileItem[]; git: GitStatus }> {
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/refresh`, { method: 'POST' });
  if (!response.ok) throw new Error(`Failed to refresh workspace: HTTP ${response.status}`);
  return (await response.json()) as { files: WorkspaceFileItem[]; git: GitStatus };
}

export async function previewWorkspaceFile(workspaceId: string, path: string): Promise<WorkspaceFilePreview> {
  const params = new URLSearchParams({ path });
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/preview?${params}`);
  if (!response.ok) throw new Error(`Failed to preview file: HTTP ${response.status}`);
  return (await response.json()) as WorkspaceFilePreview;
}

/**
 * Read the full content of a workspace file (not truncated, unlike preview).
 * Returns `encoding: 'text'` for UTF-8 files and `encoding: 'base64'` for binary.
 */
export async function readWorkspaceFile(
  workspaceId: string,
  path: string,
): Promise<{ content: string; encoding: 'text' | 'base64'; path: string }> {
  const encodedPath = path.split('/').map(encodeURIComponent).join('/');
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/files/${encodedPath}`);
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `Failed to read file: HTTP ${response.status}`);
  }
  return (await response.json()) as { content: string; encoding: 'text' | 'base64'; path: string };
}

/**
 * Download a workspace file to the user's machine via the browser (works in
 * cloud deployments where OS-open is useless). Authenticated fetch → blob →
 * synthetic <a download> click.
 */
export async function downloadWorkspaceFile(workspaceId: string, path: string): Promise<void> {
  const encodedPath = path.split('/').map(encodeURIComponent).join('/');
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/download/${encodedPath}`);
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `Failed to download file: HTTP ${response.status}`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = path.split('/').pop() || 'download';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

/** Write (save) text content to a workspace file, creating parent dirs as needed. */
export async function saveWorkspaceFile(
  workspaceId: string,
  path: string,
  content: string,
): Promise<{ status: string; path: string; size: number }> {
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/files`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path, content }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `Failed to save file: HTTP ${response.status}`);
  }
  return (await response.json()) as { status: string; path: string; size: number };
}

// ── PPT deck version history / rollback ──
export async function listPresentationVersions(
  workspaceId: string,
  deckPath: string,
): Promise<import('@/types/ppt').DeckVersion[]> {
  const params = new URLSearchParams({ deck_path: deckPath });
  const response = await fetch(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/presentations/versions?${params}`,
  );
  if (!response.ok) throw new Error(`Failed to list versions: HTTP ${response.status}`);
  const data = (await response.json()) as { success: boolean; versions: import('@/types/ppt').DeckVersion[] };
  return data.versions ?? [];
}

export async function revertPresentation(
  workspaceId: string,
  deckPath: string,
  versionId: string,
): Promise<import('@/types/ppt').DeckManifest> {
  const response = await fetch(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/presentations/revert`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ deck_path: deckPath, version_id: versionId }),
    },
  );
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `Failed to revert: HTTP ${response.status}`);
  }
  const data = (await response.json()) as { success: boolean; manifest: import('@/types/ppt').DeckManifest };
  return data.manifest;
}

// ── Structured document previews (PDF / DOCX / XLSX / PPTX) ──
export interface DocPreviewError { code: string; message: string; recoverable?: boolean; suggested_action?: string }

export interface DocBlock { id: string; type: string; level?: number; text?: string; rows?: string[][] }
export interface PdfBlock { id: string; text: string; bbox: number[] }
export interface PdfPageInfo { index: number; width: number; height: number; blocks: PdfBlock[] }
export interface SheetInfo { name: string; rows: string[][]; merges: string[]; truncated?: boolean; maxRow?: number; maxCol?: number }
export interface SlideElement { id: string; type: string; text: string; bbox: number[] }
export interface SlideInfo { index: number; title: string; elements: SlideElement[]; width: number; height: number }

export interface DocumentPreviewResult {
  success: boolean;
  kind?: 'pdf' | 'docx' | 'xlsx' | 'pptx';
  error?: DocPreviewError;
  pageCount?: number;
  truncated?: boolean;
  pages?: PdfPageInfo[];
  blocks?: DocBlock[];
  sheets?: SheetInfo[];
  slides?: SlideInfo[];
  slideWidth?: number;
  slideHeight?: number;
}

export async function getDocumentPreview(workspaceId: string, path: string): Promise<DocumentPreviewResult> {
  const params = new URLSearchParams({ path });
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/document?${params}`);
  if (!response.ok) {
    return { success: false, error: { code: `HTTP_${response.status}`, message: `Preview failed: HTTP ${response.status}` } };
  }
  return (await response.json()) as DocumentPreviewResult;
}

export interface PdfPageResult {
  success: boolean;
  index?: number;
  width?: number;
  height?: number;
  image?: string;
  error?: DocPreviewError;
}

export async function getDocumentPage(workspaceId: string, path: string, page: number, scale = 1.5): Promise<PdfPageResult> {
  const params = new URLSearchParams({ path, page: String(page), scale: String(scale) });
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/document/page?${params}`);
  if (!response.ok) {
    return { success: false, error: { code: `HTTP_${response.status}`, message: `Page render failed: HTTP ${response.status}` } };
  }
  return (await response.json()) as PdfPageResult;
}

export async function createWorkspaceItem(
  workspaceId: string,
  input: { path: string; type: 'file' | 'folder'; content?: string },
): Promise<{ status: string; type: string; path: string; size?: number }> {
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/items`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  });
  if (!response.ok) throw new Error(`Failed to create workspace item: HTTP ${response.status}`);
  return (await response.json()) as { status: string; type: string; path: string; size?: number };
}

export async function uploadWorkspaceFiles(
  workspaceId: string,
  files: File[],
  subdir = 'uploads',
): Promise<{ uploaded: WorkspaceFileItem[]; failed: { name: string; error: string }[]; total: number; successful: number }> {
  const formData = new FormData();
  files.forEach((file) => formData.append('files', file));
  const params = new URLSearchParams({ subdir });
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/upload?${params}`, {
    method: 'POST',
    body: formData,
  });
  if (!response.ok) throw new Error(`Failed to upload files: HTTP ${response.status}`);
  return (await response.json()) as { uploaded: WorkspaceFileItem[]; failed: { name: string; error: string }[]; total: number; successful: number };
}

export async function getWorkspaceGitDiff(
  workspaceId: string,
  input: { scope?: string; filePath?: string; contextLines?: number; commit?: string } = {},
): Promise<GitDiffResult> {
  const params = new URLSearchParams();
  params.set('scope', input.scope ?? 'working');
  if (input.filePath) params.set('file_path', input.filePath);
  if (input.contextLines !== undefined) params.set('context_lines', String(input.contextLines));
  if (input.commit) params.set('commit', input.commit);
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/git/diff?${params}`);
  if (!response.ok) throw new Error(`Failed to load git diff: HTTP ${response.status}`);
  return (await response.json()) as GitDiffResult;
}

export async function getWorkspaceGitHistory(
  workspaceId: string,
  input: { mode?: 'log' | 'blame'; filePath?: string; lineStart?: number; lineEnd?: number; limit?: number } = {},
): Promise<GitHistoryResult> {
  const params = new URLSearchParams();
  params.set('mode', input.mode ?? 'log');
  if (input.filePath) params.set('file_path', input.filePath);
  if (input.lineStart !== undefined) params.set('line_start', String(input.lineStart));
  if (input.lineEnd !== undefined) params.set('line_end', String(input.lineEnd));
  if (input.limit !== undefined) params.set('limit', String(input.limit));
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/git/history?${params}`);
  if (!response.ok) throw new Error(`Failed to load git history: HTTP ${response.status}`);
  return (await response.json()) as GitHistoryResult;
}

export interface TimelineReplayResult {
  success: boolean;
  mode?: 'edit' | 'retry';
  conversation_id?: string;
  workspace_id?: string;
  turn_id?: string;
  archived_message_ids?: string[];
  payload?: {
    message?: string;
    resources?: UploadedFileMeta[];
    references?: Reference[];
    modes?: string[];
  };
  rollback?: Record<string, unknown>;
  error?: string;
}

export async function editTimelineTurn(
  workspaceId: string,
  conversationId: string,
  turnId: string,
  message: string,
): Promise<TimelineReplayResult> {
  const response = await fetch(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/timeline/turns/${encodeURIComponent(turnId)}/edit`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ conversation_id: conversationId, message }),
    },
  );
  if (!response.ok) throw new Error(`Failed to edit turn: HTTP ${response.status}`);
  return (await response.json()) as TimelineReplayResult;
}

export async function retryTimelineTurn(
  workspaceId: string,
  conversationId: string,
  turnId: string,
): Promise<TimelineReplayResult> {
  const response = await fetch(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/timeline/turns/${encodeURIComponent(turnId)}/retry`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ conversation_id: conversationId }),
    },
  );
  if (!response.ok) throw new Error(`Failed to retry turn: HTTP ${response.status}`);
  return (await response.json()) as TimelineReplayResult;
}

export interface ArtifactVersionItem {
  id: string;
  version: number;
  label: string;
  commit_hash: string;
  created_at: string;
}

function encodePath(path: string): string {
  return path.split('/').map(encodeURIComponent).join('/');
}

export async function getArtifactVersions(
  workspaceId: string,
  path: string,
): Promise<{ workspace_id: string; artifact_path: string; versions: ArtifactVersionItem[] }> {
  const response = await fetch(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/artifacts/${encodePath(path)}/versions`,
  );
  if (!response.ok) throw new Error(`Failed to load artifact versions: HTTP ${response.status}`);
  return (await response.json()) as { workspace_id: string; artifact_path: string; versions: ArtifactVersionItem[] };
}

export async function restoreArtifactVersion(
  workspaceId: string,
  path: string,
  version: number,
): Promise<{ success: boolean; error?: string }> {
  const response = await fetch(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/artifacts/${encodePath(path)}/restore-version`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version }),
    },
  );
  if (!response.ok) throw new Error(`Failed to restore artifact version: HTTP ${response.status}`);
  return (await response.json()) as { success: boolean; error?: string };
}

/**
 * Call backend to stop/interrupt an ongoing chat stream.
 */
export async function stopChat(conversationId: string): Promise<void> {
  await fetch(`/api/chat/${conversationId}/stop`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reason: 'user_request' }),
  });
}

export interface BrowserRuntimeSession {
  session_id: string;
  page_count?: number;
  urls?: string[];
  created_at?: string;
}

export interface BrowserRuntimeStatus {
  enabled: boolean;
  running: boolean;
  service_alive: boolean;
  sessions: BrowserRuntimeSession[];
  total: number;
  error?: unknown;
}

export async function getBrowserRuntimeStatus(): Promise<BrowserRuntimeStatus> {
  const response = await fetch('/api/browser-runtime/status');
  if (!response.ok) throw new Error(`Failed to load browser runtime status: HTTP ${response.status}`);
  return (await response.json()) as BrowserRuntimeStatus;
}

export async function stopBrowserRuntime(): Promise<void> {
  const response = await fetch('/api/browser-runtime/stop', { method: 'POST' });
  if (!response.ok) throw new Error(`Failed to stop browser runtime: HTTP ${response.status}`);
}

export interface BrowserRuntimeOpenResult {
  success: boolean;
  session_id?: string | null;
  page_id?: string | null;
  url?: string;
  title?: string | null;
  snapshot?: unknown;
  error?: unknown;
}

/** Open a URL in the in-app browser runtime and return session + snapshot for a Browser tab. */
export async function openInBrowserRuntime(url: string): Promise<BrowserRuntimeOpenResult> {
  const response = await fetch('/api/browser-runtime/open', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    return { success: false, error: detail || `HTTP ${response.status}` };
  }
  return (await response.json()) as BrowserRuntimeOpenResult;
}

export async function uploadConversationFiles(
  conversationId: string,
  files: File[],
  workspaceId?: string | null,
): Promise<{ uploaded: UploadedFileMeta[]; failed: UploadedFileMeta[]; total: number; successful: number }> {
  const formData = new FormData();
  files.forEach((file) => formData.append('files', file));

  const params = workspaceId ? `?workspace_id=${encodeURIComponent(workspaceId)}` : '';
  const response = await fetch(`/api/uploads/${conversationId}${params}`, {
    method: 'POST',
    body: formData,
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(detail || `File upload failed: HTTP ${response.status}`);
  }

  const body = (await response.json()) as {
    uploaded: any[];
    failed: any[];
    total: number;
    successful: number;
  };
  return {
    uploaded: (body.uploaded ?? []).map(normalizeUploadedFile),
    failed: (body.failed ?? []).map(normalizeUploadedFile),
    total: body.total,
    successful: body.successful,
  };
}

export async function streamChat(
  conversationId: string,
  message: string,
  model: string,
  contextProfile: string,
  resources: UploadedFileMeta[],
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
  options?: {
    internalContinue?: boolean;
    workspaceId?: string | null;
    permissionMode?: string;
    directoryAccessMode?: string;
    references?: Array<Record<string, unknown>>;
    chatMode?: string;
    modes?: string[];
    designContext?: DesignContextPayload;
  },
): Promise<void> {
  const response = await fetch(`/api/chat/${conversationId}/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      model,
      context_profile: contextProfile,
      enable_thinking: true,
      thinking_effort: 'max',
      internal_continue: Boolean(options?.internalContinue),
      workspace_id: options?.workspaceId || null,
      permission_mode: options?.permissionMode || 'full_access',
      directory_access_mode: options?.directoryAccessMode || 'request_external',
      chat_mode: options?.chatMode || 'chat',
      modes: options?.modes ?? [],
      // Only present on design-surface turns; omitted entirely otherwise so
      // non-design sends carry an identical body.
      ...(options?.designContext ? { design_context: options.designContext } : {}),
      references: options?.references ?? [],
      resources: resources.map((file) => ({
        uri: file.resourceUri,
        mime_type: file.mimeType,
        title: file.originalName,
        originalName: file.originalName,
        workspacePath: file.workspacePath,
        contextText: file.contextText,
        contextPolicy: file.contextPolicy,
        status: file.status,
        error: file.error,
      })),
    }),
    signal,
  });

  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new Error(
      detail
        ? `Chat stream failed: HTTP ${response.status}: ${detail.slice(0, 1000)}`
        : `Chat stream failed: HTTP ${response.status}`,
    );
  }
  if (!response.body) {
    throw new Error('Chat stream did not return a response body.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  const readWithTimeout = async () => {
    let timeoutId: ReturnType<typeof setTimeout> | undefined;
    try {
      return await Promise.race([
        reader.read(),
        new Promise<ReadableStreamReadResult<Uint8Array>>((_, reject) => {
          timeoutId = setTimeout(() => {
            void reader.cancel().catch(() => {});
            reject(new Error('Chat stream stalled: no data received for 45 seconds.'));
          }, STREAM_IDLE_TIMEOUT_MS);
        }),
      ]);
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
    }
  };

  while (true) {
    const { value, done } = await readWithTimeout();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split(/\r?\n\r?\n/);
    buffer = chunks.pop() ?? '';

    for (const chunk of chunks) {
      const parsed = parseSseChunk(chunk);
      if (parsed) {
        onEvent(parsed);
        if (parsed.event === 'error' || parsed.event === 'aborted') {
          await reader.cancel().catch(() => {});
          return;
        }
      }
    }
  }

  buffer += decoder.decode();
  if (buffer.trim()) {
    const parsed = parseSseChunk(buffer);
    if (parsed) onEvent(parsed);
  }
}

export interface ChatRunStatus {
  conversation_id: string;
  running: boolean;
  status: 'idle' | 'running' | 'completed' | 'failed' | 'cancelled' | string;
  event_count: number;
  subscriber_count?: number;
  started_at?: number | string | null;
  ended_at?: number | string | null;
  error?: string | Record<string, unknown> | null;
  fence?: number;
  owner_id?: string | null;
  lease_until?: string | null;
  active_turn_id?: string | null;
  active_step_id?: string | null;
  end_reason?: string | null;
  live?: {
    event_count: number;
    history_event_count: number;
    history_bytes: number;
    replay_available_from: number;
    subscriber_count: number;
  };
}

export interface RuntimeProjectionEnvelope {
  state_version: number;
  as_of_seq: number;
  value: Record<string, unknown>;
}

export interface RuntimeProjectionBundle {
  conversation_id: string;
  as_of_seq: number;
  views: Record<string, RuntimeProjectionEnvelope>;
}

export type ConversationNodeKind =
  | 'runtime'
  | 'turn'
  | 'tool_group'
  | 'interaction'
  | 'artifact'
  | 'browser'
  | 'research'
  | 'todo'
  | 'generic';

export interface ConversationNode {
  id: string;
  kind: ConversationNodeKind;
  projection_key: string;
  title: string;
  summary: string;
  status: string;
  tone: string;
  expandable: boolean;
  as_of_seq: number;
  payload: Record<string, unknown>;
}

export interface ConversationNodeBundle {
  conversation_id: string;
  as_of_seq: number;
  nodes: ConversationNode[];
}

export async function getChatRunStatus(conversationId: string): Promise<ChatRunStatus> {
  const response = await fetch(`/api/chat/${conversationId}/status`);
  if (!response.ok) {
    throw new Error(`Failed to load chat runtime status: HTTP ${response.status}`);
  }
  return (await response.json()) as ChatRunStatus;
}

export async function getChatRuntimeProjections(
  conversationId: string,
): Promise<RuntimeProjectionBundle> {
  const response = await fetch(`/api/chat/${conversationId}/projections`);
  if (!response.ok) {
    throw new Error(`Failed to load runtime projections: HTTP ${response.status}`);
  }
  return (await response.json()) as RuntimeProjectionBundle;
}

export async function getChatConversationNodes(
  conversationId: string,
): Promise<ConversationNodeBundle> {
  const response = await fetch(`/api/chat/${conversationId}/nodes`);
  if (!response.ok) {
    throw new Error(`Failed to load conversation nodes: HTTP ${response.status}`);
  }
  return (await response.json()) as ConversationNodeBundle;
}

export async function subscribeChatRun(
  conversationId: string,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
  after = 0,
): Promise<void> {
  let cursor = Math.max(0, Math.floor(after));
  let reconnects = 0;

  while (!signal?.aborted) {
    try {
      let receivedAnyEvent = false;
      const response = await fetch(
        `/api/chat/${conversationId}/events?after=${encodeURIComponent(cursor)}`,
        { method: 'GET', signal },
      );
      if (!response.ok) {
        const detail = await response.text().catch(() => '');
        throw new Error(
          detail
            ? `Chat runtime subscription failed: HTTP ${response.status}: ${detail.slice(0, 1000)}`
            : `Chat runtime subscription failed: HTTP ${response.status}`,
        );
      }
      if (!response.body) {
        throw new Error('Chat runtime subscription did not return a response body.');
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      const readWithTimeout = async () => {
        let timeoutId: ReturnType<typeof setTimeout> | undefined;
        try {
          return await Promise.race([
            reader.read(),
            new Promise<ReadableStreamReadResult<Uint8Array>>((_, reject) => {
              timeoutId = setTimeout(() => {
                void reader.cancel().catch(() => {});
                reject(new Error('Chat runtime subscription stalled: no data received for 45 seconds.'));
              }, STREAM_IDLE_TIMEOUT_MS);
            }),
          ]);
        } finally {
          if (timeoutId) clearTimeout(timeoutId);
        }
      };

      while (!signal?.aborted) {
        const { value, done } = await readWithTimeout();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split(/\r?\n\r?\n/);
        buffer = chunks.pop() ?? '';
        for (const chunk of chunks) {
          const parsed = parseSseChunk(chunk);
          if (!parsed) continue;
          receivedAnyEvent = true;
          if (parsed.id !== undefined) cursor = Math.max(cursor, parsed.id);
          onEvent(parsed);
        }
      }
      buffer += decoder.decode();
      if (buffer.trim()) {
        const parsed = parseSseChunk(buffer);
        if (parsed) {
          receivedAnyEvent = true;
          if (parsed.id !== undefined) cursor = Math.max(cursor, parsed.id);
          onEvent(parsed);
        }
      }

      if (signal?.aborted) return;
      if (receivedAnyEvent) reconnects = 0;
      const status = await getChatRunStatus(conversationId);
      if (!status.running) return;
    } catch (error) {
      if (signal?.aborted) return;
      const status = await getChatRunStatus(conversationId).catch(() => null);
      if (status && !status.running) return;
      reconnects += 1;
      if (reconnects > 12) throw error;
      await new Promise((resolve) => setTimeout(resolve, Math.min(5_000, 250 * 2 ** reconnects)));
      continue;
    }

    reconnects += 1;
    if (reconnects > 12) {
      throw new Error('Chat runtime subscription ended while the backend run is still active.');
    }
    await new Promise((resolve) => setTimeout(resolve, Math.min(5_000, 250 * 2 ** reconnects)));
  }
}

export async function ensureWorkspace(
  workspaceId: string,
  initGit = true,
): Promise<{ workspace_id: string; root_path: string; exists: boolean; is_git_repo: boolean; git_initialized?: boolean; error?: string }> {
  const response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/ensure?init_git=${initGit ? 'true' : 'false'}`, {
    method: 'POST',
  });
  if (!response.ok) throw new Error(`Failed to ensure workspace: HTTP ${response.status}`);
  return (await response.json()) as { workspace_id: string; root_path: string; exists: boolean; is_git_repo: boolean; git_initialized?: boolean; error?: string };
}

function toApiConfig(config: BackendApiConfig): ApiConfig {
  return {
    id: config.id,
    provider: config.provider,
    name: config.name,
    apiBase: config.api_base,
    keyPreview: config.key_preview,
    isDefault: config.is_default,
    createdAt: toTimestamp(config.created_at),
    updatedAt: toTimestamp(config.updated_at),
  };
}

export async function listApiConfigs(): Promise<ApiConfig[]> {
  const response = await fetch('/api/api-configs');
  if (!response.ok) {
    throw new Error(`Failed to load API configs: HTTP ${response.status}`);
  }
  const body = (await response.json()) as { configs: BackendApiConfig[] };
  return body.configs.map(toApiConfig);
}

export async function createApiConfig(input: {
  provider: 'deepseek' | 'kimi' | 'glm';
  name: string;
  apiBase: string;
  apiKey: string;
  isDefault: boolean;
}): Promise<ApiConfig> {
  const response = await fetch('/api/api-configs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      provider: input.provider,
      name: input.name,
      api_base: input.apiBase,
      api_key: input.apiKey,
      is_default: input.isDefault,
    }),
  });
  if (!response.ok) {
    throw new Error(`Failed to save API config: HTTP ${response.status}`);
  }
  return toApiConfig((await response.json()) as BackendApiConfig);
}

export async function updateApiConfig(
  id: string,
  input: {
    name: string;
    apiBase: string;
    apiKey?: string;
    isDefault?: boolean;
  },
): Promise<ApiConfig> {
  const response = await fetch(`/api/api-configs/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: input.name,
      api_base: input.apiBase,
      api_key: input.apiKey || undefined,
      is_default: input.isDefault,
    }),
  });
  if (!response.ok) {
    throw new Error(`Failed to update API config: HTTP ${response.status}`);
  }
  return toApiConfig((await response.json()) as BackendApiConfig);
}

export async function deleteApiConfig(id: string): Promise<void> {
  const response = await fetch(`/api/api-configs/${id}`, { method: 'DELETE' });
  if (!response.ok) {
    throw new Error(`Failed to delete API config: HTTP ${response.status}`);
  }
}

export async function setDefaultApiConfig(id: string): Promise<ApiConfig> {
  const response = await fetch(`/api/api-configs/${id}/default`, {
    method: 'POST',
  });
  if (!response.ok) {
    throw new Error(`Failed to set default API config: HTTP ${response.status}`);
  }
  return toApiConfig((await response.json()) as BackendApiConfig);
}

// ── Context Usage API ──────────────────────────────────────────────────

export interface ContextUsageData {
  conversation_id: string;
  total_tokens: number;
  max_tokens: number;
  available_budget: number;
  output_reserved: number;
  safety_margin: number;
  profile: string;
  model: string;
  usage_ratio: number;
  compression_level: string;
  budget_healthy: boolean;
  components: Record<string, number>;
  message_count: number;
  user_message_count: number;
  tool_call_count: number;
  workspace_file_count: number;
  memory_item_count: number;
}

export async function getContextUsage(
  conversationId: string,
  modelId: string,
  profileName = 'balanced',
): Promise<ContextUsageData> {
  const params = new URLSearchParams({ model_id: modelId, profile_name: profileName });
  const response = await fetch(`/api/context/${conversationId}/usage?${params}`);
  if (!response.ok) {
    throw new Error(`Failed to fetch context usage: HTTP ${response.status}`);
  }
  return (await response.json()) as ContextUsageData;
}

export async function switchContextProfile(
  conversationId: string,
  profileName: string,
): Promise<{ status: string; profile: string }> {
  const response = await fetch(`/api/context/${conversationId}/profile`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ profile: profileName }),
  });
  if (!response.ok) {
    throw new Error(`Failed to switch profile: HTTP ${response.status}`);
  }
  return (await response.json()) as { status: string; profile: string };
}

export async function compactContext(
  conversationId: string,
  profileName = 'balanced',
  modelId = 'deepseek-v4-pro',
  level = 'medium',
): Promise<{ status: string; compression_level: string; tokens_saved: number; warnings: string[] }> {
  const params = new URLSearchParams({ profile_name: profileName, model_id: modelId, level });
  const response = await fetch(`/api/context/${conversationId}/compact?${params}`, {
    method: 'POST',
  });
  if (!response.ok) {
    throw new Error(`Failed to compact context: HTTP ${response.status}`);
  }
  return (await response.json()) as { status: string; compression_level: string; tokens_saved: number; warnings: string[] };
}

// ── Tool Configuration API ────────────────────────────────────────────

export interface BackendTool {
  name: string;
  description: string;
  category: string;
  enabled?: boolean;
  risk?: string;
  risk_level?: string;
  requires_approval?: boolean;
  requires_confirmation: boolean;
  workspace_bound?: boolean;
  schema: Record<string, unknown>;
}

export async function listTools(): Promise<{ tools: BackendTool[]; total: number }> {
  const response = await fetch('/api/tools');
  if (!response.ok) throw new Error(`Failed to load tools: HTTP ${response.status}`);
  return (await response.json()) as { tools: BackendTool[]; total: number };
}

export async function fetchToolConfigs(): Promise<{ tools: Record<string, boolean> }> {
  const response = await fetch('/api/tools/config');
  if (!response.ok) throw new Error(`Failed to load tool configs: HTTP ${response.status}`);
  return (await response.json()) as { tools: Record<string, boolean> };
}

export async function enableTool(name: string): Promise<void> {
  const response = await fetch(`/api/tools/${encodeURIComponent(name)}/enabled`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: true }),
  });
  if (!response.ok) throw new Error(`Failed to enable tool: HTTP ${response.status}`);
}

export async function disableTool(name: string): Promise<void> {
  const response = await fetch(`/api/tools/${encodeURIComponent(name)}/enabled`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: false }),
  });
  if (!response.ok) throw new Error(`Failed to disable tool: HTTP ${response.status}`);
}

export async function fetchPromptPreview(): Promise<{
  token_estimate: number; hash: string; enabled_tools: string[];
  blocks: { id: string; type: string; tokens: number; enabled: boolean; source: string }[];
  content: string;
}> {
  const response = await fetch('/api/prompt/preview');
  if (!response.ok) throw new Error(`Failed to load prompt preview: HTTP ${response.status}`);
  return (await response.json()) as any;
}

function parseSseChunk(chunk: string): StreamEvent | null {
  let event = 'message';
  let id: number | undefined;
  const dataLines: string[] = [];

  for (const line of chunk.split(/\r?\n/)) {
    if (line.startsWith('id:')) {
      const parsed = Number(line.slice('id:'.length).trim());
      if (Number.isSafeInteger(parsed) && parsed >= 0) id = parsed;
    } else if (line.startsWith('event:')) {
      event = line.slice('event:'.length).trim();
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice('data:'.length).trimStart());
    }
  }

  if (dataLines.length === 0) return null;

  try {
    return {
      event,
      data: JSON.parse(dataLines.join('\n')) as Record<string, unknown>,
      id,
    };
  } catch {
    return {
      event,
      data: { content: dataLines.join('\n') },
      id,
    };
  }
}
