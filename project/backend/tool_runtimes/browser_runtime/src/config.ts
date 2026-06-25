/**
 * @fileoverview VonishAgent Browser Runtime — 配置管理模块
 *
 * 从环境变量读取运行时配置，提供合理的默认值。
 * 所有配置项集中管理，便于在不同环境（开发、测试、生产）中调整。
 *
 * @module config
 */

import { resolve } from 'path';

/**
 * Viewport 尺寸配置
 * @interface ViewportConfig
 */
export interface ViewportConfig {
  /** 视口宽度（像素） */
  width: number;
  /** 视口高度（像素） */
  height: number;
}

/**
 * 运行时完整配置接口
 * @interface RuntimeConfig
 */
export interface RuntimeConfig {
  /** 服务监听端口 */
  port: number;
  /** 服务监听地址 */
  host: string;
  /** 日志级别 */
  logLevel: 'fatal' | 'error' | 'warn' | 'info' | 'debug' | 'trace' | 'silent';
  /** 截图存储目录 */
  screenshotDir: string;
  /** Trace 日志存储目录 */
  traceDir: string;
  /** 浏览器下载文件存储目录 */
  downloadsDir: string;
  /** Session 超时时间（毫秒） */
  sessionTimeoutMs: number;
  /** 默认视口尺寸 */
  defaultViewport: ViewportConfig;
  /** 是否以 headless 模式运行浏览器 */
  headless: boolean;
  /** 运行时版本号 */
  version: string;
  /** 运行时名称 */
  runtimeName: string;
  /** 单次 Action 超时（毫秒） */
  actionTimeoutMs: number;
  /** 页面导航超时（毫秒） */
  navigationTimeoutMs: number;
  /** 截图超时（毫秒） */
  screenshotTimeoutMs: number;
  /** 最大重试次数 */
  maxRetries: number;
  /** 重试退避基数（毫秒） */
  retryBackoffMs: number;
}

/**
 * 将字符串解析为日志级别枚举值
 * @param {string} value - 环境变量值
 * @returns {RuntimeConfig['logLevel']} 合法的日志级别
 */
function parseLogLevel(value: string | undefined): RuntimeConfig['logLevel'] {
  const validLevels: RuntimeConfig['logLevel'][] = [
    'fatal', 'error', 'warn', 'info', 'debug', 'trace', 'silent',
  ];
  if (value && validLevels.includes(value as RuntimeConfig['logLevel'])) {
    return value as RuntimeConfig['logLevel'];
  }
  return 'info';
}

/**
 * 将字符串解析为正整数，失败时返回默认值
 * @param {string | undefined} value - 环境变量值
 * @param {number} defaultValue - 默认值
 * @returns {number} 解析后的正整数
 */
function parsePositiveInt(value: string | undefined, defaultValue: number): number {
  if (!value) return defaultValue;
  const parsed = parseInt(value, 10);
  return Number.isNaN(parsed) || parsed <= 0 ? defaultValue : parsed;
}

/**
 * 将字符串解析为布尔值
 * @param {string | undefined} value - 环境变量值
 * @param {boolean} defaultValue - 默认值
 * @returns {boolean} 解析后的布尔值
 */
function parseBoolean(value: string | undefined, defaultValue: boolean): boolean {
  if (value === undefined || value === '') return defaultValue;
  return value === 'true' || value === '1';
}

/**
 * 从环境变量加载运行时配置
 * @returns {RuntimeConfig} 完整的运行时配置对象
 */
function loadConfig(): RuntimeConfig {
  // 默认端口与 Python 侧 core/config.py 的 browser_runtime url(127.0.0.1:18482) 对齐，
  // 避免直接 npm start 时落在 3400 而 Python 客户端连 18482 连不上。
  const port = parsePositiveInt(process.env.BROWSER_RUNTIME_PORT, 18482);
  const host = process.env.BROWSER_RUNTIME_HOST || '127.0.0.1';
  const logLevel = parseLogLevel(process.env.LOG_LEVEL);
  const screenshotDir = process.env.SCREENSHOT_DIR
    ? resolve(process.env.SCREENSHOT_DIR)
    : resolve('./screenshots');
  const traceDir = process.env.TRACE_DIR
    ? resolve(process.env.TRACE_DIR)
    : resolve('./traces');
  const downloadsDir = process.env.DOWNLOADS_DIR
    ? resolve(process.env.DOWNLOADS_DIR)
    : resolve('./downloads');
  const sessionTimeoutMs = parsePositiveInt(
    process.env.SESSION_TIMEOUT,
    30 * 60 * 1000, // 30 分钟
  );
  const headless = parseBoolean(process.env.HEADLESS, false);

  // 视口配置：支持通过 WIDTHxHEIGHT 格式设置
  const viewportStr = process.env.VIEWPORT || '1280x720';
  const [vw, vh] = viewportStr.split('x').map((v) => parseInt(v.trim(), 10));

  return {
    port,
    host,
    logLevel,
    screenshotDir,
    traceDir,
    downloadsDir,
    sessionTimeoutMs,
    defaultViewport: {
      width: Number.isNaN(vw) || vw <= 0 ? 1280 : vw,
      height: Number.isNaN(vh) || vh <= 0 ? 720 : vh,
    },
    headless,
    version: '0.1.0',
    runtimeName: 'browser_runtime',
    actionTimeoutMs: parsePositiveInt(process.env.ACTION_TIMEOUT, 60000), // 60s
    navigationTimeoutMs: parsePositiveInt(process.env.NAVIGATION_TIMEOUT, 30000), // 30s
    screenshotTimeoutMs: parsePositiveInt(process.env.SCREENSHOT_TIMEOUT, 10000), // 10s
    maxRetries: parsePositiveInt(process.env.MAX_RETRIES, 3),
    retryBackoffMs: parsePositiveInt(process.env.RETRY_BACKOFF_MS, 1000),
  };
}

/**
 * 全局运行时配置实例
 * 在模块加载时一次性加载，避免运行中反复读取环境变量
 */
export const config: RuntimeConfig = loadConfig();

/**
 * 重新加载配置（主要用于测试场景）
 * @returns {RuntimeConfig} 新的配置实例
 */
export function reloadConfig(): RuntimeConfig {
  return loadConfig();
}

export default config;
