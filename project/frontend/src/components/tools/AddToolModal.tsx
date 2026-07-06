import { useState, useRef, useEffect } from 'react';
import { X, Plus } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { ToolDefinition, ToolCategoryType, ApprovalLevel, ToolCapability } from '@/types/tools';
import { useToolStore } from '@/stores/useToolStore';
import { generateId } from '@/lib/utils';

interface AddToolModalProps {
  open: boolean;
  onClose: () => void;
}

const CATEGORIES: { value: ToolCategoryType; label: string }[] = [
  { value: 'file_ops', label: 'File Operations' },
  { value: 'workspace', label: 'Workspace' },
  { value: 'web_search', label: 'Web Search' },
  { value: 'web_ops', label: 'Web' },
  { value: 'research', label: 'Research' },
  { value: 'visual_asset', label: 'Image Assets' },
  { value: 'browser', label: 'Browser Runtime' },
  { value: 'python_ops', label: 'Python' },
  { value: 'shell_ops', label: 'Shell' },
  { value: 'system', label: 'System' },
];

const APPROVAL_LEVELS: { value: ApprovalLevel; label: string }[] = [
  { value: 'auto', label: 'Auto' },
  { value: 'suggest', label: 'Suggest' },
  { value: 'required', label: 'Required' },
];

const CAPABILITIES: { value: ToolCapability; label: string }[] = [
  { value: 'read_only', label: 'Read Only' },
  { value: 'writes_files', label: 'Writes Files' },
  { value: 'requires_approval', label: 'Requires Approval' },
];

