/**
 * @fileoverview VonishAgent Browser Runtime — 观察路由
 *
 * 提供页面快照获取功能，用于：
 *   - 获取当前页面的可交互元素列表
 *   - 生成无障碍树快照
 *   - 对比快照差异（diff）
 *   - 截图存储（返回引用而非 base64）
 *   - Snapshot 去重（hash 未变时返回 unchanged）
 *   - 大页面元素列表截断
 *
 * 核心原则：
 *   - 绝不返回完整 DOM 或 base64 截图
 *   - 截图存储后返回 screenshot_ref
 *   - 可交互元素使用压缩表示
 *   - 重复 snapshot 返回 unchanged，不重复截图
 *   - 大页面元素列表截断并提示
 *
 * @module api/routes.observe
 */

import type { FastifyInstance, FastifyPluginOptions } from 'fastify';
import type { BrowserSnapshot } from '../types';
import { elementRegistry } from '../observe/ElementRegistry';

/**
 * 快照请求体
 * @interface SnapshotRequest
 */
interface SnapshotRequest {
  /** 会话 ID */
  session_id: string;
  /** 页面 ID */
  page_id?: string;
  /** 是否包含无障碍树 */
  include_a11y?: boolean;
  /** 是否包含截图 */
  include_screenshot?: boolean;
  /** 是否包含 SoM 标注截图 */
  include_som?: boolean;
  /** 对比基准快照 ID */
  diff_from?: string;
  /** 压缩级别 */
  compression?: 'none' | 'low' | 'medium' | 'high';
  /** 是否强制重新截图（即使页面未变化） */
  force_rescreenshot?: boolean;
}

/**
 * 快照响应（正常情况）
 * @interface SnapshotResponse
 */
interface SnapshotResponse {
  /** 是否成功 */
  success: boolean;
  /** 快照数据 */
  snapshot: BrowserSnapshot;
  /** 是否页面未变化（unchanged = true 时） */
  unchanged?: boolean;
  /** 元素总数（截断时） */
  totalElementCount?: number;
  /** 截断提示 */
  summary?: string;
}

/**
 * Unchanged 响应（页面未变化时）
 * @interface UnchangedResponse
 */
interface UnchangedResponse {
  /** 是否成功 */
  success: true;
  /** 未变化标记 */
  unchanged: true;
  /** 上一次快照 ID */
  snapshotId: string;
  /** 复用的截图引用 */
  screenshotRef?: string;
  /** DOM 哈希 */
  domHash: string;
  /** A11y 哈希 */
  a11yHash: string;
  /** 元素数量 */
  elementCount: number;
  /** 提示信息 */
  message: string;
}

/**
 * 错误响应
 * @interface ErrorResponse
 */
interface ErrorResponse {
  /** 是否成功 */
  success: false;
  /** 错误码 */
  error_code: string;
  /** 错误信息 */
  error_message: string;
}

/**
 * 注册观察路由
 *
 * @param {FastifyInstance} fastify - Fastify 实例
 * @param {FastifyPluginOptions} _opts - 插件选项
 * @returns {Promise<void>}
 */
