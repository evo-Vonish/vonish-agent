import { create } from 'zustand';
import type { ToolDefinition, ToolCategoryType, ToolCapability, ApprovalLevel } from '@/types/tools';
import { fetchToolConfigs, enableTool, disableTool, listTools } from '@/services/api';

interface ToolState {
  tools: ToolDefinition[];
  toggleTool: (name: string) => void;
  syncFromBackend: () => Promise<void>;
  loadToolsFromBackend: () => Promise<void>;
  enableCategory: (category: ToolCategoryType) => void;
  disableCategory: (category: ToolCategoryType) => void;
  getEnabledTools: () => ToolDefinition[];
  getToolByName: (name: string) => ToolDefinition | undefined;
  updateToolUsage: (name: string) => void;
  addTool: (tool: ToolDefinition) => void;
  getToolsByCategory: (category: ToolCategoryType) => ToolDefinition[];
  getCategories: () => ToolCategoryType[];
}

// Fallback list shown before loadToolsFromBackend() replaces it with the live
// registry (/api/tools). Kept in sync with the real tool names + schemas so the
// initial render and offline fallback are not misleading.
const mockTools: ToolDefinition[] = [
  // File Operations
  {
    name: 'file_read',
    description: 'Read a workspace file (line-numbered, paged; base64 for binary)',
    category: 'file_ops',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        path: { type: 'string', description: 'Relative path to the file' },
        start_line: { type: 'number', description: 'First line to read (1-based)' },
        max_lines: { type: 'number', description: 'Maximum lines to read' },
        encoding: { type: 'string', enum: ['utf-8', 'base64'], description: 'Text or binary' },
      },
      required: ['path'],
    },
    useCount: 0,
  },
  {
    name: 'write_to_file',
    description: 'Create a new file or fully overwrite one; returns a unified diff',
    category: 'file_ops',
    capabilities: ['writes_files'],
    approvalLevel: 'suggest',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        path: { type: 'string', description: 'Relative path to the file (created if missing)' },
        content: { type: 'string', description: 'Full content to write' },
      },
      required: ['path', 'content'],
    },
    useCount: 0,
  },
  {
    name: 'edit_file',
    description: 'One precise search/replace edit on an existing file; returns a diff',
    category: 'file_ops',
    capabilities: ['writes_files'],
    approvalLevel: 'suggest',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        path: { type: 'string', description: 'Relative path to the file' },
        old_string: { type: 'string', description: 'Exact text to replace (must be unique in the file)' },
        new_string: { type: 'string', description: 'Replacement text' },
      },
      required: ['path', 'old_string', 'new_string'],
    },
    useCount: 0,
  },
  {
    name: 'apply_patch',
    description: 'Apply a unified-diff patch across one or more files (transactional)',
    category: 'file_ops',
    capabilities: ['writes_files'],
    approvalLevel: 'suggest',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        patch: { type: 'string', description: 'Unified diff to apply' },
      },
      required: ['patch'],
    },
    useCount: 0,
  },
  {
    name: 'delete_file',
    description: 'Delete a workspace file (destructive; requires approval)',
    category: 'file_ops',
    capabilities: ['writes_files', 'requires_approval'],
    approvalLevel: 'required',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        path: { type: 'string', description: 'Relative path to the file to delete' },
      },
      required: ['path'],
    },
    useCount: 0,
  },
  // Workspace
  {
    name: 'list_directory',
    description: 'List files and subdirectories (optionally recursive)',
    category: 'workspace',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        path: { type: 'string', description: 'Directory path (default: workspace root)' },
        recursive: { type: 'boolean', description: 'List recursively' },
      },
    },
    useCount: 0,
  },
  {
    name: 'search_workspace',
    description: 'Search file contents (literal or regex) with surrounding context',
    category: 'workspace',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        pattern: { type: 'string', description: 'Text or regex to search for' },
        path: { type: 'string', description: 'Directory to search (default: root)' },
        regex: { type: 'boolean', description: 'Treat pattern as a regex' },
        max_results: { type: 'number', description: 'Maximum matches to return' },
      },
      required: ['pattern'],
    },
    useCount: 0,
  },
  {
    name: 'glob_search',
    description: 'Fast filename glob search with optional bounded content search',
    category: 'workspace',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        query: { type: 'string', description: 'Filename/path/content query, or regex when enabled' },
        path: { type: 'string', description: 'Directory to search (default: root)' },
        include_globs: { type: 'array', items: { type: 'string' }, description: 'Glob allow-list' },
        exclude_globs: { type: 'array', items: { type: 'string' }, description: 'Glob deny-list' },
        search_filenames: { type: 'boolean', description: 'Search file names and paths' },
        search_content: { type: 'boolean', description: 'Also search inside text files' },
        regex: { type: 'boolean', description: 'Treat query as regex' },
        max_results: { type: 'number', description: 'Maximum files to return' },
        max_file_bytes: { type: 'number', description: 'Skip content search above this byte size' },
        timeout_ms: { type: 'number', description: 'Return partial results after this timeout' },
      },
    },
    useCount: 0,
  },
  {
    name: 'create_directories',
    description: 'Create directories (batch, cross-platform safe)',
    category: 'workspace',
    capabilities: ['writes_files'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        paths: { type: 'array', items: { type: 'string' }, description: 'Relative directory paths to create' },
      },
      required: ['paths'],
    },
    useCount: 0,
  },
  {
    name: 'snapshot',
    description: 'Snapshot the workspace file tree for before/after comparison',
    category: 'workspace',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        include_files: { type: 'boolean', description: 'Include the file list' },
      },
    },
    useCount: 0,
  },
  // Web
  {
    name: 'web_search',
    description: 'Search the web (multi-query, ranked, deduped)',
    category: 'web_search',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        queries: { type: 'array', items: { type: 'string' }, description: 'One or more search queries' },
        count: { type: 'number', description: 'Results per query' },
      },
      required: ['queries'],
    },
    useCount: 0,
  },
  {
    name: 'web_fetch',
    description: 'Deep-fetch and analyze a specific URL',
    category: 'web_search',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        url: { type: 'string', description: 'URL to fetch' },
        mode: { type: 'string', enum: ['auto', 'static', 'dynamic'], description: 'Fetch mode' },
      },
      required: ['url'],
    },
    useCount: 0,
  },
  {
    name: 'research',
    description: 'High-level research workflow over search, fetch, evidence, and report handoff',
    category: 'research',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        query: { type: 'string', description: 'Research question or investigation goal' },
        mode: { type: 'string', enum: ['auto', 'quick', 'deep', 'scholar', 'dev', 'live', 'media', 'report'] },
      },
      required: ['query'],
    },
    useCount: 0,
  },
  {
    name: 'deep_research',
    description: 'Full research pipeline: search, crawl, dedupe, evidence pack',
    category: 'research',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        query: { type: 'string', description: 'Research question' },
      },
      required: ['query'],
    },
    useCount: 0,
  },
  {
    name: 'image_search',
    description: 'Search image candidates by text; returns thumbnails and license metadata only',
    category: 'visual_asset',
    capabilities: ['read_only'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: true,
    supportsParallel: true,
    schema: {
      type: 'object',
      properties: {
        query: { type: 'string', description: 'Image keywords' },
        limit: { type: 'number', description: 'Maximum candidates' },
        provider: { type: 'string', description: 'Provider key, e.g. openverse or local' },
      },
      required: ['query'],
    },
    useCount: 0,
  },
  {
    name: 'visual_asset_fetch',
    description: 'Save a selected image candidate into the workspace asset store',
    category: 'visual_asset',
    capabilities: ['writes_files'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        asset_id: { type: 'string', description: 'Candidate asset id from image_search' },
        query: { type: 'string', description: 'Original search query' },
      },
      required: ['asset_id'],
    },
    useCount: 0,
  },
  // System / Python
  {
    name: 'shell_command',
    description: 'Execute a command in the workspace; defaults to PowerShell on Windows',
    category: 'system',
    capabilities: ['writes_files'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        command: { type: 'string', description: 'Shell command to execute' },
        shell: { type: 'string', enum: ['powershell', 'cmd'], description: 'Command shell to use' },
        timeout: { type: 'number', description: 'Timeout in seconds' },
        cwd: { type: 'string', description: 'Working directory (relative to workspace)' },
      },
      required: ['command'],
    },
    useCount: 0,
  },
  {
    name: 'powershell',
    description: 'Execute a PowerShell command with UTF-8 output',
    category: 'system',
    capabilities: ['writes_files'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        command: { type: 'string', description: 'PowerShell command to execute' },
        timeout: { type: 'number', description: 'Timeout in seconds' },
        cwd: { type: 'string', description: 'Working directory' },
      },
      required: ['command'],
    },
    useCount: 0,
  },
  {
    name: 'cmd',
    description: 'Execute a Windows CMD command or .bat/.cmd script',
    category: 'system',
    capabilities: ['writes_files'],
    approvalLevel: 'auto',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        command: { type: 'string', description: 'CMD command to execute' },
        timeout: { type: 'number', description: 'Timeout in seconds' },
        cwd: { type: 'string', description: 'Working directory' },
      },
      required: ['command'],
    },
    useCount: 0,
  },
  {
    name: 'ipython',
    description: 'Execute Python in a persistent IPython kernel bound to the workspace',
    category: 'python_ops',
    capabilities: ['writes_files', 'requires_approval'],
    approvalLevel: 'required',
    isEnabled: true,
    isReadOnly: false,
    supportsParallel: false,
    schema: {
      type: 'object',
      properties: {
        code: { type: 'string', description: 'Python code to execute' },
        session_mode: { type: 'string', enum: ['continue', 'new', 'reset', 'ephemeral'], description: 'Kernel session mode' },
        session_id: { type: 'string', description: 'Optional named session id' },
        timeout_seconds: { type: 'number', description: 'Execution timeout in seconds' },
        restart: { type: 'boolean', description: 'Restart the IPython environment' },
      },
      required: ['code'],
    },
    useCount: 0,
  },
];

