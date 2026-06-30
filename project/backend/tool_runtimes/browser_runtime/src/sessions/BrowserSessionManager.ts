/**
 * BrowserSessionManager.ts
 * 浏览器 Session 管理器模块
 *
 * 功能：
 * - 管理浏览器实例（Browser）、上下文（BrowserContext）和页面（Page）
 * - 支持多 session 并发，每个 session 有唯一 ID
 * - 支持持久化上下文（cookies、localStorage）
 * - 支持配置 viewport、headless、locale、userAgent
 * - 提供 createSession、getSession、closeSession、listSessions 方法
 * - Session 数据存储在内存中（SessionStore）
 * - 支持 session 过期自动清理
 *
 * 架构关系：
 * - BrowserSessionManager -> SessionStore（存储）
 * - BrowserSessionManager -> PageManager（页面管理）
 * - BrowserSessionManager -> playwright.chromium（浏览器驱动）
 */

import { chromium, type Browser, type BrowserContext } from 'playwright-core';
import { SessionStore, type SessionConfig, type SessionEntry } from './SessionStore';
import { PageManager } from './PageManager';
import { downloadManager } from './DownloadManager';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * Session 创建选项
 * 提供给调用方的简化配置接口
 */
export interface CreateSessionOptions {
  /** Initial URL to open after the page is created. */
  url?: string;
  /** 会话 ID（可选，不指定则自动生成 UUID） */
  sessionId?: string;
  /** 是否无头模式（默认 true） */
  headless?: boolean;
  /** 视口宽度（默认 1280） */
  viewportWidth?: number;
  /** 视口高度（默认 720） */
  viewportHeight?: number;
  /** 自定义 User-Agent */
  userAgent?: string;
  /** 语言环境（默认 'en-US'） */
  locale?: string;
  /** 时区（默认 'America/New_York'） */
  timezone?: string;
  /** 是否持久化上下文（默认 false） */
  persistentContext?: boolean;
  /** 持久化状态路径（用于恢复 cookies/localStorage） */
  storageStatePath?: string;
}

/**
 * Session 信息接口（不含敏感实例引用）
 * 用于 API 响应和列表展示
 */
export interface SessionInfo {
  /** 会话唯一标识符 */
  sessionId: string;
  /** 视口尺寸 */
  viewport: { width: number; height: number };
  /** 是否无头模式 */
  headless: boolean;
  /** 语言环境 */
  locale?: string;
  /** 时区 */
  timezone?: string;
  /** 会话创建时间 */
  createdAt: string;
  /** 最后访问时间 */
  lastUsedAt: string;
  /** 页面数量 */
  pageCount: number;
  /** 持久化上下文 */
  persistentContext?: boolean;
}

/**
 * Session 创建结果接口
 */
export interface CreateSessionResult {
  /** 会话唯一标识符 */
  sessionId: string;
  /** 初始页面的 pageId */
  pageId: string;
  /** 当前页面标题 */
  title: string;
  /** 当前页面 URL */
  url: string;
}

// =============================================================================
// 工具函数
// =============================================================================

/**
 * 生成 UUID v4 格式字符串
 *
 * 使用加密安全的随机数生成标准 UUID。
 * 格式：xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx
 *
 * @returns UUID 字符串
 */
function generateUUID(): string {
  const { randomBytes } = require('crypto');
  const bytes = randomBytes(16);

  // 设置版本号（4）和变体位
  bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant

  const hex = bytes.toString('hex');
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20, 32),
  ].join('-');
}

// =============================================================================
// BrowserSessionManager 类
// =============================================================================

/**
 * BrowserSessionManager - 浏览器 Session 管理器类
 *
 * 核心职责：
 * - 创建和管理浏览器 Session 的生命周期
 * - 协调 Browser、BrowserContext、Page 三层资源
 * - 提供统一的外部接口（createSession、getSession、closeSession 等）
 * - 集成 SessionStore 进行内存存储
 * - 支持多 session 并发运行
 *
 * 资源层级：
 * Browser (1) -> BrowserContext (N) -> Page (M)
 * - 每个 Session 拥有独立的 BrowserContext
 * - 每个 BrowserContext 可以有多个 Page（标签页）
 * - Browser 实例在进程级别共享（可通过配置改为独立）
 */
export class BrowserSessionManager {
  /** Session 存储实例 */
  private readonly store: SessionStore;

  /** Playwright Browser 实例（延迟初始化） */
  private browser: Browser | null = null;

  /** Launch mode of the shared Browser instance. */
  private browserHeadless: boolean | null = null;

  /** 是否正在启动浏览器的标志（防止重复启动） */
  private isLaunching: boolean = false;

  /** 浏览器启动等待队列 */
  private launchWaiters: Array<(browser: Browser) => void> = [];

