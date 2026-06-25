/**
 * VerifyModule.ts
 *
 * Action 执行后的四层验证闭环：
 * 1. 异常捕获
 * 2. 页面变化检测（URL / DOM hash）
 * 3. 预期结果验证（元素可见、文本出现、错误提示未出现）
 * 4. 截图对比（pixelmatch + pngjs）
 *
 * @module actions/VerifyModule
 */

import { mkdir, writeFile } from 'fs/promises';
import { join } from 'path';
import { createHash } from 'crypto';
import type { Page } from 'playwright-core';
import type { AgentAction, ActionError } from '../types';
import type { PageChanges } from './ActionExecutor';
import { ScreenshotStore } from '../observe/ScreenshotStore';

// ============================================================
// 类型定义
// ============================================================

/** 验证选项 */
export interface VerifyOptions {
  /** 执行后期望出现的元素 CSS 选择器 */
  expectedSelector?: string;
  /** 执行后期望出现的文本 */
  expectedText?: string;
  /** 错误提示元素选择器（负向验证） */
  errorSelector?: string;
  /** 是否做截图对比 */
  screenshotCompare?: boolean;
  /** 像素差异阈值（默认 0.05 = 5%） */
  screenshotThreshold?: number;

  /** 内部使用的执行前截图 ref */
  beforeRef?: string;
  /** 内部使用的执行后截图 ref */
  afterRef?: string;
  /** 内部使用的 Action 执行是否成功 */
  actionSuccess?: boolean;
  /** 内部使用的 Action 错误信息 */
  actionError?: ActionError;
  /** 内部使用的页面变化信息 */
  pageChanges?: PageChanges;
}

/** 验证结果 */
export interface VerifyResult {
  /** 验证是否通过 */
  success: boolean;
  /** 验证层级 */
  level: 'exception' | 'page_change' | 'expected_element' | 'screenshot_diff';
  /** 详细数据 */
  details: Record<string, unknown>;
}

// ============================================================
// VerifyModule 类
// ============================================================

export class VerifyModule {
  constructor(
    private readonly page: Page,
    private readonly screenshotStore: ScreenshotStore,
  ) {}

  /**
   * 截取一张 PNG 截图并返回 ref，用于验证流程中的 before/after 图片。
   *
   * 使用 PNG 格式是因为 pixelmatch + pngjs 直接支持；文件存放在 ScreenshotStore
   * 的存储目录中，引用 ID 计算方式与 ScreenshotStore 保持一致。
   */
  async capturePngScreenshot(tag: string): Promise<string> {
    const dir = this.screenshotStore.getStorageDirectory();
    await mkdir(dir, { recursive: true });

    const filename = `verify_${tag}_${Date.now()}_${Math.random()
      .toString(36)
      .slice(2, 8)}.png`;
    const filePath = join(dir, filename);

    await this.page.screenshot({
      type: 'png',
      path: filePath,
      animations: 'disabled',
    });

    // 与 ScreenshotStore.generateRef 保持一致：sha256(path).slice(0,16)
    return createHash('sha256').update(filePath).digest('hex').slice(0, 16);
  }

  /**
   * 对比两张截图，返回差异比例 0-1。
   *
   * 依赖 pixelmatch + pngjs；如果未安装，graceful fallback 返回 diffRatio: 0
   * 并标记 screenshotCompare: false。
   */
  async compareScreenshots(
    beforeRef: string,
    afterRef: string,
  ): Promise<{ diffRatio: number; diffRef?: string; screenshotCompare?: boolean }> {
    let pixelmatchFn: any;
    let PNG: any;

    try {
      const pmMod = await import('pixelmatch');
      const pngMod = await import('pngjs');
      pixelmatchFn = (pmMod as any).default ?? pmMod;
      PNG = (pngMod as any).PNG;
    } catch {
      return { diffRatio: 0, screenshotCompare: false };
    }

    try {
      const [beforeBuf, afterBuf] = await Promise.all([
        this.screenshotStore.getScreenshot(beforeRef),
        this.screenshotStore.getScreenshot(afterRef),
      ]);

      const beforeImg = PNG.sync.read(beforeBuf);
      const afterImg = PNG.sync.read(afterBuf);

      if (beforeImg.width !== afterImg.width || beforeImg.height !== afterImg.height) {
        return { diffRatio: 1, screenshotCompare: true };
      }

      const { width, height } = beforeImg;
      const diff = new PNG({ width, height });
      const diffPixels = pixelmatchFn(
        beforeImg.data,
        afterImg.data,
        diff.data,
        width,
        height,
        { threshold: 0.1, includeAA: false },
      );
      const diffRatio = width * height > 0 ? diffPixels / (width * height) : 0;

      const dir = this.screenshotStore.getStorageDirectory();
      const diffFilename = `diff_${Date.now()}_${Math.random()
        .toString(36)
        .slice(2, 8)}.png`;
      const diffPath = join(dir, diffFilename);
      await writeFile(diffPath, PNG.sync.write(diff));

      const diffRef = createHash('sha256').update(diffPath).digest('hex').slice(0, 16);
      return { diffRatio, diffRef, screenshotCompare: true };
    } catch (err) {
      return {
        diffRatio: 0,
        screenshotCompare: false,
        diffRef: undefined,
      };
    }
  }

