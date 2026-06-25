/**
 * LongPressAction.ts
 *
 * 处理长按（long_press）操作的 Action Handler。
 *
 * 功能特性：
 * - 支持通过 element_id 定位目标元素
 * - 支持自定义 duration_ms（默认 800ms）
 * - 使用 page.mouse 控制实现：move → down → wait(duration) → up
 * - 支持坐标模式（直接指定 x, y 坐标）
 * - 支持 element 模式（解析元素后获取中心坐标）
 * - 完善的错误分类和恢复建议
 * - 确保鼠标释放（finally 中 mouse.up，避免影响后续操作）
 *
 * @module actions/LongPressAction
 */

import { Page, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget } from './LocatorResolver';

// ============================================================
// 类型定义
// ============================================================

/** 长按操作的坐标点 */
export interface LongPressPoint {
  /** X 坐标 */
  x: number;
  /** Y 坐标 */
  y: number;
}

/** LongPress Action 的参数结构 */
export interface LongPressActionParams {
  /** 目标元素（支持 element_id、role、text、selector 等） */
  target: ElementTarget;
  /** 长按持续时间（毫秒，默认 800） */
  duration_ms?: number;
  /** 操作超时时间（毫秒，默认 5000） */
  timeout?: number;
}

/** Action 执行结果 */
export interface LongPressActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 实际按压持续时间（毫秒） */
  pressDuration: number;
  /** 点击坐标 */
  coordinate?: LongPressPoint;
  /** 使用的定位策略 */
  strategyUsed?: string;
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

/** 默认长按持续时间（毫秒） */
const DEFAULT_PRESS_DURATION = 800;

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 5000;

/** 鼠标按下前的等待时间（毫秒） */
const MOUSE_DOWN_PREPARE_DELAY = 50;

