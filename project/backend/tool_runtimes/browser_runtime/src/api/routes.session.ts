/**
 * @fileoverview VonishAgent Browser Runtime — 会话管理路由
 *
 * 提供浏览器会话的创建、关闭和列表管理。
 * 所有 session 操作通过 BrowserSessionManager 统一管理。
 *
 * 路由：
 *   POST /api/browser/open    — 创建 session，打开页面
 *   POST /api/browser/close   — 关闭 session
 *   GET  /api/browser/sessions — 列出所有 session
 *
 * @module api/routes.session
 */

import type { FastifyInstance, FastifyPluginOptions, FastifyRequest, FastifyReply } from 'fastify';
import type { SessionConfig } from '../types';

/**
 * 创建会话请求体
 * @interface CreateSessionRequest
 */
interface CreateSessionRequest {
  /** 会话 ID（可选，不传则自动生成） */
  session_id?: string;
  /** 目标 URL */
  url: string;
  /** 是否无头模式 */
  headless?: boolean;
  /** 视口宽度 */
  viewport_width?: number;
  /** 视口高度 */
  viewport_height?: number;
  /** 用户代理 */
  user_agent?: string;
  /** 语言区域 */
  locale?: string;
  /** 时区 */
  timezone?: string;
}

/**
 * 关闭会话请求体
 * @interface CloseSessionRequest
 */
interface CloseSessionRequest {
  /** 会话 ID */
  session_id: string;
}

/**
 * 创建会话响应
 * @interface CreateSessionResponse
 */
interface CreateSessionResponse {
  /** 是否成功 */
  success: boolean;
  /** 会话 ID */
  session_id: string;
  /** 页面 ID */
  page_id: string;
  /** 当前 URL */
  url: string;
  /** 页面标题 */
  title: string;
  /** 视口尺寸 */
  viewport: { width: number; height: number };
  /** Browser Runtime is always headless; UI is mirrored in Workbench. */
  headless: boolean;
}

/**
 * 关闭会话响应
 * @interface CloseSessionResponse
 */
interface CloseSessionResponse {
  /** 是否成功 */
  success: boolean;
  /** 会话 ID */
  session_id: string;
  /** 关闭消息 */
  message: string;
}

/**
 * 会话列表项
 * @interface SessionListItem
 */
interface SessionListItem {
  session_id: string;
  page_count: number;
  urls: string[];
  created_at: string;
}

/**
 * 会话列表响应
 * @interface SessionListResponse
 */
interface SessionListResponse {
  sessions: SessionListItem[];
  total: number;
}

/**
 * 标准错误响应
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
 * 注册会话管理路由
 *
 * @param {FastifyInstance} fastify - Fastify 实例
 * @param {FastifyPluginOptions} _opts - 插件选项
 * @returns {Promise<void>}
 */
