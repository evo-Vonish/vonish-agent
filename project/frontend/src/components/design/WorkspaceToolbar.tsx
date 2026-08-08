import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ChevronDown,
  ClipboardCheck,
  Loader2,
  MessageSquare,
  PenTool,
  Share2,
  SlidersHorizontal,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { designBridge } from '@/lib/designBridge';
import { useDesignStore, type DesignMode } from '@/stores/designStore';
import { useChatStore } from '@/stores/chatStore';
import type { ScanFindings } from '@/lib/designRuntime';
import { PagesSwitcher } from './PagesSwitcher';
import { PresentMenu } from './PresentMenu';
import { TweaksPanel } from './panels/TweaksPanel';

const MODE_BUTTON_CLS = (active: boolean) =>
  cn(
    'flex h-10 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors md:h-auto md:py-1',
    active
      ? 'bg-primary/15 text-primary ring-1 ring-primary/30'
      : 'text-foreground-muted hover:bg-surface-hover hover:text-foreground',
  );

/**
 * 微调 entry: mode button + anchored dropdown card hosting the tweak controls
 * (a small panel, per the owner — no right-side panel involved).
 */
function TweaksMenu() {
  const active = useDesignStore((s) => s.activeDesignMode === 'tweaks');
  const setDesignMode = useDesignStore((s) => s.setDesignMode);
  const schemaCount = useDesignStore((s) => s.propSchema.length);
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  // Switching to another surface mode closes the card.
  useEffect(() => {
    if (!active) setOpen(false);
  }, [active]);

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        title="微调"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => {
          setDesignMode('tweaks');
          setOpen((v) => !v);
        }}
        className={MODE_BUTTON_CLS(active)}
      >
        <SlidersHorizontal className="h-3.5 w-3.5" />
        <span>微调</span>
        {schemaCount > 0 && (
          <span className="rounded-full bg-primary/15 px-1 text-[9px] font-semibold leading-[14px] text-primary">
            {schemaCount}
          </span>
        )}
        <ChevronDown className={cn('h-3 w-3 transition-transform', open && 'rotate-180')} />
      </button>
      {open && (
        <div className="absolute left-1/2 top-full z-50 mt-1.5 -translate-x-1/2 overflow-hidden rounded-xl border border-border bg-surface shadow-lg">
          <TweaksPanel />
        </div>
      )}
    </div>
  );
}

const PLAIN_MODES: { id: Exclude<DesignMode, 'present' | 'tweaks'>; label: string; icon: typeof MessageSquare }[] = [
  { id: 'comment', label: '评论', icon: MessageSquare },
  { id: 'edit', label: '编辑', icon: PenTool },
];

const CHECKPOINT_PROMPT =
  '请根据 [工作区事件] 里的 Checkpoint 自动检查结果审查当前页面：输出结构化问题清单（严重级/类别/元素/证据/建议修复），区分客观缺陷与主观取舍，先报告、不要直接修改。';

