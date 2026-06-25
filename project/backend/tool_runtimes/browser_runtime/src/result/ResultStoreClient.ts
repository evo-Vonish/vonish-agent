/**
 * @fileoverview VonishAgent Browser Runtime — Result Store 客户端
 *
 * 管理大数据（截图、Trace、完整快照）的存储与检索。
 * 当前实现基于本地文件系统，未来可无缝替换为 S3 / MinIO / OSS 等对象存储。
 *
 * 核心原则：API 响应中绝不返回 base64 图片或完整 DOM，只返回 reference ID。
 *
 * @module result/ResultStoreClient
 */

import { mkdir, writeFile, readFile, unlink, readdir, stat } from 'fs/promises';
import { join, basename } from 'path';
import { createHash } from 'crypto';
import { config } from '../config';

/**
 * 存储条目元数据
 * @interface StoreEntryMeta
 */
export interface StoreEntryMeta {
  /** 唯一引用 ID */
  refId: string;
  /** 数据类型 */
  type: 'screenshot' | 'trace' | 'snapshot' | 'approval_screenshot';
  /** 内容 MIME 类型 */
  mimeType: string;
  /** 内容大小（字节） */
  size: number;
  /** 创建时间 ISO 字符串 */
  createdAt: string;
  /** 文件扩展名 */
  ext: string;
  /** 存储路径 */
  path: string;
}

/**
 * 存储操作结果
 * @interface StoreResult
 */
export interface StoreResult {
  /** 是否存储成功 */
  success: boolean;
  /** 引用 ID（成功时返回） */
  refId?: string;
  /** 元数据（成功时返回） */
  meta?: StoreEntryMeta;
  /** 错误信息（失败时返回） */
  error?: string;
}

/**
 * ResultStoreClient 配置选项
 * @interface ResultStoreOptions
 */
export interface ResultStoreOptions {
  /** 截图存储根目录 */
  screenshotDir: string;
  /** Trace 存储根目录 */
  traceDir: string;
}

/**
 * ResultStoreClient — 大数据存储客户端
 *
 * 负责：
 * 1. 存储截图（JPEG/PNG）并返回 screenshot_ref
 * 2. 存储完整快照 JSON
 * 3. 存储 Trace JSON
 * 4. 按 refId 检索和删除
 * 5. 自动清理过期文件
 */
export class ResultStoreClient {
  private screenshotDir: string;
  private traceDir: string;
  private metaCache: Map<string, StoreEntryMeta> = new Map();

  /**
   * 创建 ResultStoreClient 实例
   * @param {Partial<ResultStoreOptions>} options - 可选配置覆盖
   */
  constructor(options?: Partial<ResultStoreOptions>) {
    this.screenshotDir = options?.screenshotDir || config.screenshotDir;
    this.traceDir = options?.traceDir || config.traceDir;
  }

  /**
   * 初始化存储目录
   * 确保所有需要的目录存在
   */
  async initialize(): Promise<void> {
    await mkdir(this.screenshotDir, { recursive: true });
    await mkdir(this.traceDir, { recursive: true });
  }

  /**
   * 生成基于内容哈希的引用 ID
   * @param {Buffer} content - 文件内容
   * @param {string} type - 数据类型
   * @returns {string} 引用 ID（hash_based）
   */
  private generateRefId(content: Buffer, type: string): string {
    const hash = createHash('sha256').update(content).update(type).digest('hex');
    return `${type}_${hash.slice(0, 16)}`;
  }

  /**
   * 存储截图
   * @param {Buffer} imageBuffer - 图片二进制数据
   * @param {string} ext - 文件扩展名（jpg / png）
   * @returns {Promise<StoreResult>} 存储结果，包含 refId
   */
  async storeScreenshot(imageBuffer: Buffer, ext: string = 'jpg'): Promise<StoreResult> {
    try {
      await this.initialize();
      const refId = this.generateRefId(imageBuffer, 'screenshot');
      const filename = `${refId}.${ext}`;
      const filepath = join(this.screenshotDir, filename);

      await writeFile(filepath, imageBuffer);

      const meta: StoreEntryMeta = {
        refId,
        type: 'screenshot',
        mimeType: ext === 'png' ? 'image/png' : 'image/jpeg',
        size: imageBuffer.length,
        createdAt: new Date().toISOString(),
        ext,
        path: filepath,
      };

      this.metaCache.set(refId, meta);

      return { success: true, refId, meta };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      return { success: false, error: `Failed to store screenshot: ${message}` };
    }
  }