export default async function observeRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  const log = fastify.log;

  /**
   * POST /api/browser/snapshot — 获取页面快照
   *
   * 请求体：
   *   {
   *     "session_id": "xxx",
   *     "page_id": "page_0（可选）",
   *     "include_a11y": true,
   *     "include_screenshot": true,
   *     "diff_from": "snapshot_id（可选，用于对比差异）",
   *     "compression": "medium",
   *     "force_rescreenshot": false
   *   }
   *
   * 成功响应（页面变化时）：
   *   {
   *     "success": true,
   *     "snapshot": {
   *       "snapshotId": "snap_xxx",
   *       "url": "https://example.com",
   *       "title": "Example",
   *       "viewport": { "width": 1280, "height": 720 },
   *       "scrollPosition": { "x": 0, "y": 0 },
   *       "elements": [...],
   *       "screenshotRef": "screenshot_xxx（非 base64）",
   *       "domHash": "sha256_xxx",
   *       "a11yHash": "sha256_xxx",
   *       "timestamp": "2024-01-01T00:00:00.000Z",
   *       "truncated": false,
   *       "totalElementCount": 45
   *     }
   *   }
   *
   * 成功响应（页面未变化时）：
   *   {
   *     "success": true,
   *     "unchanged": true,
   *     "snapshotId": "snap_xxx",
   *     "screenshotRef": "screenshot_xxx",
   *     "domHash": "sha256_xxx",
   *     "a11yHash": "sha256_xxx",
   *     "elementCount": 45,
   *     "message": "页面未变化，复用上一次快照"
   *   }
   *
   * 注意：snapshot 中不包含完整 DOM 或 base64 截图数据，
   * 截图通过 screenshotRef 引用，需要时单独获取。
   * 元素列表最多返回 100 个，超过时截断并提示。
   */
  fastify.post<{
    Body: SnapshotRequest;
    Reply: SnapshotResponse | UnchangedResponse | ErrorResponse;
  }>('/api/browser/snapshot', async (request, reply) => {
    const sessionManager = (fastify as any).browserSessionManager;
    if (!sessionManager) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Browser session manager not initialized',
      };
    }

    const {
      session_id,
      page_id,
      include_a11y,
      include_screenshot,
      include_som,
      diff_from,
      compression,
      force_rescreenshot,
    } = request.body;

    // 参数校验
    if (!session_id) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "session_id" is required',
      };
    }

    try {
      // 检查 session 是否存在
      if (!sessionManager.hasSession || !sessionManager.hasSession(session_id)) {
        reply.status(400);
        return {
          success: false,
          error_code: 'INVALID_SESSION',
          error_message: `Session "${session_id}" does not exist`,
        };
      }

      log.debug(
        { session_id, page_id, include_a11y, include_screenshot, include_som, diff_from, compression, force_rescreenshot },
        'Taking page snapshot',
      );

      // 调用 ObservationBuilder 构建快照
      const observationBuilder = (fastify as any).observationBuilder;
      if (!observationBuilder) {
        reply.status(500);
        return {
          success: false,
          error_code: 'RUNTIME_NOT_AVAILABLE',
          error_message: 'Observation builder not initialized',
        };
      }

      // 获取 page 实例
      const page = sessionManager.getActivePage(session_id);
      if (!page) {
        reply.status(400);
        return {
          success: false,
          error_code: 'NO_ACTIVE_PAGE',
          error_message: `No active page for session "${session_id}"`,
        };
      }

      // 执行观察
      const obsResult = await observationBuilder.observe(page, {
        includeScreenshot: include_screenshot ?? true,
        includeSoM: include_som ?? true,
        forceRescreenshot: force_rescreenshot ?? false,
      });

      // ===== 注册元素到 ElementRegistry（支持 element_id 反查）=====
      if (obsResult.snapshot?.elements?.length) {
        const snapshotId = obsResult.snapshot.snapshotId;
        elementRegistry.register(snapshotId, obsResult.snapshot.elements);
        log.debug(
          { snapshotId, elementCount: obsResult.snapshot.elements.length },
          'Elements registered to ElementRegistry',
        );
      }

      // ===== 处理 unchanged 情况 =====
      // 如果页面未变化，返回轻量级响应，不重复注入上下文
      if (obsResult.unchanged) {
        log.debug(
          { session_id, snapshotId: obsResult.snapshot.snapshotId },
          'Page unchanged, returning cached snapshot reference',
        );

        return {
          success: true,
          unchanged: true,
          snapshotId: obsResult.snapshot.snapshotId,
          screenshotRef: obsResult.snapshot.screenshotRef,
          domHash: obsResult.snapshot.domHash,
          a11yHash: obsResult.snapshot.a11yHash,
          elementCount: obsResult.snapshot.elements.length,
          message: 'Page unchanged, reusing previous snapshot',
        };
      }

      // ===== 给页面元素添加 data-va-id 标记 =====
      // 使后续 click 可以通过 element_id 定位
      if (obsResult.snapshot?.elements?.length) {
        try {
          await page.evaluate((elements: any[]) => {
            for (const el of Array.from(document.querySelectorAll('a, button, input, select, textarea'))) {
              const role = el.getAttribute('role') || el.tagName.toLowerCase();
              const name = el.getAttribute('aria-label') || el.getAttribute('name') || (el as any).innerText?.substring(0, 50) || '';
              const match = elements.find((e: any) => e.role === role && (e.name === name || e.text === name));
              if (match) {
                (el as HTMLElement).setAttribute('data-va-id', match.id);
              }
            }
          }, obsResult.snapshot.elements);
        } catch (err) {
          log.warn({ err }, 'Failed to add data-va-id markers');
          // 不影响主流程
        }
      }

      // ===== 构建响应 =====
      const snapshot = obsResult.snapshot;
      const response: SnapshotResponse = {
        success: true,
        snapshot,
      };

      // 添加截断信息（如果元素列表被截断）
      if (snapshot.truncated && snapshot.totalCount) {
        response.totalElementCount = snapshot.totalCount;
        response.summary = snapshot.summary ||
          `共 ${snapshot.totalCount} 个可交互元素，显示前 ${snapshot.elements.length} 个（已截断）。完整列表可通过 ref "${snapshot.fullDataRef}" 获取。`;

        log.debug(
          {
            totalElements: snapshot.totalCount,
            shownElements: snapshot.elements.length,
            fullDataRef: snapshot.fullDataRef,
          },
          'Element list truncated for large page',
        );
      }

      // 记录 diff 统计
      if (obsResult.hasChanges !== undefined) {
        log.debug(
          {
            hasChanges: obsResult.hasChanges,
            added: obsResult.addedCount,
            removed: obsResult.removedCount,
            modified: obsResult.modifiedCount,
            elementCount: snapshot.elements.length,
          },
          'Snapshot captured',
        );
      }

      reply.status(200);
      return response;
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, session_id }, 'Failed to take snapshot');

      reply.status(500);
      return {
        success: false,
        error_code: 'SNAPSHOT_ERROR',
        error_message: `Failed to capture snapshot: ${message}`,
      };
    }
  });

  /**
   * GET /api/browser/elements/:ref — 根据 ref 获取完整元素列表
   *
   * 用于获取被截断的完整元素列表。
   * 当 snapshot 响应中 truncated=true 时，
   * 通过此端点获取完整的元素数据。
   */
  fastify.get<{
    Params: { ref: string };
    Reply: { success: boolean; elements?: any[]; error_code?: string; error_message?: string };
  }>('/api/browser/elements/:ref', async (request, reply) => {
    const resultStore = (fastify as any).resultStore;
    if (!resultStore) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Result store not initialized',
      };
    }

    const { ref } = request.params;

    try {
      const data = await resultStore.get(ref);
      if (!data) {
        reply.status(404);
        return {
          success: false,
          error_code: 'NOT_FOUND',
          error_message: `Element list with ref "${ref}" not found`,
        };
      }

      // 解析 JSON 内容
      const parsed = JSON.parse(data.toString('utf-8'));
      reply.status(200);
      return {
        success: true,
        elements: parsed.elements || parsed,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, ref }, 'Failed to get element list');
      reply.status(500);
      return {
        success: false,
        error_code: 'FETCH_ERROR',
        error_message: `Failed to get element list: ${message}`,
      };
    }
  });
}