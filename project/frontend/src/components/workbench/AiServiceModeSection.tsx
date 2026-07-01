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
}: {
  selected: boolean;
  disabled?: boolean;
  onClick: () => void;
  icon: ReactNode;
  title: string;
  subtitle: string;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={cn(
        'flex-1 rounded-md border px-4 py-3 text-left transition-colors',
        selected
          ? 'border-[#8FF6D2]/40 bg-[#8FF6D2]/[0.06]'
          : 'border-white/[0.09] bg-[#1b1b1b] hover:bg-white/[0.04]',
        disabled && 'cursor-not-allowed opacity-50',
      )}
    >
      <div className="flex items-center gap-2">
        <span className={cn('text-foreground-muted', selected && 'text-[#8fbf98]')}>{icon}</span>
        <span className="text-[13px] font-semibold text-foreground">{title}</span>
        <span
          className={cn(
            'ml-auto h-3.5 w-3.5 rounded-full border',
            selected ? 'border-[#8FF6D2] bg-[#8FF6D2]' : 'border-white/20',
          )}
        />
      </div>
      <p className="mt-1.5 text-[12px] leading-5 text-foreground-muted">{subtitle}</p>
    </button>
  );
}

function StatusRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-center justify-between border-b border-white/[0.07] px-3 py-2 last:border-b-0">
      <span className="text-[12px] text-foreground-muted">{label}</span>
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

  return (
    <section className="space-y-3">
      <div>
        <h2 className="text-[15px] font-semibold text-foreground">AI 服务模式</h2>
        <p className="mt-0.5 text-[12px] leading-5 text-foreground-muted">
          Official 通过 Vonish 官方网关调用模型，客户端只保存临时令牌、不保存厂商 API Key；Custom API 使用你自己的 provider 配置。
        </p>
      </div>

      <div className="flex gap-3">
        <ModeCard
          selected={mode === 'official'}
          disabled={loading || saving || !officialAvailable}
          onClick={() => select('official')}
          icon={<ShieldCheck className="h-4 w-4" />}
          title="Official"
          subtitle="官方网关托管，密钥不下发到本地。推荐。"
        />
        <ModeCard
          selected={mode === 'custom'}
          disabled={loading || saving}
          onClick={() => select('custom')}
          icon={<KeyRound className="h-4 w-4" />}
          title="Custom API"
          subtitle="使用你自己的 Provider / API Base / API Key / Model。"
        />
      </div>

      {mode === 'official' ? (
        <div className="overflow-hidden rounded-md border border-white/[0.09] bg-[#202020]">
          <div className="flex items-center gap-2 border-b border-white/[0.07] px-3 py-2">
            <span className="text-[13px] font-medium text-foreground">官方网关</span>
            <span className="rounded bg-warning/10 px-1.5 py-0.5 text-[10px] font-medium text-warning">
              内测占位数据
            </span>
            <button
              type="button"
              onClick={checkConnection}
              disabled={check === 'checking'}
              className="ml-auto flex items-center gap-1.5 rounded-md border border-white/10 px-2.5 py-1 text-[12px] text-foreground-muted transition-colors hover:bg-white/[0.07] hover:text-foreground disabled:opacity-50"
            >
              {check === 'checking' && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              检查连接
            </button>
          </div>

          <StatusRow
            label="服务状态"
            value={
              <span className={status?.status === 'online' ? 'text-[#8fbf98]' : 'text-foreground-muted'}>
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
                'px-3 py-2 text-[12px]',
                check === 'ok' ? 'text-[#8fbf98]' : 'text-error',
              )}
            >
              {checkMsg}
            </div>
          )}
          <p className="border-t border-white/[0.07] px-3 py-2 text-[11px] leading-5 text-foreground-subtle">
            额度、限速与日成本上限当前为内测占位数据（后端 mock），接入真实网关后将替换为实时用量。
          </p>
        </div>
      ) : (
        <div className="overflow-hidden rounded-md border border-white/[0.09] bg-[#202020]">
          <div className="min-h-[440px]">{customPanel}</div>
        </div>
      )}
    </section>
  );
}