  /**
   * 执行四层验证：异常 → 页面变化 → 预期元素 → 截图对比。
   */
  async verify(action: AgentAction, options: VerifyOptions): Promise<VerifyResult> {
    // ---- Level 1: 异常捕获 ----
    if (options.actionSuccess === false) {
      return {
        success: false,
        level: 'exception',
        details: {
          actionType: action.type,
          error: options.actionError ?? null,
        },
      };
    }

    const changes = options.pageChanges;
    const hasPageChange = !!(changes && (changes.urlChanged || changes.domHashChanged));

    // ---- Level 2: 页面变化检测 ----
    // 如果用户没有设置更严格的预期元素/截图条件，页面变化本身即可视为通过
    if (hasPageChange && !options.expectedSelector && !options.expectedText && !options.errorSelector && !options.screenshotCompare) {
      return {
        success: true,
        level: 'page_change',
        details: { pageChanges: changes as unknown as Record<string, unknown> },
      };
    }

    // ---- Level 3: 预期结果验证 ----
    if (options.errorSelector) {
      try {
        const visible = await this.page
          .locator(options.errorSelector)
          .isVisible({ timeout: 3000 });
        if (visible) {
          return {
            success: false,
            level: 'expected_element',
            details: {
              errorSelector: options.errorSelector,
              reason: 'error element is visible',
            },
          };
        }
      } catch {
        // 负向验证失败（选择器异常）不阻断，继续后续检查
      }
    }

    if (options.expectedSelector) {
      try {
        const visible = await this.page
          .locator(options.expectedSelector)
          .isVisible({ timeout: 3000 });
        if (visible) {
          return {
            success: true,
            level: 'expected_element',
            details: { expectedSelector: options.expectedSelector },
          };
        }
        return {
          success: false,
          level: 'expected_element',
          details: {
            expectedSelector: options.expectedSelector,
            reason: 'expected element is not visible',
          },
        };
      } catch (err) {
        return {
          success: false,
          level: 'expected_element',
          details: {
            expectedSelector: options.expectedSelector,
            reason: err instanceof Error ? err.message : String(err),
          },
        };
      }
    }

    if (options.expectedText) {
      try {
        const locator = this.page.locator(`text=${options.expectedText}`).first();
        const visible = await locator.isVisible({ timeout: 3000 });
        if (visible) {
          return {
            success: true,
            level: 'expected_element',
            details: { expectedText: options.expectedText },
          };
        }
      } catch {
        // fallback：检查整个页面源码是否包含文本
        try {
          const body = await this.page.content();
          if (body.includes(options.expectedText)) {
            return {
              success: true,
              level: 'expected_element',
              details: { expectedText: options.expectedText, matchedBy: 'pageContent' },
            };
          }
        } catch {
          // ignore
        }
      }

      return {
        success: false,
        level: 'expected_element',
        details: {
          expectedText: options.expectedText,
          reason: 'expected text is not visible',
        },
      };
    }

    // ---- Level 4: 截图对比 ----
    if (options.screenshotCompare && options.beforeRef && options.afterRef) {
      const compare = await this.compareScreenshots(options.beforeRef, options.afterRef);
      const threshold = options.screenshotThreshold ?? 0.05;
      // 有意义的视觉变化（>= 阈值）视为通过
      const passed = compare.screenshotCompare === true && compare.diffRatio >= threshold;

      return {
        success: passed,
        level: 'screenshot_diff',
        details: {
          diffRatio: compare.diffRatio,
          diffRef: compare.diffRef,
          threshold,
          screenshotCompare: compare.screenshotCompare,
        },
      };
    }

    // 默认兜底：页面变化即通过，否则也通过（无验证条件且无明显异常）
    if (hasPageChange) {
      return {
        success: true,
        level: 'page_change',
        details: { pageChanges: changes as unknown as Record<string, unknown> },
      };
    }

    return {
      success: true,
      level: 'page_change',
      details: {
        reason: 'no verification criteria matched',
        actionType: action.type,
      },
    };
  }
}
