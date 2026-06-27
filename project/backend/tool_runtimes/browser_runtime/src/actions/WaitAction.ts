/**
 * WaitAction.ts
 * 
 * 处理等待（wait）操作的 Action Handler。
 * 
 * 功能特性：
 * - 支持多种等待条件：
 *   - load: 等待页面加载完成（page.waitForLoadState('load')）
 *   - networkidle: 等待网络空闲（page.waitForLoadState('networkidle')）
 *   - selector: 等待选择器匹配的元素出现在 DOM 中
 *   - timeout: 固定时长的睡眠等待
 * - 默认超时 10000ms
 * - 利用 Playwright 的 waitForLoadState 和 waitForSelector 实现
 * - 完善的错误分类：导航超时、选择器未找到、安全阻断等
 * - 支持自定义目标选择器（condition='selector' 时使用）
 * 
 * @module actions/WaitAction
 */

import { Page, errors as playwrightErrors } from 'playwright-core';

// ============================================================
// 类型定义
// ============================================================

/** 支持的等待条件类型 */
export type WaitCondition = 'load' | 'networkidle' | 'selector' | 'timeout';

/** Wait Action 的参数结构 */
export interface WaitActionParams {
  /** 等待条件类型（缺省时按 ms/target 智能推断） */
  condition?: WaitCondition;
  /** 便捷别名：固定等待毫秒数（等价于 condition='timeout'，waitTimeout=ms） */
  ms?: number;
  /** 目标选择器（condition='selector' 时必填） */
  target?: string;
  /** 等待超时时间（毫秒，默认 10000） */
  timeout?: number;
  /** condition='timeout' 时的等待时长（毫秒，默认 1000） */
  waitTimeout?: number;
  /** 等待选择器时是否要求可见（默认 true） */
  visible?: boolean;
  /** 等待选择器时是否要求元素不存在（默认 false，用于等待元素消失） */
  hidden?: boolean;
  /** 是否严格模式（selector 匹配到多个元素时报错，默认 false） */
  strict?: boolean;
}

/** Action 执行结果 */
export interface WaitActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 等待的条件类型 */
  condition: WaitCondition;
  /** 警告信息列表 */
  warnings: string[];
  /** 匹配到的元素数量（condition='selector' 时） */
  elementCount?: number;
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
const DEFAULT_TIMEOUT = 10000;

/** 固定等待的默认时长（毫秒） */
const DEFAULT_WAIT_TIMEOUT = 1000;