export const useToolStore = create<ToolState>((set, get) => ({
  tools: mockTools,

  toggleTool: async (name) => {
    const current = get().tools.find((t) => t.name === name);
    if (!current) return;
    const newState = !current.isEnabled;
    // Optimistic UI update
    set((state) => ({
      tools: state.tools.map((t) =>
        t.name === name ? { ...t, isEnabled: newState } : t
      ),
    }));
    // Sync to backend
    try {
      if (newState) await enableTool(name);
      else await disableTool(name);
    } catch {
      // Revert on failure
      set((state) => ({
        tools: state.tools.map((t) =>
          t.name === name ? { ...t, isEnabled: !newState } : t
        ),
      }));
    }
  },

  loadToolsFromBackend: async () => {
    try {
      const { tools: backendTools } = await listTools();
      const mapped: ToolDefinition[] = backendTools.map((t) => {
        const writesFiles = t.category === 'visual_asset' && /fetch|prepare/.test(t.name);
        return {
          name: t.name,
          description: t.description,
          category: t.category as ToolCategoryType,
          capabilities: (t.requires_confirmation || t.requires_approval
            ? ['requires_approval']
            : writesFiles
              ? ['writes_files']
              : ['read_only']) as ToolCapability[],
          approvalLevel: ((t.requires_confirmation || t.requires_approval)
            ? 'required'
            : t.category === 'file_ops'
              ? 'suggest'
              : 'auto') as ApprovalLevel,
          isEnabled: t.enabled ?? true,
          isReadOnly: !t.requires_confirmation && !writesFiles,
          supportsParallel: !writesFiles,
          schema: t.schema,
          riskLevel: (t.risk_level ?? t.risk ?? 'low') as 'low' | 'medium' | 'high',
          workspaceBound: Boolean(t.workspace_bound),
          useCount: 0,
        };
      });
      set({ tools: mapped });
      // Sync enabled states from backend config
      await get().syncFromBackend();
    } catch {
      // Keep current state if backend unavailable
    }
  },

  syncFromBackend: async () => {
    try {
      const { tools: configs } = await fetchToolConfigs();
      set((state) => ({
        tools: state.tools.map((t) => ({
          ...t,
          isEnabled: configs[t.name] ?? t.isEnabled,
        })),
      }));
    } catch {
      // Keep current state if backend unavailable
    }
  },

  enableCategory: (category) => {
    const names = get().tools.filter((t) => t.category === category && !t.isEnabled).map((t) => t.name);
    set((state) => ({
      tools: state.tools.map((t) =>
        t.category === category ? { ...t, isEnabled: true } : t
      ),
    }));
    void Promise.all(names.map((name) => enableTool(name))).catch(() => get().syncFromBackend());
  },

  disableCategory: (category) => {
    const names = get().tools.filter((t) => t.category === category && t.isEnabled).map((t) => t.name);
    set((state) => ({
      tools: state.tools.map((t) =>
        t.category === category ? { ...t, isEnabled: false } : t
      ),
    }));
    void Promise.all(names.map((name) => disableTool(name))).catch(() => get().syncFromBackend());
  },

  getEnabledTools: () => get().tools.filter((t) => t.isEnabled),

  getToolByName: (name) => get().tools.find((t) => t.name === name),

  updateToolUsage: (name) =>
    set((state) => ({
      tools: state.tools.map((t) =>
        t.name === name
          ? { ...t, useCount: t.useCount + 1, lastUsed: new Date().toISOString() }
          : t
      ),
    })),

  addTool: (tool) =>
    set((state) => ({
      tools: [...state.tools, tool],
    })),

  getToolsByCategory: (category) =>
    get().tools.filter((t) => t.category === category),

  getCategories: () => {
    const cats = new Set<ToolCategoryType>();
    get().tools.forEach((t) => cats.add(t.category));
    return Array.from(cats);
  },
}));
