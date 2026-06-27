import { createHash } from 'crypto';
import type { Page } from 'playwright-core';
import { A11ySnapshotBuilder, type InteractiveElement } from './A11ySnapshotBuilder';
import { ScreenshotStore, type ScreenshotOptions, type ScreenshotResult } from './ScreenshotStore';
import { somMarker } from './SoMMarker';
import { SnapshotDiff, type DiffResult } from './SnapshotDiff';
import { ElementRegistry } from './ElementRegistry';
import { LargeOutputRouter } from '../result/LargeOutputRouter';
import type { BrowserSnapshot } from '../types';

// =============================================================================
// 类型定义
// =============================================================================

/** 观察选项 */
export interface ObservationOptions {
  includeScreenshot?: boolean;
  includeSoM?: boolean;
  includeDiff?: boolean;
  fullPageScreenshot?: boolean;
  maskSelectors?: string[];
  screenshotQuality?: number;
  forceRescreenshot?: boolean;
  sessionId?: string;
}

/** 观察结果 */
export interface ObservationResult {
  snapshot: BrowserSnapshot;
  hasChanges: boolean;
  addedCount: number;
  removedCount: number;
  modifiedCount: number;
  unchanged?: boolean;
  diff?: DiffResult;
}

/** Unchanged 结果（页面未变化时） */
export interface UnchangedResult {
  unchanged: true;
  snapshotId: string;
  screenshotRef?: string;
  domHash: string;
  a11yHash: string;
  elementCount: number;
}

// =============================================================================
// ObservationBuilder 类
// =============================================================================

/**
 * ObservationBuilder — 核心观察构建器
 *
 * 职责：
 * - 协调 A11ySnapshotBuilder、ScreenshotStore、SnapshotDiff、ElementRegistry
 * - 构建完整的 BrowserSnapshot（含真实元素、hash、diff、screenshot_ref）
 * - 绝不返回 base64 截图或完整 DOM
 * - 大数据进 Result Store，上下文只留 ref
 */
export class ObservationBuilder {
  private readonly a11yBuilder: A11ySnapshotBuilder;
  private readonly screenshotStore: ScreenshotStore;
  private readonly elementRegistry: ElementRegistry;
  private largeOutputRouter?: LargeOutputRouter;
  private snapshotCounter = 0;

  // Per-session 状态（避免跨 session 污染）
  private sessionSnapshots: Map<string, BrowserSnapshot> = new Map();
  private sessionHashes: Map<string, string> = new Map();

  constructor(
    screenshotStore?: ScreenshotStore,
    elementRegistry?: ElementRegistry,
  ) {
    this.screenshotStore = screenshotStore ?? new ScreenshotStore();
    this.a11yBuilder = new A11ySnapshotBuilder();
    this.elementRegistry = elementRegistry ?? new ElementRegistry();
  }

  // ---------------------------------------------------------------------------
  // 主观察方法
  // ---------------------------------------------------------------------------

