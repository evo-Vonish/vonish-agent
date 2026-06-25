/**
 * ScreenshotStore.ts
 * 截图存储管理模块
 *
 * 功能：
 * - 将 Playwright Page 截图保存到本地文件系统
 * - 生成唯一文件名（基于时间戳 + 随机 ID）
 * - 支持 JPEG 格式压缩（quality: 80）
 * - 返回 screenshot_ref（绝对文件路径）供后续引用
 * - 支持截图读取（getScreenshot）
 * - 可选支持缩略图生成
 *
 * 存储路径：
 * - 默认存储目录：./screenshots/
 * - 文件名格式：screenshot_<timestamp>_<randomId>.jpg
 */

import { mkdir, readFile, access, copyFile } from 'fs/promises';
import { join, resolve } from 'path';
import { createHash, randomBytes } from 'crypto';
import type { Page } from 'playwright-core';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 截图存储选项接口
 */
export interface ScreenshotOptions {
  /** 是否截取完整页面（默认 false，只截取视口） */
  fullPage?: boolean;
  /** 遮罩选择器列表（截图时隐藏这些元素） */
  maskSelectors?: string[];
  /** JPEG 质量（1-100，默认 80） */
  quality?: number;
  /** 超时时间（毫秒，默认 10000） */
  timeout?: number;
}

/**
 * 截图存储结果接口
 */
export interface ScreenshotResult {
  /** 截图引用 ID（文件路径或唯一标识） */
  screenshotRef: string;
  /** 截图文件的绝对路径 */
  filePath: string;
  /** 截图文件大小（字节） */
  fileSize: number;
  /** 截图宽度 */
  width: number;
  /** 截图高度 */
  height: number;
  /** 文件名 */
  filename: string;
}

/**
 * 缩略图选项接口
 */
export interface ThumbnailOptions {
  /** 缩略图最大宽度（默认 300） */
  maxWidth?: number;
  /** 缩略图最大高度（默认 200） */
  maxHeight?: number;
  /** JPEG 质量（1-100，默认 60） */
  quality?: number;
}

// =============================================================================
// ScreenshotStore 类
// =============================================================================

/**
 * ScreenshotStore - 截图存储管理类
 *
 * 职责：
 * - 管理截图文件的存储目录
 * - 生成唯一文件名
 * - 执行截图并保存
 * - 提供截图读取功能
 * - 可选生成缩略图
 *
 * 文件名生成策略：
 * - 格式：screenshot_<timestamp>_<randomId>.jpg
 * - timestamp: 13 位时间戳（毫秒级）
 * - randomId: 8 位十六进制随机字符串
 * - 确保全局唯一性
 */
export class ScreenshotStore {
  /** 截图存储目录的绝对路径 */
  private readonly storageDir: string;

  /** 默认 JPEG 质量 */
  private readonly defaultQuality: number = 80;

  /** 默认截图超时（毫秒） */
  private readonly defaultTimeout: number = 10000;

  /**
   * 创建 ScreenshotStore 实例
   * @param storageDir - 截图存储目录路径（相对或绝对），默认 './screenshots'
   */
  constructor(storageDir: string = './screenshots') {
    // 转换为绝对路径，确保文件操作的一致性
    this.storageDir = resolve(storageDir);
  }

