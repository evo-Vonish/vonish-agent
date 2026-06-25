/**
 * SwipeAction.ts
 *
 * 处理滑动（swipe）操作的 Action Handler。
 *
 * 功能特性：
 * - 支持 start[x,y] → end[x,y] 的滑动操作
 * - 支持 duration（滑动持续时间，默认 500ms）
 * - 支持 steps（滑动步数，默认 20）
 * - 使用 page.mouse 控制实现：move → down → 分步 move → up
 * - 使用 easeInOutCubic 缓动函数模拟自然滑动轨迹
 * - 支持坐标和元素两种滑动方式
 * - 完善的错误分类和恢复建议
 *
 * @module actions/SwipeAction
 */

import { Page, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget } from './LocatorResolver';

// ============================================================
// 类型定义
// ============================================================

/** 滑动操作的坐标点 */
export interface SwipePoint {
  /** X 坐标 */
  x: number;
  /** Y 坐标 */
  y: number;
}

/** Swipe Action 的参数结构 */
export interface SwipeActionParams {
  /** 滑动起点（元素或坐标） */
  start: ElementTarget | SwipePoint;
  /** 滑动终点（元素或坐标） */
  end: ElementTarget | SwipePoint;
  /** 滑动持续时间（毫秒，默认 500） */
  duration?: number;
  /** 滑动步数（默认 20） */
  steps?: number;
  /** 操作超时时间（毫秒，默认 10000） */
  timeout?: number;
  /** 按键修饰符（如 Shift、Control） */
  modifiers?: ('Alt' | 'Control' | 'Meta' | 'Shift')[];
}

/** Action 执行结果 */
export interface SwipeActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 起点坐标 */
  startPoint: SwipePoint;
  /** 终点坐标 */
  endPoint: SwipePoint;
  /** 滑动步数 */
  steps: number;
  /** 滑动持续时间 */
  duration: number;
  /** 警告信息列表 */
  warnings: string[];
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

/** 默认滑动步数 */
const DEFAULT_STEPS = 20;

/** 默认滑动持续时间（毫秒） */
const DEFAULT_DURATION = 500;

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 10000;

