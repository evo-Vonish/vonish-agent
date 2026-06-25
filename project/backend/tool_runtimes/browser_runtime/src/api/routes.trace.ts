/**
 * @fileoverview VonishAgent Browser Runtime — Trace 路由
 *
 * 提供 Trace 日志的查询功能：
 *   - GET /api/browser/trace/:sessionId — 获取 session 的完整 trace
 *
 * 审批功能已迁移至 routes.approval.ts
 *
 * @module api/routes.trace
 */

import type { FastifyInstance, FastifyPluginOptions } from 'fastify';
import type { BrowserTrace } from '../types';

/**
 * Trace 查询响应
 * @interface TraceResponse
 */
interface TraceResponse {
  /** 是否成功 */
  success: boolean;
  /** Session ID */
  session_id: string;
  /** Trace 数据 */
  trace: BrowserTrace | null;
  /** Step 数量 */
  step_count: number;
}

/**
 * 错误响应
 * @interface ErrorResponse
 */
interface ErrorResponse {
  /** 是否成功 */
  success: false;
  /** 错误码 */
  error_code: string;
  /** 错误信息 */
  error_message: string;
}

/**
 * 注册 Trace 路由
 *
 * @param {FastifyInstance} fastify - Fastify 实例
 * @param {FastifyPluginOptions} _opts - 插件选项
 * @returns {Promise<void>}
 */
export default async function traceRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  const log = fastify.log;

  /**
   * GET /api/browser/trace/:sessionId — 获取 session 的完整 trace
   *
   * 从内存中获取指定 session 的 trace 日志。
   * 如果内存中没有，尝试从文件系统加载。
   *
   * 响应：
   *   {
   *     "success": true,
   *     "session_id": "xxx",
   *     "trace": {
   *       "sessionId": "xxx",
   *       "startedAt": "2024-01-01T00:00:00.000Z",
   *       "steps": [...],
   *       "stepCount": 5
   *     },
   *     "step_count": 5
   *   }
   */
  fastify.get<{
    Params: { sessionId: string };
    Reply: TraceResponse | ErrorResponse;
  }>('/api/browser/trace/:sessionId', async (request, reply) => {
    const { sessionId } = request.params;
    const traceLogger = (fastify as any).traceLogger;
    const traceStore = (fastify as any).traceStore;

    if (!traceLogger) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Trace logger not initialized',
      };
    }

    try {
      // 先从内存中获取
      let trace = traceLogger.getTraceForSession(sessionId);

      // 内存中没有，尝试从文件系统加载
      if (!trace && traceStore) {
        trace = await traceStore.loadBySessionId(sessionId);
      }

      if (!trace) {
        reply.status(404);
        return {
          success: false,
          error_code: 'TRACE_NOT_FOUND',
          error_message: `No trace found for session "${sessionId}"`,
        };
      }

      reply.status(200);
      return {
        success: true,
        session_id: sessionId,
        trace,
        step_count: trace.steps.length,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, sessionId }, 'Failed to get trace');

      reply.status(500);
      return {
        success: false,
        error_code: 'TRACE_ERROR',
        error_message: `Failed to retrieve trace: ${message}`,
      };
    }
  });

}
