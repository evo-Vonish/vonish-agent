/**
 * @fileoverview VonishAgent Browser Runtime — 健康检查路由
 *
 * 提供 /health 端点，用于：
 *   - 服务健康检查
 *   - Playwright 可用性验证
 *   - 活跃会话统计
 *   - 运行时版本信息
 *
 * @module api/routes.health
 */

import type { FastifyInstance, FastifyPluginOptions } from 'fastify';

/**
 * 健康检查响应
 * @interface HealthResponse
 */
interface HealthResponse {
  /** 服务是否正常 */
  ok: boolean;
  /** 运行时名称 */
  runtime: string;
  /** 版本号 */
  version: string;
  /** Playwright 是否可用 */
  playwright: boolean;
  /** 活跃会话数量 */
  active_sessions: number;
  /** 时间戳 */
  timestamp: string;
}

/**
 * 注册健康检查路由
 *
 * @param {FastifyInstance} fastify - Fastify 实例
 * @param {FastifyPluginOptions} _opts - 插件选项（未使用）
 * @returns {Promise<void>}
 */
export default async function healthRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  /**
   * GET /health — 健康检查
   *
   * 返回服务状态、版本、Playwright 可用性和活跃会话数。
   * 不包含敏感信息，可安全暴露给外部监控系统。
   */
  fastify.get<{ Reply: HealthResponse }>('/health', async (_request, reply) => {
    // 检查 Playwright 是否可用
    let playwrightAvailable = false;
    try {
      const { chromium } = await import('playwright-core');
      // 尝试连接浏览器（不启动，仅检查模块是否可加载）
      playwrightAvailable = typeof chromium.launch === 'function';
    } catch {
      playwrightAvailable = false;
    }

    // 从 app 实例获取会话管理器中的活跃会话数
    const sessionManager = (fastify as any).browserSessionManager;
    const activeSessions = sessionManager?.getSessionCount?.() || 0;

    const response: HealthResponse = {
      ok: true,
      runtime: (fastify as any).runtimeConfig?.runtimeName || 'browser_runtime',
      version: (fastify as any).runtimeConfig?.version || '0.1.0',
      playwright: playwrightAvailable,
      active_sessions: activeSessions,
      timestamp: new Date().toISOString(),
    };

    reply.status(200);
    return response;
  });
}
