import type { ElementType, ReactNode } from 'react';
import { useMemo, useState } from 'react';
import {
  CheckCircle2,
  Code2,
  Database,
  FolderTree,
  KeyRound,
  Palette,
  Settings,
  Wrench,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { ContextManagerPanel } from '@/components/composer/ContextManagerPanel';
import { AiServiceModeSection } from '@/components/workbench/AiServiceModeSection';
import { useChatStore } from '@/stores/chatStore';
import { useLanguageStore } from '@/stores/languageStore';
import { useSettingsStore, type AutoSaveMode } from '@/stores/settingsStore';
import { useToolStore } from '@/stores/useToolStore';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useWorkbenchStore } from '@/stores/workbenchStore';
import type { Locale } from '@/i18n/types';
import { useUIStore } from '@/stores/uiStore';

type SettingsSectionId = 'general' | 'models' | 'tools' | 'context' | 'appearance' | 'workbench' | 'capabilities';

const LOCALES: { id: Locale; label: string }[] = [
  { id: 'en-US', label: 'English' },
  { id: 'zh-CN', label: '简体中文' },
  { id: 'ja-JP', label: '日本語' },
  { id: 'ko-KR', label: '한국어' },
  { id: 'fr-FR', label: 'Français' },
  { id: 'de-DE', label: 'Deutsch' },
];

const AUTO_SAVE: { id: AutoSaveMode; label: string; hint: string }[] = [
  { id: 'off', label: '关闭', hint: '只在手动保存时写入文件。' },
  { id: 'delay', label: '延时自动保存', hint: '编辑停止约 1.2 秒后保存。' },
  { id: 'blur', label: '失焦时保存', hint: '切换窗口或离开编辑器时保存。' },
];

const sections: Array<{ id: SettingsSectionId; label: string; group: string; icon: ElementType }> = [
  { id: 'general', label: '常规', group: '个人', icon: Settings },
  { id: 'appearance', label: '外观', group: '个人', icon: Palette },
  { id: 'models', label: '模型与 API', group: '集成', icon: KeyRound },
  { id: 'tools', label: '工具', group: '集成', icon: Wrench },
  { id: 'context', label: '上下文', group: '智能体', icon: Database },
  { id: 'workbench', label: '工作台', group: '编码', icon: Code2 },
  { id: 'capabilities', label: '能力状态', group: '编码', icon: CheckCircle2 },
];

const selectClass =
  'h-11 w-full max-w-[320px] rounded-md border border-border bg-[var(--v-panel)] px-2.5 text-[13px] text-foreground outline-none transition-colors focus:border-primary/50 sm:h-9';

function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <div className="mb-3 text-[13px] font-medium text-foreground-muted">
      {children}
    </div>
  );
}

function SettingsGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <SectionLabel>{title}</SectionLabel>
      <div className="overflow-hidden rounded-xl border border-border bg-white/[0.02]">{children}</div>
    </section>
  );
}

function SettingsRow({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children?: ReactNode;
}) {
  return (
    <div className="flex min-h-[64px] flex-col items-stretch justify-between gap-3 border-b border-white/[0.055] px-4 py-3.5 last:border-b-0 sm:flex-row sm:items-center sm:gap-5">
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-foreground">{label}</div>
        {hint && <div className="mt-1 max-w-[460px] text-[11.5px] leading-[1.55] text-foreground-subtle">{hint}</div>}
      </div>
      {children && <div className="flex w-full min-w-0 shrink-0 justify-start sm:w-auto sm:justify-end">{children}</div>}
    </div>
  );
}

function Pill({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'ok' | 'warn' | 'error' }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-[3px] font-mono-code text-[10px] tracking-[.4px]',
        tone === 'ok' && 'border-primary/40 bg-primary/[0.08] text-primary',
        tone === 'warn' && 'border-warning/40 bg-warning/[0.08] text-warning',
        tone === 'error' && 'border-error/40 bg-error/[0.08] text-error',
        tone === 'neutral' && 'border-border text-foreground-muted',
      )}
    >
      {children}
    </span>
  );
}

function Capability({ label, detail }: { label: string; detail: string }) {
  return (
    <div className="flex items-start gap-3 border-b border-white/[0.055] px-4 py-3 last:border-b-0">
      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-foreground-subtle" />
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-foreground">{label}</div>
        <div className="mt-1 text-[11.5px] leading-[1.55] text-foreground-subtle">{detail}</div>
      </div>
    </div>
  );
}

