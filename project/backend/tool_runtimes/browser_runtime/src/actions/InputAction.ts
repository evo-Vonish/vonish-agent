/**
 * InputAction.ts
 * 
 * 处理表单输入（fill）操作的 Action Handler。
 * 
 * 功能特性：
 * - 使用 LocatorResolver 将 ElementTarget 解析为 Playwright Locator
 * - 支持 clearFirst 模式（默认 true）：先清空再填充
 * - 使用 Playwright 的 locator.fill() 或 locator.clear() + locator.fill()
 * - 利用 Playwright auto-waiting 等待输入框可交互
 * - 默认超时 5000ms
 * - 完善的错误分类：元素未找到、非输入元素、元素禁用、超时等
 * - 支持 press 模式（逐字符输入，模拟真实键盘行为）
 * 
 * @module actions/InputAction
 */

import { Page, Locator, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget } from './LocatorResolver';

// ============================================================
// 类型定义
// ============================================================

/** Input Action 的参数结构 */
export interface InputActionParams {
  /** 目标输入框元素描述 */
  target: ElementTarget;
  /** 要填充的文本值 */
  value: string;
  /** 是否先清空再填充（默认 true） */
  clearFirst?: boolean;
  /** 操作超时时间（毫秒，默认 5000） */
  timeout?: number;
  /** 是否逐字符输入（模拟真实打字，默认 false） */
  pressMode?: boolean;
  /** 逐字符输入时的延迟（毫秒，默认 25ms） */
  pressDelay?: number;
}

/** Action 执行结果 */
export interface InputActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 使用的定位策略 */
  strategyUsed?: string;
  /** 警告信息列表 */
  warnings: string[];
  /** 实际填充的值 */
  filledValue?: string;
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

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 5000;

/** 逐字符输入默认延迟（毫秒） */
const DEFAULT_PRESS_DELAY = 25;