  /**
   * 确保存储目录存在
   *
   * 如果目录不存在则自动创建（包括所有中间目录）。
   * 使用 fs/promises 的 mkdir 递归模式。
   *
   * @throws 如果目录创建失败则抛出错误
   */
  private async ensureDirectory(): Promise<void> {
    try {
      await mkdir(this.storageDir, { recursive: true });
    } catch (error) {
      throw new Error(
        `ScreenshotStore: 无法创建存储目录 '${this.storageDir}': ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 生成唯一文件名
   *
   * 命名规则：screenshot_<timestamp>_<randomId>.jpg
   * - timestamp: Date.now() 返回的 13 位毫秒时间戳
   * - randomId: crypto.randomBytes(4) 生成的 8 位十六进制字符串
   *
   * @returns 生成的唯一文件名
   */
  private generateFilename(): string {
    const timestamp = Date.now();
    const randomId = randomBytes(4).toString('hex');
    return `screenshot_${timestamp}_${randomId}.jpg`;
  }

  /**
   * 生成 screenshot_ref（文件路径哈希形式）
   *
   * 使用 SHA-256 对文件路径进行哈希，生成固定长度的引用 ID。
   * 这种方式确保引用 ID 不包含敏感路径信息。
   *
   * @param filePath - 文件绝对路径
   * @returns 哈希后的引用 ID
   */
  private generateRef(filePath: string): string {
    return createHash('sha256').update(filePath).digest('hex').slice(0, 16);
  }

  /**
   * 保存页面截图
   *
   * 核心方法：对 Playwright Page 执行截图并保存为 JPEG 文件。
   * 流程：
   * 1. 确保存储目录存在
   * 2. 生成唯一文件名
   * 3. 执行 Playwright 截图（type: 'jpeg'）
   * 4. 获取文件大小和尺寸信息
   * 5. 返回 ScreenshotResult
   *
   * @param page - Playwright Page 实例
   * @param options - 截图选项（fullPage, maskSelectors, quality, timeout）
   * @returns ScreenshotResult 包含 screenshotRef 和文件信息
   *
   * @throws 截图失败时抛出错误
   */
  async saveScreenshot(
    page: Page,
    options: ScreenshotOptions = {}
  ): Promise<ScreenshotResult> {
    const {
      fullPage = false,
      maskSelectors,
      quality = this.defaultQuality,
      timeout = this.defaultTimeout,
    } = options;

    try {
      // 步骤 1：确保存储目录存在
      await this.ensureDirectory();

      // 步骤 2：生成唯一文件名
      const filename = this.generateFilename();
      const filePath = join(this.storageDir, filename);

      // 步骤 3：准备截图参数
      const screenshotOpts: Parameters<Page['screenshot']>[0] = {
        type: 'jpeg',
        quality,
        fullPage,
        path: filePath,
        timeout,
        animations: 'disabled',
      };

      // 处理遮罩选择器（将选择器转换为 Locator 遮罩）
      if (maskSelectors && maskSelectors.length > 0) {
        screenshotOpts.mask = maskSelectors.map((selector) => page.locator(selector));
      }

      // 步骤 4：执行 Playwright 截图
      await page.screenshot(screenshotOpts);

      // 步骤 5：获取截图尺寸和文件大小信息
      const viewportSize = page.viewportSize() || { width: 0, height: 0 };
      let fileSize = 0;
      try {
        const stats = await readFile(filePath);
        fileSize = stats.length;
      } catch {
        // 文件大小获取失败不影响主流程
        fileSize = 0;
      }

      // 步骤 6：生成引用 ID
      const screenshotRef = this.generateRef(filePath);

      return {
        screenshotRef,
        filePath,
        fileSize,
        width: viewportSize.width,
        height: viewportSize.height,
        filename,
      };
    } catch (error) {
      throw new Error(
        `ScreenshotStore.saveScreenshot 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取截图文件内容
   *
   * 根据 filePath 或 screenshotRef 读取截图文件的二进制内容。
   * 用于将截图传输给客户端或进行后续处理。
   *
   * 支持两种调用方式：
   * 1. 传入文件绝对路径：直接读取
   * 2. 传入 screenshotRef：先解析 ref 获取路径，再读取
   *
   * @param filePathOrRef - 截图文件的绝对路径，或 screenshotRef
   * @returns 截图文件的 Buffer
   *
   * @throws 如果文件不存在或读取失败则抛出错误
   */
  async getScreenshot(filePathOrRef: string): Promise<Buffer> {
    try {
      // 判断传入的是路径还是 ref
      // 路径通常包含 / 或 \，ref 是纯哈希字符串（16位十六进制）
      const isRef = !filePathOrRef.includes('/') && !filePathOrRef.includes('\\');

      let filePath: string;

      if (isRef) {
        // 通过 ref 解析路径
        const resolved = await this.resolveRef(filePathOrRef);
        if (!resolved) {
          throw new Error(`找不到截图: ref="${filePathOrRef}"`);
        }
        filePath = resolved;
      } else {
        // 直接就是路径
        filePath = filePathOrRef;
      }

      // 验证文件存在性
      await access(filePath);
      // 读取文件内容
      return await readFile(filePath);
    } catch (error) {
      throw new Error(
        `ScreenshotStore.getScreenshot 失败 [input=${filePathOrRef}]: ${
          error instanceof Error ? error.message : String(error)
        }`,
      );
    }
  }

  /**
   * 根据 screenshotRef 获取截图元数据
   *
   * @param screenshotRef - 截图引用 ID
   * @returns 截图元数据（包含文件路径、尺寸等），未找到返回 null
   */
  async getScreenshotMeta(screenshotRef: string): Promise<ScreenshotResult | null> {
    try {
      const filePath = await this.resolveRef(screenshotRef);
      if (!filePath) return null;

      const stats = await readFile(filePath);
      const fileSize = stats.length;

      // 解析文件名获取信息
      const filename = filePath.split(/[/\\]/).pop() || '';

      return {
        screenshotRef,
        filePath,
        fileSize,
        width: 0, // 需要通过图片解析获取，这里简化
        height: 0,
        filename,
      };
    } catch {
      return null;
    }
  }

  /**
   * 根据引用 ID 获取截图文件路径
   *
   * 在存储目录中查找匹配的截图文件。
   * 注意：此方法遍历目录查找匹配文件，性能在大规模场景下可能需要优化。
   *
   * @param screenshotRef - 截图引用 ID
   * @returns 截图文件的绝对路径，如果未找到返回 null
   */
  async resolveRef(screenshotRef: string): Promise<string | null> {
    try {
      const { readdir } = await import('fs/promises');
      const files = await readdir(this.storageDir);

      for (const filename of files) {
        if (!filename.endsWith('.jpg') && !filename.endsWith('.png')) continue;
        const filePath = join(this.storageDir, filename);
        const ref = this.generateRef(filePath);
        if (ref === screenshotRef) {
          return filePath;
        }
      }

      return null;
    } catch {
      return null;
    }
  }

  /**
   * 生成缩略图
   *
   * 对已有截图生成缩略图版本，用于前端快速预览。
   * 缩略图命名：在原文件名后添加 _thumb 后缀。
   *
   * @param originalPath - 原始截图文件路径
   * @param options - 缩略图选项（maxWidth, maxHeight, quality）
   * @returns 缩略图文件路径
   *
   * @throws 如果原始文件不存在或处理失败则抛出错误
   */
  async generateThumbnail(
    originalPath: string,
    options: ThumbnailOptions = {}
  ): Promise<string> {
    const {
      maxWidth = 300,
      maxHeight = 200,
      quality = 60,
    } = options;

    try {
      // 确保目录存在
      await this.ensureDirectory();

      // 生成缩略图文件名
      const ext = '.jpg';
      const baseName = originalPath.slice(0, -ext.length);
      const thumbPath = `${baseName}_thumb${ext}`;

      // 尝试使用 sharp 生成缩略图；未安装时 graceful fallback 为复制原图
      let sharpModule: any;
      try {
        sharpModule = await import('sharp');
      } catch {
        sharpModule = null;
      }

      if (sharpModule && sharpModule.default) {
        const sharp = sharpModule.default;
        await sharp(originalPath)
          .resize(maxWidth, maxHeight, { fit: 'inside', withoutEnlargement: true })
          .jpeg({ quality, progressive: true })
          .toFile(thumbPath);
      } else {
        // sharp 不可用：复制原图作为 fallback，不中断主流程
        await copyFile(originalPath, thumbPath);
      }

      return thumbPath;
    } catch (error) {
      throw new Error(
        `ScreenshotStore.generateThumbnail 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取存储目录的绝对路径
   *
   * @returns 截图存储目录的绝对路径
   */
  getStorageDirectory(): string {
    return this.storageDir;
  }

  /**
   * 删除指定路径的截图文件
   *
   * @param filePath - 要删除的截图文件路径
   * @returns true 如果删除成功
   *
   * @throws 如果删除失败则抛出错误
   */
  async deleteScreenshot(filePath: string): Promise<boolean> {
    try {
      const { unlink } = await import('fs/promises');
      await unlink(filePath);
      return true;
    } catch (error) {
      throw new Error(
        `ScreenshotStore.deleteScreenshot 失败 [path=${filePath}]: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }
}

/**
 * 全局 ScreenshotStore 单例实例
 */
export const screenshotStore = new ScreenshotStore();
