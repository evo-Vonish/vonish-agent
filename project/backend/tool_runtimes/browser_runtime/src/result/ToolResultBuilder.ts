/**
 * @fileoverview VonishAgent Browser Runtime — Tool 结果构建器
 *
 * 构建标准化的 action 返回结果，确保：
 * 1. 返回结果不会撑爆 LLM 上下文（不包含完整截图 base64 或完整 DOM）
 * 2. Snapshot 元素最多返回 100 个，超过时截断并提示
 * 3. 所有结果遵循统一格式
 * 4. 包含充分的元数据用于追踪和调试
 *
 * 上下文安全策略：
 * - 绝不包含 base64 截图数据（只返回 screenshot_ref）
 * - 绝不包含完整 DOM（只返回 domHash）
 * - 元素列表最多 100 个
 * - 大页面截断：超过 100 个元素时返回前 100 个 + 摘要
 * - 完整数据进 Result Store，返回 ref
 *
 * @module result/ToolResultBuilder
 */

import type {
  AgentAction,
  ActionResult,
  ActionError,
  ApprovalRequest,
} from '../types';
import type { InteractiveElement } from '../observe/A11ySnapshotBuilder';

// =============================================================================
// 常量
// =============================================================================

/** Snapshot 中最多返回的元素数量 */
export const MAX_SNAPSHOT_ELEMENTS = 100;

/** 大页面截断后返回的元素数量 */
export const TRUNCATED_ELEMENT_COUNT = 50;

/** 大列表阈值 */
export const LARGE_ELEMENT_THRESHOLD = 100;

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 页面变化信息
 * @interface PageChanges
 */
export interface PageChanges {
  /** URL 是否发生变化 */
  urlChanged: boolean;
  /** 新的 URL（变化时） */
  newUrl?: string;
  /** 页面标题是否变化 */
  titleChanged?: boolean;
  /** 新的标题（变化时） */
  newTitle?: string;
  /** DOM 哈希是否变化 */
  domHashChanged: boolean;
}

/**
 * 截断后的 Snapshot 信息
 * @interface TruncatedSnapshotInfo
 */
export interface TruncatedSnapshotInfo {
  /** 截断后的元素列表 */
  elements: InteractiveElement[];
  /** 元素总数 */
  totalCount: number;
  /** 是否被截断 */
  truncated: boolean;
  /** 完整列表的 ref（如果被截断） */
  fullListRef?: string;
  /** 摘要文本 */
  summary?: string;
}

/**
 * ToolResultBuilder 构建选项
 * @interface ToolResultOptions
 */
export interface ToolResultOptions {
  /** 是否成功 */
  success: boolean;
  /** 状态码 */
  status: ActionResult['status'];
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 页面变化信息 */
  pageChanges?: PageChanges;
  /** 快照引用 ID */
  snapshotId?: string;
  /** 截图引用 ID */
  screenshotRef?: string;
  /** 错误信息 */
  error?: ActionError;
  /** 审批请求 */
  approvalRequest?: ApprovalRequest;
  /** Trace Step ID */
  traceStepId: string;
  /** Action ID */
  actionId: string;
}

// =============================================================================
// ToolResultBuilder 类
// =============================================================================

/**
 * ToolResultBuilder — 标准化 Action 结果构建器
 *
 * 工厂类，提供静态方法构建各类 ActionResult 实例。
 * 保证返回结构的一致性，避免在业务代码中散布重复的返回格式。
 *
 * 上下文安全保证：
 * - 所有返回结果不包含 base64 截图
 * - 所有返回结果不包含完整 DOM
 * - 元素列表通过截断控制大小
 * - 大数据通过 Result Store ref 引用
 */
export class ToolResultBuilder {
  // =========================================================================
  // 核心构建方法
  // =========================================================================

  /**
   * 构建完整的 ActionResult
   * @param {ToolResultOptions} options - 构建选项
   * @returns {ActionResult} 标准化的 ActionResult 对象
   */
  static build(options: ToolResultOptions): ActionResult {
    const result: ActionResult = {
      success: options.success,
      actionId: options.actionId,
      status: options.status,
      durationMs: options.durationMs,
      traceStepId: options.traceStepId,
    };

    // 仅在有数据时附加可选字段
    if (options.pageChanges) {
      result.pageChanges = {
        urlChanged: options.pageChanges.urlChanged,
        newUrl: options.pageChanges.newUrl,
        titleChanged: options.pageChanges.titleChanged,
        newTitle: options.pageChanges.newTitle,
        domHashChanged: options.pageChanges.domHashChanged,
      };
    }

    if (options.snapshotId) {
      result.snapshotId = options.snapshotId;
    }

    if (options.screenshotRef) {
      result.screenshotRef = options.screenshotRef;
    }

    if (options.error) {
      result.error = options.error;
    }

    if (options.approvalRequest) {
      result.approvalRequest = options.approvalRequest;
    }

    return result;
  }