/** 标准错误码定义 */
const ERROR_CODES = {
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  ELEMENT_NOT_VISIBLE: 'ELEMENT_NOT_VISIBLE',
  ELEMENT_OCCLUDED: 'ELEMENT_OCCLUDED',
  ELEMENT_DISABLED: 'ELEMENT_DISABLED',
  ELEMENT_NOT_INPUT: 'ELEMENT_NOT_INPUT',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

// ============================================================
// InputAction 类
// ============================================================

export class InputAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器 */
  private resolver: LocatorResolver;

  /**
   * 创建 InputAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
  }

  /**
   * 执行输入（fill）操作
   * 
   * 执行流程：
   * 1. 解析目标元素为 Locator
   * 2. 验证目标元素是否为可输入元素
   * 3. 根据 clearFirst 参数决定清空或直接填充
   * 4. 使用 fill() 或 press() 执行输入
   * 5. 捕获并分类所有可能的错误
   * 
   * @param params - Input 操作参数
   * @returns InputActionResult 执行结果
   * 
   * @example
   * ```typescript
   * const result = await inputAction.execute({
   *   target: { kind: 'role', role: 'textbox', name: 'Username' },
   *   value: 'john_doe',
   *   clearFirst: true,
   *   timeout: 5000,
   * });
   * ```
   */
  public async execute(params: InputActionParams): Promise<InputActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;
    const clearFirst = params.clearFirst ?? true;
    const pressMode = params.pressMode ?? false;
    const pressDelay = params.pressDelay ?? DEFAULT_PRESS_DELAY;

    try {
      // ---- Step 1: 解析目标元素 ----
      const resolveResult = await this.resolver.resolve(params.target, timeout);
      warnings.push(...resolveResult.warnings);

      // coordinate 策略不适合 fill 操作
      if (resolveResult.highRiskCoordinates || resolveResult.strategyUsed === 'coordinate') {
        return {
          success: false,
          durationMs: Date.now() - startTime,
          strategyUsed: resolveResult.strategyUsed,
          warnings: [...warnings, '坐标策略不支持 fill 操作'],
          error: {
            code: ERROR_CODES.ELEMENT_NOT_INPUT,
            message: '坐标定位策略无法用于输入操作，请使用其他定位策略',
            recoverable: true,
            suggestedAction: '使用 element_id、role、text 或 selector 策略定位输入框',
          },
        };
      }

      if (!resolveResult.locator) {
        return {
          success: false,
          durationMs: Date.now() - startTime,
          strategyUsed: resolveResult.strategyUsed,
          warnings,
          error: {
            code: ERROR_CODES.ELEMENT_NOT_FOUND,
            message: `未能定位到目标输入框: kind=${params.target.kind}`,
            recoverable: true,
            suggestedAction: '尝试使用更宽松的定位策略或刷新页面 snapshot',
          },
        };
      }

      // ---- Step 2: 验证元素是否为可输入元素 ----
      const isInput = await this.isInputElement(resolveResult.locator);
      if (!isInput) {
        warnings.push('目标元素可能不是标准的输入元素，但仍尝试填充');
      }

      // ---- Step 3: 执行输入 ----
      if (pressMode) {
        // 逐字符输入模式（模拟真实打字）
        await this.typeWithPress(resolveResult.locator, params.value, clearFirst, timeout, pressDelay);
      } else {
        // 快速填充模式
        await this.typeWithFill(resolveResult.locator, params.value, clearFirst, timeout);
      }

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        strategyUsed: resolveResult.strategyUsed,
        warnings,
        filledValue: params.value,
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
   * 使用 Playwright 的 fill() 方法快速填充
   * 
   * fill() 的优势：
   * - 自动等待元素可交互
   * - 自动聚焦元素
   * - 自动清空已有内容（selectAll + delete）
   * - 输入完成后触发 input 和 change 事件
   * 
   * 但如果 clearFirst 为 true 且需要更精细的控制，
   * 我们先调用 clear() 再调用 fill()。
   * 
   * @param locator - 解析后的 Playwright Locator
   * @param value - 要填充的值
   * @param clearFirst - 是否先清空
   * @param timeout - 超时时间
   */
  private async typeWithFill(
    locator: Locator,
    value: string,
    clearFirst: boolean,
    timeout: number,
  ): Promise<void> {
    if (clearFirst) {
      // 先清空再填充
      // clear() 会 selectAll + delete，然后触发 input 事件
      await locator.clear({ timeout });
      await locator.fill(value, { timeout });
    } else {
      // 直接填充（Playwright 会自动 selectAll + delete）
      await locator.fill(value, { timeout });
    }
  }

  /**
   * 使用 press() 方法逐字符输入
   * 
   * 模拟真实键盘输入，每字符之间有延迟。
   * 适用于需要触发逐字符事件的场景（如自动完成、搜索建议等）。
   * 
   * @param locator - 解析后的 Playwright Locator
   * @param value - 要填充的值
   * @param clearFirst - 是否先清空
   * @param timeout - 超时时间
   * @param delay - 字符间延迟（毫秒）
   */
  private async typeWithPress(
    locator: Locator,
    value: string,
    clearFirst: boolean,
    timeout: number,
    delay: number,
  ): Promise<void> {
    // 先聚焦元素
    await locator.focus({ timeout });

    if (clearFirst) {
      // 使用 Ctrl+A + Delete 清空
      await locator.press('Control+a', { timeout });
      await locator.press('Delete', { timeout });
    }

    // 逐字符输入
    for (const char of value) {
      await locator.press(char as any, { timeout, delay });
    }
  }

  /**
   * 验证目标元素是否为可输入元素
   * 
   * 检查元素的 tag name 和 editable 属性。
   * 支持的输入元素：input, textarea, select, contenteditable
   * 
   * @param locator - 解析后的 Playwright Locator
   * @returns 是否为可输入元素
   */
  private async isInputElement(locator: Locator): Promise<boolean> {
    try {
      const tagName = await locator.evaluate((el: HTMLElement) => {
        return el.tagName.toLowerCase();
      });

      const editableTags = ['input', 'textarea', 'select'];
      if (editableTags.includes(tagName)) {
        return true;
      }

      // 检查 contenteditable 属性
      const isContentEditable = await locator.evaluate((el: HTMLElement) => {
        return el.isContentEditable;
      });

      return isContentEditable;
    } catch {
      // 如果评估失败，保守地假设它是可输入的
      return true;
    }
  }

  /**
   * 对 Playwright 错误进行分类
   * 
   * 将 Playwright 的原始错误转换为标准错误码。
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
        message: `输入操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查页面加载状态',
      };
    }

    // 元素未找到
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到目标输入框: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '尝试使用更宽松的定位策略或刷新页面 snapshot',
      };
    }

    // 元素不可见
    if (errorMessage.includes('not visible') || errorMessage.includes('hidden')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_VISIBLE,
        message: `输入框存在但不可见: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '滚动页面使输入框可见',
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
        message: `输入框被其他元素遮挡: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '关闭遮挡层（如弹窗）后重试',
      };
    }

    // 元素被禁用
    if (errorMessage.includes('disabled') || errorMessage.includes('not enabled')) {
      return {
        code: ERROR_CODES.ELEMENT_DISABLED,
        message: `输入框被禁用: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '等待元素启用或检查前置条件',
      };
    }

    // 非输入元素
    if (errorMessage.includes('not an input') || errorMessage.includes('editable')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_INPUT,
        message: `目标元素不是可输入元素: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '确保目标元素是 input、textarea 或 contenteditable 元素',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `输入操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default InputAction;