export function SettingsTab() {
  const isMobile = useUIStore((s) => s.isMobile);
  const [active, setActive] = useState<SettingsSectionId>('general');
  const locale = useLanguageStore((s) => s.locale);
  const setLocale = useLanguageStore((s) => s.setLocale);
  const autoSave = useSettingsStore((s) => s.autoSave);
  const setAutoSave = useSettingsStore((s) => s.setAutoSave);
  const {
    selectedModelId,
    setSelectedModel,
    models,
    isStreaming,
    contextProfile,
    availableProfiles,
    contextUsage,
    switchContextProfile,
    apiError,
  } = useChatStore();
  const tools = useToolStore((s) => s.tools);
  const gitStatus = useWorkspaceStore((s) => s.gitStatus);
  const activeWorkspaceId = useWorkspaceStore((s) => s.activeWorkspaceId);
  const openSpecialTab = useWorkbenchStore((s) => s.openSpecialTab);

  const enabledToolCount = tools.filter((tool) => tool.isEnabled).length;
  const groupedSections = useMemo(() => {
    const result = new Map<string, typeof sections>();
    sections.forEach((section) => {
      const current = result.get(section.group) ?? [];
      current.push(section);
      result.set(section.group, current);
    });
    return [...result.entries()];
  }, []);
  const activeAutoSave = AUTO_SAVE.find((item) => item.id === autoSave);

  return (
    <div className={cn('va-settings-layout grid h-full min-h-0 bg-background md:grid-cols-[224px_minmax(0,1fr)]', isMobile && 'va-mobile-settings')}>
      <aside className="va-mobile-scroll flex min-h-0 flex-row items-center gap-1 overflow-x-auto border-b border-white/[0.08] bg-[var(--v-panel)]/60 px-2 py-2 md:flex-col md:items-stretch md:gap-0.5 md:overflow-y-auto md:border-b-0 md:border-r md:px-2.5 md:py-3.5">
        <button
          type="button"
          onClick={() => openSpecialTab('workspace')}
          className="flex h-[38px] w-auto shrink-0 items-center gap-2 rounded-lg px-3 text-left text-[14px] text-foreground-muted transition-colors hover:bg-white/[0.04] hover:text-foreground md:mb-3 md:w-full"
        >
          <FolderTree className="h-4 w-4" />
          返回 Workspace
        </button>

        {groupedSections.map(([group, items]) => (
          <div key={group} className="contents md:mb-4 md:block">
            <div className="hidden px-3 pb-1.5 text-[12.5px] font-medium text-foreground-subtle md:block">{group}</div>
            <div className="flex gap-1 space-y-0 md:block md:space-y-0.5">
              {items.map((item) => {
                const selected = active === item.id;
                const Icon = item.icon;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setActive(item.id)}
                    className={cn(
                      'flex h-[38px] w-auto shrink-0 items-center gap-2.5 rounded-lg px-3 text-left text-[14px] transition-colors md:w-full',
                      selected
                        ? 'bg-white/[0.08] font-medium text-foreground'
                        : 'text-foreground-muted hover:bg-white/[0.04] hover:text-foreground',
                    )}
                  >
                    <Icon className="h-4 w-4 shrink-0 text-foreground-subtle" />
                    {item.label}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </aside>

      <div className="va-mobile-scroll min-h-0 overflow-y-auto">
        <div className="mx-auto max-w-[860px] space-y-6 px-3 py-4 sm:space-y-8 sm:px-6 sm:py-7">
          {active === 'general' && (
            <>
              <SettingsGroup title="常规 · GENERAL">
                <SettingsRow label="当前模型" hint="用于新的聊天请求；真实可选项来自后端 /api/models。">
                  <select className={selectClass} value={selectedModelId} onChange={(event) => setSelectedModel(event.target.value)}>
                    {models.map((model) => (
                      <option key={model.id} value={model.id}>{model.name}</option>
                    ))}
                  </select>
                </SettingsRow>
                <SettingsRow label="运行状态" hint="这里只显示必要信息；详细文件和 Git 状态请去 Workspace 标签。">
                  <Pill tone={isStreaming ? 'warn' : 'ok'}>{isStreaming ? 'RUNNING' : 'READY'}</Pill>
                </SettingsRow>
                <SettingsRow label="界面语言" hint="应用 UI 语言。">
                  <select className={selectClass} value={locale} onChange={(e) => setLocale(e.target.value as Locale)}>
                    {LOCALES.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
                  </select>
                </SettingsRow>
                {apiError && (
                  <SettingsRow label="最近初始化错误" hint={apiError}>
                    <Pill tone="error">ERROR</Pill>
                  </SettingsRow>
                )}
              </SettingsGroup>

              <SettingsGroup title="权限与 WORKSPACE">
                <SettingsRow label="当前 Workspace" hint={activeWorkspaceId || '未选择'}>
                  <button
                    type="button"
                    onClick={() => openSpecialTab('workspace')}
                    className="h-11 rounded-md border border-white/[0.16] px-3.5 text-[12px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-foreground sm:h-9"
                  >
                    打开 Workspace
                  </button>
                </SettingsRow>
                <SettingsRow label="Git 状态" hint="Workspace 面板里可以查看文件树、Diff 和历史。">
                  <Pill tone={gitStatus?.is_git_repo ? 'ok' : 'neutral'}>{gitStatus?.is_git_repo ? gitStatus.branch || 'repo' : 'no git'}</Pill>
                </SettingsRow>
              </SettingsGroup>
            </>
          )}

          {active === 'appearance' && (
            <SettingsGroup title="外观 · APPEARANCE (只读)">
              <SettingsRow label="主题" hint="三色成规:掌灯青 + 纸骨 + 炭黑,层级只用透明度。">
                <span className="mono h-9 rounded-md border border-white/10 px-3 text-[10.5px] leading-9 text-foreground-subtle">graphite</span>
              </SettingsRow>
              <SettingsRow label="背景效果" hint="已关闭流动扫描、霓虹光晕和网格底纹。">
                <Pill tone="neutral">Static</Pill>
              </SettingsRow>
              <SettingsRow label="强调色" hint="掌灯青只给选中、本地确认、识别焦点与复核定位。">
                <Pill tone="ok">#E3A455</Pill>
              </SettingsRow>
            </SettingsGroup>
          )}

          {active === 'models' && (
            <AiServiceModeSection
              customPanel={
                <div className="h-[calc(100dvh-360px)] min-h-[440px]">
                  <ContextManagerPanel embedded lockedTab="api" className="border-0 bg-transparent" />
                </div>
              }
            />
          )}

          {active === 'tools' && (
            <SettingsGroup title="工具 · TOOL REGISTRY">
              <SettingsRow label="启用工具" hint="工具注册、启停状态来自后端 /api/tools 和 /api/tools/config。">
                <Pill tone="ok">{enabledToolCount} / {tools.length}</Pill>
              </SettingsRow>
              <div className="h-[calc(100dvh-260px)] min-h-[520px] border-t border-white/[0.055]">
                <ContextManagerPanel embedded lockedTab="tools" className="border-0 bg-transparent" />
              </div>
            </SettingsGroup>
          )}

          {active === 'context' && (
            <SettingsGroup title="上下文 · CONTEXT">
              <SettingsRow label="上下文档位" hint="影响 tool result、thinking、文件引用进入模型上下文时的保留策略。">
                <select
                  className={selectClass}
                  value={contextProfile.id}
                  onChange={(event) => switchContextProfile(event.target.value)}
                >
                  {availableProfiles.map((profile) => (
                    <option key={profile.id} value={profile.id}>{profile.name}</option>
                  ))}
                </select>
              </SettingsRow>
              <SettingsRow label="Token 使用" hint="发送消息后会根据当前模型窗口刷新。">
                <Pill tone="neutral">
                  {contextUsage ? `${(contextUsage.totalTokens / 1000).toFixed(1)}K / ${(contextUsage.maxTokens / 1000).toFixed(0)}K` : '暂无'}
                </Pill>
              </SettingsRow>
              <SettingsRow label="工具结果策略" hint="默认保留关键段、头尾和必要摘要；需要完整内容时由模型通过展开工具申请。">
                <Pill tone="ok">Smart</Pill>
              </SettingsRow>
            </SettingsGroup>
          )}

          {active === 'workbench' && (
            <SettingsGroup title="工作台 · WORKBENCH">
              <SettingsRow label="自动保存" hint={activeAutoSave?.hint}>
                <select className={selectClass} value={autoSave} onChange={(e) => setAutoSave(e.target.value as AutoSaveMode)}>
                  {AUTO_SAVE.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                </select>
              </SettingsRow>
              <SettingsRow label="文件预览器" hint="文件、HTML、PDF、Office、图片与文本编辑都在右侧 Workbench 标签内打开。">
                <Pill tone="ok">Enabled</Pill>
              </SettingsRow>
              <SettingsRow label="Workspace 标签" hint="Workspace 已从 Control 拆出，和 Settings、文件标签处于同一级。">
                <button
                  type="button"
                  onClick={() => openSpecialTab('workspace')}
                  className="h-11 rounded-md border border-white/[0.16] px-3.5 text-[12px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-foreground sm:h-9"
                >
                  打开
                </button>
              </SettingsRow>
            </SettingsGroup>
          )}

          {active === 'capabilities' && (
            <SettingsGroup title="能力状态 · CAPABILITIES">
              <Capability label="API 方案管理" detail="DeepSeek / Kimi / GLM 方案由后端保存，前端只展示 key preview，不回显完整密钥。" />
              <Capability label="工具管理" detail="所有工具从后端 registry 同步，可按类别启停，默认状态由 /api/tools/config 持久化。" />
              <Capability label="Workspace 工作台" detail="文件树、Git Diff、历史、上传、新建文件和文件预览集中在 Workspace 标签。" />
              <Capability label="Artifact 预览" detail="HTML、PDF、Office、图片和文本文件可作为 Workbench 标签打开，并支持选区引用。" />
              <Capability label="上下文机制" detail="上下文统计、工具结果压缩和展开策略由后端维护，前端展示当前状态和档位。" />
            </SettingsGroup>
          )}
        </div>
      </div>
    </div>
  );
}