  /**
   * 观察页面并生成 BrowserSnapshot
   *
   * 流程：
   * 1. 获取页面基本信息（URL、标题、视口）
   * 2. A11ySnapshotBuilder 提取可交互元素（含 id、role、name、bbox、selectorHint）
   * 3. 计算 domHash + a11yHash
   * 4. 检查是否与上次相同（per-session）→ unchanged
   * 5. 截图 → ScreenshotStore → screenshot_ref（非 base64）
   * 6. SnapshotDiff 计算 diff
   * 7. ElementRegistry 注册元素
   * 8. 组装 BrowserSnapshot
   */
  async observe(
    page: Page,
    options: ObservationOptions = {},
  ): Promise<ObservationResult> {
    const {
      includeScreenshot = true,
      includeSoM = true,
      includeDiff = true,
      fullPageScreenshot = false,
      maskSelectors,
      screenshotQuality = 80,
      forceRescreenshot = false,
      sessionId,
    } = options;

    const sid = sessionId || 'default';

    // 步骤 1：页面基本信息
    const pageInfo = await this.getPageInfo(page);

    // 步骤 2：A11y Tree 提取可交互元素
    let elements = await this.a11yBuilder.buildSnapshot(page);

    // 步骤 3：计算 hash（基于原始元素列表，确保 unchanged 检测准确）
    const domHash = await this.computeDomHash(page);
    const a11yHash = this.computeA11yHash(elements);
    const compositeHash = `${domHash}:${a11yHash}`;

    // 步骤 4：去重检查（per-session）
    const lastSnapshot = this.sessionSnapshots.get(sid);
    const lastHash = this.sessionHashes.get(sid);

    if (!forceRescreenshot && lastHash === compositeHash && lastSnapshot && lastSnapshot.elements.length > 0) {
      // 页面未变化且上次已抓到元素 → 复用上次 snapshot。
      // 上次元素为空通常意味着页面还没加载好，这种"未变化"是假象：不能复用，
      // 否则模型会反复拿到空快照、被告知"unchanged/reusing previous"而误以为页面无变化放弃。
      return {
        snapshot: lastSnapshot,
        hasChanges: false,
        addedCount: 0,
        removedCount: 0,
        modifiedCount: 0,
        unchanged: true,
      };
    }

    // 步骤 5：截图（仅 hash 变化时）
    let screenshotRef: string | undefined;
    let somScreenshotRef: string | undefined;
    if (includeScreenshot) {
      const ssOptions: ScreenshotOptions = {
        fullPage: fullPageScreenshot,
        maskSelectors,
        quality: screenshotQuality,
      };
      try {
        const ssResult: ScreenshotResult = await this.screenshotStore.saveScreenshot(page, ssOptions);
        screenshotRef = ssResult.screenshotRef;

        // 步骤 5.5：生成 SoM 标注图
        if (includeSoM && screenshotRef) {
          try {
            const somResult = await somMarker.mark(ssResult.filePath, elements);
            somScreenshotRef = somResult.somScreenshotRef;
          } catch {
            // SoM 生成失败不影响主 snapshot
            somScreenshotRef = undefined;
          }
        }
      } catch {
        // 截图失败不影响 snapshot
        screenshotRef = undefined;
      }
    }

    // 步骤 6：计算 diff（与上次 snapshot 比较）
    let diffResult: DiffResult | undefined;
    if (includeDiff && lastSnapshot) {
      diffResult = SnapshotDiff.compare(lastSnapshot, this.buildTempSnapshot(pageInfo, elements, domHash, a11yHash));
    }

    // 步骤 7：生成 snapshotId 并注册元素
    this.snapshotCounter++;
    const snapshotId = `snap_${Date.now()}_${this.snapshotCounter}`;

    // 步骤 7.5：大页面元素列表截断
    let truncated = false;
    let totalCount = elements.length;
    let fullDataRef: string | undefined;
    let summary: string | undefined;

    if (this.largeOutputRouter && this.largeOutputRouter.needsTruncation(elements)) {
      const routeResult = await this.largeOutputRouter.routeElements(elements, snapshotId);
      elements = routeResult.elements;
      truncated = routeResult.truncated;
      totalCount = routeResult.totalCount;
      fullDataRef = routeResult.fullDataRef;
      summary = routeResult.summary;
    }

    // 注册到 ElementRegistry（截断后元素）
    this.elementRegistry.register(snapshotId, elements);

    // 步骤 8：组装 BrowserSnapshot
    const snapshot: BrowserSnapshot = {
      snapshotId,
      url: pageInfo.url,
      title: pageInfo.title,
      viewport: pageInfo.viewport,
      scrollPosition: pageInfo.scrollPosition,
      elements,
      diff: diffResult?.diffs,
      screenshotRef,
      somScreenshotRef,
      domHash,
      a11yHash,
      timestamp: new Date().toISOString(),
      truncated,
      totalCount,
      fullDataRef,
      summary,
    };

    // 更新 per-session 状态
    this.sessionSnapshots.set(sid, snapshot);
    this.sessionHashes.set(sid, compositeHash);

    const addedCount = diffResult?.addedCount ?? elements.length;
    const removedCount = diffResult?.removedCount ?? 0;
    const modifiedCount = diffResult?.modifiedCount ?? 0;

    return {
      snapshot,
      hasChanges: true,
      addedCount,
      removedCount,
      modifiedCount,
    };
  }

