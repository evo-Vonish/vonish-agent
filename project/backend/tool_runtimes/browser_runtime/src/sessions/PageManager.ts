/**
 * PageManager.ts
 * 页面（标签页）管理模块
 *
 * 功能：
 * - 管理单个 Session 中的多个页面（tabs）
 * - 支持创建新页面、切换活跃页面、关闭页面
 * - 每个页面有唯一的 page_id（格式：p1, p2, p3...）
 * - 跟踪当前活跃页面（active page）
 * - 维护页面元数据（URL、标题、创建时间等）
 *
 * 设计说明：
 * - 每个 BrowserContext 可以有多个 Page（对应浏览器的多个标签页）
 * - page_id 在 Session 范围内唯一，格式为 p{N}（N 为自增序号）
 * - 活跃页面切换时自动更新引用
 * - 关闭最后一个页面时不会自动关闭 Session
 */

import type { Page } from 'playwright-core';
import type { DownloadManager } from './DownloadManager';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 页面条目接口
 * 存储单个页面的元数据和 Playwright Page 实例引用
 */
export interface PageEntry {
  /** 页面唯一标识符（如 p1, p2） */
  pageId: string;
  /** Playwright Page 实例 */
  page: Page;
  /** 页面创建时间（ISO 8601 格式） */
  createdAt: string;
  /** 页面标题（最后一次已知值） */
  title?: string;
  /** 页面 URL（最后一次已知值） */
  url?: string;
}

/**
 * 页面信息接口（不含 Page 实例引用）
 * 用于 API 响应和列表展示
 */
export interface PageInfo {
  pageId: string;
  title?: string;
  url?: string;
  createdAt: string;
  isActive: boolean;
}

// =============================================================================
// PageManager 类
// =============================================================================

/**
 * PageManager - 页面管理类
 *
 * 职责：
 * - 管理单个 Session 内的所有页面（标签页）
 * - 分配和维护 page_id
 * - 跟踪活跃页面状态
 * - 提供页面 CRUD 操作
 *
 * 线程安全：
 * - 在单线程 Event Loop 中运行，无并发问题
 * - 所有状态变更均为同步操作
 */
export class PageManager {
  /** 页面存储：Map<pageId, PageEntry> */
  private readonly pages: Map<string, PageEntry> = new Map();

  /** 当前活跃页面的 ID */
  private activePageId: string | null = null;

  /** 页面 ID 自增计数器，用于生成唯一的 page_id */
  private pageCounter: number = 0;

  /** 所属 session ID，用于下载事件关联 */
  private readonly sessionId: string;

  /** 下载管理器（可选，未设置时忽略下载事件） */
  private downloadManager: DownloadManager | null = null;

  /**
   * 创建 PageManager 实例
   * @param sessionId - 所属浏览器 session ID
   */
  constructor(sessionId: string) {
    this.sessionId = sessionId;
  }

  /**
   * 设置下载管理器，用于自动处理页面下载事件
   */
  setDownloadManager(manager: DownloadManager | null): void {
    this.downloadManager = manager;
  }

  /**
   * 生成唯一的页面 ID
   *
   * 格式：p{N}，其中 N 为自增序号（p1, p2, p3...）
   * 确保在 Session 生命周期内唯一且单调递增。
   *
   * @returns 新生成的页面 ID
   */
  private generatePageId(): string {
    this.pageCounter += 1;
    return `p${this.pageCounter}`;
  }