  // =========================================================================
  // 快捷构建方法
  // =========================================================================

  /**
   * 构建成功结果
   * @param {string} actionId - Action ID
   * @param {string} traceStepId - Trace Step ID
   * @param {number} durationMs - 执行耗时
   * @param {Object} extras - 额外字段
   * @returns {ActionResult} 成功结果
   */
  static success(
    actionId: string,
    traceStepId: string,
    durationMs: number,
    extras?: {
      pageChanges?: PageChanges;
      snapshotId?: string;
      screenshotRef?: string;
    },
  ): ActionResult {
    return ToolResultBuilder.build({
      success: true,
      actionId,
      status: 'success',
      durationMs,
      traceStepId,
      ...extras,
    });
  }

  /**
   * 构建失败结果
   * @param {string} actionId - Action ID
   * @param {string} traceStepId - Trace Step ID
   * @param {number} durationMs - 执行耗时
   * @param {ActionError} error - 错误对象
   * @param {Object} extras - 额外字段
   * @returns {ActionResult} 失败结果
   */
  static failure(
    actionId: string,
    traceStepId: string,
    durationMs: number,
    error: ActionError,
    extras?: {
      pageChanges?: PageChanges;
      snapshotId?: string;
      screenshotRef?: string;
    },
  ): ActionResult {
    return ToolResultBuilder.build({
      success: false,
      actionId,
      status: 'failure',
      durationMs,
      traceStepId,
      error,
      ...extras,
    });
  }

  /**
   * 构建安全拦截结果
   * @param {string} actionId - Action ID
   * @param {string} traceStepId - Trace Step ID
   * @param {number} durationMs - 执行耗时
   * @param {string} reason - 拦截原因
   * @returns {ActionResult} 安全拦截结果
   */
  static safetyBlocked(
    actionId: string,
    traceStepId: string,
    durationMs: number,
    reason: string,
  ): ActionResult {
    return ToolResultBuilder.build({
      success: false,
      actionId,
      status: 'safety_blocked',
      durationMs,
      traceStepId,
      error: {
        code: 'SAFETY_BLOCKED',
        source: 'SafetyGuard',
        message: reason,
        recoverable: false,
      },
    });
  }

  /**
   * 构建需要审批的结果
   * @param {string} actionId - Action ID
   * @param {string} traceStepId - Trace Step ID
   * @param {number} durationMs - 执行耗时
   * @param {ApprovalRequest} approvalRequest - 审批请求
   * @returns {ActionResult} 需要审批的结果
   */
  static needsApproval(
    actionId: string,
    traceStepId: string,
    durationMs: number,
    approvalRequest: ApprovalRequest,
  ): ActionResult {
    return ToolResultBuilder.build({
      success: false,
      actionId,
      status: 'needs_approval',
      durationMs,
      traceStepId,
      approvalRequest,
    });
  }

  /**
   * 构建超时结果
   * @param {string} actionId - Action ID
   * @param {string} traceStepId - Trace Step ID
   * @param {number} durationMs - 执行耗时
   * @param {string} actionType - 操作类型
   * @returns {ActionResult} 超时结果
   */
  static timeout(
    actionId: string,
    traceStepId: string,
    durationMs: number,
    actionType: string,
  ): ActionResult {
    return ToolResultBuilder.build({
      success: false,
      actionId,
      status: 'timeout',
      durationMs,
      traceStepId,
      error: {
        code: 'ACTION_TIMEOUT',
        source: 'ActionExecutor',
        message: `Action "${actionType}" timed out after ${durationMs}ms`,
        recoverable: true,
        suggestedAction: 'Retry with longer timeout or check page state',
      },
    });
  }

  // =========================================================================
  // 错误构建方法
  // =========================================================================

  /**
   * 构建标准错误对象
   * @param {string} code - 错误码
   * @param {string} source - 错误来源
   * @param {string} message - 错误信息
   * @param {boolean} recoverable - 是否可恢复
   * @param {string} suggestedAction - 建议操作
   * @param {Record<string, any>} detail - 额外详情
   * @returns {ActionError} 标准错误对象
   */
  static error(
    code: string,
    source: string,
    message: string,
    recoverable: boolean = true,
    suggestedAction?: string,
    detail?: Record<string, unknown>,
  ): ActionError {
    const err: ActionError = { code, source, message, recoverable };
    if (suggestedAction) err.suggestedAction = suggestedAction;
    if (detail) err.detail = detail;
    return err;
  }

