/**
 * ClickAction.ts
 * 
 * 处理点击（click）操作的 Action Handler。
 * 
 * 功能特性：
 * - 使用 LocatorResolver 将 ElementTarget 解析为 Playwright Locator
 * - 支持 left / right / middle 三种鼠标按键
 * - 支持 force 模式（跳过 Playwright 的 actionability 检查）
 * - 利用 Playwright 的 auto-waiting 机制自动等待元素可交互
 * - 默认超时 5000ms
 * - 完善的错误分类：元素未找到、元素不可见、元素被遮挡、超时等
 * - 坐标兜底时直接调用 page.mouse.click
 * 
 * @module actions/ClickAction
 */

import { Page, Locator, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget, ResolveResult } from './LocatorResolver';

// ============================================================
// 类型定义
// ============================================================

/** 支持的鼠标按键类型 */
export type MouseButton = 'left' | 'right' | 'middle';

/** Click Action 的参数结构 */
export interface ClickActionParams {
  /** 目标元素描述 */
  target: ElementTarget;
  /** 鼠标按键（默认 left） */
  button?: MouseButton;
  /** 是否强制点击（跳过 actionability 检查） */
  force?: boolean;
  /** 操作超时时间（毫秒，默认 5000） */
  timeout?: number;
  /** 点击次数（默认 1） */
  clickCount?: number;
  /** 点击位置偏移（相对元素左上角） */
  position?: { x: number; y: number };
  /** 按下 modifiers（如 Shift、Control 等） */
  modifiers?: ('Alt' | 'Control' | 'Meta' | 'Shift')[];
}

/** Action 执行结果 */
export interface ClickActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 使用的定位策略 */
  strategyUsed?: string;
  /** 警告信息列表 */
  warnings: string[];
  /** 错误信息（执行失败时） */
  error?: {
    /** 标准错误码 */
    code: string;
    /** 错误消息 */
    message: string;
    /** 是否可恢复 */
    recoverable: boolean;
    /** 建议的修复操作 */
    suggestedAction?: string;
  };
  /** 是否使用了坐标兜底策略 */
  usedCoordinateFallback?: boolean;
}

// ============================================================
// 常量
// ============================================================

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 5000;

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
// ClickAction 类
// ============================================================

