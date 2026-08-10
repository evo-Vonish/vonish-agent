import {
  BrainCircuit,
  CheckCircle2,
  ChevronRight,
  FolderOpen,
  MessageCircleMore,
  Sparkles,
} from 'lucide-react';
import { Logo } from '@/components/layout/Logo';
import { cn } from '@/lib/utils';

interface MemoryConsoleStageProps {
  className?: string;
  poster?: boolean;
}

/**
 * A real DOM miniature of the AChat console. Marketing captures therefore
 * stay faithful to the shipped UI and remain crisp at every resolution.
 */
export function MemoryConsoleStage({ className, poster = false }: MemoryConsoleStageProps) {
  return (
    <div
      className={cn('relative [perspective:1200px]', className)}
      aria-label="AChat 跨会话记忆控制台演示"
    >
      <div
        className={cn(
          'relative mx-auto overflow-hidden rounded-[22px] border border-white/[0.14] bg-[#111215] shadow-[0_30px_90px_rgba(0,0,0,0.62),0_0_55px_rgba(227,164,85,0.08)] [transform-style:preserve-3d]',
          poster
            ? 'h-[420px] w-[620px] [transform:rotateX(3deg)_rotateY(-7deg)_rotateZ(-1.4deg)]'
            : 'h-[230px] w-[390px] max-w-full [transform:rotateX(4deg)_rotateY(-8deg)_rotateZ(-1.8deg)] sm:h-[248px] sm:w-[430px]',
        )}
      >
        <div className="pointer-events-none absolute inset-0 z-30 bg-[linear-gradient(118deg,rgba(255,255,255,0.10),transparent_19%,transparent_68%,rgba(227,164,85,0.06))]" />
        <div className="grid h-full grid-cols-[76px_minmax(0,1fr)]">
          <aside className="border-r border-white/[0.07] bg-[#191a1d] px-2.5 py-3">
            <div className="mb-4 flex items-center gap-1.5 px-1 text-[8px] font-semibold tracking-[0.12em] text-[#eae5da]">
              <Logo size={13} />
              AChat
            </div>
            <div className="space-y-1.5 text-[7px] text-[#817b70]">
              <div className="flex items-center gap-1.5 rounded-md bg-white/[0.055] px-1.5 py-1.5 text-[#eae5da]">
                <MessageCircleMore className="h-2.5 w-2.5 text-[#e3a455]" /> 对话
              </div>
              <div className="flex items-center gap-1.5 px-1.5 py-1.5">
                <FolderOpen className="h-2.5 w-2.5" /> 工作区
              </div>
              <div className="flex items-center gap-1.5 px-1.5 py-1.5">
                <BrainCircuit className="h-2.5 w-2.5" /> 记忆
              </div>
            </div>
            <div className="mt-5 border-t border-white/[0.06] pt-2.5 text-[6.5px] leading-4 text-[#817b70]">
              今天
              <div className="mt-1 truncate text-[#b9b3a6]">继续 Context OS</div>
              <div className="truncate text-[#817b70]">跨会话验证</div>
            </div>
          </aside>

          <div className="min-w-0 bg-[radial-gradient(circle_at_75%_10%,rgba(227,164,85,0.06),transparent_36%)]">
            <header className="flex h-9 items-center justify-between border-b border-white/[0.065] px-3.5">
              <div className="min-w-0">
                <div className="truncate text-[8px] font-medium text-[#eae5da]">Context OS · 继续昨天的工作</div>
                <div className="text-[6px] text-[#817b70]">项目已连接 · VonishAgent</div>
              </div>
              <div className="flex items-center gap-1 rounded-full border border-[#e3a455]/25 bg-[#e3a455]/10 px-2 py-1 text-[6px] text-[#e3a455]">
                <span className="h-1 w-1 rounded-full bg-[#56f28c]" /> 长期记忆在线
              </div>
            </header>

            <main className="space-y-2.5 px-4 py-3">
              <div className="ml-auto max-w-[76%] rounded-xl rounded-br-sm bg-[#2a2926] px-3 py-2 text-[7px] leading-[1.55] text-[#eae5da] shadow-sm">
                继续昨天的记忆系统测试，把工作区也带上。
              </div>

              <div className="max-w-[88%] text-[7px] leading-[1.55] text-[#b9b3a6]">
                <div className="mb-1.5 flex items-center gap-1.5 text-[6px] font-medium tracking-[0.08em] text-[#e3a455]">
                  <Sparkles className="h-2.5 w-2.5" /> ACHAT
                </div>
                我记得：你正在构建分层长期记忆，并要求验证跨会话与长任务连续性。我已经重新绑定
                <span className="mx-1 rounded bg-white/[0.06] px-1 py-0.5 font-mono text-[6px] text-[#eae5da]">VonishAgent</span>
                工作区，接着上次进度继续。
              </div>

              <div className="grid grid-cols-3 gap-1.5">
                <div className="rounded-lg border border-white/[0.07] bg-white/[0.025] p-2">
                  <div className="flex items-center gap-1 text-[6px] text-[#817b70]"><BrainCircuit className="h-2 w-2" /> 跨会话</div>
                  <div className="mt-1 flex items-center gap-1 text-[6.5px] text-[#56f28c]"><CheckCircle2 className="h-2 w-2" /> 已召回</div>
                </div>
                <div className="rounded-lg border border-white/[0.07] bg-white/[0.025] p-2">
                  <div className="flex items-center gap-1 text-[6px] text-[#817b70]"><FolderOpen className="h-2 w-2" /> 工作区</div>
                  <div className="mt-1 truncate text-[6.5px] text-[#eae5da]">VonishAgent</div>
                </div>
                <div className="rounded-lg border border-white/[0.07] bg-white/[0.025] p-2">
                  <div className="text-[6px] text-[#817b70]">长任务</div>
                  <div className="mt-1 flex items-center gap-1 text-[6.5px] text-[#e3a455]">继续执行 <ChevronRight className="h-2 w-2" /></div>
                </div>
              </div>
            </main>
          </div>
        </div>
      </div>

      <div className={cn(
        'absolute z-40 rounded-xl border border-white/[0.12] bg-[#202126]/90 shadow-[0_14px_40px_rgba(0,0,0,0.45)] backdrop-blur-xl',
        poster ? '-right-2 top-9 px-4 py-3' : '-right-1 top-2 px-2.5 py-2 sm:-right-5',
      )}>
        <div className="text-[6px] tracking-[0.12em] text-[#817b70]">主动记起</div>
        <div className={cn('mt-1 font-medium text-[#eae5da]', poster ? 'text-[12px]' : 'text-[7px]')}>偏好 · 简洁、具体、有证据</div>
      </div>

      <div className={cn(
        'absolute z-40 rounded-xl border border-[#e3a455]/25 bg-[#211d17]/95 shadow-[0_18px_48px_rgba(0,0,0,0.52),0_0_26px_rgba(227,164,85,0.08)] backdrop-blur-xl',
        poster ? '-bottom-6 left-16 px-4 py-3' : '-bottom-2 left-2 px-2.5 py-2 sm:-bottom-4 sm:left-5',
      )}>
        <div className="flex items-center gap-1.5 text-[#e3a455]">
          <Sparkles className={poster ? 'h-3 w-3' : 'h-2.5 w-2.5'} />
          <span className={poster ? 'text-[11px]' : 'text-[7px]'}>昨天的上下文，今天接着用</span>
        </div>
      </div>
    </div>
  );
}

