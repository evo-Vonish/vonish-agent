/**
 * ScreenshotAction.ts
 *
 * 处理截图（screenshot）操作的 Action Handler。
 *
 * 功能特性：
 * - 支持三种截图模式：viewport（默认）、fullPage、element
 * - 支持 maskSelectors 隐藏敏感元素（密码输入框等）
 * - 截图保存到 ScreenshotStore，返回 screenshotRef
 * - 绝不返回 base64 数据（上下文安全）
 * - 支持自定义截图质量和超时
 * - 完善的错误分类和恢复建议
 *
 * 上下文安全保证：
 * - 返回结果只包含 screenshotRef（引用 ID），不包含图片数据
 * - 截图文件保存在磁盘，通过独立接口获取
 *
 * @module actions/ScreenshotAction
 */

import { Page, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget } from './LocatorResolver';
import { ScreenshotStore } from '../observe/ScreenshotStore';

// ============================================================
// 类型定义
// ============================================================

/** 支持的截图模式 */
export type ScreenshotMode = 'viewport' | 'fullPage' | 'element';

/** Screenshot Action 的参数结构 */
export interface ScreenshotActionParams {
  /** 截图模式（默认 viewport） */
  mode?: ScreenshotMode;
  /** 目标元素（mode='element' 时必填） */
  target?: ElementTarget;
  /** 遮罩选择器列表（隐藏敏感元素） */
  maskSelectors?: string[];
  /** JPEG 质量（1-100，默认 80） */
  quality?: number;
  /** 操作超时时间（毫秒，默认 10000） */
  timeout?: number;
  /** 截图存储目录（可选，默认使用 ScreenshotStore 默认目录） */
  storageDir?: string;
}

/** Action 执行结果 */
export interface ScreenshotActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 截图引用 ID（用于后续获取截图） */
  screenshotRef?: string;
  /** 截图文件路径 */
  filePath?: string;
  /** 截图宽度 */
  width?: number;
  /** 截图高度 */
  height?: number;
  /** 截图模式 */
  mode?: ScreenshotMode;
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

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 10000;

/** 默认 JPEG 质量 */
const DEFAULT_QUALITY = 80;

/** 默认截图模式 */
const DEFAULT_MODE: ScreenshotMode = 'viewport';