  /**
   * 存储 Trace JSON 数据
   * @param {string} sessionId - 会话 ID
   * @param {unknown} traceData - Trace 数据对象
   * @returns {Promise<StoreResult>} 存储结果
   */
  async storeTrace(sessionId: string, traceData: unknown): Promise<StoreResult> {
    try {
      await this.initialize();
      const content = Buffer.from(JSON.stringify(traceData, null, 2), 'utf-8');
      const timestamp = Date.now();
      const refId = `trace_${sessionId}_${timestamp}`;
      const filename = `${refId}.json`;
      const filepath = join(this.traceDir, filename);

      await writeFile(filepath, content);

      const meta: StoreEntryMeta = {
        refId,
        type: 'trace',
        mimeType: 'application/json',
        size: content.length,
        createdAt: new Date().toISOString(),
        ext: 'json',
        path: filepath,
      };

      this.metaCache.set(refId, meta);

      return { success: true, refId, meta };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      return { success: false, error: `Failed to store trace: ${message}` };
    }
  }

  /**
   * 存储完整快照 JSON
   * @param {string} snapshotId - 快照 ID
   * @param {unknown} snapshotData - 快照数据
   * @returns {Promise<StoreResult>} 存储结果
   */
  async storeSnapshot(snapshotId: string, snapshotData: unknown): Promise<StoreResult> {
    try {
      await this.initialize();
      const content = Buffer.from(JSON.stringify(snapshotData, null, 2), 'utf-8');
      const refId = `snapshot_${snapshotId}`;
      const filename = `${refId}.json`;
      // 快照存储在 screenshotDir 下
      const filepath = join(this.screenshotDir, filename);

      await writeFile(filepath, content);

      const meta: StoreEntryMeta = {
        refId,
        type: 'snapshot',
        mimeType: 'application/json',
        size: content.length,
        createdAt: new Date().toISOString(),
        ext: 'json',
        path: filepath,
      };

      this.metaCache.set(refId, meta);

      return { success: true, refId, meta };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      return { success: false, error: `Failed to store snapshot: ${message}` };
    }
  }

  /**
   * 根据 refId 读取存储内容
   * @param {string} refId - 引用 ID
   * @returns {Promise<Buffer | null>} 文件内容，不存在返回 null
   */
  async get(refId: string): Promise<Buffer | null> {
    try {
      const meta = this.metaCache.get(refId);
      if (meta) {
        return await readFile(meta.path);
      }

      // 缓存未命中，尝试按类型推断路径
      if (refId.startsWith('screenshot_')) {
        // 尝试 jpg 和 png
        for (const ext of ['jpg', 'png']) {
          const filepath = join(this.screenshotDir, `${refId}.${ext}`);
          try {
            return await readFile(filepath);
          } catch {
            continue;
          }
        }
      } else if (refId.startsWith('trace_')) {
        const filepath = join(this.traceDir, `${refId}.json`);
        return await readFile(filepath);
      } else if (refId.startsWith('snapshot_')) {
        const filepath = join(this.screenshotDir, `${refId}.json`);
        return await readFile(filepath);
      }

      return null;
    } catch {
      return null;
    }
  }

  /**
   * 获取存储条目的元数据
   * @param {string} refId - 引用 ID
   * @returns {StoreEntryMeta | null} 元数据
   */
  getMeta(refId: string): StoreEntryMeta | null {
    return this.metaCache.get(refId) || null;
  }

