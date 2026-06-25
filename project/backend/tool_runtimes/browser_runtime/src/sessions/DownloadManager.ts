/**
 * DownloadManager.ts
 * 浏览器下载文件管理模块
 *
 * 职责：
 * - 接收 Playwright 的 download 事件，等待下载完成
 * - 将临时下载文件移动到统一目录（按 session 隔离）
 * - 维护下载记录内存索引，支持按 session / downloadId 查询
 * - 提供文件路径读取和清理接口
 *
 * 设计：
 * - 模块导出单例 downloadManager，供 PageManager、路由和 server 共享
 * - 每个 Session 的下载文件存放在 <downloadsDir>/<sessionId>/
 * - 文件名做安全处理，防止路径遍历和覆盖
 */

import { randomUUID } from 'node:crypto';
import { mkdir, stat, rm, readFile, cp, access, constants } from 'node:fs/promises';
import path from 'node:path';
import type { Download } from 'playwright-core';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 单条下载记录
 */
export interface DownloadRecord {
  /** 下载唯一标识符 */
  downloadId: string;
  /** 所属 session */
  sessionId: string;
  /** 来源页面 */
  pageId: string;
  /** 存储后的文件名（已安全处理） */
  filename: string;
  /** 本地绝对路径 */
  path: string;
  /** 下载来源 URL */
  url: string;
  /** 文件大小（字节） */
  size: number;
  /** 推断的 MIME 类型 */
  mimeType?: string;
  /** 下载完成时间 ISO 8601 */
  downloadedAt: string;
}

/**
 * 下载列表响应项（去除本地绝对路径等敏感信息）
 */
export interface DownloadListItem {
  download_id: string;
  filename: string;
  url: string;
  size: number;
  mime_type?: string;
  downloaded_at: string;
}

// =============================================================================
// MIME 推断
// =============================================================================

const EXT_TO_MIME: Record<string, string> = {
  '.pdf': 'application/pdf',
  '.csv': 'text/csv',
  '.txt': 'text/plain',
  '.json': 'application/json',
  '.xml': 'application/xml',
  '.html': 'text/html',
  '.htm': 'text/html',
  '.js': 'application/javascript',
  '.ts': 'application/typescript',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
  '.zip': 'application/zip',
  '.tar': 'application/x-tar',
  '.gz': 'application/gzip',
  '.rar': 'application/vnd.rar',
  '.7z': 'application/x-7z-compressed',
  '.doc': 'application/msword',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.xls': 'application/vnd.ms-excel',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  '.ppt': 'application/vnd.ms-powerpoint',
  '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  '.mp3': 'audio/mpeg',
  '.mp4': 'video/mp4',
  '.webm': 'video/webm',
  '.ogg': 'audio/ogg',
  '.wav': 'audio/wav',
};

function inferMimeType(filename: string): string | undefined {
  const ext = path.extname(filename).toLowerCase();
  return EXT_TO_MIME[ext];
}

// =============================================================================
// 工具函数
// =============================================================================

/**
 * 安全处理文件名，防止路径遍历和非法字符
 */