/** 标准错误码定义 */
const ERROR_CODES = {
  NAVIGATION_TIMEOUT: 'NAVIGATION_TIMEOUT',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  SAFETY_BLOCKED: 'SAFETY_BLOCKED',
  INVALID_ACTION: 'INVALID_ACTION',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

// ============================================================
// WaitAction 类
// ============================================================

export class WaitAction {
  /** Playwright Page 实例 */
  private page: Page;

  /**
   * 创建 WaitAction 实例
   * @param page - Playwright Page 实例
   */
  constructor(page: Page) {
    this.page = page;
  }

  /**
   * 执行等待操作
   * 
   * 根据 condition 参数分派到对应的等待逻辑：
   * - load: 调用 page.waitForLoadState('load')
   * - networkidle: 调用 page.waitForLoadState('networkidle')
   * - selector: 调用 page.waitForSelector(target)
   * - timeout: 调用 page.waitForTimeout(waitTimeout)
   * 
   * @param params - Wait 操作参数
   * @returns WaitActionResult 执行结果
   * 
   * @example
   * ```typescript
   * // 等待页面加载完成
   * const result = await waitAction.execute({ condition: 'load', timeout: 30000 });
   * 
   * // 等待网络空闲
   * const result = await waitAction.execute({ condition: 'networkidle', timeout: 30000 });
   * 
   * // 等待元素出现
   * const result = await waitAction.execute({
   *   condition: 'selector',
   *   target: '#submit-button',
   *   timeout: 10000,
   * });
   * 
   * // 固定等待 2 秒
   * const result = await waitAction.execute({ condition: 'timeout', waitTimeout: 2000 });
   * ```
   */
  public async execute(params: WaitActionParams): Promise<WaitActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];

    // 人体工学容错：模型常发 {type:'wait', ms:3000} 或根本不带 condition。
    // 缺省/非法 condition 时：给了 ms/waitTimeout → 固定等待(timeout)；给了 target → selector；否则等待 load。
    if (!params.condition || !['load', 'networkidle', 'selector', 'timeout'].includes(params.condition)) {
      const inferred: WaitCondition =
        params.ms != null || params.waitTimeout != null ? 'timeout'
        : params.target ? 'selector'
        : 'load';
      if (params.condition) {
        warnings.push(`未识别的 condition='${params.condition}'，已回退为 '${inferred}'`);
      }
      params.condition = inferred;
    }
    if (params.condition === 'timeout' && params.waitTimeout == null && params.ms != null) {
      params.waitTimeout = params.ms;
    }

    const timeout = params.timeout ?? DEFAULT_TIMEOUT;

    try {
      switch (params.condition) {
        case 'load': {
          await this.waitForLoad(timeout);
          break;
        }

        case 'networkidle': {
          await this.waitForNetworkIdle(timeout);
          break;
        }

        case 'selector': {
          if (!params.target) {
            return {
              success: false,
              durationMs: Date.now() - startTime,
              condition: 'selector',
              warnings: [...warnings, 'condition="selector" 时 target 参数必填'],
              error: {
                code: ERROR_CODES.INVALID_ACTION,
                message: 'selector 等待条件缺少 target 参数',
                recoverable: true,
                suggestedAction: '提供要等待的 CSS/XPath 选择器',
              },
            };
          }
          const elementCount = await this.waitForSelector(
            params.target,
            timeout,
            params.visible ?? true,
            params.hidden ?? false,
            params.strict ?? false,
          );

          const durationMs = Date.now() - startTime;
          return {
            success: true,
            durationMs,
            condition: 'selector',
            warnings,
            elementCount,
          };
        }

        case 'timeout': {
          const waitTimeout = params.waitTimeout ?? DEFAULT_WAIT_TIMEOUT;
          await this.waitForFixedTimeout(waitTimeout);
          break;
        }

        default: {
          return {
            success: false,
            durationMs: Date.now() - startTime,
            condition: params.condition,
            warnings: [...warnings, `未知的等待条件: ${params.condition}`],
            error: {
              code: ERROR_CODES.INVALID_ACTION,
              message: `不支持的等待条件类型: ${params.condition}`,
              recoverable: true,
              suggestedAction: '使用 load、networkidle、selector 或 timeout',
            },
          };
        }
      }

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        condition: params.condition,
        warnings,
      };

    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyError(err as Error, params.condition);

      return {
        success: false,
        durationMs,
        condition: params.condition,
        warnings,
        error: errorInfo,
      };
    }
  }

  /**
   * 等待页面加载完成
   * 
   * 使用 Playwright 的 page.waitForLoadState('load')。
   * 
   * 触发条件：
   * - 页面的 load 事件已触发
   * - 所有资源（图片、样式表、脚本等）已加载完成
   * 
   * @param timeout - 超时时间（毫秒）
   */
  private async waitForLoad(timeout: number): Promise<void> {
    await this.page.waitForLoadState('load', { timeout });
  }

  /**
   * 等待网络空闲
   * 
   * 使用 Playwright 的 page.waitForLoadState('networkidle')。
   * 
   * 触发条件：
   * - 页面在至少 500 毫秒内没有网络连接
   * - 适用于等待 AJAX 请求、动态加载内容完成
   * 
   * 注意：networkidle 在某些场景下可能永远不会触发
   * （如页面有长轮询、WebSocket 连接等），
   * 建议配合合理的 timeout 使用。
   * 
   * @param timeout - 超时时间（毫秒）
   */
  private async waitForNetworkIdle(timeout: number): Promise<void> {
    await this.page.waitForLoadState('networkidle', { timeout });
  }

  /**
   * 等待选择器匹配的元素出现在 DOM 中
   * 
   * 使用 Playwright 的 page.waitForSelector。
   * 
   * 支持选项：
   * - visible: 等待元素可见（默认 true）
   * - hidden: 等待元素不可见/不存在（默认 false）
   * - strict: 严格模式，匹配多个时报错
   * 
   * @param selector - CSS/XPath 选择器
   * @param timeout - 超时时间
   * @param visible - 是否要求可见
   * @param hidden - 是否等待元素消失
   * @param strict - 严格模式
   * @returns 匹配到的元素数量
   */
  private async waitForSelector(
    selector: string,
    timeout: number,
    visible: boolean,
    hidden: boolean,
    strict: boolean,
  ): Promise<number> {
    const options: {
      timeout: number;
      state?: 'visible' | 'hidden' | 'attached' | 'detached';
      strict?: boolean;
    } = {
      timeout,
      strict,
    };

    if (hidden) {
      options.state = 'hidden';
    } else if (visible) {
      options.state = 'visible';
    } else {
      options.state = 'attached';
    }

    await this.page.waitForSelector(selector, options);

    // 返回匹配的元素数量
    const count = await this.page.locator(selector).count();
    return count;
  }

  /**
   * 固定时长的睡眠等待
   * 
   * 使用 page.waitForTimeout 进行固定时长的等待。
   * 
   * 适用场景：
   * - 等待动画完成
   * - 等待动态内容加载（无法通过选择器检测时）
   * - 简单的延迟操作
   * 
   * 注意：过度使用固定等待会降低执行效率，
   * 优先使用 load、networkidle 或 selector 条件。
   * 
   * @param waitTimeout - 等待时长（毫秒）
   */
  private async waitForFixedTimeout(waitTimeout: number): Promise<void> {
    await this.page.waitForTimeout(waitTimeout);
  }

  /**
   * 等待页面 URL 匹配指定模式
   * 
   * 这是一个扩展方法，可用于等待页面导航完成。
   * 使用 Playwright 的 page.waitForURL。
   * 
   * @param urlPattern - URL 匹配模式（字符串、正则或函数）
   * @param timeout - 超时时间
   */
  public async waitForURL(
    urlPattern: string | RegExp | ((url: URL) => boolean),
    timeout: number = DEFAULT_TIMEOUT,
  ): Promise<void> {
    await this.page.waitForURL(urlPattern, { timeout });
  }

  /**
   * 等待页面标题匹配指定模式
   * 
   * 使用 page.evaluate 轮询检查 document.title。
   * 
   * @param titlePattern - 标题匹配模式（字符串或正则）
   * @param timeout - 超时时间
   */
  public async waitForTitle(
    titlePattern: string | RegExp,
    timeout: number = DEFAULT_TIMEOUT,
  ): Promise<void> {
    const startTime = Date.now();
    const checkInterval = 100;

    while (Date.now() - startTime < timeout) {
      const title = await this.page.title();

      if (typeof titlePattern === 'string') {
        if (title === titlePattern) return;
      } else if (titlePattern instanceof RegExp) {
        if (titlePattern.test(title)) return;
      }

      await this.page.waitForTimeout(checkInterval);
    }

    throw new Error(`等待页面标题超时: ${timeout}ms`);
  }

  /**
   * 等待指定函数返回 true
   * 
   * 使用 page.waitForFunction 在浏览器端执行自定义等待逻辑。
   * 
   * @param pageFunction - 在浏览器端执行的函数
   * @param timeout - 超时时间
   * @param args - 传递给函数的参数
   */
  public async waitForFunction<R>(
    pageFunction: () => R | Promise<R>,
    timeout: number = DEFAULT_TIMEOUT,
  ): Promise<R> {
    return this.page.waitForFunction(pageFunction, { timeout }) as unknown as Promise<R>;
  }

  /**
   * 对 Playwright 错误进行分类
   * 
   * 将 Playwright 的原始错误转换为标准错误码。
   * 
   * @param err - Playwright 抛出的错误
   * @param condition - 当前等待的条件类型
   * @returns 标准化的错误信息
   */
  private classifyError(err: Error, condition: WaitCondition): {
    code: string;
    message: string;
    recoverable: boolean;
    suggestedAction?: string;
  } {
    const errorMessage = err.message || '';

    // 导航超时（load / networkidle 时）
    if (
      (condition === 'load' || condition === 'networkidle') &&
      (err instanceof playwrightErrors.TimeoutError || errorMessage.includes('timeout'))
    ) {
      return {
        code: ERROR_CODES.NAVIGATION_TIMEOUT,
        message: `页面加载超时 (${condition}): ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查网络连接',
      };
    }

    // 一般超时
    if (err instanceof playwrightErrors.TimeoutError || errorMessage.includes('timeout')) {
      return {
        code: ERROR_CODES.ACTION_TIMEOUT,
        message: `等待操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数',
      };
    }

    // selector 未找到
    if (
      condition === 'selector' &&
      (errorMessage.includes('Timeout') || errorMessage.includes('waiting for selector'))
    ) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `等待选择器超时，元素未出现: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '检查选择器是否正确，或增加 timeout',
      };
    }

    // 安全阻断
    if (errorMessage.includes('safety') || errorMessage.includes('blocked')) {
      return {
        code: ERROR_CODES.SAFETY_BLOCKED,
        message: `操作被安全规则阻断: ${errorMessage}`,
        recoverable: false,
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `等待操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default WaitAction;
