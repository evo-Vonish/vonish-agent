export interface ConfirmCloseDialogProps {
  fileName: string;
  onSave: () => void;
  onDiscard: () => void;
  onCancel: () => void;
}

/** "Save / Don't Save / Cancel" prompt shown when closing a tab with unsaved edits. */
export function ConfirmCloseDialog({ fileName, onSave, onDiscard, onCancel }: ConfirmCloseDialogProps) {
  return (
    <div
      className="absolute inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm"
      onClick={onCancel}
    >
      <div
        className="w-[min(320px,calc(100vw-24px))] rounded-xl border border-white/[0.14] bg-surface p-4 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="text-[13px] font-semibold text-foreground">是否保存更改？</div>
        <div className="mt-1.5 text-[12px] leading-5 text-foreground-muted">
          文件 <span className="font-mono-code text-foreground">{fileName}</span> 有未保存的更改。如果不保存，更改将会丢失。
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <button onClick={onCancel} className="min-h-10 rounded-md px-3 py-1.5 text-[12px] text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground sm:min-h-0">
            取消
          </button>
          <button onClick={onDiscard} className="min-h-10 rounded-md px-3 py-1.5 text-[12px] text-error transition-colors hover:bg-error/10 sm:min-h-0">
            不保存
          </button>
          <button onClick={onSave} className="min-h-10 rounded-md bg-primary px-3 py-1.5 text-[12px] font-semibold text-background transition-colors hover:bg-primary-hover sm:min-h-0">
            保存
          </button>
        </div>
      </div>
    </div>
  );
}