export class ClickAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器 */
  private resolver: LocatorResolver;

  /**
   * 创建 ClickAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
  }

  /**
   * 执行点击操作
   * 
   * 执行流程：
   * 1. 解析目标元素为 Locator
   * 2. 检查是否需要使用坐标兜底
   * 3. 使用 Playwright 的 locator.click() 执行点击
   * 4. 捕获并分类所有可能的错误
   * 
   * @param params - Click 操作参数
   * @returns ClickActionResult 执行结果
   * 
   * @example
   * ```typescript
   * const result = await clickAction.execute({
   *   target: { kind: 'role', role: 'button', name: 'Submit' },
   *   button: 'left',
   *   timeout: 5000,
   * });
   * ```
   */
  public async execute(params: ClickActionParams): Promise<ClickActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;

    try {
      // ---- Step 1: 解析目标元素 ----
      const resolveResult = await this.resolver.resolve(params.target, timeout);
      warnings.push(...resolveResult.warnings);

      // ---- Step 2: 检查是否使用了坐标兜底策略 ----
      if (resolveResult.highRiskCoordinates || resolveResult.strategyUsed === 'coordinate') {
        warnings.push('使用坐标兜底策略进行点击（高风险）');
        const coordinateResult = await this.executeCoordinateClick(
          params,
          resolveResult.detail?.x ?? params.target.x,
          resolveResult.detail?.y ?? params.target.y,
          startTime,
          warnings,
        );
        return coordinateResult;
      }

      // 未解析到 locator 且非坐标策略
      if (!resolveResult.locator) {
        const durationMs = Date.now() - startTime;
        return {
          success: false,
          durationMs,
          strategyUsed: resolveResult.strategyUsed,
          warnings,
          error: {
            code: ERROR_CODES.ELEMENT_NOT_FOUND,
            message: `未能定位到目标元素: kind=${params.target.kind}`,
            recoverable: true,
            suggestedAction: '尝试使用更宽松的定位策略（如 text 或 selector）',
          },
        };
      }

      // ---- Step 3: 执行点击 ----
      await this.performClick(resolveResult.locator, params, timeout);

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        strategyUsed: resolveResult.strategyUsed,
        warnings,
        usedCoordinateFallback: false,
      };

    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyError(err as Error, params);

      return {
        success: false,
        durationMs,
        warnings,
        error: errorInfo,
      };
    }
  }

  /**
   * 使用 Playwright Locator 执行标准点击
   * 
   * 使用 Playwright 的 auto-waiting 机制，自动等待元素：
   * - attached to DOM
   * - visible
   * - stable (not animating)
   * - receive events (not obscured by other element)
   * - enabled
   * 
   * @param locator - 解析后的 Playwright Locator
   * @param params - Click 操作参数
   * @param timeout - 超时时间
   */
  private async performClick(
    locator: Locator,
    params: ClickActionParams,
    timeout: number,
  ): Promise<void> {
    const clickOptions: {
      button?: MouseButton;
      force?: boolean;
      timeout?: number;
      clickCount?: number;
      position?: { x: number; y: number };
      modifiers?: ('Alt' | 'Control' | 'Meta' | 'Shift')[];
    } = {
      button: params.button ?? 'left',
      force: params.force ?? false,
      timeout,
    };

    if (params.clickCount) {
      clickOptions.clickCount = params.clickCount;
    }
    if (params.position) {
      clickOptions.position = params.position;
    }
    if (params.modifiers) {
      clickOptions.modifiers = params.modifiers;
    }

    await locator.click(clickOptions);
  }

  /**
   * 使用坐标执行点击（兜底策略）
   * 
   * 直接操作 page.mouse，不通过 Locator。
   * 标记为高风险操作。
   * 
   * @param params - Click 操作参数
   * @param x - 屏幕 X 坐标
   * @param y - 屏幕 Y 坐标
   * @param startTime - 开始时间戳
   * @param warnings - 警告信息列表
   */
  private async executeCoordinateClick(
    params: ClickActionParams,
    x: number | undefined,
    y: number | undefined,
    startTime: number,
    warnings: string[],
  ): Promise<ClickActionResult> {
    if (x === undefined || y === undefined) {
      return {
        success: false,
        durationMs: Date.now() - startTime,
        strategyUsed: 'coordinate',
        warnings: [...warnings, '坐标兜底策略缺少有效的 x/y 坐标值'],
        error: {
          code: ERROR_CODES.COORDINATE_FALLBACK,
          message: '坐标兜底策略失败：缺少有效的坐标值',
          recoverable: true,
          suggestedAction: '提供明确的 x, y 坐标值',
        },
        usedCoordinateFallback: true,
      };
    }

    try {
      // 直接操作鼠标
      const button = params.button ?? 'left';
      await this.page.mouse.click(x, y, { button: button as any });

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        strategyUsed: 'coordinate',
        warnings: [...warnings, `坐标点击成功: (${x}, ${y})`],
        usedCoordinateFallback: true,
      };
    } catch (err) {
      const durationMs = Date.now() - startTime;
      return {
        success: false,
        durationMs,
        strategyUsed: 'coordinate',
        warnings: [...warnings, `坐标点击失败: (${x}, ${y})`],
        error: {
          code: ERROR_CODES.COORDINATE_FALLBACK,
          message: `坐标点击失败: ${(err as Error).message}`,
          recoverable: false,
        },
        usedCoordinateFallback: true,
      };
    }
  }

  /**
   * 对 Playwright 错误进行分类
   * 
   * 将 Playwright 的原始错误转换为标准错误码，
   * 便于上层进行统一的错误处理和恢复决策。
   * 
   * @param err - Playwright 抛出的错误
   * @param params - 原始操作参数（用于构造建议）
   * @returns 标准化的错误信息
   */
  private classifyError(err: Error, params: ClickActionParams): {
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
        message: `点击操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查页面加载状态',
      };
    }

    // 元素未找到
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到目标元素: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '尝试使用更宽松的定位策略或刷新页面 snapshot',
      };
    }

    // 元素不可见
    if (errorMessage.includes('not visible') || errorMessage.includes('hidden')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_VISIBLE,
        message: `元素存在但不可见: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '滚动页面使元素可见，或检查元素是否被隐藏',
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
        message: `元素被其他元素遮挡: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '关闭遮挡层（如弹窗、模态框）后重试',
      };
    }

    // 元素被禁用
    if (errorMessage.includes('disabled') || errorMessage.includes('not enabled')) {
      return {
        code: ERROR_CODES.ELEMENT_DISABLED,
        message: `元素被禁用: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '等待元素启用或检查前置条件是否满足',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `点击操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default ClickAction;
