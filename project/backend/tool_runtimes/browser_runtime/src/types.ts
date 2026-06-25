/**
 * @fileoverview VonishAgent Browser Runtime — 核心类型定义
 *
 * 定义所有模块共享的数据模型和类型接口。
 * 与 SPEC.md 中的类型定义保持一致。
 *
 * @module types
 */

// ============================================================
// 会话相关类型
// ============================================================

/**
 * Session 配置
 * @interface SessionConfig
 */
export interface SessionConfig {
  /** 会话唯一标识 */
  sessionId: string;
  /** 是否无头模式 */
  headless: boolean;
  /** 视口尺寸 */
  viewport: { width: number; height: number };
  /** 自定义 User-Agent */
  userAgent?: string;
  /** 语言区域 */
  locale?: string;
  /** 时区 */
  timezone?: string;
  /** 是否使用持久化上下文 */
  persistentContext?: boolean;
  /** 存储状态路径 */
  storageStatePath?: string;
}

// ============================================================
// 元素相关类型
// ============================================================

/**
 * 元素定位目标
 * @interface ElementTarget
 */
export interface ElementTarget {
  /** 定位方式 */
  kind: 'element_id' | 'role' | 'text' | 'selector' | 'coordinate' | 'a11y_ref';
  /** 元素 ID */
  id?: string;
  /** ARIA Role */
  role?: string;
  /** ARIA Name */
  name?: string;
  /** 文本内容 */
  text?: string;
  /** CSS 选择器 */
  selector?: string;
  /** X 坐标 */
  x?: number;
  /** Y 坐标 */
  y?: number;
  /** iframe 标识（如 frame_0），用于在指定 iframe 中定位元素 */
  frameId?: string;
}

/**
 * 可交互元素
 * @interface InteractiveElement
 */
export interface InteractiveElement {
  /** 元素唯一 ID（稳定哈希格式，如 e_8f3a21） */
  id: string;
  /** 内部序号索引（用于内部定位，如 1, 2, 3） */
  internalIndex: number;
  /** ARIA Role */
  role: string;
  /** 可访问名称 */
  name?: string;
  /** 文本内容 */
  text?: string;
  /** HTML 标签名（a, button, input...） */
  tag?: string;
  /** CSS 选择器提示（如 a[href='...']） */
  selectorHint?: string;
  /** XPath 提示（如 //a[text()='Learn more']） */
  xpathHint?: string;
  /** 占位文本 */
  placeholder?: string;
  /** 当前值 */
  value?: string;
  /** 包围盒 [x, y, width, height] */
  bbox: [number, number, number, number];
  /** 是否可见 */
  visible: boolean;
  /** 是否可用 */
  enabled: boolean;
  /** 是否选中（checkbox/radio） */
  checked?: boolean;
  /** 是否选中（select/option） */
  selected?: boolean;
  /** 子元素 ID 列表 */
  children?: string[];
  /** iframe 标识（如 frame_0） */
  frameId?: string;
  /** iframe 的 URL */
  frameUrl?: string;
  /** iframe 的 name 属性 */
  frameName?: string;
}

// ============================================================
// 快照相关类型
// ============================================================

/**
 * 快照差异项
 * @interface SnapshotDiff
 */
export interface SnapshotDiff {
  /** 操作类型 */
  op: 'added' | 'removed' | 'modified';
  /** 元素 ID */
  id: string;
  /** 角色 */
  role?: string;
  /** 名称 */
  name?: string;
  /** 变更详情 */
  changes?: Record<string, { old: unknown; new: unknown }>;
}

/**
 * 浏览器页面快照
 * @interface BrowserSnapshot
 */
export interface BrowserSnapshot {
  /** 快照唯一 ID */
  snapshotId: string;
  /** 当前 URL */
  url: string;
  /** 页面标题 */
  title: string;
  /** 视口尺寸 */
  viewport: { width: number; height: number };
  /** 滚动位置 */
  scrollPosition: { x: number; y: number };
  /** 可交互元素列表 */
  elements: InteractiveElement[];
  /** 差异（与上次快照比较） */
  diff?: SnapshotDiff[];
  /** 截图引用 ID */
  screenshotRef?: string;
  /** SoM 标注截图引用 ID */
  somScreenshotRef?: string;
  /** DOM 哈希 */
  domHash: string;
  /** 无障碍树哈希 */
  a11yHash: string;
  /** 时间戳 */
  timestamp: string;
  /** 元素列表是否被截断 */
  truncated?: boolean;
  /** 元素总数（截断时） */
  totalCount?: number;
  /** 完整元素列表的 Result Store ref（截断时） */
  fullDataRef?: string;
  /** 截断摘要文本 */
  summary?: string;
}

// ============================================================
// Action 相关类型
// ============================================================

/**
 * Agent Action 联合类型
 * 支持的所有浏览器操作
 */
