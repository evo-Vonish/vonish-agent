/**
 * @fileoverview VonishAgent Browser Runtime — Fastify 服务器主文件
 *
 * 核心职责：
 *   1. 创建和配置 Fastify 实例
 *   2. 注册所有路由插件（health, session, observe, action, trace）
 *   3. 配置 CORS、日志、错误处理
 *   4. 检查 Playwright 可用性
 *   5. 初始化所有业务组件（SessionManager, SafetyGuard, TraceLogger 等）
 *   6. 提供优雅关闭：关闭所有 browser session 后退出
 *
 * @module server
 */

import Fastify, { type FastifyInstance, type FastifyError } from 'fastify';
import cors from '@fastify/cors';

// 配置
import { config, type RuntimeConfig } from './config';

// Session 管理
import { BrowserSessionManager } from './sessions/BrowserSessionManager';
import { downloadManager } from './sessions/DownloadManager';

// 安全模块
import { SafetyGuard } from './safety/SafetyGuard';

// Trace 模块
import { BrowserTraceLogger } from './trace/BrowserTraceLogger';
import { TraceStore } from './trace/TraceStore';

// Result 模块
import { ResultStoreClient } from './result/ResultStoreClient';
import { ToolResultBuilder } from './result/ToolResultBuilder';

// 观察构建器
import { ObservationBuilder } from './observe/ObservationBuilder';
import { ScreenshotStore } from './observe/ScreenshotStore';
import { ElementRegistry } from './observe/ElementRegistry';
import { LargeOutputRouter } from './result/LargeOutputRouter';

// 路由插件
import healthRoutes from './api/routes.health';
import sessionRoutes from './api/routes.session';
import observeRoutes from './api/routes.observe';
import actionRoutes from './api/routes.action';
import approvalRoutes from './api/routes.approval';
import traceRoutes from './api/routes.trace';
import eventRoutes from './api/routes.events';
import screenshotRoutes from './api/routes.screenshot';
import downloadRoutes from './api/routes.downloads';

/**
 * 服务器全局状态（附加到 Fastify 实例）
 * @interface ServerState
 */
interface ServerState {
  /** 运行时配置 */
  runtimeConfig: RuntimeConfig;
  /** 浏览器会话管理器 */
  browserSessionManager: any;
  /** 安全检查守卫 */
  safetyGuard: SafetyGuard;
  /** Trace 日志记录器 */
  traceLogger: BrowserTraceLogger;
  /** Trace 文件存储 */
  traceStore: TraceStore;
  /** 结果存储客户端 */
  resultStore: ResultStoreClient;
  /** 结果构建器 */
  resultBuilder: typeof ToolResultBuilder;
  /** 观察构建器（由外部注入或延迟初始化） */
  observationBuilder: any;
  /** 元素注册表（管理 snapshot -> elements 映射） */
  elementRegistry: any;
  /** 下载管理器 */
  downloadManager: typeof downloadManager;
}

/**
 * 声明 Fastify 实例扩展
 * 通过装饰器将业务组件附加到 fastify 实例，便于路由插件访问。
 */
declare module 'fastify' {
  interface FastifyInstance {
    runtimeConfig: RuntimeConfig;
    browserSessionManager: any;
    safetyGuard: SafetyGuard;
    traceLogger: BrowserTraceLogger;
    traceStore: TraceStore;
    resultStore: ResultStoreClient;
    resultBuilder: typeof ToolResultBuilder;
    observationBuilder: any;
    elementRegistry: ElementRegistry;
    downloadManager: typeof downloadManager;
  }
}

/**
 * 检查 Playwright 是否可用
 *
 * 尝试加载 playwright 模块，验证 chromium 浏览器是否可连接。
 * 如果不可用，服务仍然启动，但 health check 会标记 playwright: false。
 *
 * @returns {Promise<boolean>} Playwright 是否可用
 */
async function checkPlaywrightAvailability(): Promise<boolean> {
  try {
    const { chromium } = await import('playwright-core');
    // 尝试启动一个临时浏览器实例验证
    const browser = await chromium.launch({ headless: true, timeout: 10000 });
    await browser.close();
    return true;
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    console.warn(`[WARN] Playwright not available: ${message}`);
    return false;
  }
}