/** 标准错误码定义 */
const ERROR_CODES = {
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  ELEMENT_NOT_VISIBLE: 'ELEMENT_NOT_VISIBLE',
  ELEMENT_OCCLUDED: 'ELEMENT_OCCLUDED',
  ELEMENT_DISABLED: 'ELEMENT_DISABLED',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  COORDINATE_FALLBACK: 'COORDINATE_FALLBACK',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

// ============================================================
// LongPressAction 类
// ============================================================

export class LongPressAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器 */
  private resolver: LocatorResolver;

  /**
   * 创建 LongPressAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
  }

  /**
   * 执行长按操作
   *
   * 执行流程：
   * 1. 解析目标元素为 Locator
   * 2. 获取元素中心坐标（boundingBox）
   * 3. 移动鼠标到元素中心
   * 4. 按下鼠标左键
   * 5. 等待指定 duration_ms
   * 6. 释放鼠标左键
   * 7. 确保鼠标释放（finally 兜底）
   *
   * @param params - LongPress 操作参数
   * @returns LongPressActionResult 执行结果
   *
   * @example
   * ```typescript
   * // 长按元素 800ms（默认）
   * await longPressAction.execute({
   *   target: { kind: 'element_id', id: 'e_8f3a21' },
   * });
   *
   * // 长按 1.5 秒
   * await longPressAction.execute({
   *   target: { kind: 'role', role: 'button', name: 'Hold Me' },
   *   duration_ms: 1500,
   * });
   *
   * // 长按坐标位置
   * await longPressAction.execute({
   *   target: { kind: 'coordinate', x: 500, y: 300 },
   *   duration_ms: 1000,
   * });
   * ```
   */
  public async execute(params: LongPressActionParams): Promise<LongPressActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;
    const pressDuration = Math.max(100, params.duration_ms ?? DEFAULT_PRESS_DURATION);

    // 确保鼠标最终会释放
    let mouseReleased = false;

    try {
      // ---- Step 1: 解析目标元素 ----
      const resolveResult = await this.resolver.resolve(params.target, timeout);
      warnings.push(...resolveResult.warnings);

      // ---- Step 2: 获取点击坐标 ----
      let coordinate: LongPressPoint | undefined;

      if (resolveResult.locator) {
        // 通过元素定位获取坐标
        try {
          const box = await resolveResult.locator.boundingBox({ timeout });
          if (box) {
            coordinate = {
              x: box.x + box.width / 2,
              y: box.y + box.height / 2,
            };
          }
        } catch {
          warnings.push('无法获取元素 bounding box');
        }
      }

      // 使用 coordinate 策略兜底
      if (!coordinate) {
        if (resolveResult.detail?.x !== undefined && resolveResult.detail?.y !== undefined) {
          coordinate = {
            x: resolveResult.detail.x as number,
            y: resolveResult.detail.y as number,
          };
          warnings.push(`使用坐标兜底: (${coordinate.x}, ${coordinate.y})`);
        } else if (params.target.x !== undefined && params.target.y !== undefined) {
          coordinate = { x: params.target.x, y: params.target.y };
        }
      }

      if (!coordinate) {
        const durationMs = Date.now() - startTime;
        return {
          success: false,
          durationMs,
          pressDuration,
          strategyUsed: resolveResult.strategyUsed,
          warnings,
          error: {
            code: ERROR_CODES.ELEMENT_NOT_FOUND,
            message: '未能定位到长按目标元素，且无法获取有效坐标',
            recoverable: true,
            suggestedAction: '尝试使用更宽松的定位策略或提供坐标',
          },
        };
      }

      // ---- Step 3: 执行长按 ----
      await this.performLongPress(coordinate.x, coordinate.y, pressDuration);
      mouseReleased = true;

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        pressDuration,
        coordinate,
        strategyUsed: resolveResult.strategyUsed,
        warnings: [...warnings, `长按 (${coordinate.x}, ${coordinate.y}) ${pressDuration}ms`],
      };

    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyError(err as Error);

      return {
        success: false,
        durationMs,
        pressDuration,
        warnings,
        error: errorInfo,
      };

    } finally {
      // ---- 兜底：确保鼠标释放 ----
      if (!mouseReleased) {
        try {
          await this.page.mouse.up();
        } catch {
          // 忽略释放失败
        }
      }
    }
  }

  /**
   * 执行长按操作（核心逻辑）
   *
   * 使用 page.mouse 控制实现：
   * 1. mouse.move 到目标位置
   * 2. mouse.down 按下左键
   * 3. waitForTimeout(duration) 等待
   * 4. mouse.up 释放左键
   *
   * @param x - 目标 X 坐标
   * @param y - 目标 Y 坐标
   * @param duration - 按压持续时间（毫秒）
   */
  private async performLongPress(
    x: number,
    y: number,
    duration: number,
  ): Promise<void> {
    // Step 1: 移动鼠标到目标位置
    await this.page.mouse.move(x, y);
    await this.page.waitForTimeout(MOUSE_DOWN_PREPARE_DELAY);

    // Step 2: 按下鼠标左键
    await this.page.mouse.down({ button: 'left' });

    // Step 3: 等待指定时间（长按的核心）
    await this.page.waitForTimeout(duration);

    // Step 4: 释放鼠标左键
    await this.page.mouse.up({ button: 'left' });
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
        message: `长按操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查页面状态',
      };
    }

    // 元素未找到
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到长按目标: ${errorMessage}`,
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

    // 元素被遮挡
    if (
      errorMessage.includes('intercepts') ||
      errorMessage.includes('obscured') ||
      errorMessage.includes('overlay')
    ) {
      return {
        code: ERROR_CODES.ELEMENT_OCCLUDED,
        message: `目标元素被遮挡: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '关闭遮挡层后重试',
      };
    }

    // 元素被禁用
    if (errorMessage.includes('disabled') || errorMessage.includes('not enabled')) {
      return {
        code: ERROR_CODES.ELEMENT_DISABLED,
        message: `目标元素被禁用: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '等待元素启用',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `长按操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default LongPressAction;