function sanitizeFilename(raw: string): string {
  if (!raw || typeof raw !== 'string') {
    return 'download';
  }

  // 仅保留最后一段 basename，丢弃任何路径
  let name = path.basename(raw.replace(/\\/g, '/'));

  // 移除控制字符和常见非法字符
  name = name
    .replace(/[\x00-\x1f]/g, '')
    .replace(/[<>:"|?*]/g, '_')
    .trim();

  // 防止空名、仅点号、保留名称
  if (!name || name === '.' || name === '..') {
    return 'download';
  }

  // 限制长度
  if (name.length > 200) {
    const ext = path.extname(name);
    name = name.slice(0, 200 - ext.length) + ext;
  }

  return name || 'download';
}

async function fileExists(targetPath: string): Promise<boolean> {
  try {
    await access(targetPath, constants.F_OK);
    return true;
  } catch {
    return false;
  }
}

// =============================================================================
// DownloadManager 类
// =============================================================================

export class DownloadManager {
  /** 根下载目录（绝对路径） */
  private downloadsDir: string | null = null;

  /** 按 session 分组的记录 */
  private readonly recordsBySession = new Map<string, DownloadRecord[]>();

  /** 按 downloadId 索引的记录 */
  private readonly recordsById = new Map<string, DownloadRecord>();

  /**
   * 初始化下载目录
   * @param downloadsDir 本地存储根目录（绝对或相对路径）
   */
  async initialize(downloadsDir: string): Promise<void> {
    const resolved = path.resolve(downloadsDir);
    await mkdir(resolved, { recursive: true });
    this.downloadsDir = resolved;
  }

  /**
   * 处理一次 Playwright 下载事件
   *
   * 流程：
   * 1. 等待下载完成（通过 download.path()）
   * 2. 安全处理文件名
   * 3. 移动到 <downloadsDir>/<sessionId>/
   * 4. 生成 DownloadRecord 并索引
   *
   * @returns 生成的记录；如果下载失败或未初始化则返回 undefined
   */
  async handleDownload(
    sessionId: string,
    pageId: string,
    download: Download,
  ): Promise<DownloadRecord | undefined> {
    if (!this.downloadsDir) {
      console.warn('[DownloadManager] Not initialized, skipping download');
      return undefined;
    }

    let tmpPath: string | undefined;
    try {
      // download.path() 会在下载完成后 resolve；失败则 reject
      tmpPath = await download.path();
    } catch (err) {
      // 尝试获取失败原因用于日志
      const failure = await download.failure().catch(() => null);
      console.warn(
        `[DownloadManager] Download failed for session ${sessionId}:`,
        failure || (err instanceof Error ? err.message : String(err)),
      );
      return undefined;
    }

    if (!tmpPath) {
      return undefined;
    }

    const suggested = download.suggestedFilename();
    const safeName = sanitizeFilename(suggested);
    const sessionDir = path.join(this.downloadsDir, sessionId);
    await mkdir(sessionDir, { recursive: true });

    // 处理同名冲突：在文件名后追加 _1, _2 ...
    let destName = safeName;
    let destPath = path.join(sessionDir, destName);
    let counter = 1;
    const ext = path.extname(safeName);
    const base = path.basename(safeName, ext);
    while (await fileExists(destPath)) {
      destName = `${base}_${counter}${ext}`;
      destPath = path.join(sessionDir, destName);
      counter += 1;
    }

    try {
      await cp(tmpPath, destPath);
    } catch (err) {
      console.error(
        `[DownloadManager] Failed to copy downloaded file for session ${sessionId}:`,
        err instanceof Error ? err.message : String(err),
      );
      return undefined;
    }

    let size = 0;
    try {
      const stats = await stat(destPath);
      size = stats.size;
    } catch {
      // 即使无法获取 stat，也保留记录，size 为 0
    }

    const record: DownloadRecord = {
      downloadId: randomUUID(),
      sessionId,
      pageId,
      filename: destName,
      path: destPath,
      url: download.url(),
      size,
      mimeType: inferMimeType(destName),
      downloadedAt: new Date().toISOString(),
    };

    const list = this.recordsBySession.get(sessionId) ?? [];
    list.push(record);
    this.recordsBySession.set(sessionId, list);
    this.recordsById.set(record.downloadId, record);

    console.info(
      `[DownloadManager] Saved download ${record.downloadId} for session ${sessionId}: ${destName} (${size} bytes)`,
    );

    return record;
  }

  /**
   * 列出指定 session 的所有下载记录（不含本地绝对路径）
   */
  listDownloads(sessionId: string): DownloadListItem[] {
    const list = this.recordsBySession.get(sessionId) ?? [];
    return list.map((record) => ({
      download_id: record.downloadId,
      filename: record.filename,
      url: record.url,
      size: record.size,
      mime_type: record.mimeType,
      downloaded_at: record.downloadedAt,
    }));
  }

  /**
   * 根据 downloadId 获取完整记录
   */
  getDownload(downloadId: string): DownloadRecord | undefined {
    return this.recordsById.get(downloadId);
  }

  /**
   * 获取下载文件的本地绝对路径
   */
  getDownloadPath(downloadId: string): string | undefined {
    return this.recordsById.get(downloadId)?.path;
  }

  /**
   * 删除下载记录及对应文件
   * @returns 是否删除成功
   */
  async deleteDownload(downloadId: string): Promise<boolean> {
    const record = this.recordsById.get(downloadId);
    if (!record) {
      return false;
    }

    // 删除文件（忽略不存在的情况）
    try {
      await rm(record.path, { force: true });
    } catch (err) {
      console.warn(
        `[DownloadManager] Failed to remove file for ${downloadId}:`,
        err instanceof Error ? err.message : String(err),
      );
    }

    // 从 session 列表移除
    const list = this.recordsBySession.get(record.sessionId);
    if (list) {
      const idx = list.findIndex((r) => r.downloadId === downloadId);
      if (idx >= 0) {
        list.splice(idx, 1);
      }
      if (list.length === 0) {
        this.recordsBySession.delete(record.sessionId);
      }
    }

    this.recordsById.delete(downloadId);
    return true;
  }

  /**
   * 清理指定 session 的下载记录和文件；如果不传 sessionId，则清理全部
   */
  async cleanup(sessionId?: string): Promise<number> {
    if (!sessionId) {
      let count = 0;
      const ids = Array.from(this.recordsById.keys());
      for (const id of ids) {
        await this.deleteDownload(id);
        count += 1;
      }
      if (this.downloadsDir) {
        try {
          await rm(this.downloadsDir, { recursive: true, force: true });
        } catch {
          // 忽略清理目录失败
        }
      }
      return count;
    }

    const list = this.recordsBySession.get(sessionId) ?? [];
    const ids = list.map((r) => r.downloadId);
    let count = 0;
    for (const id of ids) {
      await this.deleteDownload(id);
      count += 1;
    }

    // 同时尝试删除 session 子目录
    if (this.downloadsDir) {
      try {
        await rm(path.join(this.downloadsDir, sessionId), { recursive: true, force: true });
      } catch {
        // 忽略
      }
    }

    return count;
  }

  /**
   * 读取下载文件内容（Buffer）
   */
  async readFile(downloadId: string): Promise<Buffer | undefined> {
    const record = this.recordsById.get(downloadId);
    if (!record) {
      return undefined;
    }
    try {
      return await readFile(record.path);
    } catch (err) {
      console.error(
        `[DownloadManager] Failed to read file ${record.path}:`,
        err instanceof Error ? err.message : String(err),
      );
      return undefined;
    }
  }
}

/**
 * 全局 DownloadManager 单例
 */
export const downloadManager = new DownloadManager();