/**
 * 创建和配置 Fastify 服务器实例
 *
 * @returns {Promise<FastifyInstance>} 配置好的 Fastify 实例
 */
export async function createServer(): Promise<FastifyInstance> {
  // ===== 创建 Fastify 实例 =====
  const fastify = Fastify({
    logger: {
      level: config.logLevel,
      transport:
        process.env.NODE_ENV === 'development'
          ? {
              target: 'pino-pretty',
              options: {
                colorize: true,
                translateTime: 'SYS:standard',
                ignore: 'pid,hostname',
              },
            }
          : undefined,
    },
    // 请求体大小限制：50MB（用于接收大型 snapshot 数据）
    bodyLimit: 50 * 1024 * 1024,
    // 请求超时
    connectionTimeout: 65000,
    // Keep-Alive 超时
    keepAliveTimeout: 65000,
  });

  // ===== 注册 CORS =====
  await fastify.register(cors, {
    origin: true, // 允许所有来源（开发环境）
    methods: ['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'],
    allowedHeaders: ['Content-Type', 'Authorization'],
    credentials: true,
  });

  // ===== 注册全局错误处理钩子 =====
  fastify.setErrorHandler((error: FastifyError, request, reply) => {
    request.log.error(
      { err: error.message, code: error.code, stack: error.stack },
      'Request error',
    );

    // 标准化错误响应
    reply.status(error.statusCode || 500).send({
      success: false,
      error_code: error.code || 'INTERNAL_ERROR',
      error_message: error.message || 'An unexpected error occurred',
    });
  });

  // ===== 注册 404 处理 =====
  fastify.setNotFoundHandler((request, reply) => {
    request.log.warn({ path: request.url }, 'Route not found');
    reply.status(404).send({
      success: false,
      error_code: 'ROUTE_NOT_FOUND',
      error_message: `Route ${request.method} ${request.url} not found`,
    });
  });

  // ===== 检查 Playwright 可用性 =====
  const playwrightAvailable = await checkPlaywrightAvailability();
  if (!playwrightAvailable) {
    fastify.log.warn('Playwright is not available. Browser functionality will be limited.');
  } else {
    fastify.log.info('Playwright is available');
  }

  // ===== 初始化业务组件 =====
  fastify.log.info('Initializing business components...');

  // 安全守卫（硬编码规则）
  const safetyGuard = new SafetyGuard();

  // Trace 日志记录器
  const traceLogger = new BrowserTraceLogger();

  // Trace 文件存储
  const traceStore = new TraceStore({
    traceDir: config.traceDir,
    defaultRetentionMs: 7 * 24 * 60 * 60 * 1000, // 7 天
    autoCleanup: true,
  });

  // 结果存储客户端
  const resultStore = new ResultStoreClient({
    screenshotDir: config.screenshotDir,
    traceDir: config.traceDir,
  });

  // 初始化下载目录
  await downloadManager.initialize(config.downloadsDir);

  // 初始化存储目录
  await resultStore.initialize();
  await traceStore.initialize();

  // ===== 将组件附加到 Fastify 实例 =====
  fastify.decorate('runtimeConfig', config);
  fastify.decorate('safetyGuard', safetyGuard);
  fastify.decorate('traceLogger', traceLogger);
  fastify.decorate('traceStore', traceStore);
  fastify.decorate('resultStore', resultStore);
  fastify.decorate('resultBuilder', ToolResultBuilder);
  // 初始化 Browser Session Manager
  const browserSessionManager = new BrowserSessionManager();
  fastify.decorate('browserSessionManager', browserSessionManager);

  // 初始化 Observation Builder（需要 ScreenshotStore）
  const screenshotStore = new ScreenshotStore(config.screenshotDir);
  const observationBuilder = new ObservationBuilder(screenshotStore);

  // 初始化 LargeOutputRouter（处理大页面元素列表截断）
  const largeOutputRouter = new LargeOutputRouter(resultStore);
  observationBuilder.setLargeOutputRouter(largeOutputRouter);

  fastify.decorate('observationBuilder', observationBuilder);
  fastify.decorate('screenshotStore', screenshotStore);
  fastify.decorate('largeOutputRouter', largeOutputRouter);

  // 初始化 ElementRegistry（使用模块单例，确保与 observe 路由使用同一实例）
  const { elementRegistry } = await import('./observe/ElementRegistry');
  fastify.decorate('elementRegistry', elementRegistry);
  fastify.decorate('downloadManager', downloadManager);

  // ===== 注册路由插件 =====
  await fastify.register(healthRoutes, { prefix: '' });
  await fastify.register(sessionRoutes, { prefix: '' });
  await fastify.register(observeRoutes, { prefix: '' });
  await fastify.register(actionRoutes, { prefix: '' });
  await fastify.register(approvalRoutes, { prefix: '' });
  await fastify.register(traceRoutes, { prefix: '' });
  await fastify.register(eventRoutes, { prefix: '' });
  await fastify.register(screenshotRoutes, { prefix: '' });
  await fastify.register(downloadRoutes, { prefix: '' });

  fastify.log.info('All routes registered');

  // ===== 启动 idle session 定时清理（默认 60 秒）=====
  const cleanupIntervalMs = Number(process.env.SESSION_CLEANUP_INTERVAL_MS) || 60000;
  const cleanupInterval = setInterval(async () => {
    try {
      const removed = await browserSessionManager.cleanupExpiredSessions();
      if (removed.length > 0) {
        fastify.log.info({ removedSessions: removed }, 'Expired sessions cleaned up');
      }
    } catch (err) {
      fastify.log.warn({ err }, 'Failed to cleanup expired sessions');
    }
  }, cleanupIntervalMs);

  // ===== 优雅关闭处理 =====
  async function gracefulShutdown(signal: string): Promise<void> {
    fastify.log.info({ signal }, 'Received shutdown signal, starting graceful shutdown...');

    try {
      // 0. 停止 idle session 清理定时器
      if (cleanupInterval) {
        clearInterval(cleanupInterval);
        fastify.log.info('Session cleanup interval cleared');
      }

      // 1. 停止接受新请求
      fastify.log.info('Stopping to accept new requests...');

      // 2. 关闭所有浏览器 session
      const sessionManager = fastify.browserSessionManager;
      if (sessionManager && sessionManager.closeAllSessions) {
        fastify.log.info('Closing all browser sessions...');
        await sessionManager.closeAllSessions();
        fastify.log.info('All browser sessions closed');
      }

      // 3. 保存所有未持久化的 trace
      const traceLogger = fastify.traceLogger;
      const traceStore = fastify.traceStore;
      if (traceLogger && traceStore) {
        const allTraces = traceLogger.getAllTraces();
        for (const [sessionId, trace] of allTraces.entries()) {
          try {
            traceLogger.finalizeSession(sessionId);
            await traceStore.save(trace);
            fastify.log.debug({ sessionId }, 'Trace saved before shutdown');
          } catch (err) {
            fastify.log.warn({ err, sessionId }, 'Failed to save trace during shutdown');
          }
        }
      }

      // 4. 关闭 Fastify 服务器
      await fastify.close();
      fastify.log.info('Server closed gracefully');

      // 5. 退出进程
      process.exit(0);
    } catch (err) {
      fastify.log.error({ err }, 'Error during graceful shutdown');
      process.exit(1);
    }
  }

  // 注册进程信号处理
  process.on('SIGTERM', () => gracefulShutdown('SIGTERM'));
  process.on('SIGINT', () => gracefulShutdown('SIGINT'));

  // 未捕获的异常处理
  process.on('uncaughtException', (err) => {
    fastify.log.fatal({ err }, 'Uncaught exception');
    gracefulShutdown('uncaughtException').catch(() => process.exit(1));
  });

  process.on('unhandledRejection', (reason) => {
    fastify.log.error({ reason }, 'Unhandled promise rejection');
    // 不退出，记录后继续运行
  });

  return fastify;
}

/**
 * 启动服务器
 *
 * @returns {Promise<FastifyInstance>} 启动后的 Fastify 实例
 */
export async function startServer(): Promise<FastifyInstance> {
  const fastify = await createServer();

  const { host, port } = config;

  try {
    await fastify.listen({ host, port });
    fastify.log.info(
      `VonishAgent Browser Runtime v${config.version} listening on http://${host}:${port}`,
    );
  } catch (err) {
    fastify.log.error({ err }, 'Failed to start server');
    throw err;
  }

  return fastify;
}

export default createServer;