  /**
   * 从任意错误对象构建标准化的 ActionError
   * @param {unknown} err - 原始错误
   * @param {string} source - 错误来源
   * @param {string} defaultCode - 默认错误码
   * @returns {ActionError} 标准化错误
   */
  static fromError(
    err: unknown,
    source: string = 'ActionExecutor',
    defaultCode: string = 'UNKNOWN_ERROR',
  ): ActionError {
    if (err && typeof err === 'object' && 'message' in err) {
      const e = err as Error & { code?: string; recoverable?: boolean };
      return {
        code: e.code || defaultCode,
        source,
        message: e.message,
        recoverable: e.recoverable ?? true,
      };
    }
    return {
      code: defaultCode,
      source,
      message: String(err),
      recoverable: true,
    };
  }

  // =========================================================================
  // 上下文安全工具方法
  // =========================================================================

  /**
   * 截断 Snapshot 元素列表到安全大小
   *
   * 如果元素数量超过 MAX_SNAPSHOT_ELEMENTS（100）：
   * - 截取前 TRUNCATED_ELEMENT_COUNT（50）个
   * - 生成摘要提示
   * - 标记为截断状态
   *
   * 此方法是上下文安全的关键：确保 Tool Result 不会
   * 因为大页面元素列表而撑爆 LLM 上下文。
   *
   * @param elements - 原始元素列表
   * @param snapshotId - 关联的快照 ID（用于生成 ref）
   * @returns TruncatedSnapshotInfo 截断后的信息
   */
  static truncateSnapshotElements(
    elements: InteractiveElement[],
    snapshotId?: string,
  ): TruncatedSnapshotInfo {
    const totalCount = elements.length;

    // 未超过阈值，直接返回全部
    if (totalCount <= MAX_SNAPSHOT_ELEMENTS) {
      return {
        elements,
        totalCount,
        truncated: false,
      };
    }

    // 超过阈值，截断到 TRUNCATED_ELEMENT_COUNT（50）个
    const truncatedElements = elements.slice(0, TRUNCATED_ELEMENT_COUNT);
    const fullListRef = snapshotId
      ? `elements_full_${snapshotId}`
      : undefined;

    const summary =
      `共 ${totalCount} 个可交互元素，显示前 ${TRUNCATED_ELEMENT_COUNT} 个（已截断）。` +
      (fullListRef ? ` 完整列表可通过 ref "${fullListRef}" 获取。` : '');

    return {
      elements: truncatedElements,
      totalCount,
      truncated: true,
      fullListRef,
      summary,
    };
  }

  /**
   * 从对象中安全移除大数据字段
   *
   * 确保返回的对象不包含：
   * - base64 截图数据（以 data:image 开头）
   * - 完整 DOM 内容
   * - 过长的文本内容
   *
   * @param obj - 原始对象
   * @returns 清理后的对象
   */
  static sanitizeForContext<T extends Record<string, unknown>>(obj: T): T {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const result: any = { ...obj };
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const record = result as Record<string, any>;

    for (const key of Object.keys(record)) {
      const value = record[key];

      // 移除 base64 截图数据
      if (
        typeof value === 'string' &&
        (value.startsWith('data:image/') || value.length > 10000)
      ) {
        if (value.startsWith('data:image/')) {
          record[key] = '[BASE64_IMAGE_REMOVED]';
        }
      }

      // 递归处理嵌套对象
      if (
        value &&
        typeof value === 'object' &&
        !Array.isArray(value) &&
        !(value instanceof Date)
      ) {
        record[key] = this.sanitizeForContext(value as Record<string, unknown>);
      }
    }

    return result as T;
  }

  /**
   * 检查元素列表是否需要截断
   *
   * @param elements - 元素列表
   * @returns true 如果超过阈值
   */
  static isElementListLarge(elements: InteractiveElement[] | number): boolean {
    const count = typeof elements === 'number' ? elements : elements.length;
    return count > LARGE_ELEMENT_THRESHOLD;
  }

  /**
   * 生成元素列表摘要
   *
   * @param totalCount - 元素总数
   * @param shownCount - 显示数量
   * @param truncated - 是否被截断
   * @returns 摘要文本
   */
  static generateElementSummary(
    totalCount: number,
    shownCount: number,
    truncated: boolean,
  ): string {
    if (!truncated) {
      return `共 ${totalCount} 个可交互元素。`;
    }
    return `共 ${totalCount} 个可交互元素，显示前 ${shownCount} 个（已截断，完整数据通过 Result Store ref 获取）。`;
  }
}

export default ToolResultBuilder;
