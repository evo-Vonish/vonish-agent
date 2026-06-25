/**
 * ScrollAction.ts
 * 
 * 处理滚动（scroll）操作的 Action Handler。
 * 
 * 功能特性：
 * - 支持方向滚动：up / down / left / right / top / bottom
 * - 支持滚动到指定元素（使用 scrollIntoViewIfNeeded）
 * - 支持自定义滚动距离（默认 600px）
 * - 使用 window.scrollBy() 执行页面级滚动
 * - 滚动到底部时自动检测是否已到达底部（scrollHeight 比较）
 * - 支持最大滚动次数限制（默认 50），防止无限滚动
 * - 完善的错误分类和恢复建议
 * - 利用 Playwright 的 page.evaluate 在浏览器端执行滚动
 * 
 * @module actions/ScrollAction
 */

import { Page, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget } from './LocatorResolver';

// ============================================================
// 类型定义
// ============================================================

/** 支持的滚动方向 */
export type ScrollDirection = 'up' | 'down' | 'left' | 'right' | 'top' | 'bottom' | 'to_bottom';

/** Scroll Action 的参数结构 */
export interface ScrollActionParams {
  /** 滚动方向 */
  direction: ScrollDirection;
  /** 目标元素（可选，若指定则滚动该元素而非页面） */
  target?: ElementTarget;
  /** 滚动距离（像素，默认 600） */
  amount?: number;
  /** 操作超时时间（毫秒，默认 5000） */
  timeout?: number;
  /** 最大滚动次数限制（默认 50，仅对 bottom 方向有效） */
  maxScrolls?: number;
}

/** scrollToBottom 专用返回值 */
export interface ScrollResult {
  /** 实际滚动次数 */
  scrolled: number;
  /** 是否已到达底部（scrollHeight 不再变化） */
  reachedBottom: boolean;
}

/** 页面滚动状态 */
export interface ScrollState {
  /** 当前垂直滚动位置 */
  scrollY: number;
  /** 当前水平滚动位置 */
  scrollX: number;
  /** 页面总高度 */
  scrollHeight: number;
  /** 页面总宽度 */
  scrollWidth: number;
  /** 视口高度 */
  viewportHeight: number;
  /** 视口宽度 */
  viewportWidth: number;
  /** 是否已滚动到底部 */
  isAtBottom: boolean;
  /** 是否已滚动到顶部 */
  isAtTop: boolean;
}

/** Action 执行结果 */
export interface ScrollActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 使用的定位策略 */
  strategyUsed?: string;
  /** 警告信息列表 */
  warnings: string[];
  /** 滚动后的页面状态 */
  scrollState?: ScrollState;
  /** 是否已到达底部（bottom / to_bottom 方向时） */
  reachedBottom?: boolean;
  /** 滚动次数（bottom / to_bottom 方向时） */
  scrollCount?: number;
  /** 错误信息（执行失败时） */
  error?: {
    code: string;
    message: string;
    recoverable: boolean;
    suggestedAction?: string;
  };
}

// ============================================================
// 常量
// ============================================================

/** 默认滚动距离（像素） */
const DEFAULT_SCROLL_AMOUNT = 600;

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 5000;

/** 默认最大滚动次数 */
const DEFAULT_MAX_SCROLLS = 50;

/** to_bottom 默认滚动距离（像素） */
const DEFAULT_SCROLL_TO_BOTTOM_AMOUNT = 800;

/** 到达底部检测的阈值（像素） */
const BOTTOM_THRESHOLD = 10;

