/**
 * EventBus.ts
 * 浏览器运行时事件总线
 *
 * 用于 SSE 推送和跨模块事件通知。
 * 每个 session 有独立的事件流，避免串话。
 */

import { EventEmitter } from 'events';

/** 浏览器运行时事件类型 */
export type BrowserRuntimeEvent =
  | { type: 'browser_run_started'; runId: string; sessionId: string; url: string; timestamp: string }
  | { type: 'browser_step_started'; runId: string; stepIndex: number; actionType: string; actionSummary: string; timestamp: string }
  | { type: 'browser_step_success'; runId: string; stepIndex: number; actionType: string; durationMs: number; urlChanged: boolean; newUrl?: string; newTitle?: string; screenshotRef?: string; timestamp: string }
  | { type: 'browser_step_failed'; runId: string; stepIndex: number; actionType: string; errorCode: string; errorMessage: string; recoverable: boolean; timestamp: string }
  | { type: 'approval_required'; runId: string; traceStepId: string; actionType: string; target: string; riskLevel: string; reason: string; action?: unknown; screenshotRef?: string; timeoutAt: string; timestamp: string }
  | { type: 'approval_resolved'; runId: string; traceStepId: string; decision: 'approved' | 'denied'; comment?: string; timestamp: string }
  | { type: 'workflow_failure'; runId: string; reason: string; errorCode: string; timestamp: string }
  | { type: 'stalled'; runId: string; reason: string; durationSeconds: number; timestamp: string };

/** Session 事件总线 */
class SessionEventBus {
  private emitter = new EventEmitter();
  private listeners = new Set<(event: BrowserRuntimeEvent) => void>();

  emit(event: BrowserRuntimeEvent): void {
    this.emitter.emit('event', event);
    for (const cb of this.listeners) {
      cb(event);
    }
  }

  on(callback: (event: BrowserRuntimeEvent) => void): () => void {
    this.listeners.add(callback);
    return () => this.listeners.delete(callback);
  }

  dispose(): void {
    this.listeners.clear();
    this.emitter.removeAllListeners();
  }
}

/** 全局事件总线管理器 */
export class EventBus {
  private buses = new Map<string, SessionEventBus>();

  /** 获取或创建 session 的事件总线 */
  getBus(sessionId: string): SessionEventBus {
    let bus = this.buses.get(sessionId);
    if (!bus) {
      bus = new SessionEventBus();
      this.buses.set(sessionId, bus);
    }
    return bus;
  }

  /** 发送事件到指定 session */
  emit(sessionId: string, event: BrowserRuntimeEvent): void {
    this.getBus(sessionId).emit(event);
  }

  /** 清理 session 的事件总线 */
  cleanup(sessionId: string): void {
    const bus = this.buses.get(sessionId);
    if (bus) {
      bus.dispose();
      this.buses.delete(sessionId);
    }
  }
}

/** 全局单例 */
export const eventBus = new EventBus();
