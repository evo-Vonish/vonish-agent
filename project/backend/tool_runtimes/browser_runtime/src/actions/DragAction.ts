/**
 * DragAction.ts
 * 
 * 处理拖拽（drag）操作的 Action Handler。
 * 
 * 功能特性：
 * - 支持 source -> destination 拖拽
 * - 双模式执行：
 *   1. 使用 Playwright 内置的 locator.dragTo()（推荐，简单场景）
 *   2. 手动 mouse 控制：mouse.move -> mouse.down -> mouse.move(steps) -> mouse.up
 *      （模拟真实拖拽，支持更精细的控制）
 * - 手动模式支持 steps 参数（默认 20）模拟真实拖动轨迹
 * - 支持 duration 参数（默认 500ms）控制拖拽速度
 * - 利用 Playwright 的 auto-waiting 等待元素可交互
 * - 完善的错误分类：元素未找到、元素不可拖拽、超时等
 * 
 * @module actions/DragAction
 */

import { Page, Locator, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget } from './LocatorResolver';

// ============================================================
// 类型定义
// ============================================================

/** 拖拽操作的坐标点 */
export interface DragPoint {
  x: number;
  y: number;
}

/** Drag Action 的参数结构 */
export interface DragActionParams {
  /** 拖拽源元素 */
  source: ElementTarget;
  /** 拖拽目标元素 */
  destination: ElementTarget;
  /** 手动模式下的步数（默认 20） */
  steps?: number;
  /** 拖拽持续时间（毫秒，默认 500） */
  duration?: number;
  /** 操作超时时间（毫秒，默认 10000） */
  timeout?: number;
  /** 是否使用 Playwright 内置的 dragTo（默认 false，使用手动模式） */
  useNativeDrag?: boolean;
  /** 是否强制拖拽（跳过 actionability 检查） */
  force?: boolean;
}

/** Action 执行结果 */
export interface DragActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 使用的定位策略 */
  sourceStrategy?: string;
  destStrategy?: string;
  /** 警告信息列表 */
  warnings: string[];
  /** 源元素坐标 */
  sourcePoint?: DragPoint;
  /** 目标元素坐标 */
  destPoint?: DragPoint;
  /** 是否使用了手动模式 */
  usedManualMode?: boolean;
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

/** 默认拖拽步数 */
const DEFAULT_STEPS = 20;

/** 默认拖拽持续时间（毫秒） */
const DEFAULT_DURATION = 500;

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 10000;

