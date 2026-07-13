import { useState, useEffect, useRef, useCallback } from 'react';
import { cn } from '@/lib/utils';
import { useChatStore } from '@/stores/chatStore';
import { useUIStore } from '@/stores/uiStore';
import {
  Bug,
  ChevronDown,
  ClipboardList,
  Code2,
  FileText,
  FolderTree,
  GraduationCap,
  Layers,
  PenLine,
  Plus,
  Presentation,
  Search,
  Send,
  Square,
  Terminal,
} from 'lucide-react';
import { ConfigPanel } from '@/components/composer/ConfigPanel';
import { ComposerContextBar } from '@/components/composer/ComposerContextBar';
import { ModeDrawer, ModeChips } from '@/components/composer/ModeDrawer';
import { useModeStore } from '@/stores/modeStore';
import { useReferenceStore } from '@/stores/referenceStore';
import { useAuthStore } from '@/stores/authStore';

// ── Time-of-day greeting ─────────────────────────────────────────────────

function getGreeting(name: string): string {
  const h = new Date().getHours();
  if (h >= 5 && h < 11) return `Good morning, ${name}`;
  if (h >= 11 && h < 14) return 'Ready when you are.';
  if (h >= 14 && h < 18) return `Good afternoon, ${name}`;
  if (h >= 18 && h < 23) return `Good evening, ${name}`;
  return 'Moonlit chat?';
}

// ── Task Prompts ─────────────────────────────────────────────────────────

const MODE_CONTENT = {
  chat: {
    note: '以对话为中心，适合问答、研究、总结、方案推演。工具、Workspace、上下文和模型配置都会走真实后端。',
    tasks: [
      {
        icon: PenLine,
        chip: 'Write',
        title: 'Write',
        desc: '写作、整理、润色',
        prompt: 'Help me write and polish this into a clear, useful response.',
      },
      {
        icon: GraduationCap,
        chip: 'Learn',
        title: 'Learn',
        desc: '解释概念、梳理知识',
        prompt: 'Teach me this topic clearly with examples and key distinctions.',
      },
      {
        icon: Code2,
        chip: 'Code',
        title: 'Code',
        desc: '代码问答与实现建议',
        prompt: 'Help me reason through a coding task and propose a practical implementation.',
      },
      {
        icon: Search,
        chip: 'Research',
        title: 'Research & summarize',
        desc: '多源搜索、爬取、证据整理',
        prompt: 'Research this topic with web search and evidence, then summarize the key findings with citations.',
      },
      {
        icon: ClipboardList,
        chip: "Agent's choice",
        title: 'Plan a task',
        desc: '拆解目标、列风险、给执行顺序',
        prompt: 'Help me plan this task. Break it down into steps, risks, and a practical execution order.',
      },
      {
        icon: FileText,
        title: 'Explain a document',
        desc: '读取 workspace 文件并提炼重点',
        prompt: 'Read the relevant files in the current workspace and explain the important points clearly.',
      },
    ],
  },
  build: {
    note: '把想法变成交付物：办公文档、PPT、表格、报告，以及代码理解、修复、审查与本地工具调用。',
    tasks: [
      {
        icon: Presentation,
        chip: 'Deck',
        title: 'Make a presentation',
        desc: '从资料生成 PPT 或演示结构',
        prompt: 'Create a presentation plan from the workspace materials, then generate a polished slide deck outline.',
      },
      {
        icon: FileText,
        chip: 'Report',
        title: 'Draft a report',
        desc: '提纲、正文、证据、交付物',
        prompt: 'Draft a structured report from the current workspace materials. Include assumptions, evidence, and next steps.',
      },
      {
        icon: FolderTree,
        chip: 'Organize',
        title: 'Organize files',
        desc: '检查 workspace，整理目录和文件说明',
        prompt: 'Inspect the current workspace files, summarize what is inside, and propose a clean organization plan.',
      },
      {
        icon: Terminal,
        chip: 'Inspect',
        title: 'Analyze a codebase',
        desc: '搜索结构、识别模式和风险',
        prompt: 'Analyze the current workspace codebase. Map the architecture, identify key patterns, potential issues, and suggest improvements.',
      },
      {
        icon: Bug,
        chip: 'Debug',
        title: 'Debug & fix errors',
        desc: '追踪日志、修复、验证',
        prompt: 'Search through build logs and error traces. Identify root causes of failures, apply fixes, and verify the solution works.',
      },
      {
        icon: Code2,
        chip: 'Build',
        title: 'Implement a feature',
        desc: '按现有代码风格完成落地',
        prompt: 'Implement the requested feature in the current codebase, following existing patterns and verifying the result.',
      },
    ],
  },
};

