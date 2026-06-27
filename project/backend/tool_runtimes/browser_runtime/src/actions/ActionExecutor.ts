/**
 * ActionExecutor.ts
 *
 * Action 执行器主类，Browser Runtime 的核心调度组件。
 *
 * 职责：
 * - 接收 AgentAction，根据 action.type 分发到具体的 action handler
 * - 每个 action 都有独立的 timeout 控制
 * - 执行前后记录 trace（调用 BrowserTraceLogger）
 * - 执行前调用 SafetyGuard 进行安全检查
 * - 返回标准化的 ActionResult 对象
 * - 支持 retry 逻辑：失败后按策略链降级定位策略
 * - RetryPolicy: maxRetries=2, backoffMs=1000, escalateStrategy=true
 * - 策略链: element_id -> role -> text -> selector -> coordinate
 * - element_id 反查：通过 ElementRegistry 获取最近 snapshot 的元素信息
 *   优先级：element_id -> role+name -> selectorHint -> xpathHint -> text -> bbox coordinate
 *
 * 支持的 Action 类型：
 * - goto: 页面导航
 * - click: 元素点击
 * - fill: 表单输入
 * - press / press_key: 按键操作
 * - scroll: 页面/元素滚动
 * - select: 下拉选择
 * - drag: 拖拽操作
 * - longPress / long_press: 长按操作
 * - swipe: 滑动操作
 * - wait: 等待条件
 * - screenshot: 截图
 * - switch_frame: 切换 iframe
 * - close: 关闭会话
 *
 * @module actions/ActionExecutor
 */

import { Page, Frame, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget, ElementMapEntry } from './LocatorResolver';
import { ClickAction } from './ClickAction';
import { InputAction } from './InputAction';
import { ScrollAction } from './ScrollAction';
import { DragAction } from './DragAction';
import { WaitAction } from './WaitAction';
import { PressKeyAction } from './PressKeyAction';
import { ScreenshotAction } from './ScreenshotAction';
import { SwipeAction } from './SwipeAction';
import { LongPressAction } from './LongPressAction';
import { ElementRegistry } from '../observe/ElementRegistry';
import { ScreenshotStore } from '../observe/ScreenshotStore';
import { VerifyModule, VerifyOptions, VerifyResult } from './VerifyModule';

// ============================================================
// 类型定义
// ============================================================

/** AgentAction 联合类型，所有支持的 Action 变体 */
export type AgentAction =
  | GotoAction
  | ClickActionSpec
  | FillActionSpec
  | PressActionSpec
  | ScrollActionSpec
  | SelectActionSpec
  | DragActionSpec
  | LongPressActionSpec
  | SwipeActionSpec
  | WaitActionSpec
  | ScreenshotActionSpec
  | SwitchFrameActionSpec
  | CloseActionSpec;

/** 页面导航 Action */
export interface GotoAction {
  type: 'goto';
  url: string;
  waitUntil?: 'load' | 'domcontentloaded' | 'networkidle';
  timeout?: number;
}

/** 点击 Action */
export interface ClickActionSpec {
  type: 'click';
  target: ElementTarget;
  button?: 'left' | 'right' | 'middle';
  force?: boolean;
  timeout?: number;
}

/** 表单填充 Action */
export interface FillActionSpec {
  type: 'fill';
  target: ElementTarget;
  value: string;
  clearFirst?: boolean;
  timeout?: number;
}

/** 按键 Action */
export interface PressActionSpec {
  type: 'press' | 'press_key';
  key: string;
  target?: ElementTarget;
  times?: number;
  delay?: number;
  timeout?: number;
}

/** 滚动 Action */
export interface ScrollActionSpec {
  type: 'scroll';
  direction: 'up' | 'down' | 'left' | 'right' | 'top' | 'bottom' | 'to_bottom';
  target?: ElementTarget;
  amount?: number;
  maxScrolls?: number;
  timeout?: number;
}

/** 下拉选择 Action */
export interface SelectActionSpec {
  type: 'select';
  target: ElementTarget;
  value: string;
  timeout?: number;
}

/** 拖拽 Action */
export interface DragActionSpec {
  type: 'drag';
  source: ElementTarget;
  destination: ElementTarget;
  duration?: number;
  steps?: number;
  timeout?: number;
}

/** 长按 Action */
export interface LongPressActionSpec {
  type: 'longPress' | 'long_press';
  target: ElementTarget;
  duration?: number;
  duration_ms?: number;
  timeout?: number;
}

/** 滑动 Action */
export interface SwipeActionSpec {
  type: 'swipe';
  start: ElementTarget | { x: number; y: number };
  end: ElementTarget | { x: number; y: number };
  duration?: number;
  steps?: number;
  timeout?: number;
}

/** 等待 Action */
export interface WaitActionSpec {
  type: 'wait';
  /** 缺省时按 ms/target 智能推断（见 WaitAction.execute） */
  condition?: 'load' | 'networkidle' | 'selector' | 'timeout';
  target?: string;
  timeout?: number;
  /** 便捷别名：固定等待毫秒数（缺省 condition 时推断为 timeout） */
  ms?: number;
  /** condition='timeout' 时的等待时长（毫秒） */
  waitTimeout?: number;
}

/** 截图 Action */
export interface ScreenshotActionSpec {
  type: 'screenshot';
  mode?: 'viewport' | 'fullPage' | 'element';
  target?: ElementTarget;
  fullPage?: boolean;
  maskSelectors?: string[];
  timeout?: number;
}

/** iframe 切换 Action */
export interface SwitchFrameActionSpec {
  type: 'switch_frame';
  /** iframe URL 正则匹配模式 */
  frameUrlPattern?: string;
  /** iframe name 属性 */
  frameName?: string;
  timeout?: number;
}

/** 关闭 Action */
export interface CloseActionSpec {
  type: 'close';
}

/** 风险等级 */
export type RiskLevel = 'safe' | 'needs_approval' | 'high_risk' | 'blocked';

/** 安全检查结果 */
export interface SafetyResult {
  passed: boolean;
  riskLevel: RiskLevel;
  rulesTriggered: string[];
  approvalRequired: boolean;
}

/** 审批请求 */
export interface ApprovalRequest {
  traceStepId: string;
  action: AgentAction;
  riskLevel: 'high' | 'critical';
  reason: string;
  screenshot?: string;
  suggestedAction: 'approve' | 'deny' | 'modify';
  timeoutAt: string;
}

