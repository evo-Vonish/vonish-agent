/**
 * SessionStore.ts
 * 内存中的 Session 存储管理模块
 *
 * 功能：
 * - 提供内存级别的 Session 数据存储（基于 Map）
 * - 管理 Session 生命周期（创建、访问、删除、列表）
 * - 支持 Session 过期自动清理（默认 30 分钟无活动）
 * - 跟踪最后访问时间，用于过期判断
 *
 * 数据结构：
 * SessionEntry 包含完整的浏览器运行时状态：
 * - browser: Playwright Browser 实例
 * - context: Playwright BrowserContext 实例
 * - pages: PageManager 实例
 * - config: Session 配置
 * - createdAt: 创建时间戳
 * - lastUsedAt: 最后访问时间戳
 */

import type { Browser, BrowserContext } from 'playwright-core';
import type { PageManager } from './PageManager';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * Session 配置接口
 * 定义创建浏览器会话时所需的所有配置项
 */
export interface SessionConfig {
  /** 会话唯一标识符（UUID） */
  sessionId: string;
  /** 是否以无头模式运行浏览器 */
  headless: boolean;
  /** 浏览器视口尺寸 */
  viewport: { width: number; height: number };
  /** 自定义 User-Agent 字符串（可选） */
  userAgent?: string;
  /** 浏览器语言环境（可选） */
  locale?: string;
  /** 浏览器时区（可选） */
  timezone?: string;
  /** 是否使用持久化上下文（保留 cookies/localStorage） */
  persistentContext?: boolean;
  /** 持久化状态的存储路径（可选） */
  storageStatePath?: string;
}

/**
 * Session 存储条目接口
 * 包含完整的会话运行时状态和所有相关资源引用
 */
export interface SessionEntry {
  /** 会话唯一标识符 */
  sessionId: string;
  /** Playwright Browser 实例 */
  browser: Browser;
  /** Playwright BrowserContext 实例 */
  context: BrowserContext;
  /** 页面管理器实例 */
  pages: PageManager;
  /** 会话配置 */
  config: SessionConfig;
  /** 会话创建时间（ISO 8601 格式） */
  createdAt: string;
  /** 最后访问时间（ISO 8601 格式） */
  lastUsedAt: string;
}

/**
 * Session 清理结果接口
 * 返回被清理的过期会话信息
 */
export interface CleanupResult {
  /** 被清理的会话 ID 列表 */
  removedSessions: string[];
  /** 被清理的会话数量 */
  count: number;
}

// =============================================================================
// SessionStore 类
// =============================================================================

/**
 * SessionStore - 内存中的 Session 存储管理类
 *
 * 设计模式：单例模式（通过模块级导出实现）
 * 存储方式：基于 ES6 Map 的键值对存储
 * 过期策略：基于最后访问时间的惰性清理
 *
 * 线程安全说明：
 * - 当前为单线程（Node.js Event Loop）实现
 * - 所有操作均为同步或 await 异步操作
 * - 无并发写入冲突风险
 */
export class SessionStore {
  /** 内存存储容器：Map<sessionId, SessionEntry> */
  private readonly store: Map<string, SessionEntry> = new Map();

  /** 默认 Session 过期时间（毫秒）：30 分钟 */
  public static readonly DEFAULT_EXPIRY_MS = 30 * 60 * 1000;

  /** 实际的过期时间（毫秒），可在构造时指定 */
  private readonly expiryMs: number;

  /**
   * 创建 SessionStore 实例
   * @param expiryMs - Session 过期时间（毫秒），默认 30 分钟
   */
  constructor(expiryMs: number = SessionStore.DEFAULT_EXPIRY_MS) {
    this.expiryMs = expiryMs;
  }

  /**
   * 存储新的 Session 条目
   *
   * 如果已存在相同 sessionId 的条目，将被覆盖。
   * 调用后自动更新 lastUsedAt 为当前时间。
   *
   * @param entry - 要存储的 SessionEntry 对象
   * @returns 存储成功的 SessionEntry
   */
  set(entry: SessionEntry): SessionEntry {
    try {
      // 更新最后访问时间为当前时间
      entry.lastUsedAt = new Date().toISOString();
      this.store.set(entry.sessionId, entry);
      return entry;
    } catch (error) {
      throw new Error(
        `SessionStore.set 失败: ${error instanceof Error ? error.message : String(error)}`
      );
    }
  }