/** Trim + hard-truncate console/text evidence so the checkpoint line stays compact. */
function truncate(value: string, max: number): string {
  const text = (value ?? '').replace(/\s+/g, ' ').trim();
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

/** Fold the deterministic scan findings into one compact [Checkpoint] event line. */
function buildCheckpointLine(title: string, revision: number, f: ScanFindings): string {
  const overflow =
    f.overflowElements
      .slice(0, 3)
      .map((o) => `${o.designId ?? o.path}/${o.by}px`)
      .join('，') || '无';
  const small =
    f.smallText
      .slice(0, 3)
      .map((s) => `${s.size}px:"${truncate(s.sample, 20)}"`)
      .join('，') || '无';
  const errs =
    f.consoleErrors
      .slice(0, 2)
      .map((e) => truncate(e, 80))
      .join(' | ') || '无';
  const blank =
    typeof f.bodyVisibleHeight === 'number' && f.bodyVisibleHeight < 50
      ? `⚠️疑似白屏(主体可见高度仅 ${f.bodyVisibleHeight}px${
          f.hiddenTopLevel?.length
            ? `,被隐藏的顶层容器: ${f.hiddenTopLevel
                .slice(0, 3)
                .map((h) => h.designId ?? h.path)
                .join('，')}`
            : ''
        }); `
      : '';
  return (
    `[Checkpoint] 用户请求审查页面「${title}」(修订 ${revision})。自动检查: ` +
    blank +
    `横向溢出 ${f.horizontalOverflowPx}px; ` +
    `溢出元素 ${f.overflowElements.length}个 ${overflow}; ` +
    `小字号 ${f.smallText.length}处 ${small}; ` +
    `缺alt图片 ${f.missingAlt.length}; ` +
    `控制台错误 ${f.consoleErrors.length} ${errs}; ` +
    `元素总数 ${f.elementCount}。`
  );
}

/**
 * Top bar of the DesignWorkspace. Left: refresh + page switcher dropdown.
 * Center: the 4 operational modes over the SAME canvas artifact — 评论/微调/编辑
 * plain buttons plus 演示 as a dropdown (在此窗口/全屏/新窗口). Right: 检查
 * (checkpoint red-pen) + 分享.
 */
export function WorkspaceToolbar() {
  const activeDesignMode = useDesignStore((s) => s.activeDesignMode);
  const setDesignMode = useDesignStore((s) => s.setDesignMode);
  const activePage = useDesignStore((s) => s.pages.find((p) => p.id === s.activePageId) ?? null);
  const isStreaming = useChatStore((s) => s.isStreaming);
  const isPresent = activeDesignMode === 'present';

  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);

  const hasHtml = Boolean(activePage?.html);
  const checkpointDisabled = !hasHtml || scanning || isStreaming;

  const handleCheckpoint = useCallback(async () => {
    if (!activePage?.html || scanning || isStreaming) return;
    setScanError(null);
    setScanning(true);
    try {
      const findings = await designBridge.requestScan();
      if (!findings) {
        setScanError('画布未响应，请刷新后重试');
        window.setTimeout(() => setScanError(null), 4000);
        return;
      }
      useDesignStore.getState().queueEvent(buildCheckpointLine(activePage.title, activePage.revision, findings));
      await useChatStore.getState().sendMessage(CHECKPOINT_PROMPT);
    } finally {
      setScanning(false);
    }
  }, [activePage, scanning, isStreaming]);

  const checkpointTitle = scanError
    ? scanError
    : !hasHtml
      ? '当前页面没有内容可检查'
      : isStreaming
        ? '正在生成中，请稍候'
        : '对当前页面运行检查点审查';

  return (
    <div
      className={cn(
        'flex min-h-12 flex-shrink-0 flex-wrap items-center justify-center gap-1.5 border-b border-border px-2 py-1.5 md:h-12 md:flex-nowrap md:justify-between md:gap-3 md:py-0 md:px-3',
        isPresent ? 'bg-background' : 'bg-surface',
      )}
    >
      {/* Left: canvas refresh + active-page dropdown */}
      <PagesSwitcher />

      {/* Center: 4 operational modes over the shared artifact — 评论 微调(下拉) 编辑 演示(下拉) */}
      <div className="flex shrink-0 items-center gap-0.5 rounded-lg border border-border bg-background p-0.5">
        {(() => {
          const [comment, edit] = PLAIN_MODES;
          const renderPlain = ({ id, label, icon: Icon }: (typeof PLAIN_MODES)[number]) => (
            <button
              key={id}
              type="button"
              onClick={() => setDesignMode(id)}
              title={label}
              className={MODE_BUTTON_CLS(activeDesignMode === id)}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{label}</span>
            </button>
          );
          return (
            <>
              {renderPlain(comment)}
              <TweaksMenu />
              {renderPlain(edit)}
              <PresentMenu />
            </>
          );
        })()}
      </div>

      {/* Right: checkpoint red-pen entry + share */}
      <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          onClick={handleCheckpoint}
          disabled={checkpointDisabled}
          title={checkpointTitle}
          className={cn(
            'flex h-10 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors md:h-auto md:py-1',
            scanError
              ? 'border-error/40 text-error'
              : 'border-border bg-background text-foreground-muted hover:bg-surface-hover hover:text-foreground',
            checkpointDisabled && !scanError && 'cursor-not-allowed opacity-50',
          )}
        >
          {scanning ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <ClipboardCheck className="h-3.5 w-3.5" />
          )}
          <span>{scanError ? '未响应' : '检查'}</span>
        </button>

        <button
          type="button"
          className="flex h-10 items-center gap-1.5 rounded-md border border-border bg-background px-2.5 text-xs font-medium text-foreground-muted transition-colors hover:bg-surface-hover hover:text-foreground md:h-auto md:py-1"
        >
          <Share2 className="h-3.5 w-3.5" />
          <span>分享</span>
        </button>
      </div>
    </div>
  );
}
