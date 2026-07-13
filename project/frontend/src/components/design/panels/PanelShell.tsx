/** Shared chrome for the right-hand context panels (comment/tweaks/edit). */
export function PanelShell({
  title,
  badge,
  children,
}: {
  title: string;
  badge?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flex h-full w-72 flex-shrink-0 flex-col border-l border-border bg-surface">
      <div className="flex h-12 flex-shrink-0 items-center justify-between border-b border-border px-4">
        <span className="text-sm font-medium text-foreground">{title}</span>
        {badge}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
    </div>
  );
}