  /**
   * 根据 sessionId 获取 Session 条目
   *
   * 获取时自动更新 lastUsedAt 时间戳，防止在使用中被过期清理。
   * 如果 Session 不存在，返回 undefined。
   *
   * @param sessionId - 会话唯一标识符
   * @returns 对应的 SessionEntry，或 undefined（如果不存在）
   */
  get(sessionId: string): SessionEntry | undefined {
    try {
      const entry = this.store.get(sessionId);
      if (entry) {
        // 更新最后访问时间，防止活跃 Session 被清理
        entry.lastUsedAt = new Date().toISOString();
      }
      return entry;
    } catch (error) {
      throw new Error(
        `SessionStore.get 失败 [sessionId=${sessionId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 检查指定 sessionId 的 Session 是否存在
   *
   * @param sessionId - 会话唯一标识符
   * @returns true 如果存在，false 如果不存在
   */
  has(sessionId: string): boolean {
    return this.store.has(sessionId);
  }

  /**
   * 根据 sessionId 删除 Session 条目
   *
   * 仅删除存储中的引用，不负责关闭浏览器资源。
   * 资源关闭应由调用方（BrowserSessionManager）处理。
   *
   * @param sessionId - 要删除的会话标识符
   * @returns true 如果删除成功，false 如果不存在
   */
  delete(sessionId: string): boolean {
    try {
      return this.store.delete(sessionId);
    } catch (error) {
      throw new Error(
        `SessionStore.delete 失败 [sessionId=${sessionId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取所有活跃 Session 的列表
   *
   * 返回的信息包含会话元数据，但不包含实际的 Browser/Context 实例引用。
   * 用于健康检查、监控和调试。
   *
   * @returns Session 元数据数组（不含 Browser/Context 实例）
   */
  list(): Array<{
    sessionId: string;
    config: SessionConfig;
    createdAt: string;
    lastUsedAt: string;
    pageCount: number;
  }> {
    try {
      const result: Array<{
        sessionId: string;
        config: SessionConfig;
        createdAt: string;
        lastUsedAt: string;
        pageCount: number;
      }> = [];

      for (const [sessionId, entry] of this.store.entries()) {
        result.push({
          sessionId,
          config: entry.config,
          createdAt: entry.createdAt,
          lastUsedAt: entry.lastUsedAt,
          // 通过 PageManager 获取当前页面数量
          pageCount: entry.pages ? entry.pages.getPageCount() : 0,
        });
      }

      return result;
    } catch (error) {
      throw new Error(
        `SessionStore.list 失败: ${error instanceof Error ? error.message : String(error)}`
      );
    }
  }

  /**
   * 获取当前存储的 Session 数量
   *
   * @returns 活跃 Session 数量
   */
  get size(): number {
    return this.store.size;
  }

  /**
   * 清理过期的 Session
   *
   * 过期判断标准：lastUsedAt 距离当前时间超过 expiryMs。
   * 清理流程：
   * 1. 遍历所有 Session，检查 lastUsedAt
   * 2. 收集过期 Session 的 sessionId
   * 3. 从存储中删除过期条目
   * 4. 返回清理结果（注意：不关闭浏览器资源，仅删除存储引用）
   *
   * 最佳实践：由 BrowserSessionManager 在清理后负责关闭浏览器资源。
   *
   * @returns CleanupResult 包含被清理的 sessionId 列表和数量
   */
  cleanupExpired(): CleanupResult {
    try {
      const now = Date.now();
      const expiredIds: string[] = [];

      // 第一轮：收集所有过期 Session ID
      for (const [sessionId, entry] of this.store.entries()) {
        const lastUsedTime = new Date(entry.lastUsedAt).getTime();
        if (now - lastUsedTime > this.expiryMs) {
          expiredIds.push(sessionId);
        }
      }

      // 第二轮：删除过期条目
      for (const sessionId of expiredIds) {
        this.store.delete(sessionId);
      }

      return {
        removedSessions: expiredIds,
        count: expiredIds.length,
      };
    } catch (error) {
      throw new Error(
        `SessionStore.cleanupExpired 失败: ${error instanceof Error ? error.message : String(error)}`
      );
    }
  }

  /**
   * 清空所有 Session（危险操作）
   *
   * 仅删除存储中的引用，不负责关闭浏览器资源。
   * 主要用于测试和紧急清理场景。
   *
   * @returns 被清空的 Session 数量
   */
  clear(): number {
    const count = this.store.size;
    this.store.clear();
    return count;
  }

  /**
   * 获取指定 Session 的剩余存活时间
   *
   * @param sessionId - 会话唯一标识符
   * @returns 剩余存活时间（毫秒），如果 Session 不存在返回 0
   */
  getRemainingTtl(sessionId: string): number {
    const entry = this.store.get(sessionId);
    if (!entry) {
      return 0;
    }
    const lastUsedTime = new Date(entry.lastUsedAt).getTime();
    const remaining = this.expiryMs - (Date.now() - lastUsedTime);
    return Math.max(0, remaining);
  }
}

/**
 * 全局 SessionStore 单例实例
 * 整个应用共享同一个存储实例
 */
export const sessionStore = new SessionStore();
