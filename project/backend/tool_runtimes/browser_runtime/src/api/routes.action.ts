/**
 * @fileoverview VonishAgent Browser Runtime — Action 执行路由
 *
 * 本路由只负责：
 *   - 解析请求
 *   - 安全检查（SafetyGuard）
 *   - Trace 日志记录
 *   - 调用 ActionExecutor.executeRaw() 执行 Action
 *   - observe_after 自动快照（可选）
 *   - 返回结果
 *
 * Action 的实际执行完全委托给 ActionExecutor，本路由绝不直接调用：
 *   - page.locator() / page.keyboard.press() / page.mouse.click/move/down/up
 *
 * ActionExecutor.executeRaw() 是所有动作的唯一下发口。
 *
 * element_id 反查由 ActionExecutor 内部处理（通过 ElementRegistry），
 * 本路由不再将 element_id 降级为 role+name。
 *
 * @module api/routes.action
 */

import type { FastifyInstance, FastifyPluginOptions } from 'fastify';
import type { ActionResult } from '../types';
import { ActionExecutor } from '../actions/ActionExecutor';
import type { VerifyOptions } from '../actions/VerifyModule';
import { eventBus } from './EventBus';
import { approvalStore } from '../safety/ApprovalStore';

/** 等待审批的 action 存储（traceStepId → { sessionId, action }） */
const pendingActions = new Map<string, { sessionId: string; pageId: string; action: any }>();

/** Action 类型（简化版，用于路由参数解析） */
interface AgentActionLike {
  type: string;
  [key: string]: unknown;
}

/** Action 执行请求体 */
interface ActionRequest {
  session_id: string;
  page_id?: string;
  action_id?: string;
  action: AgentActionLike;
  observe_after?: boolean;
  verify?: VerifyOptions;
  /** 用户预授权 Token（可选） */
  approval_token?: string;
}

/** Action 执行成功响应 */
interface ActionResponse {
  success: boolean;
  result: ActionResult;
}

/** 错误响应 */
interface ErrorResponse {
  success: false;
  error_code: string;
  error_message: string;
}

/**
 * 注册 Action 执行路由
 */
