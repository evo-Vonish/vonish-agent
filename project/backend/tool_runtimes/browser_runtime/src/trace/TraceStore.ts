/**
 * @fileoverview VonishAgent Browser Runtime — Trace 存储管理
 *
 * 负责将内存中的 Trace 数据持久化到本地文件系统：
 *   - 存储目录: ./traces/
 *   - 文件名格式: trace_<sessionId>_<timestamp>.json
 *   - 支持按 sessionId 查询
 *   - 支持清理过期 trace 文件
 *
 * 与 BrowserTraceLogger 协作：Logger 负责记录，TraceStore 负责持久化。
 *
 * @module trace/TraceStore
 */

import {
  mkdir,
  writeFile,
  readFile,
  readdir,
  unlink,
  stat,
} from 'fs/promises';
import { join, basename } from 'path';
import { config } from '../config';
import type { BrowserTrace } from '../types';

/**
 * Trace 文件元数据
 * @interface TraceFileMeta
 */
export interface TraceFileMeta {
  /** 文件名 */
  filename: string;
  /** 完整路径 */
  filepath: string;
  /** 关联的 sessionId */
  sessionId: string;
  /** 文件大小（字节） */
  size: number;
  /** 创建时间 */
  createdAt: Date;
  /** 修改时间 */
  modifiedAt: Date;
}

/**
 * TraceStore 配置
 * @interface TraceStoreConfig
 */
export interface TraceStoreConfig {
  /** 存储目录路径 */
  traceDir: string;
  /** 默认文件保留时间（毫秒） */
  defaultRetentionMs: number;
  /** 是否自动清理 */
  autoCleanup: boolean;
}

/**
 * TraceStore — Trace 文件存储管理器
 *
 * 功能：
 * 1. 将 trace 保存为 JSON 文件
 * 2. 按 sessionId 检索 trace
 * 3. 列出所有存储的 trace
 * 4. 清理过期文件
 * 5. 删除指定 trace
 */
export class TraceStore {
  private traceDir: string;
  private defaultRetentionMs: number;
  private autoCleanup: boolean;
  private initialized: boolean = false;

  /**
   * 创建 TraceStore 实例
   * @param {Partial<TraceStoreConfig>} options - 可选配置
   */
  constructor(options?: Partial<TraceStoreConfig>) {
    this.traceDir = options?.traceDir || config.traceDir;
    this.defaultRetentionMs =
      options?.defaultRetentionMs || 7 * 24 * 60 * 60 * 1000; // 7 天
    this.autoCleanup = options?.autoCleanup ?? false;
  }

  /**
   * 初始化存储目录
   */
  async initialize(): Promise<void> {
    if (this.initialized) return;
    await mkdir(this.traceDir, { recursive: true });
    this.initialized = true;

    // 如果开启自动清理，执行一次清理
    if (this.autoCleanup) {
      await this.cleanup();
    }
  }

  /**
   * 生成 trace 文件名
   * @param {string} sessionId - 会话 ID
   * @returns {string} 文件名
   */
  private generateFilename(sessionId: string): string {
    const timestamp = Date.now();
    const safeSessionId = sessionId.replace(/[^a-zA-Z0-9_-]/g, '_');
    return `trace_${safeSessionId}_${timestamp}.json`;
  }

  /**
   * 从文件名解析 sessionId
   * @param {string} filename - 文件名
   * @returns {string | null} sessionId
   */
  private parseSessionId(filename: string): string | null {
    const match = filename.match(/^trace_([a-zA-Z0-9_-]+)_\d+\.json$/);
    return match ? match[1] : null;
  }

  /**
   * 保存 trace 到文件
   *
   * @param {BrowserTrace} trace - Trace 数据
   * @param {string} [sessionId] - 可选 sessionId 覆盖
   * @returns {Promise<TraceFileMeta>} 文件元数据
   */
  async save(trace: BrowserTrace, sessionId?: string): Promise<TraceFileMeta> {
    await this.initialize();

    const sid = sessionId || trace.sessionId;
    const filename = this.generateFilename(sid);
    const filepath = join(this.traceDir, filename);

    const content = JSON.stringify(trace, null, 2);
    await writeFile(filepath, content, 'utf-8');

    const fileStat = await stat(filepath);

    return {
      filename,
      filepath,
      sessionId: sid,
      size: fileStat.size,
      createdAt: fileStat.birthtime,
      modifiedAt: fileStat.mtime,
    };
  }

