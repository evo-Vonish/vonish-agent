/**
 * @fileoverview VonishAgent Browser Runtime — Trace 日志记录器
 *
 * 记录每一次浏览器操作的完整生命周期：
 *   - Action 请求（类型、目标、参数）
 *   - Observation（页面状态、URL、标题、截图）
 *   - Result（成功/失败、错误、耗时）
 *   - Safety Check（风险等级、触发规则）
 *   - Timing（开始时间、结束时间、耗时）
 *
 * Trace 数据存储在内存中，按 sessionId 分组，
 * 支持导出完整 trace JSON 用于调试和审计。
 *
 * @module trace/BrowserTraceLogger
 */

import { randomUUID } from 'crypto';
import type {
  AgentAction,
  ActionResult,
  SafetyResult,
  BrowserTrace,
  BrowserTraceStep,
} from '../types';

/**
 * Step 构建器选项
 * @interface StepBuilderOptions
 */
export interface StepBuilderOptions {
  /** 会话 ID */
  sessionId: string;
  /** 页面 ID */
  pageId: string;
  /** 执行的 Action */
  action: AgentAction;
  /** 当前 URL */
  currentUrl: string;
  /** 当前标题 */
  currentTitle: string;
}

/**
 * Step 完成选项
 * @interface StepCompletionOptions
 */
export interface StepCompletionOptions {
  /** Action 执行结果 */
  result: ActionResult;
  /** 安全检查结果 */
  safetyCheck: SafetyResult;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 快照 ID */
  snapshotId?: string;
  /** 截图引用 */
  screenshotRef?: string;
}

/**
 * 正在进行中的 Step 记录（内部使用）
 * @interface InProgressStep
 */
interface InProgressStep {
  stepIndex: number;
  traceStepId: string;
  startedAt: number;
  sessionId: string;
  pageId: string;
  action: AgentAction;
  url: string;
  title: string;
}

/**
 * BrowserTraceLogger — Trace 日志记录器
 *
 * 单例模式管理所有 session 的 trace 数据。
 * 每个 session 对应一个 BrowserTrace，包含多个 BrowserTraceStep。
 */
export class BrowserTraceLogger {
  /** 每个 session 的 trace 记录：sessionId -> BrowserTrace */
  private traces: Map<string, BrowserTrace> = new Map();
  /** 每个 session 的 step 计数器 */
  private stepCounters: Map<string, number> = new Map();
  /** 正在进行中的 step：traceStepId -> InProgressStep */
  private inProgressSteps: Map<string, InProgressStep> = new Map();

  /**
   * 创建或获取指定 session 的 trace 记录
   * @param {string} sessionId - 会话 ID
   * @returns {BrowserTrace} Trace 记录
   */
  private getOrCreateTrace(sessionId: string): BrowserTrace {
    let trace = this.traces.get(sessionId);
    if (!trace) {
      trace = {
        sessionId,
        startedAt: new Date().toISOString(),
        steps: [],
        stepCount: 0,
      };
      this.traces.set(sessionId, trace);
      this.stepCounters.set(sessionId, 0);
    }
    return trace;
  }

  /**
   * 生成唯一的 Trace Step ID
   * @returns {string} UUID
   */
  private generateStepId(): string {
    return randomUUID();
  }

  /**
   * 开始记录一个新 Step
   *
   * 在 Action 执行前调用，记录初始状态。
   * 返回 traceStepId 用于后续 endStep 关联。
   *
   * @param {StepBuilderOptions} options - Step 选项
   * @returns {string} traceStepId — 用于 endStep 关联
   */
  startStep(options: StepBuilderOptions): string {
    const { sessionId, pageId, action, currentUrl, currentTitle } = options;

    // 确保 trace 存在
    const trace = this.getOrCreateTrace(sessionId);

    // 获取并递增 step 序号
    let counter = this.stepCounters.get(sessionId) || 0;
    const stepIndex = counter;
    counter += 1;
    this.stepCounters.set(sessionId, counter);

    // 生成 Step ID
    const traceStepId = this.generateStepId();

    // 记录进行中状态
    const inProgress: InProgressStep = {
      stepIndex,
      traceStepId,
      startedAt: Date.now(),
      sessionId,
      pageId,
      action,
      url: currentUrl,
      title: currentTitle,
    };
    this.inProgressSteps.set(traceStepId, inProgress);

    return traceStepId;
  }

