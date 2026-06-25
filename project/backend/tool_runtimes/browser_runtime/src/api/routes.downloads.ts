/**
 * @fileoverview VonishAgent Browser Runtime — 下载管理路由
 *
 * 提供浏览器下载文件的查询、下载和删除接口：
 *   GET  /api/browser/downloads/:sessionId      — 列出 session 下载记录
 *   GET  /api/browser/download/:downloadId/file — 下载文件内容（binary + Content-Disposition）
 *   DELETE /api/browser/download/:downloadId    — 删除下载记录及文件
 *
 * @module api/routes.downloads
 */

import type { FastifyInstance, FastifyPluginOptions, FastifyRequest, FastifyReply } from 'fastify';
import type { DownloadListItem } from '../sessions/DownloadManager';
import { downloadManager } from '../sessions/DownloadManager';

/**
 * 下载列表响应
 */
interface ListDownloadsResponse {
  success: true;
  session_id: string;
  downloads: DownloadListItem[];
  total: number;
}

/**
 * 删除下载响应
 */
interface DeleteDownloadResponse {
  success: true;
  download_id: string;
  deleted: boolean;
}

/**
 * 标准错误响应
 */
interface ErrorResponse {
  success: false;
  error_code: string;
  error_message: string;
}

/**
 * 注册下载管理路由
 */
export default async function downloadRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  const log = fastify.log;

  /**
   * GET /api/browser/downloads/:sessionId — 列出指定 session 的下载记录
   */
  fastify.get<{
    Params: { sessionId: string };
    Reply: ListDownloadsResponse | ErrorResponse;
  }>('/api/browser/downloads/:sessionId', async (request, reply) => {
    const { sessionId } = request.params;

    if (!sessionId) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "sessionId" is required',
      };
    }

    try {
      const downloads = downloadManager.listDownloads(sessionId);
      reply.status(200);
      return {
        success: true,
        session_id: sessionId,
        downloads,
        total: downloads.length,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, sessionId }, 'Failed to list downloads');

      reply.status(500);
      return {
        success: false,
        error_code: 'LIST_DOWNLOADS_ERROR',
        error_message: `Failed to list downloads: ${message}`,
      };
    }
  });

  /**
   * GET /api/browser/download/:downloadId/file — 下载文件内容
   *
   * 返回二进制文件流，并设置 Content-Disposition 头以便浏览器触发下载。
   */
  fastify.get<{
    Params: { downloadId: string };
    Reply: Buffer | ErrorResponse;
  }>('/api/browser/download/:downloadId/file', async (request, reply) => {
    const { downloadId } = request.params;

    if (!downloadId) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "downloadId" is required',
      };
    }

    try {
      const record = downloadManager.getDownload(downloadId);
      if (!record) {
        reply.status(404);
        return {
          success: false,
          error_code: 'NOT_FOUND',
          error_message: `Download "${downloadId}" not found`,
        };
      }

      const buffer = await downloadManager.readFile(downloadId);
      if (!buffer) {
        reply.status(500);
        return {
          success: false,
          error_code: 'READ_ERROR',
          error_message: `Failed to read file for download "${downloadId}"`,
        };
      }

      const mimeType = record.mimeType || 'application/octet-stream';
      reply
        .status(200)
        .type(mimeType)
        .header(
          'Content-Disposition',
          `attachment; filename="${record.filename}"; filename*=UTF-8''${encodeURIComponent(record.filename)}`,
        );

      return buffer;
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, downloadId }, 'Failed to serve download file');

      reply.status(500);
      return {
        success: false,
        error_code: 'SERVE_DOWNLOAD_ERROR',
        error_message: `Failed to serve download file: ${message}`,
      };
    }
  });

  /**
   * DELETE /api/browser/download/:downloadId — 删除下载记录及文件
   */
  fastify.delete<{
    Params: { downloadId: string };
    Reply: DeleteDownloadResponse | ErrorResponse;
  }>('/api/browser/download/:downloadId', async (request, reply) => {
    const { downloadId } = request.params;

    if (!downloadId) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "downloadId" is required',
      };
    }

    try {
      const existed = downloadManager.getDownload(downloadId) !== undefined;
      const deleted = await downloadManager.deleteDownload(downloadId);

      if (!deleted) {
        reply.status(404);
        return {
          success: false,
          error_code: 'NOT_FOUND',
          error_message: `Download "${downloadId}" not found`,
        };
      }

      reply.status(200);
      return {
        success: true,
        download_id: downloadId,
        deleted: existed,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, downloadId }, 'Failed to delete download');

      reply.status(500);
      return {
        success: false,
        error_code: 'DELETE_DOWNLOAD_ERROR',
        error_message: `Failed to delete download: ${message}`,
      };
    }
  });
}