  /**
   * 根据文件名加载 trace
   * @param {string} filename - 文件名
   * @returns {Promise<BrowserTrace | null>} Trace 数据
   */
  async load(filename: string): Promise<BrowserTrace | null> {
    await this.initialize();

    try {
      const filepath = join(this.traceDir, filename);
      const content = await readFile(filepath, 'utf-8');
      return JSON.parse(content) as BrowserTrace;
    } catch {
      return null;
    }
  }

  /**
   * 根据 sessionId 查找并加载 trace
   *
   * 返回最新的 trace 文件。
   *
   * @param {string} sessionId - 会话 ID
   * @returns {Promise<BrowserTrace | null>} Trace 数据
   */
  async loadBySessionId(sessionId: string): Promise<BrowserTrace | null> {
    await this.initialize();

    try {
      const files = await readdir(this.traceDir);
      let latestFile: string | null = null;
      let latestTime = 0;

      for (const file of files) {
        const sid = this.parseSessionId(file);
        if (sid === sessionId) {
          const filepath = join(this.traceDir, file);
          const fileStat = await stat(filepath);
          if (fileStat.mtimeMs > latestTime) {
            latestTime = fileStat.mtimeMs;
            latestFile = file;
          }
        }
      }

      if (latestFile) {
        return await this.load(latestFile);
      }

      return null;
    } catch {
      return null;
    }
  }

  /**
   * 根据 sessionId 查找所有关联的 trace 文件
   * @param {string} sessionId - 会话 ID
   * @returns {Promise<TraceFileMeta[]>} 文件元数据列表
   */
  async listBySessionId(sessionId: string): Promise<TraceFileMeta[]> {
    await this.initialize();

    const allFiles = await this.listAll();
    return allFiles.filter((f) => f.sessionId === sessionId);
  }

  /**
   * 列出所有存储的 trace 文件
   * @returns {Promise<TraceFileMeta[]>} 文件元数据列表（按时间倒序）
   */
  async listAll(): Promise<TraceFileMeta[]> {
    await this.initialize();

    const metas: TraceFileMeta[] = [];

    try {
      const files = await readdir(this.traceDir);
      for (const filename of files) {
        if (!filename.endsWith('.json')) continue;

        const sid = this.parseSessionId(filename);
        if (!sid) continue;

        try {
          const filepath = join(this.traceDir, filename);
          const fileStat = await stat(filepath);
          metas.push({
            filename,
            filepath,
            sessionId: sid,
            size: fileStat.size,
            createdAt: fileStat.birthtime,
            modifiedAt: fileStat.mtime,
          });
        } catch {
          // 单个文件读取失败不影响整体
        }
      }
    } catch {
      // 目录读取失败返回空列表
    }

    // 按修改时间倒序
    return metas.sort((a, b) => b.modifiedAt.getTime() - a.modifiedAt.getTime());
  }

  /**
   * 删除指定 trace 文件
   * @param {string} filename - 文件名
   * @returns {Promise<boolean>} 是否删除成功
   */
  async delete(filename: string): Promise<boolean> {
    try {
      const filepath = join(this.traceDir, filename);
      await unlink(filepath);
      return true;
    } catch {
      return false;
    }
  }

  /**
   * 删除指定 sessionId 的所有 trace 文件
   * @param {string} sessionId - 会话 ID
   * @returns {Promise<number>} 删除的文件数量
   */
  async deleteBySessionId(sessionId: string): Promise<number> {
    const files = await this.listBySessionId(sessionId);
    let deleted = 0;

    for (const file of files) {
      if (await this.delete(file.filename)) {
        deleted++;
      }
    }

    return deleted;
  }

  /**
   * 清理过期 trace 文件
   *
   * @param {number} [maxAgeMs] - 最大保留时间（毫秒），默认 7 天
   * @returns {Promise<number>} 清理的文件数量
   */
  async cleanup(maxAgeMs?: number): Promise<number> {
    const retention = maxAgeMs || this.defaultRetentionMs;
    const now = Date.now();
    let cleaned = 0;

    try {
      const files = await this.listAll();
      for (const file of files) {
        if (now - file.modifiedAt.getTime() > retention) {
          if (await this.delete(file.filename)) {
            cleaned++;
          }
        }
      }
    } catch {
      // 清理失败不抛异常
    }

    return cleaned;
  }

  /**
   * 获取存储统计信息
   * @returns {Promise<{ totalFiles: number; totalSize: number }>} 统计信息
   */
  async getStats(): Promise<{ totalFiles: number; totalSize: number }> {
    const files = await this.listAll();
    return {
      totalFiles: files.length,
      totalSize: files.reduce((sum, f) => sum + f.size, 0),
    };
  }
}

/**
 * 全局 TraceStore 单例
 */
export const traceStore = new TraceStore();

export default TraceStore;
