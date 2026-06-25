/**
 * routes.events.ts
 * SSE 事件流路由
 *
 * GET /api/browser/events/:sessionId
 * Content-Type: text/event-stream
 *
 * 推送事件：
 * - browser_run_started
 * - browser_step_started
 * - browser_step_success
 * - browser_step_failed
 * - approval_required
 * - approval_resolved
 * - workflow_failure
 * - stalled
 */

import type { FastifyInstance, FastifyPluginOptions } from 'fastify';
import { eventBus, type BrowserRuntimeEvent } from './EventBus';

function toSsePayload(sessionId: string, evt: BrowserRuntimeEvent | { type: string; timestamp?: string }) {
  const { type, ...payload } = evt as any;
  return {
    type,
    sessionId: (evt as any).sessionId || (evt as any).runId || sessionId,
    timestamp: (evt as any).timestamp || new Date().toISOString(),
    payload,
  };
}

export default async function eventRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  fastify.get<{
    Params: { sessionId: string };
  }>(
    '/api/browser/events/:sessionId',
    {
      // SSE 需要保持连接 open
      logLevel: 'warn',
    },
    async (request, reply) => {
      const { sessionId } = request.params;

      // 设置 SSE headers
      reply.raw.writeHead(200, {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache',
        Connection: 'keep-alive',
        'X-Accel-Buffering': 'no', // 禁用 Nginx 缓冲
      });

      // 发送初始连接成功事件
      const connected = toSsePayload(sessionId, {
        type: 'connected',
        timestamp: new Date().toISOString(),
      });
      reply.raw.write(`event: connected\n`);
      reply.raw.write(`data: ${JSON.stringify(connected)}\n\n`);

      // 订阅事件总线
      const unsubscribe = eventBus.getBus(sessionId).on((evt: BrowserRuntimeEvent) => {
        try {
          reply.raw.write(`event: ${evt.type}\n`);
          reply.raw.write(`data: ${JSON.stringify(toSsePayload(sessionId, evt))}\n\n`);
        } catch {
          // 客户端断开，忽略写入错误
        }
      });

      // 客户端断开时清理
      request.raw.on('close', () => {
        unsubscribe();
      });

      // 心跳（每 30 秒）
      const heartbeat = setInterval(() => {
        try {
          const heartbeatEvent = toSsePayload(sessionId, {
            type: 'heartbeat',
            timestamp: new Date().toISOString(),
          });
          reply.raw.write(`event: heartbeat\n`);
          reply.raw.write(`data: ${JSON.stringify(heartbeatEvent)}\n\n`);
        } catch {
          clearInterval(heartbeat);
        }
      }, 30000);

      request.raw.on('close', () => {
        clearInterval(heartbeat);
      });

      // 保持连接
      await new Promise<void>(() => {
        // 永远等待，直到客户端断开
      });
    },
  );
}