/** 标准化错误信息 */
export interface ActionError {
  code: string;
  source: string;
  message: string;
  recoverable: boolean;
  suggestedAction?: string;
  detail?: Record<string, any>;
}

/** 页面变化信息 */
export interface PageChanges {
  urlChanged: boolean;
  newUrl?: string;
  titleChanged?: boolean;
  newTitle?: string;
  domHashChanged: boolean;
}

/** Action 执行结果 */
export interface ActionResult {
  success: boolean;
  actionId: string;
  status: 'success' | 'failure' | 'needs_approval' | 'timeout' | 'safety_blocked';
  durationMs: number;
  pageChanges?: PageChanges;
  snapshotId?: string;
  screenshotRef?: string;
  error?: ActionError;
  approvalRequest?: ApprovalRequest;
  traceStepId: string;
  /** 附加元数据（如 to_bottom 的 scroll_count/reached_bottom） */
  metadata?: Record<string, unknown>;
  /** 执行后验证结果（可选） */
  verification?: VerifyResult;
}

/** 重试策略配置 */
export interface RetryPolicy {
  maxRetries: number;
  backoffMs: number;
  escalateStrategy: boolean;
}

/** Trace 日志记录器接口 */
export interface TraceLogger {
  logStep(step: TraceStep): Promise<string>;
}

/** Trace 步骤记录 */
export interface TraceStep {
  stepIndex: number;
  traceStepId: string;
  timestamp: string;
  sessionId: string;
  pageId: string;
  action: AgentAction;
  observation: {
    url: string;
    title: string;
    snapshotId?: string;
    screenshotRef?: string;
  };
  result: ActionResult;
  duration: number;
  safetyCheck: SafetyResult;
}

/** 安全检查器接口 */
export interface SafetyGuard {
  check(action: AgentAction, pageUrl: string): Promise<SafetyResult>;
}

/** Snapshot 构建器接口 */
export interface SnapshotBuilder {
  capture(): Promise<{
    snapshotId: string;
    domHash: string;
    url: string;
    title: string;
    elements: ElementMapEntry[];
    screenshotRef?: string;
  }>;
}

/** createForPage 工厂选项 */
export interface ActionExecutorFactoryOptions {
  safetyGuard?: SafetyGuard;
  traceLogger?: TraceLogger;
  retryPolicy?: Partial<RetryPolicy>;
  elementRegistry?: ElementRegistry;
  screenshotStore?: ScreenshotStore;
}

// ============================================================
// 常量
// ============================================================

/** 默认重试策略 */
const DEFAULT_RETRY_POLICY: RetryPolicy = {
  maxRetries: 2,
  backoffMs: 1000,
  escalateStrategy: true,
};

/** 各 Action 类型的默认超时时间（毫秒） */
const DEFAULT_TIMEOUTS: Record<string, number> = {
  goto: 30000,
  click: 5000,
  fill: 5000,
  press: 5000,
  press_key: 5000,
  scroll: 5000,
  select: 5000,
  drag: 10000,
  longPress: 5000,
  long_press: 5000,
  swipe: 10000,
  wait: 10000,
  screenshot: 10000,
  switch_frame: 5000,
  close: 5000,
};