export type AgentAction =
  | { type: 'goto'; url: string; waitUntil?: 'load' | 'domcontentloaded' | 'networkidle'; timeout?: number }
  | { type: 'click'; target: ElementTarget; button?: 'left' | 'right' | 'middle'; force?: boolean; timeout?: number }
  | { type: 'fill'; target: ElementTarget; value: string; clearFirst?: boolean; timeout?: number }
  | { type: 'press'; key: string; target?: ElementTarget; timeout?: number }
  | { type: 'scroll'; direction: 'up' | 'down' | 'left' | 'right' | 'top' | 'bottom' | 'to_bottom'; target?: ElementTarget; amount?: number; maxScrolls?: number; timeout?: number }
  | { type: 'select'; target: ElementTarget; value: string; timeout?: number }
  | { type: 'drag'; source: ElementTarget; destination: ElementTarget; duration?: number; steps?: number; timeout?: number }
  | { type: 'longPress'; target: ElementTarget; duration?: number; timeout?: number }
  | { type: 'wait'; condition: 'load' | 'networkidle' | 'selector' | 'timeout'; target?: string; timeout?: number }
  | { type: 'screenshot'; fullPage?: boolean; maskSelectors?: string[]; timeout?: number }
  | { type: 'switch_frame'; frameUrlPattern?: string; frameName?: string; timeout?: number }
  | { type: 'close' };

// ============================================================
// 结果相关类型
// ============================================================

/**
 * Action 错误详情
 * @interface ActionError
 */
export interface ActionError {
  /** 错误码 */
  code: string;
  /** 错误来源模块 */
  source: string;
  /** 错误描述 */
  message: string;
  /** 是否可恢复 */
  recoverable: boolean;
  /** 建议操作 */
  suggestedAction?: string;
  /** 额外详情 */
  detail?: Record<string, unknown>;
}

/**
 * 审批请求
 * @interface ApprovalRequest
 */
export interface ApprovalRequest {
  /** 对应 Trace Step ID */
  traceStepId: string;
  /** 请求审批的 Action */
  action: AgentAction;
  /** 风险等级 */
  riskLevel: 'high' | 'critical';
  /** 审批原因 */
  reason: string;
  /** 当前截图引用 */
  screenshot?: string;
  /** 建议操作 */
  suggestedAction: 'approve' | 'deny' | 'modify';
  /** 超时时间 */
  timeoutAt: string;
}

/**
 * Action 执行结果
 * @interface ActionResult
 */
export interface ActionResult {
  /** 是否成功 */
  success: boolean;
  /** Action ID */
  actionId: string;
  /** 执行状态 */
  status: 'success' | 'failure' | 'needs_approval' | 'timeout' | 'safety_blocked';
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 页面变化 */
  pageChanges?: {
    urlChanged: boolean;
    newUrl?: string;
    titleChanged?: boolean;
    newTitle?: string;
    domHashChanged: boolean;
  };
  /** 快照 ID */
  snapshotId?: string;
  /** 截图引用 */
  screenshotRef?: string;
  /** 错误信息 */
  error?: ActionError;
  /** 审批请求（需要审批时） */
  approvalRequest?: ApprovalRequest;
  /** Trace Step ID */
  traceStepId: string;
  /** 附加元数据（如 to_bottom 的 scroll_count/reached_bottom） */
  metadata?: Record<string, unknown>;
}

// ============================================================
// 安全相关类型
// ============================================================

/** 风险等级 */
export type RiskLevel = 'safe' | 'needs_approval' | 'high_risk' | 'blocked';

/**
 * 安全规则
 * @interface SafetyRule
 */
export interface SafetyRule {
  /** 规则唯一 ID */
  id: string;
  /** 规则类别 */
  category: 'block' | 'confirm';
  /** 匹配模式 */
  patterns: {
    /** URL 正则匹配 */
    urlPattern?: RegExp;
    /** 元素文本正则匹配 */
    elementPattern?: RegExp;
    /** Action 类型匹配 */
    actionType?: string;
    /** 表单字段名匹配 */
    formFields?: string[];
  };
  /** 触发时的提示信息 */
  message: string;
}

/**
 * 安全检查结果
 * @interface SafetyResult
 */
export interface SafetyResult {
  /** 是否通过检查 */
  passed: boolean;
  /** 风险等级 */
  riskLevel: RiskLevel;
  /** 触发的规则 ID 列表 */
  rulesTriggered: string[];
  /** 是否需要审批 */
  approvalRequired: boolean;
}

// ============================================================
// Trace 相关类型
// ============================================================

/**
 * 浏览器 Trace 单步记录
 * @interface BrowserTraceStep
 */
export interface BrowserTraceStep {
  /** 步骤序号 */
  stepIndex: number;
  /** Trace Step ID */
  traceStepId: string;
  /** 时间戳 */
  timestamp: string;
  /** 会话 ID */
  sessionId: string;
  /** 页面 ID */
  pageId: string;
  /** 执行的 Action */
  action: AgentAction;
  /** 观察结果 */
  observation: {
    /** 当前 URL */
    url: string;
    /** 当前标题 */
    title: string;
    /** 快照 ID */
    snapshotId?: string;
    /** 截图引用 */
    screenshotRef?: string;
  };
  /** 执行结果 */
  result: ActionResult;
  /** 执行耗时 */
  duration: number;
  /** 安全检查结果 */
  safetyCheck: SafetyResult;
}

/**
 * 完整 Trace 记录
 * @interface BrowserTrace
 */
export interface BrowserTrace {
  /** 会话 ID */
  sessionId: string;
  /** 起始时间 */
  startedAt: string;
  /** 结束时间 */
  endedAt?: string;
  /** 所有步骤 */
  steps: BrowserTraceStep[];
  /** 步骤计数 */
  stepCount: number;
}