/** 标准错误码定义 */
const ERROR_CODES = {
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  ELEMENT_NOT_VISIBLE: 'ELEMENT_NOT_VISIBLE',
  ELEMENT_OCCLUDED: 'ELEMENT_OCCLUDED',
  ELEMENT_DISABLED: 'ELEMENT_DISABLED',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  DRAG_FAILED: 'DRAG_FAILED',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

// ============================================================
// DragAction 类
// ============================================================

export class DragAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器 */
  private resolver: LocatorResolver;

  /**
   * 创建 DragAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
  }

  /**
   * 执行拖拽操作
   * 
   * 执行流程：
   * 1. 解析源元素和目标元素为 Locator
   * 2. 根据 useNativeDrag 参数选择执行模式
   *   - true: 使用 Playwright 内置的 dragTo()
   *   - false: 使用手动 mouse 控制模式
   * 3. 执行拖拽
   * 4. 捕获并分类所有可能的错误
   * 
   * @param params - Drag 操作参数
   * @returns DragActionResult 执行结果
   * 
   * @example
   * ```typescript
   * // 手动模式拖拽（默认）
   * const result = await dragAction.execute({
   *   source: { kind: 'text', text: 'Drag Me' },
   *   destination: { kind: 'text', text: 'Drop Zone' },
   *   steps: 20,
   *   duration: 500,
   * });
   * 
   * // 使用 Playwright 内置拖拽
   * const result = await dragAction.execute({
   *   source: { kind: 'selector', selector: '#item1' },
   *   destination: { kind: 'selector', selector: '#zone1' },
   *   useNativeDrag: true,
   * });
   * ```
   */
  public async execute(params: DragActionParams): Promise<DragActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;
    const steps = params.steps ?? DEFAULT_STEPS;
    const duration = params.duration ?? DEFAULT_DURATION;
    const useNativeDrag = params.useNativeDrag ?? false;

    try {
      // ---- Step 1: 解析源元素 ----
      const sourceResult = await this.resolver.resolve(params.source, timeout);
      warnings.push(...sourceResult.warnings);

      if (!sourceResult.locator) {
        return {
          success: false,
          durationMs: Date.now() - startTime,
          sourceStrategy: sourceResult.strategyUsed,
          warnings,
          error: {
            code: ERROR_CODES.ELEMENT_NOT_FOUND,
            message: `未能定位到拖拽源元素: kind=${params.source.kind}`,
            recoverable: true,
            suggestedAction: '尝试使用更宽松的定位策略定位源元素',
          },
        };
      }

      // ---- Step 2: 解析目标元素 ----
      const destResult = await this.resolver.resolve(params.destination, timeout);
      warnings.push(...destResult.warnings);

      if (!destResult.locator) {
        return {
          success: false,
          durationMs: Date.now() - startTime,
          sourceStrategy: sourceResult.strategyUsed,
          destStrategy: destResult.strategyUsed,
          warnings,
          error: {
            code: ERROR_CODES.ELEMENT_NOT_FOUND,
            message: `未能定位到拖拽目标元素: kind=${params.destination.kind}`,
            recoverable: true,
            suggestedAction: '尝试使用更宽松的定位策略定位目标元素',
          },
        };
      }

      // ---- Step 3: 根据模式执行拖拽 ----
      if (useNativeDrag) {
        // 使用 Playwright 内置的 dragTo
        await this.performNativeDrag(sourceResult.locator, destResult.locator, params, timeout);
      } else {
        // 使用手动 mouse 控制模式
        await this.performManualDrag(
          sourceResult.locator,
          destResult.locator,
          steps,
          duration,
          timeout,
        );
      }

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        sourceStrategy: sourceResult.strategyUsed,
        destStrategy: destResult.strategyUsed,
        warnings,
        usedManualMode: !useNativeDrag,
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
   * 使用 Playwright 内置的 dragTo() 执行拖拽
   * 
   * Playwright 的 dragTo 方法：
   * - 自动等待源元素可交互
   * - 自动等待目标元素可交互
   * - 自动处理 hover、按下、移动、释放的完整流程
   * - 支持 force 选项跳过 actionability 检查
   * - 支持 timeout 控制
   * 
   * 适用于：简单拖拽场景，如排序列表、文件上传区等
   * 
   * @param sourceLocator - 源元素 Locator
   * @param destLocator - 目标元素 Locator
   * @param params - Drag 操作参数
   * @param timeout - 超时时间
   */
  private async performNativeDrag(
    sourceLocator: Locator,
    destLocator: Locator,
    params: DragActionParams,
    timeout: number,
  ): Promise<void> {
    const dragOptions: {
      force?: boolean;
      timeout?: number;
      noWaitAfter?: boolean;
      strict?: boolean;
    } = {
      force: params.force ?? false,
      timeout,
    };

    await sourceLocator.dragTo(destLocator, dragOptions);
  }

  /**
   * 使用手动 mouse 控制执行拖拽
   * 
   * 手动模式的执行流程：
   * 1. 获取源元素中心坐标
   * 2. 获取目标元素中心坐标
   * 3. mouse.move 到源元素位置
   * 4. mouse.down 按下左键
   * 5. 分多步 mouse.move 到目标位置（模拟真实拖动轨迹）
   * 6. mouse.up 释放左键
   * 
   * 适用于：
   * - 需要自定义拖拽轨迹的场景
   * - Playwright 内置 dragTo 不支持的复杂拖拽
   * - 需要精确控制拖拽速度和路径的场景
   * 
   * @param sourceLocator - 源元素 Locator
   * @param destLocator - 目标元素 Locator
   * @param steps - 移动步数
   * @param duration - 拖拽持续时间
   * @param timeout - 超时时间
   */
  private async performManualDrag(
    sourceLocator: Locator,
    destLocator: Locator,
    steps: number,
    duration: number,
    timeout: number,
  ): Promise<void> {
    // 获取源元素和目标元素的中心坐标
    const sourceBox = await sourceLocator.boundingBox({ timeout });
    const destBox = await destLocator.boundingBox({ timeout });

    if (!sourceBox) {
      throw new Error('无法获取源元素的 bounding box');
    }
    if (!destBox) {
      throw new Error('无法获取目标元素的 bounding box');
    }

    // 计算中心点坐标
    const startX = sourceBox.x + sourceBox.width / 2;
    const startY = sourceBox.y + sourceBox.height / 2;
    const endX = destBox.x + destBox.width / 2;
    const endY = destBox.y + destBox.height / 2;

    // 计算每步的间隔时间
    const stepDelay = Math.max(1, Math.floor(duration / steps));

    // ---- 执行拖拽 ----

    // Step 1: 移动鼠标到源元素
    await this.page.mouse.move(startX, startY);
    await this.page.waitForTimeout(50);

    // Step 2: 按下鼠标左键
    await this.page.mouse.down();
    await this.page.waitForTimeout(100);

    // Step 3: 分步移动鼠标到目标位置（模拟拖动轨迹）
    for (let i = 1; i <= steps; i++) {
      const progress = i / steps;
      // 使用 easeInOut 缓动函数让移动更自然
      const easedProgress = this.easeInOutCubic(progress);
      const currentX = startX + (endX - startX) * easedProgress;
      const currentY = startY + (endY - startY) * easedProgress;

      await this.page.mouse.move(currentX, currentY);
      await this.page.waitForTimeout(stepDelay);
    }

    // Step 4: 释放鼠标左键
    await this.page.mouse.up();
    await this.page.waitForTimeout(50);
  }

  /**
   * 从指定坐标拖拽到目标坐标
   * 
   * 不通过 Locator 解析，直接使用屏幕坐标。
   * 适用于已知精确坐标的场景。
   * 
   * @param fromX - 源 X 坐标
   * @param fromY - 源 Y 坐标
   * @param toX - 目标 X 坐标
   * @param toY - 目标 Y 坐标
   * @param steps - 移动步数（默认 20）
   * @param duration - 拖拽持续时间（默认 500ms）
   */
  public async dragByCoordinate(
    fromX: number,
    fromY: number,
    toX: number,
    toY: number,
    steps: number = DEFAULT_STEPS,
    duration: number = DEFAULT_DURATION,
  ): Promise<{ success: boolean; warnings: string[] }> {
    const warnings: string[] = [];

    try {
      const stepDelay = Math.max(1, Math.floor(duration / steps));

      // 移动到源位置
      await this.page.mouse.move(fromX, fromY);
      await this.page.waitForTimeout(50);

      // 按下
      await this.page.mouse.down();
      await this.page.waitForTimeout(100);

      // 分步移动
      for (let i = 1; i <= steps; i++) {
        const progress = i / steps;
        const easedProgress = this.easeInOutCubic(progress);
        const currentX = fromX + (toX - fromX) * easedProgress;
        const currentY = fromY + (toY - fromY) * easedProgress;
        await this.page.mouse.move(currentX, currentY);
        await this.page.waitForTimeout(stepDelay);
      }

      // 释放
      await this.page.mouse.up();
      await this.page.waitForTimeout(50);

      return { success: true, warnings };
    } catch (err) {
      warnings.push(`坐标拖拽失败: ${(err as Error).message}`);
      return { success: false, warnings };
    }
  }

  /**
   * easeInOutCubic 缓动函数
   * 
   * 使拖拽轨迹更自然，模拟人类拖拽行为。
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
        message: `拖拽操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查页面加载状态',
      };
    }

    // 元素未找到
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到拖拽元素: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '尝试使用更宽松的定位策略',
      };
    }

    // 元素不可见
    if (errorMessage.includes('not visible') || errorMessage.includes('hidden')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_VISIBLE,
        message: `拖拽元素不可见: ${errorMessage}`,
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
        message: `元素被遮挡: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '关闭遮挡层后重试',
      };
    }

    // 元素被禁用
    if (errorMessage.includes('disabled') || errorMessage.includes('not enabled')) {
      return {
        code: ERROR_CODES.ELEMENT_DISABLED,
        message: `元素被禁用: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '等待元素启用',
      };
    }

    // 拖拽特定错误
    if (errorMessage.includes('drag') || errorMessage.includes('drop')) {
      return {
        code: ERROR_CODES.DRAG_FAILED,
        message: `拖拽操作失败: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '尝试使用手动模式或检查拖拽区域是否正确',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `拖拽操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default DragAction;