export default async function sessionRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  const log = fastify.log;

  /**
   * POST /api/browser/open — 创建/打开浏览器会话和页面
   *
   * 请求体：
   *   {
   *     "session_id": "可选，自定义会话ID",
   *     "url": "目标URL（必填）",
   *     "headless": false,
   *     "viewport_width": 1280,
   *     "viewport_height": 720
   *   }
   *
   * 成功响应：
   *   {
   *     "success": true,
   *     "session_id": "xxx",
   *     "page_id": "page_0",
   *     "url": "https://example.com",
   *     "title": "Example",
   *     "viewport": { "width": 1280, "height": 720 }
   *   }
   */
  fastify.post<{
    Body: CreateSessionRequest;
    Reply: CreateSessionResponse | ErrorResponse;
  }>('/api/browser/open', async (request, reply) => {
    const sessionManager = (fastify as any).browserSessionManager;
    if (!sessionManager) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Browser session manager not initialized',
      };
    }

    const { url, session_id, viewport_width, viewport_height, user_agent, locale, timezone } =
      request.body;

    // 参数校验
    if (!url || typeof url !== 'string') {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "url" is required and must be a string',
      };
    }

    try {
      // 构建 SessionConfig
      const viewport = {
        width: viewport_width || (fastify as any).runtimeConfig?.defaultViewport?.width || 1280,
        height: viewport_height || (fastify as any).runtimeConfig?.defaultViewport?.height || 720,
      };
      const config: Partial<SessionConfig> = {
        // VonishAgent mirrors browser state inside the Workbench. The runtime
        // must never pop a native Chrome window, regardless of request payload.
        headless: true,
        viewport,
      };

      if (user_agent) config.userAgent = user_agent;
      if (locale) config.locale = locale;
      if (timezone) config.timezone = timezone;

      log.info({ url, session_id, headless: config.headless }, 'Creating browser session');

      // 调用 SessionManager 创建 session 并打开目标 URL
      const result = await sessionManager.createSession({
        url,
        sessionId: session_id,
        headless: config.headless,
        viewportWidth: viewport.width,
        viewportHeight: viewport.height,
        userAgent: config.userAgent,
        locale: config.locale,
        timezone: config.timezone,
        persistentContext: config.persistentContext,
        storageStatePath: config.storageStatePath,
      });

      reply.status(201);
      return {
        success: true,
        session_id: result.sessionId,
        page_id: result.pageId,
        url: result.url,
        title: result.title,
        viewport,
        headless: true,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, url }, 'Failed to create browser session');

      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: `Failed to create session: ${message}`,
      };
    }
  });

  /**
   * POST /api/browser/close — 关闭浏览器会话
   *
   * 请求体：
   *   { "session_id": "xxx" }
   *
   * 成功响应：
   *   { "success": true, "session_id": "xxx", "message": "Session closed" }
   */
  fastify.post<{
    Body: CloseSessionRequest;
    Reply: CloseSessionResponse | ErrorResponse;
  }>('/api/browser/close', async (request, reply) => {
    const sessionManager = (fastify as any).browserSessionManager;
    if (!sessionManager) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Browser session manager not initialized',
      };
    }

    const { session_id } = request.body;

    if (!session_id) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "session_id" is required',
      };
    }

    try {
      // 关闭 session 前结束 trace
      const traceLogger = (fastify as any).traceLogger;
      if (traceLogger) {
        traceLogger.finalizeSession(session_id);

        // 保存 trace 到文件
        const trace = traceLogger.getTraceForSession(session_id);
        if (trace) {
          const traceStore = (fastify as any).traceStore;
          if (traceStore) {
            await traceStore.save(trace);
          }
        }
      }

      await sessionManager.closeSession(session_id);

      log.info({ session_id }, 'Browser session closed');

      reply.status(200);
      return {
        success: true,
        session_id,
        message: 'Session closed successfully',
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.warn({ err: message, session_id }, 'Error closing session');

      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_SESSION',
        error_message: `Failed to close session: ${message}`,
      };
    }
  });

  /**
   * GET /api/browser/sessions — 列出所有活跃会话
   *
   * 响应：
   *   {
   *     "sessions": [
   *       { "session_id": "xxx", "page_count": 1, "urls": ["https://..."], "created_at": "..." }
   *     ],
   *     "total": 1
   *   }
   */
  fastify.get<{
    Reply: SessionListResponse | ErrorResponse;
  }>('/api/browser/sessions', async (_request, reply) => {
    const sessionManager = (fastify as any).browserSessionManager;
    if (!sessionManager) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Browser session manager not initialized',
      } as any;
    }

    try {
      const sessions = sessionManager.listSessions
        ? sessionManager.listSessions()
        : [];

      const items: SessionListItem[] = sessions.map((s: any) => ({
        session_id: s.sessionId,
        page_count: s.pageCount || 0,
        urls: s.urls || [],
        created_at: s.createdAt,
      }));

      reply.status(200);
      return {
        sessions: items,
        total: items.length,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message }, 'Failed to list sessions');

      reply.status(500);
      return {
        sessions: [],
        total: 0,
      };
    }
  });

  /**
   * POST /api/browser/content — 返回当前活动页渲染后的完整 HTML
   *
   * 供 VonishAgent 的 web_scrape / 应用内阅读视图复用本运行时已有的浏览器渲染能力，
   * 避免为抓取再安装第二套 Chromium。取活动页 page.content() 原样返回，
   * 交给上层（Scrapling Selector）做选择器抽取 / 阅读器排版。
   *
   * 请求体: { "session_id": "xxx", "page_id"?: "yyy" }
   * 成功:   { "success": true, "session_id", "url", "html" }
   */
  fastify.post<{
    Body: { session_id: string; page_id?: string };
  }>('/api/browser/content', async (request, reply) => {
    const sessionManager = (fastify as any).browserSessionManager;
    if (!sessionManager) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Browser session manager not initialized',
      };
    }

    const { session_id } = (request.body || {}) as { session_id?: string };
    if (!session_id) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "session_id" is required',
      };
    }

    if (sessionManager.hasSession && !sessionManager.hasSession(session_id)) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_SESSION',
        error_message: `Session not found: ${session_id}`,
      };
    }

    try {
      const page = sessionManager.getActivePage(session_id);
      if (!page) {
        reply.status(400);
        return {
          success: false,
          error_code: 'INVALID_SESSION',
          error_message: `No active page for session: ${session_id}`,
        };
      }
      const html: string = await page.content();
      reply.status(200);
      return {
        success: true,
        session_id,
        url: page.url(),
        html,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, session_id }, 'Failed to get page content');
      reply.status(500);
      return {
        success: false,
        error_code: 'CONTENT_FETCH_FAILED',
        error_message: `Failed to get page content: ${message}`,
      };
    }
  });
}