  // ---------------------------------------------------------------------------
  // 辅助方法
  // ---------------------------------------------------------------------------

  /** 获取页面基本信息 */
  private async getPageInfo(page: Page): Promise<{
    url: string;
    title: string;
    viewport: { width: number; height: number };
    scrollPosition: { x: number; y: number };
  }> {
    const url = page.url();
    const title = await page.title().catch(() => '');
    const viewport = page.viewportSize() || { width: 1280, height: 720 };
    const scrollPosition = await page.evaluate(() => ({
      x: window.scrollX,
      y: window.scrollY,
    })).catch(() => ({ x: 0, y: 0 }));

    return { url, title, viewport, scrollPosition };
  }

  /** 计算 DOM Hash（SHA-256） */
  private async computeDomHash(page: Page): Promise<string> {
    try {
      const html = await page.evaluate(() => document.documentElement?.outerHTML || '');
      return createHash('sha256').update(html).digest('hex');
    } catch {
      return createHash('sha256').update('').digest('hex');
    }
  }

  /** 计算 A11y Hash（基于元素列表的 SHA-256） */
  private computeA11yHash(elements: InteractiveElement[]): string {
    const data = elements.map(e => `${e.id}:${e.role}:${e.name}:${e.tag}`).join('|');
    return createHash('sha256').update(data).digest('hex');
  }

  /** 构建临时 snapshot（用于 diff 比较） */
  private buildTempSnapshot(
    pageInfo: { url: string; title: string; viewport: { width: number; height: number }; scrollPosition: { x: number; y: number } },
    elements: InteractiveElement[],
    domHash: string,
    a11yHash: string,
  ): BrowserSnapshot {
    return {
      snapshotId: `temp_${Date.now()}`,
      url: pageInfo.url,
      title: pageInfo.title,
      viewport: pageInfo.viewport,
      scrollPosition: pageInfo.scrollPosition,
      elements,
      domHash,
      a11yHash,
      timestamp: new Date().toISOString(),
    };
  }

  // ---------------------------------------------------------------------------
  // 兼容方法（供外部调用）
  // ---------------------------------------------------------------------------

  /** 注册 ElementRegistry（外部注入用） */
  registerElements(snapshotId: string, elements: InteractiveElement[]): void {
    this.elementRegistry.register(snapshotId, elements);
  }

  /** 按 snapshotId + elementId 查找元素 */
  lookupElement(snapshotId: string, elementId: string): InteractiveElement | undefined {
    return this.elementRegistry.lookup(snapshotId, elementId);
  }

  /** 清理 session 状态 */
  resetForSession(sessionId: string): void {
    const sid = sessionId || 'default';
    this.sessionSnapshots.delete(sid);
    this.sessionHashes.delete(sid);
  }

  /** 获取 ElementRegistry 实例 */
  getElementRegistry(): ElementRegistry {
    return this.elementRegistry;
  }

  /** 设置 LargeOutputRouter（启用大页面元素列表截断） */
  setLargeOutputRouter(router: LargeOutputRouter): void {
    this.largeOutputRouter = router;
  }

  /** 检查 unchanged 状态（兼容接口） */
  checkUnchanged(hash: string, sessionId?: string): { unchanged: boolean; snapshotId?: string; elementCount?: number } {
    const sid = sessionId || 'default';
    const lastHash = this.sessionHashes.get(sid);
    const lastSnap = this.sessionSnapshots.get(sid);
    if (lastHash === hash && lastSnap) {
      return {
        unchanged: true,
        snapshotId: lastSnap.snapshotId,
        elementCount: lastSnap.elements.length,
      };
    }
    return { unchanged: false };
  }
}

// =============================================================================
// 模块级 ElementRegistry 导出（供 routes.observe 使用）
// =============================================================================

const globalRegistry = new ElementRegistry();
export { globalRegistry as elementRegistry };