/** 标准错误码定义 */
const ERROR_CODES = {
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  ELEMENT_NOT_VISIBLE: 'ELEMENT_NOT_VISIBLE',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  SCROLL_FAILED: 'SCROLL_FAILED',
  MAX_SCROLLS_REACHED: 'MAX_SCROLLS_REACHED',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

// ============================================================
// ScrollAction 类
// ============================================================

export class ScrollAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器 */
  private resolver: LocatorResolver;
  /** 滚动到底部的次数计数器 */
  private bottomScrollCount: number;

  /**
   * 创建 ScrollAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
    this.bottomScrollCount = 0;
  }

  /**
   * 执行滚动操作
   * 
   * 执行流程：
   * 1. 获取当前滚动状态
   * 2. 若指定了 target 元素，解析并滚动到该元素
   * 3. 根据 direction 执行对应的滚动逻辑
   * 4. 滚动后获取新状态并比较
   * 5. 对 bottom 方向进行到达底部检测
   * 
   * @param params - Scroll 操作参数
   * @returns ScrollActionResult 执行结果
   * 
   * @example
   * ```typescript
   * // 向下滚动 600px
   * const result = await scrollAction.execute({ direction: 'down' });
   * 
   * // 滚动到指定元素
   * const result = await scrollAction.execute({
   *   direction: 'down',
   *   target: { kind: 'text', text: 'Load More' },
   * });
   * 
   * // 滚动到页面底部
   * const result = await scrollAction.execute({ direction: 'bottom', maxScrolls: 30 });
   * ```
   */
  public async execute(params: ScrollActionParams): Promise<ScrollActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;
    const amount = params.amount ?? DEFAULT_SCROLL_AMOUNT;
    const maxScrolls = params.maxScrolls ?? DEFAULT_MAX_SCROLLS;

    try {
      // ---- Step 1: 获取当前滚动状态 ----
      const beforeState = await this.getScrollState();

      // ---- Step 2: 若指定了 target 元素，先解析 ----
      let targetLocator = null;
      let strategyUsed: string | undefined;

      if (params.target) {
        const resolveResult = await this.resolver.resolve(params.target, timeout);
        warnings.push(...resolveResult.warnings);
        strategyUsed = resolveResult.strategyUsed;

        if (resolveResult.locator) {
          targetLocator = resolveResult.locator;
        } else if (!resolveResult.highRiskCoordinates) {
          return {
            success: false,
            durationMs: Date.now() - startTime,
            strategyUsed,
            warnings,
            error: {
              code: ERROR_CODES.ELEMENT_NOT_FOUND,
              message: `未能定位到目标滚动元素: kind=${params.target.kind}`,
              recoverable: true,
              suggestedAction: '尝试使用更宽松的定位策略',
            },
          };
        }
      }

      // ---- Step 3: 根据方向执行滚动 ----
      let scrollCount: number | undefined;
      let reachedBottom: boolean | undefined;

      switch (params.direction) {
        case 'up':
          await this.scrollBy(0, -amount);
          break;

        case 'down':
          if (targetLocator) {
            // 滚动到指定元素
            await targetLocator.scrollIntoViewIfNeeded({ timeout });
          } else {
            await this.scrollBy(0, amount);
          }
          break;

        case 'left':
          await this.scrollBy(-amount, 0);
          break;

        case 'right':
          await this.scrollBy(amount, 0);
          break;

        case 'top':
          await this.scrollTo(0, 0);
          break;

        case 'bottom':
          await this.scrollToBottomIterative(maxScrolls, timeout);
          break;

        case 'to_bottom':
          {
            const sbResult = await this.scrollToBottom({ maxScrolls, amount });
            scrollCount = sbResult.scrolled;
            reachedBottom = sbResult.reachedBottom;
          }
          break;

        default:
          return {
            success: false,
            durationMs: Date.now() - startTime,
            strategyUsed,
            warnings: [...warnings, `未知的滚动方向: ${params.direction}`],
            error: {
              code: ERROR_CODES.SCROLL_FAILED,
              message: `不支持的滚动方向: ${params.direction}`,
              recoverable: true,
              suggestedAction: '使用 up/down/left/right/top/bottom/to_bottom 之一',
            },
          };
      }

      // ---- Step 4: 获取滚动后状态 ----
      const afterState = await this.getScrollState();
      const durationMs = Date.now() - startTime;

      // 检查是否实际发生了滚动（滚动距离是否为0）
      const didScroll =
        Math.abs(afterState.scrollY - beforeState.scrollY) > 0 ||
        Math.abs(afterState.scrollX - beforeState.scrollX) > 0;

      if (!didScroll && params.direction !== 'top' && params.direction !== 'bottom' && params.direction !== 'to_bottom') {
        if (params.direction === 'down' && afterState.isAtBottom) {
          warnings.push('已经滚动到页面底部');
        } else if (params.direction === 'up' && afterState.isAtTop) {
          warnings.push('已经滚动到页面顶部');
        } else {
          warnings.push(`滚动操作未产生位移，可能已到达边界`);
        }
      }

      if (params.direction === 'bottom') {
        scrollCount = this.bottomScrollCount;
        reachedBottom = afterState.isAtBottom;
      } else if (params.direction === 'to_bottom' && reachedBottom === undefined) {
        reachedBottom = afterState.isAtBottom;
      }

      return {
        success: true,
        durationMs,
        strategyUsed,
        warnings,
        scrollState: afterState,
        reachedBottom,
        scrollCount,
      };

    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyError(err as Error);

      return {
        success: false,
        durationMs,
        warnings,
        error: errorInfo,
      };
    }
  }

  /**
   * 获取当前页面滚动状态
   * 
   * 在浏览器端执行 JavaScript 获取滚动信息。
   * 
   * @returns ScrollState 当前滚动状态
   */
  private async getScrollState(): Promise<ScrollState> {
    return this.page.evaluate(() => {
      const scrollY = window.scrollY || window.pageYOffset || document.documentElement.scrollTop;
      const scrollX = window.scrollX || window.pageXOffset || document.documentElement.scrollLeft;
      const scrollHeight = Math.max(
        document.body.scrollHeight,
        document.documentElement.scrollHeight,
        document.body.offsetHeight,
        document.documentElement.offsetHeight,
      );
      const scrollWidth = Math.max(
        document.body.scrollWidth,
        document.documentElement.scrollWidth,
        document.body.offsetWidth,
        document.documentElement.offsetWidth,
      );
      const viewportHeight = window.innerHeight;
      const viewportWidth = window.innerWidth;

      return {
        scrollY: Math.round(scrollY),
        scrollX: Math.round(scrollX),
        scrollHeight: Math.round(scrollHeight),
        scrollWidth: Math.round(scrollWidth),
        viewportHeight: Math.round(viewportHeight),
        viewportWidth: Math.round(viewportWidth),
        isAtBottom: scrollY + viewportHeight >= scrollHeight - 10,
        isAtTop: scrollY <= 10,
      };
    });
  }

  /**
   * 按相对距离滚动页面
   * 
   * 使用 window.scrollBy 在浏览器端执行平滑滚动。
   * 
   * @param deltaX - 水平滚动距离（正数向右，负数向左）
   * @param deltaY - 垂直滚动距离（正数向下，负数向上）
   */
  private async scrollBy(deltaX: number, deltaY: number): Promise<void> {
    await this.page.evaluate(
      ({ dx, dy }) => {
        window.scrollBy({
          left: dx,
          top: dy,
          behavior: 'smooth',
        });
      },
      { dx: deltaX, dy: deltaY },
    );

    // 等待滚动动画完成（平滑滚动约 300ms）
    await this.page.waitForTimeout(300);
  }

  /**
   * 滚动到指定坐标
   * 
   * 使用 window.scrollTo 直接跳转到指定位置。
   * 
   * @param x - 水平目标位置
   * @param y - 垂直目标位置
   */
  private async scrollTo(x: number, y: number): Promise<void> {
    await this.page.evaluate(
      ({ targetX, targetY }) => {
        window.scrollTo({
          left: targetX,
          top: targetY,
          behavior: 'smooth',
        });
      },
      { targetX: x, targetY: y },
    );

    // 等待滚动动画完成
    await this.page.waitForTimeout(300);
  }

  /**
   * 滚动到页面底部
   * 
   * 通过多次增量滚动逐步接近底部，
   * 每次滚动后检测是否已到达底部。
   * 限制最大滚动次数以防止无限滚动（如无限加载页面）。
   * 
   * @param maxScrolls - 最大滚动次数
   * @param timeout - 单次滚动超时
   */
  private async scrollToBottomIterative(maxScrolls: number, timeout: number): Promise<void> {
    let scrollCount = 0;
    let previousScrollY = -1;

    while (scrollCount < maxScrolls) {
      // 获取当前状态
      const state = await this.getScrollState();

      // 检查是否已到达底部
      if (state.isAtBottom) {
        break;
      }

      // 检查是否有进展（防止某些页面 scrollHeight 不变化导致死循环）
      if (state.scrollY === previousScrollY && scrollCount > 0) {
        break;
      }
      previousScrollY = state.scrollY;

      // 计算本次滚动距离（视口高度的 80%，或剩余距离）
      const remainingDistance = state.scrollHeight - state.scrollY - state.viewportHeight;
      const scrollAmount = Math.min(
        Math.floor(state.viewportHeight * 0.8),
        Math.max(remainingDistance, DEFAULT_SCROLL_AMOUNT),
      );

      // 执行滚动
      await this.scrollBy(0, scrollAmount);
      scrollCount++;

      // 等待页面可能的动态加载
      await this.page.waitForTimeout(200);
    }

    this.bottomScrollCount = scrollCount;
  }

  /**
   * 持续滚动直到底部高度不再变化（用于 to_bottom）
   *
   * 每次滚动固定距离后等待懒加载，比较 scrollHeight 判断是否有新内容。
   * 若达到最大次数仍未停止，则返回 reachedBottom=false。
   *
   * @param options - 滚动选项
   * @returns ScrollResult 滚动次数与是否到达底部
   */
  public async scrollToBottom(options: { maxScrolls?: number; amount?: number } = {}): Promise<ScrollResult> {
    const maxScrolls = options.maxScrolls ?? DEFAULT_MAX_SCROLLS;
    const amount = options.amount ?? DEFAULT_SCROLL_TO_BOTTOM_AMOUNT;
    let scrollCount = 0;
    let previousHeight = 0;
    let reachedBottom = false;

    while (scrollCount < maxScrolls) {
      previousHeight = await this.page.evaluate(() => document.body.scrollHeight);
      await this.page.evaluate((amt) => window.scrollBy(0, amt), amount);
      await this.page.waitForTimeout(300);
      const newHeight = await this.page.evaluate(() => document.body.scrollHeight);
      scrollCount++;
      if (newHeight === previousHeight) {
        reachedBottom = true;
        break;
      }
    }

    this.bottomScrollCount = scrollCount;
    return { scrolled: scrollCount, reachedBottom };
  }

  /**
   * 获取已执行的 bottom 滚动次数
   */
  public getBottomScrollCount(): number {
    return this.bottomScrollCount;
  }

  /**
   * 重置底部滚动计数器
   */
  public resetBottomScrollCount(): void {
    this.bottomScrollCount = 0;
  }

  /**
   * 对 Playwright 错误进行分类
   * 
   * @param err - Playwright 抛出的错误
   * @returns 标准化的错误信息
   */
  private classifyError(err: Error): {
    code: string;
    message: string;
    recoverable: boolean;
    suggestedAction?: string;
  } {
    const errorMessage = err.message || '';

    // 超时错误
    if (err instanceof playwrightErrors.TimeoutError || errorMessage.includes('timeout')) {
      return {
        code: ERROR_CODES.ACTION_TIMEOUT,
        message: `滚动操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数',
      };
    }

    // 元素未找到（scrollIntoViewIfNeeded 时）
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到滚动目标元素: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '尝试使用更宽松的定位策略',
      };
    }

    // 元素不可见
    if (errorMessage.includes('not visible') || errorMessage.includes('hidden')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_VISIBLE,
        message: `目标元素不可见: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '滚动页面使元素可见',
      };
    }

    // 最大滚动次数
    if (errorMessage.includes('max scrolls')) {
      return {
        code: ERROR_CODES.MAX_SCROLLS_REACHED,
        message: `达到最大滚动次数限制`,
        recoverable: true,
        suggestedAction: '增加 maxScrolls 参数或页面可能是无限加载类型',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `滚动操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default ScrollAction;