/** 标准错误码定义 */
const ERROR_CODES = {
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  ELEMENT_NOT_VISIBLE: 'ELEMENT_NOT_VISIBLE',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  INVALID_COORDINATES: 'INVALID_COORDINATES',
  SWIPE_FAILED: 'SWIPE_FAILED',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

// ============================================================
// SwipeAction 类
// ============================================================

export class SwipeAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器 */
  private resolver: LocatorResolver;

  /**
   * 创建 SwipeAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
  }

  /**
   * 执行滑动操作
   *
   * 执行流程：
   * 1. 解析起点（元素或坐标）
   * 2. 解析终点（元素或坐标）
   * 3. 移动鼠标到起点位置
   * 4. 按下鼠标左键
   * 5. 分多步移动鼠标到终点位置（模拟滑动轨迹）
   * 6. 释放鼠标左键
   *
   * @param params - Swipe 操作参数
   * @returns SwipeActionResult 执行结果
   *
   * @example
   * ```typescript
   * // 从坐标 (100, 200) 滑动到 (300, 400)
   * await swipeAction.execute({
   *   start: { x: 100, y: 200 },
   *   end: { x: 300, y: 400 },
   *   duration: 500,
   *   steps: 20,
   * });
   *
   * // 从元素 A 滑动到元素 B
   * await swipeAction.execute({
   *   start: { kind: 'text', text: 'Drag Handle' },
   *   end: { kind: 'text', text: 'Drop Zone' },
   *   duration: 800,
   * });
   *
   * // 快速滑动（模拟快速滑动）
   * await swipeAction.execute({
   *   start: { x: 500, y: 600 },
   *   end: { x: 100, y: 600 },
   *   duration: 200,
   *   steps: 10,
   * });
   * ```
   */
  public async execute(params: SwipeActionParams): Promise<SwipeActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;
    const steps = Math.max(2, params.steps ?? DEFAULT_STEPS);
    const duration = Math.max(50, params.duration ?? DEFAULT_DURATION);

    try {
      // ---- Step 1: 解析起点坐标 ----
      const startPoint = await this.resolvePoint(params.start, timeout);
      if (!startPoint) {
        return {
          success: false,
          durationMs: Date.now() - startTime,
          startPoint: { x: 0, y: 0 },
          endPoint: { x: 0, y: 0 },
          steps,
          duration,
          warnings: [...warnings, '无法解析滑动起点'],
          error: {
            code: ERROR_CODES.INVALID_COORDINATES,
            message: '无法解析滑动起点坐标或元素',
            recoverable: true,
            suggestedAction: '提供有效的起点坐标或元素定位',
          },
        };
      }

      // ---- Step 2: 解析终点坐标 ----
      const endPoint = await this.resolvePoint(params.end, timeout);
      if (!endPoint) {
        return {
          success: false,
          durationMs: Date.now() - startTime,
          startPoint,
          endPoint: { x: 0, y: 0 },
          steps,
          duration,
          warnings: [...warnings, '无法解析滑动终点'],
          error: {
            code: ERROR_CODES.INVALID_COORDINATES,
            message: '无法解析滑动终点坐标或元素',
            recoverable: true,
            suggestedAction: '提供有效的终点坐标或元素定位',
          },
        };
      }

      // ---- Step 3: 验证坐标有效性 ----
      if (!this.isValidCoordinate(startPoint.x, startPoint.y) ||
          !this.isValidCoordinate(endPoint.x, endPoint.y)) {
        return {
          success: false,
          durationMs: Date.now() - startTime,
          startPoint,
          endPoint,
          steps,
          duration,
          warnings: [...warnings, `坐标无效: (${startPoint.x},${startPoint.y}) -> (${endPoint.x},${endPoint.y})`],
          error: {
            code: ERROR_CODES.INVALID_COORDINATES,
            message: '滑动坐标无效（必须为有效数字且为正数）',
            recoverable: true,
            suggestedAction: '提供有效的正数坐标',
          },
        };
      }

      // ---- Step 4: 执行滑动 ----
      await this.performSwipe(
        startPoint.x,
        startPoint.y,
        endPoint.x,
        endPoint.y,
        steps,
        duration,
        params.modifiers,
      );

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        startPoint,
        endPoint,
        steps,
        duration,
        warnings: [...warnings, `从 (${startPoint.x},${startPoint.y}) 滑动到 (${endPoint.x},${endPoint.y})`],
      };

    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyError(err as Error);

      // 确保鼠标释放，避免后续操作受影响
      try {
        await this.page.mouse.up();
      } catch {
        // 忽略释放失败
      }

      return {
        success: false,
        durationMs,
        startPoint: { x: 0, y: 0 },
        endPoint: { x: 0, y: 0 },
        steps,
        duration,
        warnings,
        error: errorInfo,
      };
    }
  }

  /**
   * 解析滑动点（支持元素和坐标两种方式）
   *
   * 如果传入的是 ElementTarget，使用 LocatorResolver 解析元素并获取中心坐标；
   * 如果传入的是 SwipePoint（含 x, y），直接返回坐标。
   *
   * @param point - 滑动点描述（元素或坐标）
   * @param timeout - 解析超时时间
   * @returns SwipePoint 坐标点，解析失败返回 null
   */
  private async resolvePoint(
    point: ElementTarget | SwipePoint,
    timeout: number,
  ): Promise<SwipePoint | null> {
    // 如果是坐标点（有 x, y 属性且没有 kind）
    if (this.isSwipePoint(point)) {
      return { x: point.x, y: point.y };
    }

    // 如果是 ElementTarget
    if (this.isElementTarget(point)) {
      const resolveResult = await this.resolver.resolve(point, timeout);

      if (resolveResult.locator) {
        try {
          const box = await resolveResult.locator.boundingBox({ timeout: 3000 });
          if (box) {
            return {
              x: box.x + box.width / 2,
              y: box.y + box.height / 2,
            };
          }
        } catch {
          // boundingBox 失败，返回 coordinate 策略中的坐标
        }
      }

      // 尝试从 resolveResult detail 中获取坐标
      if (resolveResult.detail?.x !== undefined && resolveResult.detail?.y !== undefined) {
        return {
          x: resolveResult.detail.x as number,
          y: resolveResult.detail.y as number,
        };
      }

      // 尝试从 target 中直接获取坐标
      if (point.x !== undefined && point.y !== undefined) {
        return { x: point.x, y: point.y };
      }

      return null;
    }

    return null;
  }

  /**
   * 判断是否为 SwipePoint（坐标点）
   *
   * @param point - 待判断的点
   * @returns true 如果是 SwipePoint
   */
  private isSwipePoint(point: unknown): point is SwipePoint {
    return (
      typeof point === 'object' &&
      point !== null &&
      'x' in point &&
      'y' in point &&
      typeof (point as SwipePoint).x === 'number' &&
      typeof (point as SwipePoint).y === 'number' &&
      !('kind' in point)
    );
  }

  /**
   * 判断是否为 ElementTarget（元素目标）
   *
   * @param point - 待判断的点
   * @returns true 如果是 ElementTarget
   */
  private isElementTarget(point: unknown): point is ElementTarget {
    return (
      typeof point === 'object' &&
      point !== null &&
      'kind' in point &&
      typeof (point as ElementTarget).kind === 'string'
    );
  }

  /**
   * 验证坐标是否有效
   *
   * 坐标必须为有效数字且非负数。
   *
   * @param x - X 坐标
   * @param y - Y 坐标
   * @returns true 如果坐标有效
   */
  private isValidCoordinate(x: number, y: number): boolean {
    return (
      typeof x === 'number' &&
      typeof y === 'number' &&
      !isNaN(x) &&
      !isNaN(y) &&
      isFinite(x) &&
      isFinite(y) &&
      x >= 0 &&
      y >= 0
    );
  }

  /**
   * 执行滑动操作（核心逻辑）
   *
   * 使用 page.mouse 控制实现滑动：
   * 1. mouse.move 到起点
   * 2. mouse.down 按下
   * 3. 分多步 mouse.move 到终点（使用缓动函数）
   * 4. mouse.up 释放
   *
   * @param startX - 起点 X
   * @param startY - 起点 Y
   * @param endX - 终点 X
   * @param endY - 终点 Y
   * @param steps - 移动步数
   * @param duration - 滑动持续时间
   * @param modifiers - 按键修饰符
   */
  private async performSwipe(
    startX: number,
    startY: number,
    endX: number,
    endY: number,
    steps: number,
    duration: number,
    modifiers?: ('Alt' | 'Control' | 'Meta' | 'Shift')[],
  ): Promise<void> {
    const stepDelay = Math.max(1, Math.floor(duration / steps));

    // Step 1: 移动鼠标到起点
    await this.page.mouse.move(startX, startY);
    await this.page.waitForTimeout(50);

    // Step 2: 按下鼠标左键
    await this.page.mouse.down({ button: 'left' });
    await this.page.waitForTimeout(50);

    // Step 3: 分步移动鼠标到终点（模拟滑动轨迹）
    for (let i = 1; i <= steps; i++) {
      const progress = i / steps;
      // 使用 easeInOutCubic 缓动函数让滑动更自然
      const easedProgress = this.easeInOutCubic(progress);
      const currentX = startX + (endX - startX) * easedProgress;
      const currentY = startY + (endY - startY) * easedProgress;

      await this.page.mouse.move(currentX, currentY);
      await this.page.waitForTimeout(stepDelay);
    }

    // Step 4: 释放鼠标左键
    await this.page.mouse.up({ button: 'left' });
    await this.page.waitForTimeout(50);
  }

  /**
   * easeInOutCubic 缓动函数
   *
   * 使滑动轨迹更自然，模拟人类滑动行为。
   *
   * @param t - 进度值（0-1）
   * @returns 缓动后的进度值
   */
  private easeInOutCubic(t: number): number {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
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
        message: `滑动操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查页面状态',
      };
    }

    // 元素未找到
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到滑动元素: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '尝试使用更宽松的定位策略',
      };
    }

    // 无效坐标
    if (errorMessage.includes('coordinate') || errorMessage.includes('invalid position')) {
      return {
        code: ERROR_CODES.INVALID_COORDINATES,
        message: `坐标无效: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '提供有效的坐标值',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `滑动操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default SwipeAction;