  /**
   * 结束记录一个 Step
   *
   * 在 Action 执行后调用，补全结果信息。
   * 将完整的 step 数据写入 trace。
   *
   * @param {string} traceStepId - startStep 返回的 ID
   * @param {StepCompletionOptions} options - 完成选项
   * @returns {BrowserTraceStep | null} 完成的 step（如果 startStep 未找到则返回 null）
   */
  endStep(
    traceStepId: string,
    options: StepCompletionOptions,
  ): BrowserTraceStep | null {
    const inProgress = this.inProgressSteps.get(traceStepId);
    if (!inProgress) {
      // startStep 可能未被调用，返回 null
      return null;
    }

    // 从进行中移除
    this.inProgressSteps.delete(traceStepId);

    // 计算耗时（优先使用传入值，否则自行计算）
    const duration =
      options.durationMs || Date.now() - inProgress.startedAt;

    // 构建完整 Step
    const step: BrowserTraceStep = {
      stepIndex: inProgress.stepIndex,
      traceStepId: inProgress.traceStepId,
      timestamp: new Date(inProgress.startedAt).toISOString(),
      sessionId: inProgress.sessionId,
      pageId: inProgress.pageId,
      action: inProgress.action,
      observation: {
        url: inProgress.url,
        title: inProgress.title,
        snapshotId: options.snapshotId,
        screenshotRef: options.screenshotRef,
      },
      result: options.result,
      duration,
      safetyCheck: options.safetyCheck,
    };

    // 写入 trace
    const trace = this.traces.get(inProgress.sessionId);
    if (trace) {
      trace.steps.push(step);
      trace.stepCount = trace.steps.length;
    }

    return step;
  }

  /**
   * 记录一个完整的 Step（一次性记录，无需 start/end）
   *
   * @param {StepBuilderOptions} stepInfo - Step 基本信息
   * @param {StepCompletionOptions} completion - Step 完成信息
   * @returns {BrowserTraceStep} 完整的 Step 记录
   */
  logStep(
    stepInfo: StepBuilderOptions,
    completion: StepCompletionOptions,
  ): BrowserTraceStep {
    const traceStepId = this.startStep(stepInfo);
    const step = this.endStep(traceStepId, completion);
    if (!step) {
      // 正常情况下不会发生，作为兜底
      throw new Error(`Failed to log step: ${traceStepId}`);
    }
    return step;
  }

  /**
   * 获取指定 session 的完整 trace
   * @param {string} sessionId - 会话 ID
   * @returns {BrowserTrace | null} Trace 记录，不存在返回 null
   */
  getTraceForSession(sessionId: string): BrowserTrace | null {
    const trace = this.traces.get(sessionId);
    return trace ? this.cloneTrace(trace) : null;
  }

  /**
   * 获取所有 trace
   * @returns {Map<string, BrowserTrace>} sessionId -> Trace 映射
   */
  getAllTraces(): Map<string, BrowserTrace> {
    const result = new Map<string, BrowserTrace>();
    for (const [sid, trace] of this.traces.entries()) {
      result.set(sid, this.cloneTrace(trace));
    }
    return result;
  }

  /**
   * 获取指定 session 的 step 数量
   * @param {string} sessionId - 会话 ID
   * @returns {number} Step 数量
   */
  getStepCount(sessionId: string): number {
    const trace = this.traces.get(sessionId);
    return trace?.steps.length || 0;
  }

  /**
   * 结束指定 session 的 trace
   * @param {string} sessionId - 会话 ID
   */
  finalizeSession(sessionId: string): void {
    const trace = this.traces.get(sessionId);
    if (trace) {
      trace.endedAt = new Date().toISOString();
    }
  }

  /**
   * 删除指定 session 的 trace（清理内存）
   * @param {string} sessionId - 会话 ID
   */
  removeTrace(sessionId: string): void {
    this.traces.delete(sessionId);
    this.stepCounters.delete(sessionId);
    // 清理可能遗留的进行中 step
    for (const [id, step] of this.inProgressSteps.entries()) {
      if (step.sessionId === sessionId) {
        this.inProgressSteps.delete(id);
      }
    }
  }

  /**
   * 导出 trace 为 JSON 字符串
   * @param {string} sessionId - 会话 ID
   * @returns {string | null} JSON 字符串
   */
  exportTrace(sessionId: string): string | null {
    const trace = this.getTraceForSession(sessionId);
    if (!trace) return null;
    return JSON.stringify(trace, null, 2);
  }

  /**
   * 导出所有 trace
   * @returns {Record<string, BrowserTrace>} sessionId -> Trace
   */
  exportAllTraces(): Record<string, BrowserTrace> {
    const result: Record<string, BrowserTrace> = {};
    for (const [sid, trace] of this.traces.entries()) {
      result[sid] = this.cloneTrace(trace);
    }
    return result;
  }

  /**
   * 深拷贝 trace 对象（防止外部修改内部数据）
   * @param {BrowserTrace} trace - 原始 trace
   * @returns {BrowserTrace} 深拷贝
   */
  private cloneTrace(trace: BrowserTrace): BrowserTrace {
    return JSON.parse(JSON.stringify(trace)) as BrowserTrace;
  }

  /**
   * 获取内存中 trace 数量（用于健康检查）
   * @returns {number} Trace 数量
   */
  getTraceCount(): number {
    return this.traces.size;
  }

  /**
   * 获取进行中 step 数量（用于调试泄漏）
   * @returns {number} 进行中 step 数量
   */
  getInProgressCount(): number {
    return this.inProgressSteps.size;
  }
}

/**
 * 全局 BrowserTraceLogger 单例
 */
export const traceLogger = new BrowserTraceLogger();

export default BrowserTraceLogger;