export function MemoryConsoleHero({ greeting }: { greeting: string }) {
  return (
    <section className="relative w-full max-w-[790px] rounded-[28px] border border-white/[0.075] bg-[linear-gradient(135deg,#1d1e22,#111214_62%)] px-5 py-5 shadow-[0_24px_80px_rgba(0,0,0,0.24)] sm:px-7 sm:py-7">
      <div className="pointer-events-none absolute inset-0 overflow-hidden rounded-[28px]">
        <div className="absolute -left-16 -top-24 h-64 w-64 rounded-full bg-[#e3a455]/[0.055] blur-3xl" />
        <div className="absolute -bottom-24 right-8 h-56 w-56 rounded-full bg-[#6d5dfc]/[0.045] blur-3xl" />
      </div>
      <div className="relative grid items-center gap-5 sm:grid-cols-[0.82fr_1.18fr] sm:gap-4">
        <div className="z-10 max-w-[330px]">
          <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.18em] text-[#e3a455]">{greeting}</p>
          <h1
            className="text-[30px] font-medium leading-[1.08] tracking-[-0.04em] text-[#eae5da] sm:text-[34px]"
            style={{ fontFamily: 'var(--font-title)' }}
          >
            你的AChat
            <br />
            越来越懂你
          </h1>
          <p className="mt-3 max-w-[270px] text-[12px] leading-5 text-[#b9b3a6]">
            每一次对话都成为下一次理解。跨会话记忆、项目上下文与长任务进度，自动接续。
          </p>
        </div>
        <MemoryConsoleStage className="z-10 -mr-2 py-2 sm:-mr-9" />
      </div>
    </section>
  );
}