  /**
   * 根据 refId 删除存储内容
   * @param {string} refId - 引用 ID
   * @returns {Promise<boolean>} 是否删除成功
   */
  async delete(refId: string): Promise<boolean> {
    try {
      const meta = this.metaCache.get(refId);
      if (meta) {
        await unlink(meta.path);
        this.metaCache.delete(refId);
        return true;
      }

      // 尝试推断路径删除
      let filepath: string | null = null;
      if (refId.startsWith('screenshot_')) {
        filepath = join(this.screenshotDir, `${refId}.jpg`);
      } else if (refId.startsWith('trace_')) {
        filepath = join(this.traceDir, `${refId}.json`);
      } else if (refId.startsWith('snapshot_')) {
        filepath = join(this.screenshotDir, `${refId}.json`);
      }

      if (filepath) {
        await unlink(filepath);
        this.metaCache.delete(refId);
        return true;
      }

      return false;
    } catch {
      return false;
    }
  }

  /**
   * 获取截图存储目录路径
   * @returns {string} 截图存储目录
   */
  getScreenshotDir(): string {
    return this.screenshotDir;
  }

  /**
   * 获取 Trace 存储目录路径
   * @returns {string} Trace 存储目录
   */
  getTraceDir(): string {
    return this.traceDir;
  }

  /**
   * 存储大型元素列表
   *
   * 当页面可交互元素超过阈值时，将完整列表存入 Result Store，
   * 只返回截断后的列表 + ref。
   *
   * @param {string} snapshotId - 关联的快照 ID
   * @param {Array<unknown>} elements - 完整元素列表
   * @returns {Promise<StoreResult>} 存储结果
   */
  async storeElementList(
    snapshotId: string,
    elements: Array<unknown>,
  ): Promise<StoreResult> {
    try {
      await this.initialize();
      const refId = `elements_${snapshotId}`;
      const content = Buffer.from(
        JSON.stringify(
          {
            snapshotId,
            count: elements.length,
            elements,
            storedAt: new Date().toISOString(),
          },
          null,
          2,
        ),
        'utf-8',
      );

      const filename = `${refId}.json`;
      const filepath = join(this.screenshotDir, filename);

      await writeFile(filepath, content);

      const meta: StoreEntryMeta = {
        refId,
        type: 'snapshot',
        mimeType: 'application/json',
        size: content.length,
        createdAt: new Date().toISOString(),
        ext: 'json',
        path: filepath,
      };

      this.metaCache.set(refId, meta);

      return { success: true, refId, meta };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      return { success: false, error: `Failed to store element list: ${message}` };
    }
  }

  /**
   * 根据元素列表 ref 获取完整元素数据
   * @param {string} refId - 元素列表引用 ID（格式：elements_{snapshotId}）
   * @returns {Promise<Buffer | null>} 元素列表 JSON 内容
   */
  async getElementList(refId: string): Promise<Buffer | null> {
    // 首先检查缓存
    const cached = this.metaCache.get(refId);
    if (cached) {
      try {
        return await readFile(cached.path);
      } catch {
        // 缓存命中但文件读取失败，继续尝试其他路径
      }
    }

    // 尝试从截图目录读取
    try {
      const filepath = join(this.screenshotDir, `${refId}.json`);
      return await readFile(filepath);
    } catch {
      // 文件不存在
    }

    return null;
  }

  /**
   * 清理指定时间之前的过期文件
   * @param {number} maxAgeMs - 最大保留时间（毫秒）
   * @returns {Promise<number>} 清理的文件数量
   */
  async cleanup(maxAgeMs: number = 7 * 24 * 60 * 60 * 1000): Promise<number> {
    let cleaned = 0;
    const now = Date.now();

    for (const dir of [this.screenshotDir, this.traceDir]) {
      try {
        const files = await readdir(dir);
        for (const file of files) {
          try {
            const filepath = join(dir, file);
            const fileStat = await stat(filepath);
            if (now - fileStat.mtimeMs > maxAgeMs) {
              await unlink(filepath);
              // 从缓存中移除
              for (const [refId, meta] of this.metaCache.entries()) {
                if (meta.path === filepath) {
                  this.metaCache.delete(refId);
                  break;
                }
              }
              cleaned++;
            }
          } catch {
            // 单个文件清理失败不影响其他文件
          }
        }
      } catch {
        // 目录读取失败则跳过
      }
    }

    return cleaned;
  }
}

/**
 * 全局 ResultStoreClient 单例
 */
export const resultStore = new ResultStoreClient();

export default ResultStoreClient;
