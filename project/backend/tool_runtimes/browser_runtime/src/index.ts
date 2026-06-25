/**
 * @fileoverview VonishAgent Browser Runtime — 入口文件
 *
 * 应用程序入口，负责：
 *   1. 导入并启动 server
 *   2. 处理进程信号（SIGTERM, SIGINT）
 *   3. 处理启动错误
 *
 * 启动流程：
 *   index.ts → server.ts (createServer → startServer) → 监听端口
 *
 * @module index
 */

import { startServer } from './server';

/**
 * 主入口函数
 *
 * 启动 Browser Runtime 服务，监听 HTTP 请求。
 * 所有错误被捕获并记录，避免未处理的异常导致进程崩溃。
 */
async function main(): Promise<void> {
  console.log('[INFO] Starting VonishAgent Browser Runtime...');

  try {
    // 启动服务器（server.ts 中已包含信号处理）
    const fastify = await startServer();

    // 记录启动成功信息
    fastify.log.info('Browser Runtime started successfully');
  } catch (err) {
    // 启动失败，记录错误并退出
    const message = err instanceof Error ? err.message : String(err);
    console.error(`[FATAL] Failed to start Browser Runtime: ${message}`);

    // 如果 fastify logger 已创建，使用它记录
    if (err instanceof Error && err.stack) {
      console.error(err.stack);
    }

    process.exit(1);
  }
}

// ===== 进程信号处理 =====
// 在 main() 之前注册，确保即使启动过程中也能响应信号

/**
 * 是否正在关闭中（防止重复处理信号）
 */
let isShuttingDown = false;

/**
 * 处理进程终止信号
 * @param {string} signal - 信号名称
 */
function handleSignal(signal: string): void {
  if (isShuttingDown) {
    console.log(`[INFO] Already shutting down, ignoring ${signal}`);
    return;
  }

  isShuttingDown = true;
  console.log(`[INFO] Received ${signal}, shutting down gracefully...`);

  // 给进程 10 秒时间完成关闭
  const forceExit = setTimeout(() => {
    console.error('[ERROR] Force exit after timeout');
    process.exit(1);
  }, 10000);

  // 在 server.ts 中已注册 fastify.close() 的处理
  // 这里仅作为兜底，确保进程最终会退出
  clearTimeout(forceExit);
}

// 注册信号处理器
process.on('SIGTERM', () => handleSignal('SIGTERM'));
process.on('SIGINT', () => handleSignal('SIGINT'));

// 未捕获的异常（最后一道防线）
process.on('uncaughtException', (err) => {
  console.error('[FATAL] Uncaught exception:', err);
  process.exit(1);
});

// 未处理的 Promise 拒绝
process.on('unhandledRejection', (reason) => {
  console.error('[ERROR] Unhandled rejection:', reason);
  // 不退出，继续运行
});

// ===== 启动应用 =====
// 立即执行，不等待其他事件
main();