  /**
   * 创建 BrowserSessionManager 实例
   * @param store - SessionStore 实例（可选，默认使用全局单例）
   */
  constructor(store?: SessionStore) {
    this.store = store ?? new SessionStore();
  }

  /**
   * 获取或创建共享的 Browser 实例
   *
   * 使用延迟初始化策略：第一次需要时才启动浏览器。
   * 如果浏览器正在启动中，其他调用者会进入等待队列。
   *
   * @param headless - 是否以无头模式启动
   * @returns Playwright Browser 实例
   */
  private async getBrowser(headless: boolean = true): Promise<Browser> {
    // 如果浏览器已存在且连接正常，直接返回
    if (this.browser) {
      try {
        // 验证浏览器是否仍然可用
        const version = this.browser.version();
        if (version && this.browserHeadless === headless) return this.browser;
        if (version && this.browserHeadless !== headless) {
          await this.browser.close().catch(() => {});
          this.browser = null;
          this.browserHeadless = null;
        }
      } catch {
        // 浏览器已断开连接，需要重新启动
        this.browser = null;
        this.browserHeadless = null;
      }
    }

    // 如果浏览器正在启动中，加入等待队列
    if (this.isLaunching) {
      return new Promise<Browser>((resolve) => {
        this.launchWaiters.push(resolve);
      });
    }

    // 启动浏览器
    this.isLaunching = true;
    try {
      const executablePath = process.env.BROWSER_EXECUTABLE_PATH || undefined;
      const browser = await chromium.launch({
        headless,
        executablePath,
        // 提高稳定性的参数
        args: [
          '--no-sandbox',
          '--disable-setuid-sandbox',
          '--disable-dev-shm-usage',
          '--disable-accelerated-2d-canvas',
          '--disable-gpu',
        ],
      });

      this.browser = browser;
      this.browserHeadless = headless;

      // 唤醒所有等待者
      while (this.launchWaiters.length > 0) {
        const waiter = this.launchWaiters.shift();
        waiter?.(browser);
      }

      return browser;
    } catch (error) {
      // 启动失败，清空等待队列并抛出错误
      while (this.launchWaiters.length > 0) {
        const waiter = this.launchWaiters.shift();
        waiter?.(null as unknown as Browser);
      }
      this.browserHeadless = null;
      throw new Error(
        `BrowserSessionManager: 启动浏览器失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    } finally {
      this.isLaunching = false;
    }
  }

  /**
   * 创建新的浏览器 Session
   *
   * 完整流程：
   * 1. 生成或验证 sessionId
   * 2. 启动浏览器（如果尚未启动）
   * 3. 创建 BrowserContext（带配置）
   * 4. 创建初始 Page
   * 5. 创建 PageManager 并注册页面
   * 6. 构建 SessionEntry 并存入 SessionStore
   * 7. 返回创建结果
   *
   * @param options - Session 创建选项
   * @returns CreateSessionResult 包含 sessionId 和初始页面信息
   */
  async createSession(
    options: CreateSessionOptions = {}
  ): Promise<CreateSessionResult> {
    try {
      // ===== 步骤 1：生成或验证 sessionId =====
      const sessionId = options.sessionId ?? generateUUID();

      // 检查 sessionId 是否已存在
      if (this.store.has(sessionId)) {
        throw new Error(`Session '${sessionId}' 已存在`);
      }

      // ===== 步骤 2：准备配置 =====
      // Browser pages are mirrored in VonishAgent's Workbench. Keep the runtime
      // headless at the manager boundary as well, so future call sites cannot
      // accidentally pop a native browser window.
      const headless = true;
      const viewportWidth = options.viewportWidth ?? 1280;
      const viewportHeight = options.viewportHeight ?? 720;

      const config: SessionConfig = {
        sessionId,
        headless,
        viewport: { width: viewportWidth, height: viewportHeight },
        userAgent: options.userAgent,
        locale: options.locale ?? 'en-US',
        timezone: options.timezone ?? 'America/New_York',
        persistentContext: options.persistentContext ?? false,
        storageStatePath: options.storageStatePath,
      };

      // ===== 步骤 3：启动浏览器 =====
      const browser = await this.getBrowser(headless);

      // ===== 步骤 4：创建 BrowserContext =====
      const contextOptions: Parameters<Browser['newContext']>[0] = {
        viewport: config.viewport,
        locale: config.locale,
        timezoneId: config.timezone,
        // 允许所有跨域请求（用于自动化场景）
        bypassCSP: true,
        // 接受下载
        acceptDownloads: true,
      };

      // 设置 User-Agent
      if (config.userAgent) {
        contextOptions.userAgent = config.userAgent;
      }

      // 如果使用持久化状态，加载 storage state
      if (config.storageStatePath) {
        try {
          const { readFile } = await import('fs/promises');
          const stateData = await readFile(config.storageStatePath, 'utf-8');
          contextOptions.storageState = JSON.parse(stateData);
        } catch {
          // 状态文件不存在或解析失败，忽略错误继续创建
        }
      }

      const context = await browser.newContext(contextOptions);

      // ===== 步骤 5：创建初始页面 =====
      const page = await context.newPage();

      // ===== 步骤 6：创建 PageManager 并注册页面 =====
      const pageManager = new PageManager(sessionId);
      pageManager.setDownloadManager(downloadManager);
      const pageId = await pageManager.createPage(page);

      // ===== 步骤 7：构建 SessionEntry =====
      const entry: SessionEntry = {
        sessionId,
        browser,
        context,
        pages: pageManager,
        config,
        createdAt: new Date().toISOString(),
        lastUsedAt: new Date().toISOString(),
      };

      // ===== 步骤 8：存入 SessionStore =====
      this.store.set(entry);

      // ===== 步骤 9：获取页面初始信息 =====
      let title = '';
      let url = 'about:blank';
      try {
        if (options.url) {
          await page.goto(options.url, {
            waitUntil: 'domcontentloaded',
            timeout: 30000,
          });
        }
        url = page.url();
        title = await page.title();
        pageManager.updatePageMetadata(pageId, { url, title });
      } catch {
        // 页面可能还未完全加载，使用默认值
        try {
          url = page.url();
          title = await page.title();
          pageManager.updatePageMetadata(pageId, { url, title });
        } catch {
          // 保留默认值
        }
      }

      return {
        sessionId,
        pageId,
        title,
        url,
      };
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.createSession 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取指定 sessionId 的 Session
   *
   * 同时更新 Session 的最后访问时间，防止被过期清理。
   *
   * @param sessionId - 会话唯一标识符
   * @returns SessionEntry，如果不存在返回 undefined
   */
  getSession(sessionId: string): SessionEntry | undefined {
    try {
      return this.store.get(sessionId);
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.getSession 失败 [sessionId=${sessionId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 关闭指定 Session
   *
   * 关闭流程：
   * 1. 从 SessionStore 获取 SessionEntry
   * 2. 关闭所有页面（通过 PageManager）
   * 3. 关闭 BrowserContext
   * 4. 从 SessionStore 中删除
   * 5. 如果没有其他 Session，可选关闭 Browser
   *
   * @param sessionId - 要关闭的会话标识符
   * @returns true 如果关闭成功，false 如果不存在
   */
  async closeSession(sessionId: string): Promise<boolean> {
    try {
      // 获取 Session 条目
      const entry = this.store.get(sessionId);
      if (!entry) {
        // Session 不存在，返回 false
        return false;
      }

      // 步骤 1：关闭所有页面
      try {
        await entry.pages.closeAllPages();
      } catch (error) {
        console.error(`关闭 Session ${sessionId} 的页面时出错:`, error);
      }

      // 步骤 2：关闭 BrowserContext
      try {
        await entry.context.close();
      } catch (error) {
        console.error(`关闭 Session ${sessionId} 的 Context 时出错:`, error);
      }

      // 步骤 3：从存储中删除
      this.store.delete(sessionId);

      // 步骤 4：检查是否需要关闭浏览器
      // 如果没有其他 Session 了，关闭浏览器以释放资源
      if (this.store.size === 0 && this.browser) {
        try {
          await this.browser.close();
          this.browser = null;
          this.browserHeadless = null;
        } catch (error) {
          console.error('关闭浏览器时出错:', error);
        }
      }

      return true;
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.closeSession 失败 [sessionId=${sessionId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 列出所有活跃 Session
   *
   * 返回 Session 的元数据信息，不包含 Browser/Context 实例引用。
   *
   * @returns SessionInfo 数组
   */
  listSessions(): SessionInfo[] {
    try {
      const entries = this.store.list();
      return entries.map((entry) => ({
        sessionId: entry.sessionId,
        viewport: entry.config.viewport,
        headless: entry.config.headless,
        locale: entry.config.locale,
        timezone: entry.config.timezone,
        createdAt: entry.createdAt,
        lastUsedAt: entry.lastUsedAt,
        pageCount: entry.pageCount,
        persistentContext: entry.config.persistentContext,
      }));
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.listSessions 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取指定 Session 的活跃页面
   *
   * 便捷方法：快速获取 Session 当前活跃页面的 Playwright Page 实例。
   * 常用于 ActionExecutor 等需要操作页面的模块。
   *
   * @param sessionId - 会话唯一标识符
   * @returns Playwright Page 实例，如果 Session 或页面不存在则返回 undefined
   */
  getActivePage(sessionId: string): import('playwright-core').Page | undefined {
    try {
      const entry = this.store.get(sessionId);
      if (!entry) {
        return undefined;
      }
      const activePageEntry = entry.pages.getActivePage();
      return activePageEntry?.page;
    } catch (error) {
      console.error(
        `BrowserSessionManager.getActivePage 错误 [sessionId=${sessionId}]:`,
        error
      );
      return undefined;
    }
  }

  /**
   * 获取指定 Session/Page 的页面信息。
   *
   * @param sessionId - 会话唯一标识符
   * @param pageId - 页面标识符；不传则使用活跃页面
   * @returns 页面信息，不存在时返回 undefined
   */
  async getPageInfo(
    sessionId: string,
    pageId?: string,
  ): Promise<{ pageId: string; url: string; title: string } | undefined> {
    const entry = this.store.get(sessionId);
    if (!entry) return undefined;

    const pageEntry = pageId
      ? entry.pages.getPage(pageId)
      : entry.pages.getActivePage();
    if (!pageEntry) return undefined;

    let url = pageEntry.url || 'about:blank';
    let title = pageEntry.title || '';
    try {
      url = pageEntry.page.url();
      title = await pageEntry.page.title();
      entry.pages.updatePageMetadata(pageEntry.pageId, { url, title });
    } catch {
      // 返回最后一次已知信息
    }

    return { pageId: pageEntry.pageId, url, title };
  }

  /**
   * 在指定 Session 中创建新页面（标签页）
   *
   * @param sessionId - 会话唯一标识符
   * @returns 新页面的 pageId
   * @throws 如果 Session 不存在则抛出错误
   */
  async createPage(sessionId: string): Promise<string> {
    try {
      const entry = this.store.get(sessionId);
      if (!entry) {
        throw new Error(`Session '${sessionId}' 不存在`);
      }

      const page = await entry.context.newPage();
      const pageId = await entry.pages.createPage(page);

      return pageId;
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.createPage 失败 [sessionId=${sessionId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 切换 Session 的活跃页面
   *
   * @param sessionId - 会话唯一标识符
   * @param pageId - 要切换到的页面标识符
   * @returns true 如果切换成功
   * @throws 如果 Session 或页面不存在则抛出错误
   */
  switchPage(sessionId: string, pageId: string): boolean {
    try {
      const entry = this.store.get(sessionId);
      if (!entry) {
        throw new Error(`Session '${sessionId}' 不存在`);
      }

      entry.pages.switchToPage(pageId);
      return true;
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.switchPage 失败 [sessionId=${sessionId}, pageId=${pageId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 关闭 Session 中的指定页面
   *
   * @param sessionId - 会话唯一标识符
   * @param pageId - 要关闭的页面标识符
   * @returns true 如果关闭成功
   * @throws 如果 Session 或页面不存在则抛出错误
   */
  async closePage(sessionId: string, pageId: string): Promise<boolean> {
    try {
      const entry = this.store.get(sessionId);
      if (!entry) {
        throw new Error(`Session '${sessionId}' 不存在`);
      }

      return await entry.pages.closePage(pageId);
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.closePage 失败 [sessionId=${sessionId}, pageId=${pageId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 清理过期的 Session
   *
   * 委托给 SessionStore 进行过期检测，然后逐个关闭过期的 Session。
   *
   * @returns 被清理的 Session ID 列表
   */
  async cleanupExpiredSessions(): Promise<string[]> {
    try {
      const cleanupResult = this.store.cleanupExpired();

      // 逐个关闭过期 Session 的资源
      for (const sessionId of cleanupResult.removedSessions) {
        try {
          await this.closeSession(sessionId);
        } catch (error) {
          console.error(`清理过期 Session ${sessionId} 时出错:`, error);
        }
      }

      return cleanupResult.removedSessions;
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.cleanupExpiredSessions 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 关闭所有 Session 和浏览器
   *
   * 用于应用关闭时的完整清理。
   */
  async closeAll(): Promise<void> {
    try {
      // 获取所有 Session ID
      const sessions = this.listSessions();

      // 逐个关闭
      for (const session of sessions) {
        try {
          await this.closeSession(session.sessionId);
        } catch (error) {
          console.error(`关闭 Session ${session.sessionId} 时出错:`, error);
        }
      }

      // 关闭浏览器
      if (this.browser) {
        try {
          await this.browser.close();
        } catch (error) {
          console.error('关闭浏览器时出错:', error);
        }
        this.browser = null;
        this.browserHeadless = null;
      }
    } catch (error) {
      throw new Error(
        `BrowserSessionManager.closeAll 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取当前活跃 Session 数量
   *
   * @returns Session 数量
   */
  getSessionCount(): number {
    return this.store.size;
  }

  /**
   * 检查 Session 是否存在
   *
   * @param sessionId - 会话唯一标识符
   * @returns true 如果存在
   */
  hasSession(sessionId: string): boolean {
    return this.store.has(sessionId);
  }
}

/**
 * 全局 BrowserSessionManager 单例实例
 */
export const browserSessionManager = new BrowserSessionManager();
