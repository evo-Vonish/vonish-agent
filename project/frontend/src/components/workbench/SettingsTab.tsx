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

const selectClass = 'w-full max-w-[320px] rounded-md border border-white/10 bg-[#151515] px-2.5 py-1.5 text-[12px] text-foreground outline-none focus:border-white/20';

function SettingsGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="text-[15px] font-semibold text-foreground">{title}</h2>
      <div className="overflow-hidden rounded-md border border-white/[0.09] bg-[#202020]">{children}</div>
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
    <div className="min-h-[58px] border-b border-white/[0.07] px-4 py-3 last:border-b-0">
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-foreground">{label}</div>
        {hint && <div className="mt-0.5 max-w-[560px] text-[12px] leading-5 text-foreground-muted">{hint}</div>}
      </div>
      {children && <div className="mt-2 flex min-w-0 justify-start">{children}</div>}
    </div>
  );
}

function Pill({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'ok' | 'warn' | 'error' }) {
  return (
    <span
      className={cn(
        'rounded px-2 py-1 font-mono-code text-[11px]',
        tone === 'ok' && 'bg-white/[0.08] text-[#8fbf98]',
        tone === 'warn' && 'bg-warning/10 text-warning',
        tone === 'error' && 'bg-error/10 text-error',
        tone === 'neutral' && 'bg-white/[0.06] text-foreground-muted',
      )}
    >
      {children}
    </span>
  );
}

function Capability({ label, detail }: { label: string; detail: string }) {
  return (
    <div className="flex items-start gap-3 border-b border-white/[0.07] px-4 py-3 last:border-b-0">
      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-foreground-subtle" />
      <div className="min-w-0">
        <div className="text-[13px] font-medium text-foreground">{label}</div>
        <div className="mt-0.5 text-[12px] leading-5 text-foreground-muted">{detail}</div>
      </div>
    </div>
  );
}

