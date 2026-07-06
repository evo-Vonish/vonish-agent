import {
  FileSpreadsheet,
  FileText,
  ImagePlus,
  Microscope,
  MousePointerClick,
  Presentation,
  ScanSearch,
  type LucideIcon,
} from 'lucide-react';

// Modes offered in the composer "mode drawer". `id` MUST match a backend
// mode_registry mode id (research / deck / ...) so the backend can load it.
// Deliberately NOT offered here: `git` (developer-facing, the model loads it
// itself when needed) and `recall` (auto-loads on long conversations).
export interface ComposerMode {
  id: string;
  name: string;
  en: string;
  description: string;
  icon: LucideIcon;
  group: string;
}

export const COMPOSER_MODE_GROUPS = ['交付物', '信息获取', '素材'] as const;

export const COMPOSER_MODES: ComposerMode[] = [
  // ── 交付物 ──────────────────────────────────────────────────────────────
  {
    id: 'deck',
    name: 'AI PPT',
    en: 'Presentations',
    description: '用 PPT 引擎生成 / 编辑 / 审阅 .pptx 演示文稿(主题 + 版式 + 校验)。',
    icon: Presentation,
    group: '交付物',
  },
  {
    id: 'doc',
    name: '文档报告',
    en: 'Documents',
    description: 'DOCX 引擎生成排版完整的 Word 报告 / 公文(封面、目录、三线表、中西文字体)。',
    icon: FileText,
    group: '交付物',
  },
  {
    id: 'sheet',
    name: '数据表格',
    en: 'Spreadsheets',
    description: 'XLSX 引擎生成带真实 Excel 公式的表格,自动校验公式错误并修复。',
    icon: FileSpreadsheet,
    group: '交付物',
  },
  // ── 信息获取 ────────────────────────────────────────────────────────────
  {
    id: 'research',
    name: '深度研究',
    en: 'Research',
    description: '多源检索、抓取证据、去重,产出带引用的研究结论或报告。',
    icon: Microscope,
    group: '信息获取',
  },
  {
    id: 'scrape',
    name: '网页采集',
    en: 'Web scraping',
    description: '结构化抓取网页:CSS/XPath 字段提取、阅读模式、反爬与 JS 渲染兜底。',
    icon: ScanSearch,
    group: '信息获取',
  },
  {
    id: 'browser',
    name: '浏览器操作',
    en: 'Browser',
    description: '驱动真实浏览器:打开页面、点击输入、登录交互、截图与 DOM 检查。',
    icon: MousePointerClick,
    group: '信息获取',
  },
  // ── 素材 ────────────────────────────────────────────────────────────────
  {
    id: 'visual',
    name: '图片素材',
    en: 'Visual assets',
    description: '为交付物找图:本地优先搜索、许可检查、下载与裁剪处理。',
    icon: ImagePlus,
    group: '素材',
  },
];

export const COMPOSER_MODE_MAP: Record<string, ComposerMode> = Object.fromEntries(
  COMPOSER_MODES.map((mode) => [mode.id, mode]),
);