/** 标准错误码定义 */
const ERROR_CODES = {
  NAVIGATION_FAILED: 'NAVIGATION_FAILED',
  NAVIGATION_TIMEOUT: 'NAVIGATION_TIMEOUT',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  SAFETY_BLOCKED: 'SAFETY_BLOCKED',
  NEEDS_APPROVAL: 'NEEDS_APPROVAL',
  INVALID_ACTION: 'INVALID_ACTION',
  INVALID_SESSION: 'INVALID_SESSION',
  RUNTIME_NOT_AVAILABLE: 'RUNTIME_NOT_AVAILABLE',
  FRAME_NOT_FOUND: 'FRAME_NOT_FOUND',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

/** 策略降级链（从强到弱） */
const ESCALATION_CHAIN: Array<ElementTarget['kind']> = [
  'element_id',
  'a11y_ref',
  'role',
  'text',
  'selector',
  'coordinate',
];

// ============================================================
// ActionExecutor 类
// ============================================================

export class ActionExecutor {
  /** Playwright Page 实例 */
  private page: Page;
  /** 会话 ID */
  private sessionId: string;
  /** 页面 ID */
  private pageId: string;
  /** 元素定位解析器 */
  private resolver: LocatorResolver;
  /** 安全检查器（可选 — 仅 full execute() 需要） */
  private safetyGuard?: SafetyGuard;
  /** Trace 日志记录器（可选 — 仅 full execute() 需要） */
  private traceLogger?: TraceLogger;
  /** Snapshot 构建器（可选 — 仅 full execute() 需要） */
  private snapshotBuilder?: SnapshotBuilder;
  /** 截图存储（可选 — 仅 full execute() 需要） */
  private screenshotStore?: ScreenshotStore;
  /** 验证模块（可选） */
  private verifyModule?: VerifyModule;
  /** 元素注册表（用于 element_id 反查） */
  private elementRegistry?: ElementRegistry;
  /** 重试策略 */
  private retryPolicy: RetryPolicy;
  /** 步骤计数器 */
  private stepCounter: number;
  /** 当前活跃 frame（由 switch_frame 设置） */
  private activeFrame?: Frame;
  /** 各 Action Handler 实例 */
  private clickAction: ClickAction;
  private inputAction: InputAction;
  private scrollAction: ScrollAction;
  private dragAction: DragAction;
  private waitAction: WaitAction;
  private pressKeyAction: PressKeyAction;
  private screenshotAction: ScreenshotAction;
  private swipeAction: SwipeAction;
  private longPressAction: LongPressAction;

  /**
   * 静态工厂方法 — 从 Page 实例创建 ActionExecutor
   *
   * 这是 routes 等调用方使用的便捷构造方式。
   * safetyGuard、traceLogger、snapshotBuilder、screenshotStore、elementRegistry 均为可选，
   * 仅在调用完整版 execute() 时需要；调用 executeRaw() 时不需要。
   *
   * @param page - Playwright Page 实例
   * @param sessionId - 会话 ID
   * @param pageId - 页面 ID
   * @param options - 可选配置（safetyGuard, traceLogger, retryPolicy, elementRegistry）
   * @returns ActionExecutor 实例
   */
  static createForPage(
    page: Page,
    sessionId: string,
    pageId: string,
    options: ActionExecutorFactoryOptions = {},
  ): ActionExecutor {
    return new ActionExecutor({
      page,
      sessionId,
      pageId,
      safetyGuard: options.safetyGuard,
      traceLogger: options.traceLogger,
      retryPolicy: options.retryPolicy,
      elementRegistry: options.elementRegistry,
    });
  }

  /**
   * 创建 ActionExecutor 实例
   *
   * @param options - 配置选项
   */
  constructor(options: {
    page: Page;
    sessionId: string;
    pageId: string;
    safetyGuard?: SafetyGuard;
    traceLogger?: TraceLogger;
    snapshotBuilder?: SnapshotBuilder;
    screenshotStore?: ScreenshotStore;
    elementRegistry?: ElementRegistry;
    elementMap?: Map<string, ElementMapEntry>;
    retryPolicy?: Partial<RetryPolicy>;
  }) {
    this.page = options.page;
    this.sessionId = options.sessionId;
    this.pageId = options.pageId;
    this.safetyGuard = options.safetyGuard;
    this.traceLogger = options.traceLogger;
    this.snapshotBuilder = options.snapshotBuilder;
    this.screenshotStore = options.screenshotStore;
    if (this.screenshotStore) {
      this.verifyModule = new VerifyModule(this.page, this.screenshotStore);
    }
    this.elementRegistry = options.elementRegistry;
    this.retryPolicy = {
      ...DEFAULT_RETRY_POLICY,
      ...options.retryPolicy,
    };
    this.stepCounter = 0;

    // 初始化 LocatorResolver
    this.resolver = new LocatorResolver(
      this.page,
      options.elementMap ?? new Map(),
      this.retryPolicy,
    );
    // 同步当前活跃 frame（初始为 undefined，即主 frame）
    this.resolver.setActiveFrame(this.activeFrame);

    // 初始化各 Action Handler
    this.clickAction = new ClickAction(this.page, this.resolver);
    this.inputAction = new InputAction(this.page, this.resolver);
    this.scrollAction = new ScrollAction(this.page, this.resolver);
    this.dragAction = new DragAction(this.page, this.resolver);
    this.waitAction = new WaitAction(this.page);
    this.pressKeyAction = new PressKeyAction(this.page, this.resolver);
    this.screenshotAction = new ScreenshotAction(this.page, this.resolver);
    this.swipeAction = new SwipeAction(this.page, this.resolver);
    this.longPressAction = new LongPressAction(this.page, this.resolver);
  }

  /**
   * 执行单个 AgentAction（完整流程）
   *
   * 完整的执行流程：
   * 1. 生成唯一的 actionId 和 traceStepId
   * 2. 记录执行前状态（URL、标题、DOM hash）
   * 3. 调用 SafetyGuard 进行安全检查
   * 4. 若需要审批，返回 needs_approval 状态
   * 5. 若被安全规则阻断，返回 safety_blocked 状态
   * 6. 根据 action.type 分发到对应的 handler
   * 7. 捕获所有错误并转换为标准 ActionError
   * 8. 记录执行后状态，检测页面变化
   * 9. 写入 trace 日志
   * 10. 返回 ActionResult
   *
   * @param action - 要执行的 Action
   * @returns ActionResult 执行结果
   */
  public async execute(
    action: AgentAction,
    verifyOptions?: VerifyOptions,
  ): Promise<ActionResult> {
    const startTime = Date.now();
    this.stepCounter++;

    // ---- Step 1: 生成唯一标识 ----
    const actionId = this.generateActionId();
    const traceStepId = this.generateTraceStepId();

    // element_id 反查：从 ElementRegistry 更新 elementMap
    await this.resolveElementId(action);

    // 获取执行前页面状态
    const beforeState = await this.getPageState();

    // 安全检查结果（默认通过）
    let safetyResult: SafetyResult = {
      passed: true,
      riskLevel: 'safe',
      rulesTriggered: [],
      approvalRequired: false,
    };

    try {
      // ---- Step 2: 安全检查 ----
      if (this.safetyGuard) {
        safetyResult = await this.safetyGuard.check(action, beforeState.url);
      }

      if (!safetyResult.passed) {
        // 被安全规则阻断
        const durationMs = Date.now() - startTime;
        const result: ActionResult = {
          success: false,
          actionId,
          status: 'safety_blocked',
          durationMs,
          error: {
            code: ERROR_CODES.SAFETY_BLOCKED,
            source: 'safety_guard',
            message: `Action 被安全规则阻断: ${safetyResult.rulesTriggered.join(', ')}`,
            recoverable: false,
            detail: { rulesTriggered: safetyResult.rulesTriggered },
          },
          traceStepId,
        };

        await this.logTrace(action, result, startTime, safetyResult, traceStepId);
        return result;
      }

      if (safetyResult.approvalRequired) {
        // 需要用户审批
        const durationMs = Date.now() - startTime;
        const result: ActionResult = {
          success: false,
          actionId,
          status: 'needs_approval',
          durationMs,
          approvalRequest: {
            traceStepId,
            action,
            riskLevel: safetyResult.riskLevel === 'high_risk' ? 'critical' : 'high',
            reason: `触发的安全规则: ${safetyResult.rulesTriggered.join(', ')}`,
            suggestedAction: 'approve',
            timeoutAt: new Date(Date.now() + 5 * 60 * 1000).toISOString(), // 5分钟后超时
          },
          traceStepId,
        };

        await this.logTrace(action, result, startTime, safetyResult, traceStepId);
        return result;
      }

      // ---- Step 3: 执行前截图（如启用截图对比） ----
      let beforeRef: string | undefined;
      if (verifyOptions?.screenshotCompare && this.verifyModule) {
        try {
          beforeRef = await this.verifyModule.capturePngScreenshot('before');
        } catch {
          // 截图失败不影响主流程
        }
      }

      // ---- Step 4: 执行 Action ----
      const executeResult = await this.executeWithRetry(action);

      // ---- Step 5: 检测页面变化 ----
      const afterState = await this.getPageState();
      const pageChanges = this.detectPageChanges(beforeState, afterState);

      // ---- Step 6: 执行后截图（如启用截图对比） ----
      let afterRef: string | undefined;
      if (verifyOptions?.screenshotCompare && this.verifyModule) {
        try {
          afterRef = await this.verifyModule.capturePngScreenshot('after');
        } catch {
          // 截图失败不影响主流程
        }
      }

      // ---- Step 7: 四层验证闭环 ----
      let verification: VerifyResult | undefined;
      if (this.verifyModule && verifyOptions) {
        try {
          verification = await this.verifyModule.verify(action as any, {
            ...verifyOptions,
            beforeRef,
            afterRef,
            actionSuccess: executeResult.success,
            actionError: executeResult.error,
            pageChanges,
          });
        } catch {
          // 验证失败不影响主结果
        }
      }

      const durationMs = Date.now() - startTime;

      // ---- Step 8: 构造结果 ----
      const result: ActionResult = {
        success: executeResult.success,
        actionId,
        status: executeResult.success ? 'success' : 'failure',
        durationMs,
        pageChanges,
        error: executeResult.error,
        screenshotRef: executeResult.screenshotRef,
        traceStepId,
        metadata: executeResult.metadata,
        verification,
      };

      // 如果成功且页面发生变化，可以附上新 snapshot
      if (executeResult.success && pageChanges.domHashChanged && this.snapshotBuilder) {
        try {
          const snapshot = await this.snapshotBuilder.capture();
          result.snapshotId = snapshot.snapshotId;
        } catch {
          // snapshot 构建失败不影响主结果
        }
      }

      await this.logTrace(action, result, startTime, safetyResult, traceStepId);
      return result;

    } catch (err) {
      // ---- 全局错误捕获 ----
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyGlobalError(err as Error);

      const result: ActionResult = {
        success: false,
        actionId,
        status: errorInfo.code === ERROR_CODES.ACTION_TIMEOUT ? 'timeout' : 'failure',
        durationMs,
        error: errorInfo,
        traceStepId,
        verification: {
          success: false,
          level: 'exception',
          details: { error: errorInfo },
        },
      };

      await this.logTrace(action, result, startTime, safetyResult, traceStepId);
      return result;
    }
  }

  /**
   * 纯 Action 执行（不包含安全检查、Trace 记录、Snapshot 捕获）
   *
   * 这是给 routes.action.ts 使用的轻量级执行方法。
   * 路由层已自行完成安全检查、Trace 记录和 observe_after Snapshot，
   * 此处仅负责：element_id 反查 → 执行 Action → 检测页面变化 → 返回结果。
   *
   * 执行流程：
   * 1. element_id 反查（从 ElementRegistry 更新 elementMap）
   * 2. 执行 Action（带重试和策略升级）
   * 3. 检测页面变化（URL、标题、DOM hash）
   * 4. 返回包含 pageChanges 的 ActionResult
   *
   * @param action - 要执行的 Action
   * @param actionId - 由调用方生成的 Action ID
   * @param traceStepId - 由调用方生成的 Trace Step ID
   * @returns ActionResult 执行结果
   */
  public async executeRaw(
    action: AgentAction,
    actionId: string,
    traceStepId: string,
    verifyOptions?: VerifyOptions,
  ): Promise<ActionResult> {
    const startTime = Date.now();

    // Step 1: element_id 反查
    await this.resolveElementId(action);

    // 获取执行前页面状态
    const beforeState = await this.getPageState();

    try {
      // ---- 执行前截图（如启用截图对比） ----
      let beforeRef: string | undefined;
      if (verifyOptions?.screenshotCompare && this.verifyModule) {
        try {
          beforeRef = await this.verifyModule.capturePngScreenshot('before');
        } catch {
          // 截图失败不影响主流程
        }
      }

      // ---- 执行 Action（带重试） ----
      const executeResult = await this.executeWithRetry(action);

      // ---- 检测页面变化 ----
      const afterState = await this.getPageState();
      const pageChanges = this.detectPageChanges(beforeState, afterState);

      // ---- 执行后截图（如启用截图对比） ----
      let afterRef: string | undefined;
      if (verifyOptions?.screenshotCompare && this.verifyModule) {
        try {
          afterRef = await this.verifyModule.capturePngScreenshot('after');
        } catch {
          // 截图失败不影响主流程
        }
      }

      // ---- 四层验证闭环 ----
      let verification: VerifyResult | undefined;
      if (this.verifyModule && verifyOptions) {
        try {
          verification = await this.verifyModule.verify(action as any, {
            ...verifyOptions,
            beforeRef,
            afterRef,
            actionSuccess: executeResult.success,
            actionError: executeResult.error,
            pageChanges,
          });
        } catch {
          // 验证失败不影响主结果
        }
      }

      const durationMs = Date.now() - startTime;

      return {
        success: executeResult.success,
        actionId,
        status: executeResult.success ? 'success' : 'failure',
        durationMs,
        pageChanges,
        error: executeResult.error,
        screenshotRef: executeResult.screenshotRef,
        traceStepId,
        metadata: executeResult.metadata,
        verification,
      };
    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyGlobalError(err as Error);
      const isTimeout = errorInfo.code === ERROR_CODES.ACTION_TIMEOUT;

      return {
        success: false,
        actionId,
        status: isTimeout ? 'timeout' : 'failure',
        durationMs,
        pageChanges: {
          urlChanged: beforeState.url !== this.page.url(),
          domHashChanged: false,
        },
        error: errorInfo,
        traceStepId,
        verification: {
          success: false,
          level: 'exception',
          details: { error: errorInfo },
        },
      };
    }
  }

  // ============================================================
  // element_id 反查
  // ============================================================

  /**
   * element_id 反查：从 ElementRegistry 获取元素信息并更新 elementMap
   *
   * 当 action 中包含 kind='element_id' 的 target 时，
   * 从 ElementRegistry 查找最近 snapshot 中该元素的完整信息，
   * 并更新 LocatorResolver 的 elementMap，使后续定位能使用
   * 完整的优先级链：element_id -> role+name -> selectorHint -> xpathHint -> text -> bbox
   *
   * 此方法在 execute() 和 executeRaw() 的开头调用，确保 element_id 能被正确解析。
   *
   * @param action - 要执行的 Action
   */
  private async resolveElementId(action: AgentAction): Promise<void> {
    // 只处理包含 element_id target 的 action
    if (!this.hasElementTarget(action) || !this.elementRegistry) {
      return;
    }

    // 提取所有 element_id 类型的 target
    const targets: ElementTarget[] = [];

    const anyAction = action as any;
    if (anyAction.target?.kind === 'element_id' && anyAction.target.id) {
      targets.push(anyAction.target);
    }
    if (anyAction.source?.kind === 'element_id' && anyAction.source.id) {
      targets.push(anyAction.source);
    }
    if (anyAction.destination?.kind === 'element_id' && anyAction.destination.id) {
      targets.push(anyAction.destination);
    }
    if (anyAction.start?.kind === 'element_id' && anyAction.start.id) {
      targets.push(anyAction.start);
    }
    if (anyAction.end?.kind === 'element_id' && anyAction.end.id) {
      targets.push(anyAction.end);
    }

    if (targets.length === 0) {
      return;
    }

    // 从 ElementRegistry 获取所有 snapshot ID
    const snapshotIds = this.elementRegistry.getSnapshotIds();
    if (snapshotIds.length === 0) {
      return;
    }

    // 使用最近的 snapshot
    const latestSnapshotId = snapshotIds[snapshotIds.length - 1];

    // 为每个 element_id 查找元素信息并构建 elementMap
    const elementMap = new Map<string, ElementMapEntry>();

    for (const target of targets) {
      if (!target.id) continue;

      try {
        const el = this.elementRegistry.lookup(latestSnapshotId, target.id);
        if (el) {
          // 构建 ElementMapEntry（LocatorResolver 使用的格式）
          elementMap.set(target.id, {
            id: el.id,
            internalIndex: el.internalIndex,
            role: el.role,
            name: el.name,
            text: el.text,
            tag: el.tag,
            selectorHint: el.selectorHint,
            xpathHint: el.xpathHint,
            selector: el.selectorHint,
            bbox: el.bbox,
            visible: el.visible,
            enabled: el.enabled,
            frameId: (el as any).frameId,
            frameUrl: (el as any).frameUrl,
            frameName: (el as any).frameName,
          });

          // 如果元素在 iframe 中，把 frameId 写回 target，方便后续策略路由
          if ((el as any).frameId && !target.frameId) {
            target.frameId = (el as any).frameId;
          }
        }
      } catch {
        // 单个元素反查失败不影响其他元素
      }
    }

    // 更新 LocatorResolver 的 elementMap
    if (elementMap.size > 0) {
      this.resolver.updateElementMap(elementMap);
    }
  }

  // ============================================================
  // 内部执行逻辑（execute 和 executeRaw 共享）
  // ============================================================

  /**
   * 带重试的 Action 执行
   *
   * 当 action 执行失败时，根据 RetryPolicy 进行重试。
   * 若 escalateStrategy 为 true，则在重试时升级定位策略
   *（使用更宽松的定位方式）。
   *
   * @param action - 要执行的 Action
   * @returns 执行结果（简化版）
   */
  private async executeWithRetry(
    action: AgentAction,
  ): Promise<{ success: boolean; error?: ActionError; screenshotRef?: string; metadata?: Record<string, unknown> }> {
    // 只有"带元素定位"的 action 才值得重试（重试的意义是升级定位策略）。
    // wait/goto/screenshot/switch_frame/close 没有 element target，重试只是把同一个
    // 操作再跑一遍：例如 networkidle 等待会在永不空闲的 SPA 上每次叠加一个完整 timeout，
    // 三次重试 + backoff 能累计到数十秒，最终拖垮运行时直至连接断开。
    const maxAttempts = this.hasElementTarget(action) ? this.retryPolicy.maxRetries + 1 : 1;
    let lastError: ActionError | undefined;

    for (let attempt = 0; attempt < maxAttempts; attempt++) {
      try {
        // 若启用策略升级且不是第一次尝试，尝试升级定位策略
        if (attempt > 0 && this.retryPolicy.escalateStrategy) {
          const escalatedAction = this.escalateActionStrategy(action, attempt);
          const result = await this.dispatchAction(escalatedAction);
          if (result.success) {
            return result;
          }
          lastError = result.error;
        } else {
          const result = await this.dispatchAction(action);
          if (result.success) {
            return result;
          }
          lastError = result.error;
        }
      } catch (err) {
        lastError = this.createActionError(err as Error);
      }

      // 如果不是最后一次尝试，按退避策略等待
      if (attempt < maxAttempts - 1) {
        const backoffDelay = this.retryPolicy.backoffMs * (attempt + 1);
        await this.sleep(backoffDelay);
      }
    }

    // 所有重试均失败
    return {
      success: false,
      error: lastError ?? {
        code: ERROR_CODES.UNKNOWN_ERROR,
        source: 'action_executor',
        message: 'Action 执行失败，所有重试均已耗尽',
        recoverable: false,
      },
    };
  }

  /**
   * 根据 Action 类型分派到对应的 Handler
   *
   * @param action - 要执行的 Action
   * @returns 执行结果（简化版）
   */
  private async dispatchAction(
    action: AgentAction,
  ): Promise<{ success: boolean; error?: ActionError; screenshotRef?: string; metadata?: Record<string, unknown> }> {
    switch (action.type) {
      case 'goto':
        return this.handleGoto(action);

      case 'click':
        return this.handleClick(action);

      case 'fill':
        return this.handleFill(action);

      case 'press':
      case 'press_key':
        return this.handlePress(action);

      case 'scroll':
        return this.handleScroll(action);

      case 'select':
        return this.handleSelect(action);

      case 'drag':
        return this.handleDrag(action);

      case 'longPress':
      case 'long_press':
        return this.handleLongPress(action);

      case 'swipe':
        return this.handleSwipe(action);

      case 'wait':
        return this.handleWait(action);

      case 'screenshot':
        return this.handleScreenshot(action);

      case 'switch_frame':
        return this.handleSwitchFrame(action);

      case 'close':
        return this.handleClose(action);

      default: {
        const exhaustiveCheck: never = action as never;
        void exhaustiveCheck;
        return {
          success: false,
          error: {
            code: ERROR_CODES.INVALID_ACTION,
            source: 'action_executor',
            message: `不支持的 Action 类型: ${(action as any).type}`,
            recoverable: false,
            suggestedAction: '使用支持的 action 类型',
          },
        };
      }
    }
  }

  // ============================================================
  // 各 Action 类型的 Handler
  // ============================================================

  /**
   * 处理 goto Action - 页面导航
   */
  private async handleGoto(action: GotoAction): Promise<{ success: boolean; error?: ActionError }> {
    const timeout = action.timeout ?? DEFAULT_TIMEOUTS.goto;

    try {
      await this.page.goto(action.url, {
        waitUntil: action.waitUntil ?? 'load',
        timeout,
      });
      return { success: true };
    } catch (err) {
      const error = err as Error;
      if (error.message.includes('timeout')) {
        return {
          success: false,
          error: {
            code: ERROR_CODES.NAVIGATION_TIMEOUT,
            source: 'goto',
            message: `页面导航超时: ${error.message}`,
            recoverable: true,
            suggestedAction: '增加 timeout 或检查网络连接',
          },
        };
      }
      return {
        success: false,
        error: {
          code: ERROR_CODES.NAVIGATION_FAILED,
          source: 'goto',
          message: `页面导航失败: ${error.message}`,
          recoverable: true,
          suggestedAction: '检查 URL 是否正确',
        },
      };
    }
  }

  /**
   * 处理 click Action - 元素点击
   */
  private async handleClick(
    action: ClickActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const result = await this.clickAction.execute({
      target: action.target,
      button: action.button,
      force: action.force,
      timeout: action.timeout ?? DEFAULT_TIMEOUTS.click,
    });

    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: 'click',
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 fill Action - 表单输入
   */
  private async handleFill(
    action: FillActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const result = await this.inputAction.execute({
      target: action.target,
      value: action.value,
      clearFirst: action.clearFirst,
      timeout: action.timeout ?? DEFAULT_TIMEOUTS.fill,
    });

    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: 'fill',
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 press / press_key Action - 按键操作
   *
   * 委托给 PressKeyAction 处理：
   * - 危险组合键拦截（Alt+F4, Ctrl+W 等）
   * - 标准按键：Enter, Escape, Tab, Backspace 等
   * - 组合键：Ctrl+A/C/V/X/Z
   * - 支持在目标元素上聚焦后按键
   */
  private async handlePress(
    action: PressActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const timeout = action.timeout ?? DEFAULT_TIMEOUTS.press;

    const result = await this.pressKeyAction.execute({
      key: action.key,
      target: action.target,
      times: action.times,
      delay: action.delay,
      timeout,
    });

    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: action.type,
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 scroll Action - 页面/元素滚动
   */
  private async handleScroll(
    action: ScrollActionSpec,
  ): Promise<{ success: boolean; error?: ActionError; metadata?: Record<string, unknown> }> {
    const result = await this.scrollAction.execute({
      direction: action.direction,
      target: action.target,
      amount: action.amount,
      maxScrolls: action.maxScrolls,
      timeout: action.timeout ?? DEFAULT_TIMEOUTS.scroll,
    });

    if (result.success) {
      const metadata: Record<string, unknown> = {};
      if (typeof result.scrollCount === 'number') {
        metadata.scroll_count = result.scrollCount;
      }
      if (typeof result.reachedBottom === 'boolean') {
        metadata.reached_bottom = result.reachedBottom;
      }
      return Object.keys(metadata).length > 0 ? { success: true, metadata } : { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: 'scroll',
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 select Action - 下拉选择
   *
   * 使用 Playwright 的 locator.selectOption() 方法。
   */
  private async handleSelect(
    action: SelectActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const timeout = action.timeout ?? DEFAULT_TIMEOUTS.select;

    try {
      const resolveResult = await this.resolver.resolve(action.target, timeout);

      if (!resolveResult.locator) {
        return {
          success: false,
          error: {
            code: 'ELEMENT_NOT_FOUND',
            source: 'select',
            message: '未能定位到下拉选择元素',
            recoverable: true,
            suggestedAction: '尝试使用更宽松的定位策略',
          },
        };
      }

      await resolveResult.locator.selectOption(action.value, { timeout });
      return { success: true };
    } catch (err) {
      return {
        success: false,
        error: this.createActionError(err as Error, 'select'),
      };
    }
  }

  /**
   * 处理 drag Action - 拖拽操作
   */
  private async handleDrag(
    action: DragActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const result = await this.dragAction.execute({
      source: action.source,
      destination: action.destination,
      duration: action.duration,
      steps: action.steps,
      timeout: action.timeout ?? DEFAULT_TIMEOUTS.drag,
    });

    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: 'drag',
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 longPress / long_press Action - 长按操作
   *
   * 委托给 LongPressAction 处理：
   * - 支持 element_id / role / text / selector / coordinate 定位
   * - duration_ms 控制按压时长（默认 800ms）
   * - mouse move → down → wait(duration) → up
   */
  private async handleLongPress(
    action: LongPressActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const timeout = action.timeout ?? DEFAULT_TIMEOUTS.longPress;
    // 优先使用 duration_ms，其次使用 duration（兼容旧格式）
    const duration_ms = action.duration_ms ?? action.duration;

    const result = await this.longPressAction.execute({
      target: action.target,
      duration_ms,
      timeout,
    });

    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: action.type,
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 swipe Action - 滑动操作
   *
   * 委托给 SwipeAction 处理：
   * - start[x,y] → end[x,y]
   * - duration + steps 控制滑动动画
   * - mouse move → down → 分步 move → up
   */
  private async handleSwipe(
    action: SwipeActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const timeout = action.timeout ?? DEFAULT_TIMEOUTS.swipe;

    const result = await this.swipeAction.execute({
      start: action.start,
      end: action.end,
      duration: action.duration,
      steps: action.steps,
      timeout,
    });

    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: 'swipe',
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 wait Action - 等待条件
   */
  private async handleWait(
    action: WaitActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const result = await this.waitAction.execute({
      condition: action.condition,
      target: action.target,
      timeout: action.timeout ?? DEFAULT_TIMEOUTS.wait,
      ms: action.ms,
      waitTimeout: action.waitTimeout,
    });

    if (result.success) {
      return { success: true };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: 'wait',
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 screenshot Action - 截图
   *
   * 委托给 ScreenshotAction 处理：
   * - 支持 viewport / fullPage / element 三种模式
   * - 支持 maskSelectors 隐藏敏感元素
   * - 保存到 ScreenshotStore，返回 screenshotRef
   * - 绝不返回 base64
   */
  private async handleScreenshot(
    action: ScreenshotActionSpec,
  ): Promise<{ success: boolean; error?: ActionError; screenshotRef?: string }> {
    const timeout = action.timeout ?? DEFAULT_TIMEOUTS.screenshot;
    const mode = action.fullPage ? 'fullPage' : (action.mode ?? 'viewport');

    const result = await this.screenshotAction.execute({
      mode,
      target: action.target,
      maskSelectors: action.maskSelectors,
      timeout,
    });

    if (result.success) {
      return {
        success: true,
        screenshotRef: result.screenshotRef,
      };
    }
    return {
      success: false,
      error: result.error
        ? {
            code: result.error.code,
            source: 'screenshot',
            message: result.error.message,
            recoverable: result.error.recoverable,
            suggestedAction: result.error.suggestedAction,
          }
        : undefined,
    };
  }

  /**
   * 处理 switch_frame Action - 切换 iframe
   *
   * 根据 frameUrlPattern 或 frameName 查找匹配的 iframe，
   * 将其设置为当前活跃 frame。后续 role/text/selector 等策略
   * 在未指定 frameId 时会默认在此 frame 中查找。
   * 传 'main' 或不传任何匹配条件时切回主 frame。
   */
  private async handleSwitchFrame(
    action: SwitchFrameActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    const timeout = action.timeout ?? DEFAULT_TIMEOUTS.screenshot;

    try {
      // 未提供任何匹配条件，或显式要求主 frame
      if (!action.frameUrlPattern && !action.frameName) {
        this.activeFrame = undefined;
        this.resolver.setActiveFrame(undefined);
        return { success: true };
      }

      const frames = this.page.frames();
      const mainFrame = this.page.mainFrame();

      let matchedFrame: Frame | undefined;

      // 优先按 name 精确匹配
      if (action.frameName) {
        matchedFrame = frames.find(
          (f) => f !== mainFrame && f.name() === action.frameName,
        );
      }

      // 其次按 URL 模式匹配
      if (!matchedFrame && action.frameUrlPattern) {
        try {
          const regex = new RegExp(action.frameUrlPattern);
          matchedFrame = frames.find(
            (f) => f !== mainFrame && regex.test(f.url()),
          );
        } catch {
          return {
            success: false,
            error: {
              code: ERROR_CODES.INVALID_ACTION,
              source: 'switch_frame',
              message: `frame_url_pattern 不是合法正则: "${action.frameUrlPattern}"`,
              recoverable: true,
              suggestedAction: '提供合法的正则表达式或改用 frame_name',
            },
          };
        }
      }

      if (!matchedFrame) {
        return {
          success: false,
          error: {
            code: ERROR_CODES.FRAME_NOT_FOUND,
            source: 'switch_frame',
            message: `未找到匹配的 iframe (pattern="${action.frameUrlPattern || ''}", name="${action.frameName || ''}")`,
            recoverable: true,
            suggestedAction: '使用 browser_snapshot 确认 iframe URL 或 name',
          },
        };
      }

      // 等待 frame 加载完成（避免切到尚未初始化的 frame）
      try {
        await matchedFrame.waitForLoadState('domcontentloaded', { timeout });
      } catch {
        // 等待加载失败不影响切换，继续执行
      }

      this.activeFrame = matchedFrame;
      this.resolver.setActiveFrame(matchedFrame);

      return { success: true };
    } catch (err) {
      return {
        success: false,
        error: this.createActionError(err as Error, 'switch_frame'),
      };
    }
  }

  /**
   * 处理 close Action - 关闭会话
   *
   * close 操作由上层 SessionManager 处理，
   * 此处仅标记为成功。
   */
  private async handleClose(
    _action: CloseActionSpec,
  ): Promise<{ success: boolean; error?: ActionError }> {
    // close 操作由上层处理，此处仅返回成功标记
    return { success: true };
  }

  // ============================================================
  // 策略升级（Retry Escalation）
  // ============================================================

  /**
   * 升级 Action 中的定位策略
   *
   * 当 action 执行失败时，根据策略链升级到下一级更宽松的定位方式。
   * 策略链: element_id -> role -> text -> selector -> coordinate
   *
   * @param action - 原始 Action
   * @param attempt - 当前尝试次数（从 1 开始）
   * @returns 升级后的 Action
   */
  private escalateActionStrategy(action: AgentAction, attempt: number): AgentAction {
    // 只对包含 target 的 action 进行策略升级
    if (!this.hasElementTarget(action)) {
      return action;
    }

    const escalateKind = (kind: ElementTarget['kind']): ElementTarget['kind'] => {
      const currentIndex = ESCALATION_CHAIN.indexOf(kind);
      if (currentIndex === -1 || currentIndex >= ESCALATION_CHAIN.length - 1) {
        return kind;
      }
      return ESCALATION_CHAIN[currentIndex + attempt] ?? ESCALATION_CHAIN[ESCALATION_CHAIN.length - 1];
    };

    const escalateTarget = (target: ElementTarget): ElementTarget => {
      return {
        ...target,
        kind: escalateKind(target.kind),
      };
    };

    switch (action.type) {
      case 'click':
        return { ...action, target: escalateTarget(action.target) };
      case 'fill':
        return { ...action, target: escalateTarget(action.target) };
      case 'press':
      case 'press_key':
        return action.target ? { ...action, target: escalateTarget(action.target) } : action;
      case 'scroll':
        return action.target ? { ...action, target: escalateTarget(action.target) } : action;
      case 'select':
        return { ...action, target: escalateTarget(action.target) };
      case 'drag':
        return {
          ...action,
          source: escalateTarget(action.source),
          destination: escalateTarget(action.destination),
        };
      case 'longPress':
      case 'long_press':
        return { ...action, target: escalateTarget(action.target) };
      case 'screenshot':
        return action.target ? { ...action, target: escalateTarget(action.target) } : action;
      case 'swipe': {
        const escalated: SwipeActionSpec = { ...action };
        if (this.isElementTarget(action.start)) {
          escalated.start = escalateTarget(action.start);
        }
        if (this.isElementTarget(action.end)) {
          escalated.end = escalateTarget(action.end);
        }
        return escalated;
      }
      default:
        return action;
    }
  }

  /**
   * 判断 Action 是否包含 ElementTarget
   */
  private hasElementTarget(action: AgentAction): boolean {
    return ['click', 'fill', 'press', 'press_key', 'scroll', 'select', 'drag', 'longPress', 'long_press', 'screenshot', 'swipe'].includes(
      action.type,
    );
  }

  /**
   * 判断对象是否为 ElementTarget
   */
  private isElementTarget(obj: unknown): obj is ElementTarget {
    return (
      typeof obj === 'object' &&
      obj !== null &&
      'kind' in obj &&
      typeof (obj as ElementTarget).kind === 'string'
    );
  }

  // ============================================================
  // 页面状态检测
  // ============================================================

  /**
   * 获取当前页面状态
   *
   * @returns 包含 URL、标题、DOM hash 的状态对象
   */
  private async getPageState(): Promise<{
    url: string;
    title: string;
    domHash: string;
  }> {
    try {
      const url = this.page.url();
      const title = await this.page.title();
      // DOM hash 通过页面 JS 计算
      const domHash = await this.page.evaluate(() => {
        return btoa(
          Array.from(document.body.innerHTML)
            .reduce((a, b) => {
              a = (a << 5) - a + b.charCodeAt(0);
              return a & a;
            }, 0)
            .toString(36),
        );
      });
      return { url, title, domHash };
    } catch {
      return { url: '', title: '', domHash: '' };
    }
  }

  /**
   * 检测页面变化
   *
   * 比较执行前后的页面状态，检测 URL、标题、DOM 是否发生变化。
   *
   * @param before - 执行前状态
   * @param after - 执行后状态
   * @returns PageChanges 变化信息
   */
  private detectPageChanges(
    before: { url: string; title: string; domHash: string },
    after: { url: string; title: string; domHash: string },
  ): PageChanges {
    const urlChanged = before.url !== after.url;
    const titleChanged = before.title !== after.title;
    const domHashChanged = before.domHash !== after.domHash;

    return {
      urlChanged,
      newUrl: urlChanged ? after.url : undefined,
      titleChanged: titleChanged || undefined,
      newTitle: titleChanged ? after.title : undefined,
      domHashChanged,
    };
  }

  // ============================================================
  // Trace 日志
  // ============================================================

  /**
   * 记录 Trace 日志
   *
   * 调用 BrowserTraceLogger 记录完整的执行步骤信息。
   *
   * @param action - 执行的 Action
   * @param result - 执行结果
   * @param startTime - 开始时间戳
   * @param safetyCheck - 安全检查结果
   * @param traceStepId - Trace 步骤 ID
   */
  private async logTrace(
    action: AgentAction,
    result: ActionResult,
    startTime: number,
    safetyCheck: SafetyResult,
    traceStepId: string,
  ): Promise<void> {
    if (!this.traceLogger) return;

    try {
      let url = '';
      let title = '';
      try {
        url = this.page.url();
        title = await this.page.title();
      } catch {
        // 页面可能已关闭
      }

      const traceStep: TraceStep = {
        stepIndex: this.stepCounter,
        traceStepId,
        timestamp: new Date().toISOString(),
        sessionId: this.sessionId,
        pageId: this.pageId,
        action,
        observation: {
          url,
          title,
          snapshotId: result.snapshotId,
          screenshotRef: result.screenshotRef,
        },
        result,
        duration: result.durationMs,
        safetyCheck,
      };

      await this.traceLogger.logStep(traceStep);
    } catch {
      // Trace 记录失败不应影响主流程
    }
  }

  // ============================================================
  // 错误处理
  // ============================================================

  /**
   * 全局错误分类
   *
   * 将未捕获的异常转换为标准 ActionError。
   *
   * @param err - 原始错误
   * @returns ActionError 标准化错误
   */
  private classifyGlobalError(err: Error): ActionError {
    const message = err.message || '';

    if (err instanceof playwrightErrors.TimeoutError || message.includes('timeout')) {
      return {
        code: ERROR_CODES.ACTION_TIMEOUT,
        source: 'action_executor',
        message: `Action 执行超时: ${message}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数',
      };
    }

    if (message.includes('closed') || message.includes('disconnected')) {
      return {
        code: ERROR_CODES.INVALID_SESSION,
        source: 'action_executor',
        message: `浏览器会话已断开: ${message}`,
        recoverable: false,
        suggestedAction: '重新创建会话',
      };
    }

    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      source: 'action_executor',
      message: `Action 执行失败: ${message}`,
      recoverable: false,
    };
  }

  /**
   * 从原始错误创建标准 ActionError
   *
   * @param err - 原始错误
   * @param source - 错误来源
   * @returns ActionError 标准化错误
   */
  private createActionError(err: Error, source?: string): ActionError {
    const message = err.message || '';

    if (err instanceof playwrightErrors.TimeoutError || message.includes('timeout')) {
      return {
        code: ERROR_CODES.ACTION_TIMEOUT,
        source: source || 'action',
        message: `操作超时: ${message}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数',
      };
    }

    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      source: source || 'action',
      message: `操作失败: ${message}`,
      recoverable: false,
    };
  }

  // ============================================================
  // 工具方法
  // ============================================================

  /**
   * 生成唯一的 Action ID
   *
   * 格式: action_<sessionId>_<timestamp>_<random>
   */
  private generateActionId(): string {
    const timestamp = Date.now().toString(36);
    const random = Math.random().toString(36).slice(2, 6);
    return `action_${this.sessionId.slice(0, 8)}_${timestamp}_${random}`;
  }

  /**
   * 生成唯一的 Trace Step ID
   *
   * 格式: step_<stepIndex>_<timestamp>_<random>
   */
  private generateTraceStepId(): string {
    const timestamp = Date.now().toString(36);
    const random = Math.random().toString(36).slice(2, 6);
    return `step_${this.stepCounter}_${timestamp}_${random}`;
  }

  /**
   * 延迟辅助函数
   */
  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /**
   * 更新元素映射表（当 snapshot 刷新时调用）
   *
   * @param elementMap - 新的元素映射表
   */
  public updateElementMap(elementMap: Map<string, ElementMapEntry>): void {
    this.resolver.updateElementMap(elementMap);
  }

  /**
   * 设置 ElementRegistry（用于 element_id 反查）
   *
   * @param registry - ElementRegistry 实例
   */
  public setElementRegistry(registry: ElementRegistry): void {
    this.elementRegistry = registry;
  }

  /**
   * 获取当前步骤计数
   */
  public getStepCount(): number {
    return this.stepCounter;
  }

  /**
   * 设置当前活跃 frame
   *
   * @param frame - Playwright Frame 实例；undefined 表示主 frame
   */
  public setActiveFrame(frame: Frame | undefined): void {
    this.activeFrame = frame;
    this.resolver.setActiveFrame(frame);
  }

  /**
   * 获取当前活跃 frame
   * @returns 当前活跃 Frame；undefined 表示主 frame
   */
  public getActiveFrame(): Frame | undefined {
    return this.activeFrame;
  }
}

export default ActionExecutor;