export function MemoryCampaignPoster() {
  return (
    <main className="relative flex h-screen min-h-[720px] w-screen flex-col overflow-hidden bg-[#0f1012] px-[6vw] py-[5vh] text-[#eae5da]">
      <div className="pointer-events-none absolute -left-[12vw] -top-[20vh] h-[65vh] w-[65vh] rounded-full bg-[#e3a455]/[0.07] blur-[120px]" />
      <div className="pointer-events-none absolute -bottom-[25vh] right-[-8vw] h-[75vh] w-[75vh] rounded-full bg-[#6655ff]/[0.055] blur-[140px]" />

      <header className="relative z-10 flex items-center justify-between">
        <div className="flex items-center gap-3 text-[18px] font-semibold tracking-[0.08em]">
          <Logo size={30} /> AChat
        </div>
        <div className="rounded-full border border-white/[0.1] px-4 py-2 text-[12px] tracking-[0.12em] text-[#b9b3a6]">CONTEXT OS</div>
      </header>

      <section className="relative z-10 grid flex-1 grid-cols-[0.92fr_1.08fr] items-center gap-[2.5vw]">
        <div>
          <p className="mb-4 text-[13px] font-semibold uppercase tracking-[0.22em] text-[#e3a455]">记忆，不只是保存</p>
          <h1 className="text-[clamp(48px,5.1vw,68px)] font-medium leading-[0.98] tracking-[-0.055em]" style={{ fontFamily: 'var(--font-title)' }}>
            <span className="whitespace-nowrap">你的 AChat</span>
            <br />
            <span className="whitespace-nowrap">越来越懂你</span>
          </h1>
          <p className="mt-6 max-w-[500px] text-[17px] leading-7 text-[#b9b3a6]">
            跨过会话，接住长任务，也记得你真正依赖的工作方式。
          </p>
        </div>

        <MemoryConsoleStage poster className="w-[650px] max-w-[52vw]" />
      </section>

      <footer className="relative z-10 mt-auto flex items-end justify-between border-t border-white/[0.08] pt-5 text-[13px] text-[#817b70]">
        <span>让每一次对话，沉淀成下一次理解。</span>
        <span className="font-mono text-[#e3a455]">app.vonish.dev</span>
      </footer>
    </main>
  );
}

export function MemoryCampaignDetail() {
  return (
    <main className="relative flex h-screen min-h-[720px] w-screen items-center overflow-hidden bg-[#101113] px-[7vw] text-[#eae5da]">
      <div className="pointer-events-none absolute left-[22vw] top-[4vh] h-[70vh] w-[70vh] rounded-full bg-[#e3a455]/[0.055] blur-[120px]" />
      <div className="relative z-10 grid w-full grid-cols-[0.72fr_1.28fr] items-center gap-[3vw]">
        <section>
          <div className="mb-8 flex items-center gap-3 text-[16px] font-semibold tracking-[0.08em]">
            <Logo size={28} /> AChat
          </div>
          <p className="mb-3 text-[12px] font-semibold uppercase tracking-[0.22em] text-[#e3a455]">LONG TASK MEMORY</p>
          <h1 className="text-[clamp(48px,5.2vw,70px)] font-medium leading-[1.02] tracking-[-0.05em]" style={{ fontFamily: 'var(--font-title)' }}>
            昨天没做完的，
            <br />
            今天接着做。
          </h1>
          <p className="mt-6 max-w-[450px] text-[17px] leading-7 text-[#b9b3a6]">
            AChat 记住目标、工作区与下一步。换一个会话，也不用从头解释。
          </p>
          <div className="mt-8 flex flex-wrap gap-2 text-[11px] text-[#b9b3a6]">
            {['跨会话召回', '项目自动绑定', '长任务接续'].map((item) => (
              <span key={item} className="rounded-full border border-white/[0.09] bg-white/[0.025] px-3 py-1.5">{item}</span>
            ))}
          </div>
        </section>

        <MemoryConsoleStage poster className="w-[690px] max-w-[55vw]" />
      </div>
      <div className="absolute bottom-[5vh] left-[7vw] right-[7vw] flex justify-between border-t border-white/[0.07] pt-4 text-[12px] text-[#817b70]">
        <span>把上下文留给理解，而不是重复。</span>
        <span className="font-mono text-[#e3a455]">AChat · Context OS</span>
      </div>
    </main>
  );
}