export default async function actionRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  const log = fastify.log;

  fastify.post<{
    Body: ActionRequest;
    Reply: ActionResponse | ErrorResponse;
  }>('/api/browser/action', async (request, reply) => {
    const startTime = Date.now();

    // ===== 获取依赖 =====
    const sessionManager = (fastify as any).browserSessionManager;
    const safetyGuard = (fastify as any).safetyGuard;
    const traceLogger = (fastify as any).traceLogger;
    const resultBuilder = (fastify as any).resultBuilder;
    const elementRegistry = (fastify as any).elementRegistry;

    if (!sessionManager || !safetyGuard || !traceLogger || !resultBuilder) {
      reply.status(500);
      return {
        success: false,
        error_code: 'RUNTIME_NOT_AVAILABLE',
        error_message: 'Required service components not initialized',
      };
    }

    const { session_id, page_id, action_id, action, observe_after, verify } = request.body;

    // ===== 参数校验 =====
    if (!session_id) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "session_id" is required',
      };
    }

    if (!action || !action.type) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_ACTION',
        error_message: 'Parameter "action" is required and must have a "type" field',
      };
    }

    // ===== 检查 session 是否存在 =====
    if (!sessionManager.hasSession || !sessionManager.hasSession(session_id)) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_SESSION',
        error_message: `Session "${session_id}" does not exist`,
      };
    }

    // ===== 生成 IDs =====
    const generatedActionId = action_id || `action_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

    // ===== 获取当前页面信息 =====
    let currentUrl = '';
    let currentTitle = '';
    try {
      const pageInfo = await sessionManager.getPageInfo(session_id, page_id);
      currentUrl = pageInfo?.url || '';
      currentTitle = pageInfo?.title || '';
    } catch {
      // 获取页面信息失败，继续执行
    }

    // ===== 开始 Trace Step =====
    const traceStepId = traceLogger.startStep({
      sessionId: session_id,
      pageId: page_id || 'default',
      action: action as any,
      currentUrl,
      currentTitle,
    });

    try {
      log.info(
        { action_type: action.type, session_id, trace_step_id: traceStepId },
        'Executing browser action',
      );

      // ===== Step 1: 安全检查 =====
      const safetyCtx = {
        currentUrl,
        pageTitle: currentTitle,
        sessionId: session_id,
        pageId: page_id || 'default',
        traceStepId,
        approvalToken: request.body.approval_token,
      };
      const safetyOutput = safetyGuard.check(action, safetyCtx);

      if (!safetyOutput.result.passed) {
        log.warn(
          { action_type: action.type, rules: safetyOutput.result.rulesTriggered },
          'Action blocked by safety guard',
        );

        const durationMs = Date.now() - startTime;
        const result = resultBuilder.safetyBlocked(
          generatedActionId,
          traceStepId,
          durationMs,
          safetyOutput.blockReason || 'Action blocked by safety rules',
        );

        traceLogger.endStep(traceStepId, {
          result,
          safetyCheck: safetyOutput.result,
          durationMs,
        });

        reply.status(200);
        return { success: false, result };
      }

      if (safetyOutput.approvalRequest) {
        approvalStore.create(safetyOutput.approvalRequest, session_id);
        // 保存 pending action，审批后可重执行
        pendingActions.set(traceStepId, {
          sessionId: session_id,
          pageId: page_id || 'default',
          action,
        });
        const durationMs = Date.now() - startTime;
        const result = resultBuilder.needsApproval(
          generatedActionId,
          traceStepId,
          durationMs,
          safetyOutput.approvalRequest,
        );

        traceLogger.endStep(traceStepId, {
          result,
          safetyCheck: safetyOutput.result,
          durationMs,
        });

        // SSE: approval_required
        eventBus.emit(session_id, {
          type: 'approval_required',
          runId: session_id,
          traceStepId,
          actionType: String(action.type),
          target: String((action as any).target?.id || (action as any).target?.text || 'unknown'),
          riskLevel: 'high_risk',
          reason: safetyOutput.approvalRequest.reason || 'Action requires approval',
          action: safetyOutput.approvalRequest.action,
          screenshotRef: safetyOutput.approvalRequest.screenshot,
          timeoutAt: new Date(Date.now() + 5 * 60 * 1000).toISOString(),
          timestamp: new Date().toISOString(),
        });

        reply.status(200);
        return { success: false, result };
      }

      // ===== Step 2: 获取 Page 并通过 ActionExecutor 执行 =====
      const page = sessionManager.getActivePage(session_id);
      if (!page) {
        reply.status(400);
        return {
          success: false,
          error_code: 'NO_ACTIVE_PAGE',
          error_message: `No active page for session "${session_id}"`,
        };
      }

      const screenshotStore = (fastify as any).screenshotStore;

      // element_id 反查由 ActionExecutor 内部处理（通过 ElementRegistry）
      const executor = ActionExecutor.createForPage(
        page,
        session_id,
        page_id || 'default',
        { elementRegistry, screenshotStore },
      );

      const actionResult = await executor.executeRaw(
        action as any,
        generatedActionId,
        traceStepId,
        verify,
      );

      const durationMs = Date.now() - startTime;

      // ===== Step 3: observe_after 自动快照 =====
      if (observe_after && actionResult.success) {
        try {
          const obsBuilder = (fastify as any).observationBuilder;
          if (obsBuilder) {
            const obsResult = await obsBuilder.observe(page, { includeScreenshot: true });
            actionResult.snapshotId = obsResult.snapshot?.snapshotId;
            if (obsResult.snapshot?.screenshotRef) {
              actionResult.screenshotRef = obsResult.snapshot.screenshotRef;
            }
          }
        } catch (observeErr: any) {
          log.warn({ err: observeErr.message }, 'observe_after snapshot failed');
        }
      }

      if (!actionResult.durationMs) {
        actionResult.durationMs = durationMs;
      }

      // ===== 结束 Trace Step =====
      traceLogger.endStep(traceStepId, {
        result: actionResult,
        safetyCheck: safetyOutput.result,
        durationMs,
        snapshotId: actionResult.snapshotId,
        screenshotRef: actionResult.screenshotRef,
      });

      log.info(
        {
          action_type: action.type,
          status: actionResult.status,
          duration_ms: durationMs,
        },
        'Action executed',
      );

      // SSE: 推送 step 结果
      if (actionResult.success) {
        eventBus.emit(session_id, {
          type: 'browser_step_success',
          runId: session_id,
          stepIndex: 0,
          actionType: String(action.type),
          durationMs: actionResult.durationMs,
          urlChanged: actionResult.pageChanges?.urlChanged || false,
          newUrl: actionResult.pageChanges?.newUrl,
          screenshotRef: actionResult.screenshotRef,
          timestamp: new Date().toISOString(),
        });
      } else {
        eventBus.emit(session_id, {
          type: 'browser_step_failed',
          runId: session_id,
          stepIndex: 0,
          actionType: String(action.type),
          errorCode: actionResult.error?.code || 'UNKNOWN_ERROR',
          errorMessage: actionResult.error?.message || 'Action failed',
          recoverable: actionResult.error?.recoverable ?? true,
          timestamp: new Date().toISOString(),
        });
      }

      reply.status(200);
      return { success: actionResult.success, result: actionResult as ActionResult };
    } catch (err: any) {
      // ===== 全局错误捕获 =====
      const durationMs = Date.now() - startTime;
      const errorMessage = err instanceof Error ? err.message : String(err);

      log.error(
        { err: errorMessage, action_type: action.type, session_id },
        'Unhandled error during action execution',
      );

      const errorResult = resultBuilder.failure(
        generatedActionId,
        traceStepId,
        durationMs,
        {
          code: 'ACTION_EXECUTION_ERROR',
          source: 'ActionExecutor',
          message: errorMessage,
          recoverable: true,
          suggestedAction: 'Check session state and retry',
        },
      );

      try {
        traceLogger.endStep(traceStepId, {
          result: errorResult,
          safetyCheck: { passed: true, riskLevel: 'safe', rulesTriggered: [], approvalRequired: false },
          durationMs,
        });
      } catch {
        // trace 结束失败不影响主流程
      }

      reply.status(200);
      return { success: false, result: errorResult };
    }
  });
}

/** 导出 pendingActions 供审批路由使用 */
export { pendingActions };