  /**
   * 创建并注册新页面
   *
   * 流程：
   * 1. 生成唯一 page_id
   * 2. 创建 PageEntry 对象
   * 3. 存储到 pages Map 中
   * 4. 如果这是第一个页面，自动设为活跃页面
   * 5. 监听页面关闭事件，自动清理
   *
   * @param page - Playwright Page 实例（已由 BrowserContext 创建）
   * @returns 新页面的 pageId
   */
  async createPage(page: Page): Promise<string> {
    try {
      const pageId = this.generatePageId();
      const entry: PageEntry = {
        pageId,
        page,
        createdAt: new Date().toISOString(),
      };

      // 存储页面条目
      this.pages.set(pageId, entry);

      // 如果是第一个页面，自动设为活跃页面
      if (this.pages.size === 1) {
        this.activePageId = pageId;
      }

      // 监听页面关闭事件，自动从管理中移除
      page.on('close', () => {
        this.handlePageClose(pageId);
      });

      // 监听下载事件，交给 DownloadManager 处理
      const currentPageId = pageId;
      page.on('download', async (download) => {
        if (!this.downloadManager) return;
        try {
          await this.downloadManager.handleDownload(this.sessionId, currentPageId, download);
        } catch (err) {
          console.error(
            `PageManager download handler error [sessionId=${this.sessionId}, pageId=${currentPageId}]:`,
            err,
          );
        }
      });

      // 尝试获取初始页面信息
      try {
        entry.url = page.url();
        entry.title = await page.title();
      } catch {
        // 页面可能还未完全加载，忽略错误
      }

      return pageId;
    } catch (error) {
      throw new Error(
        `PageManager.createPage 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取指定 pageId 的页面条目
   *
   * @param pageId - 页面标识符
   * @returns PageEntry，如果不存在返回 undefined
   */
  getPage(pageId: string): PageEntry | undefined {
    return this.pages.get(pageId);
  }

  /**
   * 获取当前活跃页面
   *
   * @returns 活跃页面的 PageEntry，如果没有活跃页面返回 undefined
   */
  getActivePage(): PageEntry | undefined {
    if (!this.activePageId) {
      return undefined;
    }
    return this.pages.get(this.activePageId);
  }

  /**
   * 获取当前活跃页面的 ID
   *
   * @returns 活跃页面的 pageId，或 null
   */
  getActivePageId(): string | null {
    return this.activePageId;
  }

  /**
   * 切换活跃页面
   *
   * 将指定的 pageId 设为活跃页面。
   * 后续的观察和操作将针对这个页面。
   *
   * @param pageId - 要设为活跃的页面标识符
   * @returns 切换后的 PageEntry
   * @throws 如果页面不存在则抛出错误
   */
  switchToPage(pageId: string): PageEntry {
    const entry = this.pages.get(pageId);
    if (!entry) {
      throw new Error(
        `PageManager.switchToPage 失败: 页面 '${pageId}' 不存在`
      );
    }
    this.activePageId = pageId;
    return entry;
  }

  /**
   * 关闭指定页面
   *
   * 流程：
   * 1. 查找页面条目
   * 2. 调用 Playwright Page.close() 关闭页面
   * 3. 从 pages Map 中移除
   * 4. 如果被关闭的是活跃页面，自动切换到另一个页面
   *
   * @param pageId - 要关闭的页面标识符
   * @returns true 如果关闭成功
   * @throws 如果页面不存在或关闭失败则抛出错误
   */
  async closePage(pageId: string): Promise<boolean> {
    try {
      const entry = this.pages.get(pageId);
      if (!entry) {
        throw new Error(`PageManager.closePage 失败: 页面 '${pageId}' 不存在`);
      }

      // 从 Map 中移除（避免重复关闭）
      this.pages.delete(pageId);

      // 调用 Playwright 关闭页面（捕获错误，不中断流程）
      try {
        await entry.page.close();
      } catch {
        // 页面可能已被浏览器自动关闭，忽略错误
      }

      // 如果被关闭的是活跃页面，需要切换活跃页面
      if (this.activePageId === pageId) {
        this.activePageId = this.pages.size > 0 ? this.pages.keys().next().value ?? null : null;
      }

      return true;
    } catch (error) {
      throw new Error(
        `PageManager.closePage 失败 [pageId=${pageId}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 关闭所有页面
   *
   * 逐个关闭所有管理的页面，并清空存储。
   * 用于 Session 关闭时的清理操作。
   *
   * @returns 被关闭的页面数量
   */
  async closeAllPages(): Promise<number> {
    const pageIds = Array.from(this.pages.keys());
    let closedCount = 0;

    for (const pageId of pageIds) {
      try {
        await this.closePage(pageId);
        closedCount += 1;
      } catch (error) {
        // 记录错误但继续关闭其他页面
        console.error(`关闭页面 ${pageId} 失败:`, error);
      }
    }

    // 清空所有状态
    this.pages.clear();
    this.activePageId = null;
    return closedCount;
  }

  /**
   * 获取所有页面的信息列表
   *
   * 返回的信息不包含 Playwright Page 实例引用，适合 API 响应。
   *
   * @returns PageInfo 数组
   */
  listPages(): PageInfo[] {
    const result: PageInfo[] = [];
    for (const [pageId, entry] of this.pages.entries()) {
      result.push({
        pageId,
        title: entry.title,
        url: entry.url,
        createdAt: entry.createdAt,
        isActive: pageId === this.activePageId,
      });
    }
    return result;
  }

  /**
   * 获取页面数量
   *
   * @returns 当前管理的页面数量
   */
  getPageCount(): number {
    return this.pages.size;
  }

  /**
   * 更新页面元数据
   *
   * 在页面导航或标题变化时调用，更新存储的 URL 和标题。
   *
   * @param pageId - 页面标识符
   * @param metadata - 要更新的元数据（url, title）
   */
  updatePageMetadata(
    pageId: string,
    metadata: { url?: string; title?: string }
  ): void {
    const entry = this.pages.get(pageId);
    if (entry) {
      if (metadata.url !== undefined) entry.url = metadata.url;
      if (metadata.title !== undefined) entry.title = metadata.title;
    }
  }

  /**
   * 处理页面关闭事件
   *
   * 当 Playwright 触发 'close' 事件时自动调用。
   * 从管理中移除已关闭的页面，并处理活跃页面切换。
   *
   * @param pageId - 已关闭的页面标识符
   */
  private handlePageClose(pageId: string): void {
    try {
      // 从 Map 中移除
      this.pages.delete(pageId);

      // 如果被关闭的是活跃页面，自动切换到剩余的第一个页面
      if (this.activePageId === pageId) {
        if (this.pages.size > 0) {
          this.activePageId = this.pages.keys().next().value ?? null;
        } else {
          this.activePageId = null;
        }
      }
    } catch (error) {
      console.error(`PageManager.handlePageClose 错误 [pageId=${pageId}]:`, error);
    }
  }
}