export function SettingsTab() {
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
    <div className="grid h-full min-h-0 grid-cols-[150px_minmax(0,1fr)] bg-background">
      <aside className="min-h-0 overflow-y-auto border-r border-white/[0.08] bg-[#111111] px-2 py-3">
        <button
          type="button"
          onClick={() => openSpecialTab('workspace')}
          className="mb-3 flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-[12px] text-foreground-muted transition-colors hover:bg-white/[0.07] hover:text-foreground"
        >
          <FolderTree className="h-4 w-4" />
          返回 Workspace
        </button>

        {groupedSections.map(([group, items]) => (
          <div key={group} className="mb-4">
            <div className="px-2 pb-1.5 text-[11px] font-semibold text-foreground-subtle">{group}</div>
            <div className="space-y-0.5">
              {items.map((item) => {
                const Icon = item.icon;
                const selected = active === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setActive(item.id)}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-md px-2 py-2 text-left text-[13px] font-medium transition-colors',
                      selected ? 'bg-white/[0.1] text-foreground' : 'text-foreground-muted hover:bg-white/[0.06] hover:text-foreground',
                    )}
                  >
                    <Icon className="h-4 w-4" />
                    {item.label}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </aside>

      <div className="min-h-0 overflow-y-auto">
        <div className="mx-auto max-w-[860px] space-y-8 px-6 py-7">
          {active === 'general' && (
            <>
              <SettingsGroup title="常规">
                <SettingsRow label="当前模型" hint="用于新的聊天请求；真实可选项来自后端 /api/models。">
                  <select className={selectClass} value={selectedModelId} onChange={(event) => setSelectedModel(event.target.value)}>
                    {models.map((model) => (
                      <option key={model.id} value={model.id}>{model.name}</option>
                    ))}
                  </select>
                </SettingsRow>
                <SettingsRow label="运行状态" hint="这里只显示必要信息；详细文件和 Git 状态请去 Workspace 标签。">
                  <Pill tone={isStreaming ? 'warn' : 'ok'}>{isStreaming ? 'Running' : 'Ready'}</Pill>
                </SettingsRow>
                <SettingsRow label="界面语言" hint="应用 UI 语言。">
                  <select className={selectClass} value={locale} onChange={(e) => setLocale(e.target.value as Locale)}>
                    {LOCALES.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
                  </select>
                </SettingsRow>
                {apiError && (
                  <SettingsRow label="最近初始化错误" hint={apiError}>
                    <Pill tone="error">Error</Pill>
                  </SettingsRow>
                )}
              </SettingsGroup>

              <SettingsGroup title="权限与 Workspace">
                <SettingsRow label="当前 Workspace" hint={activeWorkspaceId || '未选择'}>
                  <button
                    type="button"
                    onClick={() => openSpecialTab('workspace')}
                    className="rounded-md border border-white/10 px-3 py-1.5 text-[12px] text-foreground-muted transition-colors hover:bg-white/[0.07] hover:text-foreground"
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
            <SettingsGroup title="外观">
              <SettingsRow label="主题" hint="当前采用克制深色桌面风格：纯暗底、低边框、少发光。">
                <Pill>Dark</Pill>
              </SettingsRow>
              <SettingsRow label="背景效果" hint="已关闭流动扫描、霓虹光晕和网格底纹。">
                <Pill tone="ok">Static</Pill>
              </SettingsRow>
              <SettingsRow label="强调色" hint="青色只保留给少量状态和内容高亮，不再大面积铺底。">
                <Pill>#8FF6D2</Pill>
              </SettingsRow>
            </SettingsGroup>
          )}

          {active === 'models' && (
            <AiServiceModeSection
              customPanel={
                <div className="h-[calc(100vh-360px)] min-h-[440px]">
                  <ContextManagerPanel embedded lockedTab="api" className="border-0 bg-transparent" />
                </div>
              }
            />
          )}

          {active === 'tools' && (
            <SettingsGroup title="工具">
              <SettingsRow label="启用工具" hint="工具注册、启停状态来自后端 /api/tools 和 /api/tools/config。">
                <Pill>{enabledToolCount} / {tools.length}</Pill>
              </SettingsRow>
              <div className="h-[calc(100vh-260px)] min-h-[520px]">
                <ContextManagerPanel embedded lockedTab="tools" className="border-0 bg-transparent" />
              </div>
            </SettingsGroup>
          )}

          {active === 'context' && (
            <SettingsGroup title="上下文">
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
                <Pill>
                  {contextUsage ? `${(contextUsage.totalTokens / 1000).toFixed(1)}K / ${(contextUsage.maxTokens / 1000).toFixed(0)}K` : '暂无'}
                </Pill>
              </SettingsRow>
              <SettingsRow label="工具结果策略" hint="默认保留关键段、头尾和必要摘要；需要完整内容时由模型通过展开工具申请。">
                <Pill>Smart</Pill>
              </SettingsRow>
            </SettingsGroup>
          )}

          {active === 'workbench' && (
            <SettingsGroup title="工作台">
              <SettingsRow label="自动保存" hint={activeAutoSave?.hint}>
                <select className={selectClass} value={autoSave} onChange={(e) => setAutoSave(e.target.value as AutoSaveMode)}>
                  {AUTO_SAVE.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                </select>
              </SettingsRow>
              <SettingsRow label="文件预览器" hint="文件、HTML、PDF、Office、图片与文本编辑都在右侧 Workbench 标签内打开。">
                <Pill>Enabled</Pill>
              </SettingsRow>
              <SettingsRow label="Workspace 标签" hint="Workspace 已从 Control 拆出，和 Settings、文件标签处于同一级。">
                <button
                  type="button"
                  onClick={() => openSpecialTab('workspace')}
                  className="rounded-md border border-white/10 px-3 py-1.5 text-[12px] text-foreground-muted transition-colors hover:bg-white/[0.07] hover:text-foreground"
                >
                  打开
                </button>
              </SettingsRow>
            </SettingsGroup>
          )}

          {active === 'capabilities' && (
            <SettingsGroup title="能力状态">
              <Capability label="API 方案管理" detail="DeepSeek / Kimi 方案由后端保存，前端只展示 key preview，不回显完整密钥。" />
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