const ACCEPTED_FILES = '.txt,.md,.markdown,.pdf,.doc,.docx,.ppt,.pptx,.jpg,.jpeg,.png,.webp,.gif';

// ── Component ────────────────────────────────────────────────────────────

export function WelcomeScreen() {
  const {
    sendMessage,
    stopGeneration,
    isStreaming,
    isLoadingConversation,
    inputText,
    setInputText,
    selectedModelId,
    models,
    attachments,
    addAttachment,
    removeAttachment,
  } = useChatStore();
  const referenceCount = useReferenceStore((state) => state.references.length);
  const modeCount = useModeStore((state) => state.pendingModes.length);
  const activeMode = useUIStore((state) => state.activeMode);
  // WelcomeScreen only renders for chat/build surfaces (design uses DesignWorkspace);
  // fall back to chat content defensively if ever mounted under another surface.
  const content = MODE_CONTENT[activeMode === 'build' ? 'build' : 'chat'];
  const username = useAuthStore((state) => state.user?.username) || 'Vonish';
  // Computed once per mount — static, no looping animation.
  const [greeting] = useState(() => getGreeting(username));
  const [draft, setDraft] = useState(inputText);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const selectedModel = models.find((model) => model.id === selectedModelId);
  const hasResourceBar = attachments.length > 0 || referenceCount > 0;
  const hasContextBar = hasResourceBar || modeCount > 0;
  const canSend = Boolean(draft.trim()) || attachments.length > 0 || referenceCount > 0 || modeCount > 0;

  useEffect(() => {
    if (inputText !== draft) setDraft(inputText);
  }, [draft, inputText]);

  const sendDraft = useCallback(() => {
    const trimmed = draft.trim();
    // isLoadingConversation: never send into a conversation whose load hasn't
    // been confirmed complete (half-loaded sends race the incoming messages).
    if ((!trimmed && attachments.length === 0 && referenceCount === 0 && modeCount === 0) || isStreaming || isLoadingConversation) return;
    void sendMessage(trimmed);
    setDraft('');
    setInputText('');
  }, [attachments.length, draft, isStreaming, isLoadingConversation, modeCount, referenceCount, sendMessage, setInputText]);

  const handleFilesSelected = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      Array.from(event.target.files ?? []).forEach((file) => addAttachment(file));
      event.target.value = '';
    },
    [addAttachment],
  );

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
      if (event.key !== 'Enter') return;
      if (event.shiftKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      sendDraft();
    },
    [sendDraft],
  );

  const placeholder =
    activeMode === 'build'
      ? 'Describe a task or ask a question'
      : 'How can I help you today?';

  return (
    <div className="flex-1 overflow-y-auto px-4">
      <div className="mx-auto flex min-h-full w-full max-w-[860px] flex-col items-center">
        {/* Top spacer — parks the greeting block at ~38-42% viewport height */}
        <div className="h-[30vh] min-h-[56px] w-full shrink-0" />

        {/* Greeting: static time-of-day line */}
        <div className="anim-rise flex items-center justify-center">
          <h1
            className="font-medium leading-tight tracking-normal text-foreground"
            style={{ fontFamily: 'var(--font-title)', fontSize: 'clamp(24px, 3vw, 30px)' }}
          >
            {greeting}
          </h1>
        </div>

        {/* Composer card */}
        <div className="anim-rise anim-rise-2 mt-7 w-full max-w-[780px]">
          {hasResourceBar && (
            <ComposerContextBar
              attachments={attachments.map((attachment) => ({
                id: attachment.id,
                name: attachment.file.name,
                type: attachment.file.type || 'application/octet-stream',
                size: attachment.file.size,
                uploading: attachment.uploading,
              }))}
              onRemoveAttachment={removeAttachment}
              className="rounded-t-2xl border border-b-0 border-white/[0.08] bg-surface-elevated"
            />
          )}
          {modeCount > 0 && <ModeChips stacked={hasResourceBar} />}
          <div
            className={cn(
              'relative border border-white/[0.08] bg-surface-elevated p-4 shadow-[0_18px_44px_rgba(0,0,0,0.30)]',
              'transition-[border-color,box-shadow] duration-200 focus-within:border-[#E3A455]/25 focus-within:shadow-[0_0_0_1px_rgba(227,164,85,0.12),0_22px_52px_rgba(0,0,0,0.38)]',
              hasContextBar ? 'rounded-b-2xl rounded-t-none' : 'rounded-2xl',
            )}
          >
            <ModeDrawer />
            <textarea
              ref={textareaRef}
              value={draft}
              onChange={(event) => {
                setDraft(event.target.value);
                setInputText(event.target.value);
              }}
              onKeyDown={handleKeyDown}
              disabled={isStreaming || isLoadingConversation}
              rows={3}
              placeholder={isLoadingConversation ? '正在加载会话中…' : isStreaming ? 'Generating...' : placeholder}
              className="min-h-[90px] w-full resize-none bg-transparent text-[16px] leading-6 text-foreground outline-none placeholder:text-foreground-subtle disabled:opacity-55"
            />
            <div className="mt-2 flex items-center justify-between gap-3">
              <div className="flex items-center gap-1">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={ACCEPTED_FILES}
                  multiple
                  className="hidden"
                  onChange={handleFilesSelected}
                />
                <button
                  type="button"
                  className="grid h-8 w-8 place-items-center rounded-full border border-white/[0.09] text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground"
                  aria-label="Add file"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isStreaming}
                >
                  <Plus className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => useModeStore.getState().toggleDrawer()}
                  className={cn(
                    'relative grid h-8 w-8 place-items-center rounded-full transition-colors hover:bg-white/[0.06]',
                    modeCount > 0 ? 'text-primary' : 'text-foreground-muted hover:text-foreground',
                  )}
                  title="添加能力卡片"
                >
                  <Layers className="h-4 w-4" />
                  {modeCount > 0 && (
                    <span className="absolute -right-0.5 -top-0.5 grid h-3.5 w-3.5 place-items-center rounded-full bg-primary text-[8px] font-semibold text-background">
                      {modeCount}
                    </span>
                  )}
                </button>
              </div>
              <div className="flex min-w-0 items-center gap-1.5">
                {/* Model selector — visible affordance is name + chevron; the
                    ConfigPanel trigger is stretched invisibly over it so the
                    existing popover keeps working untouched. */}
                <div className="relative flex h-8 min-w-0 items-center rounded-md px-1.5 transition-colors hover:bg-white/[0.06]">
                  <span className="pointer-events-none flex min-w-0 items-center gap-1 text-[13.5px] font-medium text-foreground">
                    <span className="max-w-[160px] truncate">{selectedModel?.name ?? selectedModelId}</span>
                    <ChevronDown className="h-3.5 w-3.5 shrink-0 text-foreground-muted" />
                  </span>
                  <ConfigPanel className="absolute inset-0 [&>button]:h-full [&>button]:w-full [&>button]:opacity-0" />
                </div>
                {isStreaming ? (
                  <button
                    type="button"
                    onClick={stopGeneration}
                    className="grid h-8 w-8 place-items-center rounded-full bg-error text-white transition-colors hover:bg-error/80"
                    aria-label="Stop"
                  >
                    <Square className="h-3.5 w-3.5" fill="currentColor" />
                  </button>
                ) : (
                  canSend && (
                    <button
                      type="button"
                      onClick={sendDraft}
                      className="anim-pop grid h-8 w-8 place-items-center rounded-full bg-primary text-background transition-colors hover:bg-primary/90"
                      aria-label="Send"
                    >
                      <Send className="h-4 w-4" />
                    </button>
                  )
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Task chips */}
        <div className="anim-rise anim-rise-3 mt-5 flex flex-wrap justify-center gap-2">
          {content.tasks.slice(0, 5).map((task) => (
            <button
              key={task.title}
              onClick={() => sendMessage(task.prompt)}
              className="group inline-flex h-[34px] items-center gap-2 rounded-[10px] border border-white/[0.09] bg-transparent px-3.5 text-[13px] font-medium text-foreground-muted transition-colors hover:bg-white/[0.04] hover:text-foreground"
            >
              <task.icon className="h-[15px] w-[15px] text-foreground-subtle transition-colors group-hover:text-foreground-muted" />
              {task.chip ?? task.title}
            </button>
          ))}
        </div>

        {/* Mode explainer */}
        <p className="anim-rise anim-rise-3 mx-auto mt-4 max-w-[640px] text-center text-[12.5px] leading-5 text-foreground-muted">
          {content.note}
        </p>

        <div className="min-h-10 w-full flex-1 shrink-0" />
      </div>
    </div>
  );
}