/** 标准错误码定义 */
const ERROR_CODES = {
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  ELEMENT_NOT_VISIBLE: 'ELEMENT_NOT_VISIBLE',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  SCREENSHOT_FAILED: 'SCREENSHOT_FAILED',
  STORE_UNAVAILABLE: 'STORE_UNAVAILABLE',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

// ============================================================
// ScreenshotAction 类
// ============================================================

export class ScreenshotAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器（mode='element' 时使用） */
  private resolver: LocatorResolver;

  /**
   * 创建 ScreenshotAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
  }

  /**
   * 执行截图操作
   *
   * 执行流程：
   * 1. 根据 mode 参数确定截图方式
   * 2. 如果 mode='element'，解析目标元素
   * 3. 处理 maskSelectors（转换为 Locator 遮罩）
   * 4. 创建临时 ScreenshotStore 执行截图
   * 5. 保存截图文件，返回 screenshotRef
   *
   * @param params - Screenshot 操作参数
   * @returns ScreenshotActionResult 执行结果
   *
   * @example
   * ```typescript
   * // 视口截图（默认）
   * await screenshotAction.execute({ mode: 'viewport' });
   *
   * // 完整页面截图
   * await screenshotAction.execute({ mode: 'fullPage' });
   *
   * // 指定元素截图
   * await screenshotAction.execute({
   *   mode: 'element',
   *   target: { kind: 'selector', selector: '#chart' },
   * });
   *
   * // 隐藏敏感元素后截图
   * await screenshotAction.execute({
   *   mode: 'viewport',
   *   maskSelectors: ['input[type="password"]', '.credit-card'],
   * });
   * ```
   */
  public async execute(params: ScreenshotActionParams): Promise<ScreenshotActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;
    const mode = params.mode ?? DEFAULT_MODE;
    const quality = params.quality ?? DEFAULT_QUALITY;

    try {
      // ---- Step 1: 创建 ScreenshotStore ----
      const store = params.storageDir
        ? new ScreenshotStore(params.storageDir)
        : new ScreenshotStore();

      // ---- Step 2: 根据 mode 执行对应的截图逻辑 ----
      switch (mode) {
        case 'viewport': {
          return await this.captureViewport(store, params, quality, timeout, startTime, warnings);
        }

        case 'fullPage': {
          return await this.captureFullPage(store, params, quality, timeout, startTime, warnings);
        }

        case 'element': {
          return await this.captureElement(store, params, quality, timeout, startTime, warnings);
        }

        default: {
          const durationMs = Date.now() - startTime;
          return {
            success: false,
            durationMs,
            mode,
            warnings: [...warnings, `不支持的截图模式: ${mode}`],
            error: {
              code: ERROR_CODES.SCREENSHOT_FAILED,
              message: `不支持的截图模式: ${mode}，支持的模式: viewport, fullPage, element`,
              recoverable: true,
              suggestedAction: '使用 viewport、fullPage 或 element 模式',
            },
          };
        }
      }

    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyError(err as Error);

      return {
        success: false,
        durationMs,
        mode,
        warnings,
        error: errorInfo,
      };
    }
  }

  /**
   * 截取视口截图
   *
   * 只截取当前浏览器视口可见区域。
   *
   * @param store - ScreenshotStore 实例
   * @param params - 截图参数
   * @param quality - JPEG 质量
   * @param timeout - 超时时间
   * @param startTime - 开始时间戳
   * @param warnings - 警告列表
   * @returns ScreenshotActionResult
   */
  private async captureViewport(
    store: ScreenshotStore,
    params: ScreenshotActionParams,
    quality: number,
    timeout: number,
    startTime: number,
    warnings: string[],
  ): Promise<ScreenshotActionResult> {
    try {
      const result = await store.saveScreenshot(this.page, {
        fullPage: false,
        maskSelectors: params.maskSelectors,
        quality,
        timeout,
      });

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        screenshotRef: result.screenshotRef,
        filePath: result.filePath,
        width: result.width,
        height: result.height,
        mode: 'viewport',
        warnings,
      };
    } catch (err) {
      const durationMs = Date.now() - startTime;
      return {
        success: false,
        durationMs,
        mode: 'viewport',
        warnings,
        error: this.classifyError(err as Error),
      };
    }
  }

  /**
   * 截取完整页面截图
   *
   * 截取整个页面（包括视口外的滚动区域）。
   *
   * @param store - ScreenshotStore 实例
   * @param params - 截图参数
   * @param quality - JPEG 质量
   * @param timeout - 超时时间
   * @param startTime - 开始时间戳
   * @param warnings - 警告列表
   * @returns ScreenshotActionResult
   */
  private async captureFullPage(
    store: ScreenshotStore,
    params: ScreenshotActionParams,
    quality: number,
    timeout: number,
    startTime: number,
    warnings: string[],
  ): Promise<ScreenshotActionResult> {
    try {
      const result = await store.saveScreenshot(this.page, {
        fullPage: true,
        maskSelectors: params.maskSelectors,
        quality,
        timeout,
      });

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        screenshotRef: result.screenshotRef,
        filePath: result.filePath,
        width: result.width,
        height: result.height,
        mode: 'fullPage',
        warnings: [...warnings, '已截取完整页面截图（包含滚动区域）'],
      };
    } catch (err) {
      const durationMs = Date.now() - startTime;
      return {
        success: false,
        durationMs,
        mode: 'fullPage',
        warnings,
        error: this.classifyError(err as Error),
      };
    }
  }

  /**
   * 截取指定元素截图
   *
   * 先定位目标元素，然后截取该元素的可见区域。
   * 如果目标元素不可见，会尝试滚动到元素位置。
   *
   * @param store - ScreenshotStore 实例
   * @param params - 截图参数
   * @param quality - JPEG 质量
   * @param timeout - 超时时间
   * @param startTime - 开始时间戳
   * @param warnings - 警告列表
   * @returns ScreenshotActionResult
   */
  private async captureElement(
    store: ScreenshotStore,
    params: ScreenshotActionParams,
    quality: number,
    timeout: number,
    startTime: number,
    warnings: string[],
  ): Promise<ScreenshotActionResult> {
    // element 模式必须有 target
    if (!params.target) {
      return {
        success: false,
        durationMs: Date.now() - startTime,
        mode: 'element',
        warnings: [...warnings, 'element 模式需要指定 target 参数'],
        error: {
          code: ERROR_CODES.ELEMENT_NOT_FOUND,
          message: 'element 截图模式必须指定 target 参数',
          recoverable: true,
          suggestedAction: '提供要截图的元素定位信息',
        },
      };
    }

    // 解析目标元素
    const resolveResult = await this.resolver.resolve(params.target, timeout);
    warnings.push(...resolveResult.warnings);

    if (!resolveResult.locator) {
      const durationMs = Date.now() - startTime;
      return {
        success: false,
        durationMs,
        mode: 'element',
        warnings,
        error: {
          code: ERROR_CODES.ELEMENT_NOT_FOUND,
          message: `未能定位到截图目标元素: kind=${params.target.kind}`,
          recoverable: true,
          suggestedAction: '尝试使用更宽松的定位策略',
        },
      };
    }

    // 确保元素可见（滚动到视口）
    try {
      await resolveResult.locator.scrollIntoViewIfNeeded({ timeout });
    } catch {
      warnings.push('滚动到目标元素失败，尝试直接截图');
    }

    // 使用元素的 screenshot 方法
    try {
      // 确保存储目录存在
      await (store as any).ensureDirectory?.();

      // 生成文件名和路径
      const filename = `screenshot_${Date.now()}_${Math.random().toString(36).slice(2, 10)}.jpg`;
      const { join, resolve } = await import('path');
      const filePath = join((store as any).storageDir || resolve('./screenshots'), filename);

      // 对元素执行截图
      await resolveResult.locator.screenshot({
        type: 'jpeg',
        quality,
        path: filePath,
        timeout,
      });

      // 获取文件大小
      const { readFile } = await import('fs/promises');
      const fileData = await readFile(filePath);

      // 生成 ref
      const { createHash } = await import('crypto');
      const screenshotRef = createHash('sha256').update(filePath).digest('hex').slice(0, 16);

      // 获取视口尺寸作为近似尺寸
      const viewportSize = this.page.viewportSize() || { width: 0, height: 0 };

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        screenshotRef,
        filePath,
        width: viewportSize.width,
        height: viewportSize.height,
        mode: 'element',
        warnings: [...warnings, `已截取目标元素截图: ${resolveResult.strategyUsed}`],
      };

    } catch (err) {
      const durationMs = Date.now() - startTime;
      return {
        success: false,
        durationMs,
        mode: 'element',
        warnings,
        error: this.classifyError(err as Error),
      };
    }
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
        message: `截图操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查页面状态',
      };
    }

    // 元素未找到
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到截图目标: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '检查选择器是否正确',
      };
    }

    // 截图失败
    if (errorMessage.includes('screenshot') || errorMessage.includes('capture')) {
      return {
        code: ERROR_CODES.SCREENSHOT_FAILED,
        message: `截图失败: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '检查页面是否已加载或尝试其他截图模式',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `截图操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default ScreenshotAction;