export function AddToolModal({ open, onClose }: AddToolModalProps) {
  const addTool = useToolStore((s) => s.addTool);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState<ToolCategoryType>('file_ops');
  const [approvalLevel, setApprovalLevel] = useState<ApprovalLevel>('suggest');
  const [capabilities, setCapabilities] = useState<ToolCapability[]>([]);
  const [schemaText, setSchemaText] = useState('{\n  "type": "object",\n  "properties": {}\n}');
  const [error, setError] = useState('');
  const [supportsParallel, setSupportsParallel] = useState(false);

  const nameInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setTimeout(() => nameInputRef.current?.focus(), 100);
    }
  }, [open]);

  useEffect(() => {
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    if (open) {
      window.addEventListener('keydown', handleEsc);
      return () => window.removeEventListener('keydown', handleEsc);
    }
  }, [open, onClose]);

  const toggleCapability = (cap: ToolCapability) => {
    setCapabilities((prev) =>
      prev.includes(cap) ? prev.filter((c) => c !== cap) : [...prev, cap]
    );
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError('');

    if (!name.trim()) {
      setError('Tool name is required');
      return;
    }
    if (!description.trim()) {
      setError('Description is required');
      return;
    }

    let schema: Record<string, unknown> = {};
    try {
      schema = JSON.parse(schemaText);
    } catch {
      setError('Invalid JSON Schema');
      return;
    }

    const existingTool = useToolStore.getState().getToolByName(name.trim());
    if (existingTool) {
      setError(`Tool "${name}" already exists`);
      return;
    }

    const newTool: ToolDefinition = {
      name: name.trim(),
      description: description.trim(),
      category,
      capabilities,
      approvalLevel,
      isEnabled: true,
      isReadOnly: capabilities.includes('read_only') && !capabilities.includes('writes_files'),
      supportsParallel,
      schema,
      useCount: 0,
    };

    addTool(newTool);
    resetForm();
    onClose();
  };

  const resetForm = () => {
    setName('');
    setDescription('');
    setCategory('file_ops');
    setApprovalLevel('suggest');
    setCapabilities([]);
    setSchemaText('{\n  "type": "object",\n  "properties": {}\n}');
    setError('');
    setSupportsParallel(false);
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      {/* Backdrop */}
      <div
        className="absolute inset-0 bg-black/60 backdrop-blur-sm"
        onClick={onClose}
      />

      {/* Modal */}
      <div className="relative flex max-h-[90vh] w-full max-w-lg mx-4 flex-col rounded-[14px] border border-white/[0.09] bg-[var(--v-bg)] shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-white/[0.07] px-5 py-4">
          <h2 className="text-[15px] font-semibold text-foreground">添加新工具</h2>
          <button
            onClick={onClose}
            className="rounded-md p-1.5 text-foreground-muted transition-colors hover:bg-white/[0.06] hover:text-foreground"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="flex-1 space-y-4 overflow-y-auto p-5">
          {error && (
            <div className="rounded-md border border-error/30 bg-error/10 px-3 py-2 text-[11.5px] text-error">
              {error}
            </div>
          )}

          {/* Name */}
          <div>
            <label className="mb-1.5 block font-mono-code text-[9.5px] tracking-[1.5px] text-foreground-subtle">工具名称</label>
            <input
              ref={nameInputRef}
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. my_custom_tool"
              className="w-full rounded-[9px] border border-white/10 bg-white/[0.05] px-3 py-2 text-[12.5px] text-foreground outline-none transition-colors placeholder:text-foreground-subtle focus:border-primary/65"
            />
          </div>

          {/* Description */}
          <div>
            <label className="mb-1.5 block font-mono-code text-[9.5px] tracking-[1.5px] text-foreground-subtle">描述</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What does this tool do?"
              className="w-full rounded-[9px] border border-white/10 bg-white/[0.05] px-3 py-2 text-[12.5px] text-foreground outline-none transition-colors placeholder:text-foreground-subtle focus:border-primary/65"
            />
          </div>

          {/* Category */}
          <div>
            <label className="mb-1.5 block font-mono-code text-[9.5px] tracking-[1.5px] text-foreground-subtle">分类</label>
            <div className="grid grid-cols-2 gap-2">
              {CATEGORIES.map((cat) => (
                <button
                  key={cat.value}
                  type="button"
                  onClick={() => setCategory(cat.value)}
                  className={cn(
                    'rounded-[9px] border px-3 py-2 text-left text-[11.5px] transition-colors',
                    category === cat.value
                      ? 'border-primary/40 bg-primary/[0.08] text-primary'
                      : 'border-white/10 bg-transparent text-foreground-muted hover:border-primary/30 hover:text-foreground'
                  )}
                >
                  {cat.label}
                </button>
              ))}
            </div>
          </div>

          {/* Approval Level */}
          <div>
            <label className="mb-1.5 block font-mono-code text-[9.5px] tracking-[1.5px] text-foreground-subtle">审批级别</label>
            <div className="flex gap-2">
              {APPROVAL_LEVELS.map((level) => (
                <button
                  key={level.value}
                  type="button"
                  onClick={() => setApprovalLevel(level.value)}
                  className={cn(
                    'flex-1 rounded-[9px] border px-3 py-2 text-[11.5px] transition-colors',
                    approvalLevel === level.value
                      ? level.value === 'auto'
                        ? 'border-success/40 bg-success/10 text-success'
                        : level.value === 'suggest'
                          ? 'border-warning/40 bg-warning/10 text-warning'
                          : 'border-error/40 bg-error/10 text-error'
                      : 'border-white/10 bg-transparent text-foreground-muted hover:border-primary/30 hover:text-foreground'
                  )}
                >
                  {level.label}
                </button>
              ))}
            </div>
          </div>

          {/* Capabilities */}
          <div>
            <label className="mb-1.5 block font-mono-code text-[9.5px] tracking-[1.5px] text-foreground-subtle">能力</label>
            <div className="flex flex-wrap gap-2">
              {CAPABILITIES.map((cap) => (
                <button
                  key={cap.value}
                  type="button"
                  onClick={() => toggleCapability(cap.value)}
                  className={cn(
                    'rounded-[9px] border px-3 py-1.5 text-[11.5px] transition-colors',
                    capabilities.includes(cap.value)
                      ? 'border-primary/40 bg-primary/[0.08] text-primary'
                      : 'border-white/10 bg-transparent text-foreground-muted hover:border-primary/30'
                  )}
                >
                  {cap.label}
                </button>
              ))}
            </div>
          </div>

          {/* Supports Parallel */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setSupportsParallel(!supportsParallel)}
              className={cn(
                'flex h-4 w-4 items-center justify-center rounded border transition-colors',
                supportsParallel
                  ? 'border-primary bg-primary'
                  : 'border-white/20 bg-transparent'
              )}
            >
              {supportsParallel && (
                <svg className="h-3 w-3 text-[#241708]" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                </svg>
              )}
            </button>
            <span className="text-[11.5px] text-foreground-muted">支持并行执行</span>
          </div>

          {/* Schema */}
          <div>
            <label className="mb-1.5 block font-mono-code text-[9.5px] tracking-[1.5px] text-foreground-subtle">JSON Schema</label>
            <textarea
              value={schemaText}
              onChange={(e) => setSchemaText(e.target.value)}
              rows={6}
              className="w-full resize-none rounded-[9px] border border-white/10 bg-[var(--v-panel)] px-3 py-2 font-mono-code text-[11px] text-foreground-muted outline-none transition-colors focus:border-primary/65"
            />
          </div>
        </form>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 border-t border-white/[0.07] px-5 py-4">
          <button
            type="button"
            onClick={onClose}
            className="h-9 rounded-[9px] border border-white/[0.16] px-3.5 text-[12px] text-foreground-muted transition-colors hover:border-primary/40 hover:text-foreground"
          >
            取消
          </button>
          <button
            onClick={handleSubmit}
            className="flex h-9 items-center gap-1.5 rounded-[9px] bg-primary px-4 text-[12px] font-semibold text-[#241708] transition-colors hover:bg-primary-hover"
          >
            <Plus className="w-3.5 h-3.5" />
            添加工具
          </button>
        </div>
      </div>
    </div>
  );
}
