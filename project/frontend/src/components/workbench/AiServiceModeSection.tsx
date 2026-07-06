import type { ReactNode } from 'react';
import { useEffect, useState } from 'react';
import { KeyRound, Loader2, ShieldCheck } from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  getAiSettings,
  getOfficialStatus,
  requestOfficialToken,
  setAiMode,
  type AiServiceMode,
  type OfficialStatus,
} from '@/services/aiSettings';

type CheckState = 'idle' | 'checking' | 'ok' | 'fail';

function fmtTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n % 1_000_000 === 0 ? 0 : 1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(0)}K`;
  return String(n);
}

function fmtCents(c: number): string {
  return `$${(c / 100).toFixed(2)}`;
}

function ModeCard({
  selected,
  disabled,
  onClick,
  icon,
  title,
  subtitle,
  badge,
}: {
  selected: boolean;
  disabled?: boolean;
  onClick: () => void;
  icon: ReactNode;
  title: string;
  subtitle: string;
  badge?: ReactNode;
}) {
  return (
    <label
      className={cn(
        'flex flex-1 cursor-pointer items-start gap-[11px] rounded-[10px] border p-3 text-left transition-colors',
        selected
          ? 'border-primary/40 bg-primary/[0.07]'
          : 'border-white/10 hover:bg-white/[0.03]',
        disabled && 'cursor-not-allowed opacity-50',
      )}
      onClick={() => {
        if (!disabled) onClick();
      }}
    >
      <span
        className={cn(
          'relative mt-[1px] h-[15px] w-[15px] shrink-0 rounded-full border-[1.5px]',
          selected ? 'border-primary' : 'border-white/35',
        )}
      >
        {selected && <span className="absolute inset-[3px] rounded-full bg-primary" />}
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2">
          <span className={cn('shrink-0', selected ? 'text-primary' : 'text-foreground-muted')}>{icon}</span>
          <span className={cn('text-[12.5px] font-semibold', selected ? 'text-foreground' : 'text-foreground-muted')}>{title}</span>
          {badge}
        </span>
        <span className="mt-1 block text-[11px] leading-[1.6] text-foreground-subtle">{subtitle}</span>
      </span>
    </label>
  );
}

function StatusRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-center justify-between border-b border-white/[0.055] px-3 py-2 last:border-b-0">
      <span className="text-[11.5px] text-foreground-muted">{label}</span>
      <span className="font-mono-code text-[12px] text-foreground">{value}</span>
    </div>
  );
}

export function AiServiceModeSection({ customPanel }: { customPanel: ReactNode }) {
  const [mode, setMode] = useState<AiServiceMode>('official');
  const [officialAvailable, setOfficialAvailable] = useState(true);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<OfficialStatus | null>(null);
  const [check, setCheck] = useState<CheckState>('idle');
  const [checkMsg, setCheckMsg] = useState('');

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const s = await getAiSettings();
        if (!alive) return;
        setMode(s.mode);
        setOfficialAvailable(s.official_available);
        if (s.mode === 'official') {
          const st = await getOfficialStatus().catch(() => null);
          if (alive) setStatus(st);
        }
      } catch {
        /* keep default */
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  async function select(next: AiServiceMode) {
    if (next === mode || saving) return;
    const prev = mode;
    setMode(next); // optimistic
    setSaving(true);
    setCheck('idle');
    setCheckMsg('');
    try {
      await setAiMode(next);
      if (next === 'official' && !status) {
        setStatus(await getOfficialStatus().catch(() => null));
      }
    } catch {
      setMode(prev); // revert on failure
    } finally {
      setSaving(false);
    }
  }

  async function checkConnection() {
    setCheck('checking');
    setCheckMsg('');
    try {
      await requestOfficialToken();
      setStatus(await getOfficialStatus().catch(() => status));
      setCheck('ok');
      setCheckMsg('已签发临时网关令牌（网关服务为内测占位）。');
    } catch (e) {
      setCheck('fail');
      setCheckMsg(e instanceof Error ? e.message : '连接检查失败');
    }
  }

  // Real gateway data reports limits_mocked=false; mock (or unloaded) is treated as placeholder.
  const mocked = status?.limits_mocked !== false;

  return (
    <section className="space-y-3">
      <div>
        <h2 className="text-[15px] font-semibold text-foreground">AI 服务模式</h2>
        <p className="mt-0.5 text-[12px] leading-5 text-foreground-subtle">
          Official 通过 Vonish 官方网关调用模型，客户端只保存临时令牌、不保存厂商 API Key；Custom API 使用你自己的 provider 配置。
        </p>
      </div>

      {saving && (
        <div className="flex items-center gap-[9px] rounded-md bg-white/[0.03] px-3.5 py-2.5">
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-primary" />
          <span className="text-[11.5px] text-foreground-muted">正在切换服务模式，请稍候…</span>
        </div>
      )}

      <div className="flex gap-3">
        <ModeCard
          selected={mode === 'official'}
          disabled={loading || saving || !officialAvailable}
          onClick={() => select('official')}
          icon={<ShieldCheck className="h-4 w-4" />}
          title="官方网关"
          subtitle="按量计费，走 Vonish 托管额度，无需自备密钥。"
          badge={mode === 'official' && <span className="ml-1 rounded-full border border-primary/40 bg-primary/[0.08] px-2 py-[1px] font-mono-code text-[9.5px] text-primary">当前</span>}
        />
        <ModeCard
          selected={mode === 'custom'}
          disabled={loading || saving}
          onClick={() => select('custom')}
          icon={<KeyRound className="h-4 w-4" />}
          title="自备密钥"
          subtitle="使用你自己的 Provider / API Base / API Key / Model，成本自理。"
        />
      </div>

      {mode === 'official' ? (
        <div className="overflow-hidden rounded-[11px] border border-border bg-white/[0.02]">
          <div className="flex items-center gap-2 border-b border-white/[0.055] px-3.5 py-2.5">
            <span className="text-[12.5px] font-medium text-foreground">官方网关</span>
            {mocked ? (
              <span className="rounded-full border border-warning/40 bg-warning/[0.08] px-2 py-[3px] font-mono-code text-[9.5px] text-warning">
                内测占位数据
              </span>
            ) : (
              <span className="rounded-full border border-primary/40 bg-primary/[0.08] px-2 py-[3px] font-mono-code text-[9.5px] text-primary">
                实时用量{status?.meter_backend ? ` · ${status.meter_backend}` : ''}
              </span>
            )}
            <button
              type="button"
              onClick={checkConnection}
              disabled={check === 'checking'}
              className="ml-auto flex h-[30px] items-center gap-1.5 rounded-md border border-white/[0.16] px-[11px] text-[11px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-foreground disabled:opacity-50"
            >
              {check === 'checking' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              检查连接
            </button>
          </div>

          <StatusRow
            label="服务状态"
            value={
              <span className={status?.status === 'online' ? 'text-primary' : 'text-foreground-muted'}>
                {loading ? '…' : status?.status ?? 'unknown'}
              </span>
            }
          />
          <StatusRow
            label="今日额度 (tokens)"
            value={status ? `${fmtTokens(status.daily_used_tokens)} / ${fmtTokens(status.daily_limit_tokens)}` : '—'}
          />
          <StatusRow
            label="每分钟限速"
            value={status ? `${status.rate_limit_per_minute} req/min` : '—'}
          />
          <StatusRow
            label="日成本上限"
            value={status ? `${fmtCents(status.daily_cost_used_cents)} / ${fmtCents(status.daily_cost_limit_cents)}` : '—'}
          />

          {check !== 'idle' && check !== 'checking' && (
            <div
              className={cn(
                'border-t border-white/[0.055] px-3.5 py-2.5 text-[11.5px]',
                check === 'ok' ? 'text-primary' : 'text-error',
              )}
            >
              {check === 'fail' && '↻ '}
              {checkMsg}
            </div>
          )}
          {mocked && (
            <p className="border-t border-white/[0.055] px-3.5 py-2.5 text-[11px] leading-[1.6] text-foreground-subtle">
              额度、限速与日成本上限当前为内测占位数据（官方网关未接入或不可达），接入后将显示实时用量。
            </p>
          )}
        </div>
      ) : (
        <div className="overflow-hidden rounded-[11px] border border-border bg-white/[0.02]">
          <div className="min-h-[440px]">{customPanel}</div>
        </div>
      )}
    </section>
  );
}
