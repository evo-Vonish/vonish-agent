/**
 * @fileoverview VonishAgent Browser Runtime — Approval Routes
 *
 * Provides REST API endpoints for the approval workflow:
 *   - POST /api/browser/approve            – submit approve/deny decision
 *   - GET /api/browser/approvals/:sessionId – list pending approvals for session
 *   - POST /api/browser/approvals/grant    – grant a pre-approval token
 *   - POST /api/browser/approvals/revoke   – revoke a pre-approval token
 *   - GET /api/browser/approvals/tokens/:sessionId – list active tokens for session
 *
 * @module api/routes.approval
 */

import type { FastifyInstance, FastifyPluginOptions } from 'fastify';
import type { ApprovalEntry } from '../safety/ApprovalStore';
import { approvalStore } from '../safety/ApprovalStore';
import type { ApprovalToken } from '../safety/SafetyGuard';
import { ActionExecutor } from '../actions/ActionExecutor';
import { pendingActions } from './routes.action';
import { eventBus } from './EventBus';

/**
 * Approval decision request body
 * @interface ApproveRequest
 */
interface ApproveRequest {
  /** Trace Step ID */
  traceStepId: string;
  /** Decision: approve or deny */
  decision: 'approve' | 'deny' | 'modify';
  /** Optional comment */
  comment?: string;
  /** Optional modified action to execute when decision is modify */
  modifiedAction?: Record<string, unknown>;
}

/**
 * Approval decision response
 * @interface ApproveResponse
 */
interface ApproveResponse {
  /** Whether the operation succeeded */
  success: boolean;
  /** Trace Step ID */
  traceStepId: string;
  /** Human-readable result */
  message: string;
  /** Current status after decision */
  status?: string;
}

/**
 * Pending approvals list response
 * @interface PendingListResponse
 */
interface PendingListResponse {
  /** Whether the operation succeeded */
  success: boolean;
  /** Session ID */
  sessionId: string;
  /** Pending approval entries */
  pending: Array<{
    traceStepId: string;
    actionType: string;
    riskLevel: string;
    reason: string;
    createdAt: number;
    expiresAt: number;
    timeoutMsRemaining: number;
  }>;
  /** Total count */
  total: number;
}

/**
 * Grant pre-approval request body
 * @interface GrantApprovalRequest
 */
interface GrantApprovalRequest {
  /** Session ID */
  sessionId: string;
  /** Authorization scope */
  scope: 'domain' | 'action' | 'global';
  /** Scope value (hostname or action type) */
  value: string;
  /** Optional validity duration in milliseconds (default: 30 minutes) */
  durationMs?: number;
}

/**
 * Grant pre-approval response
 * @interface GrantApprovalResponse
 */
interface GrantApprovalResponse {
  /** Whether the operation succeeded */
  success: boolean;
  /** Issued token */
  token: string;
  /** Expiration timestamp */
  expiresAt: number;
}

/**
 * Revoke pre-approval request body
 * @interface RevokeApprovalRequest
 */
interface RevokeApprovalRequest {
  /** Token to revoke */
  token: string;
}

/**
 * Revoke pre-approval response
 * @interface RevokeApprovalResponse
 */
interface RevokeApprovalResponse {
  /** Whether the operation succeeded */
  success: boolean;
  /** Whether the token existed and was revoked */
  revoked: boolean;
}

/**
 * Active tokens list response
 * @interface TokensListResponse
 */
interface TokensListResponse {
  /** Whether the operation succeeded */
  success: boolean;
  /** Session ID */
  sessionId: string;
  /** Active tokens */
  tokens: ApprovalToken[];
  /** Total count */
  total: number;
}

/**
 * Error response
 * @interface ErrorResponse
 */
interface ErrorResponse {
  /** Whether the operation succeeded */
  success: false;
  /** Error code */
  error_code: string;
  /** Error message */
  error_message: string;
}

/**
 * Register approval routes
 *
 * @param {FastifyInstance} fastify - Fastify instance
 * @param {FastifyPluginOptions} _opts - Plugin options
 * @returns {Promise<void>}
 */
export default async function approvalRoutes(
  fastify: FastifyInstance,
  _opts: FastifyPluginOptions,
): Promise<void> {
  const log = fastify.log;

  /**
   * POST /api/browser/approve — Submit approval decision
   *
   * Request body:
   *   {
   *     "traceStepId": "step_xxx",
   *     "decision": "approve",
   *     "comment": "确认执行"
   *   }
   *
   * Success response (approved):
   *   {
   *     "success": true,
   *     "traceStepId": "step_xxx",
   *     "message": "Action approved. It can now be executed.",
   *     "status": "approved"
   *   }
   *
   * Success response (denied):
   *   {
   *     "success": true,
   *     "traceStepId": "step_xxx",
   *     "message": "Action denied by user.",
   *     "status": "denied"
   *   }
   */
  fastify.post<{
    Body: ApproveRequest;
    Reply: ApproveResponse | ErrorResponse;
  }>('/api/browser/approve', async (request, reply) => {
    const { traceStepId, decision, comment, modifiedAction } = request.body;

    // ===== Parameter validation =====
    if (!traceStepId) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "traceStepId" is required',
      };
    }

    if (!decision || !['approve', 'deny', 'modify'].includes(decision)) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "decision" must be one of: approve, deny, modify',
      };
    }

    try {
      log.info({ traceStepId, decision, comment }, 'Processing approval decision');

      // ===== Execute decision =====
      if (decision === 'approve' || decision === 'modify') {
        const entry = approvalStore.approve(traceStepId, comment);

        if (!entry) {
          reply.status(404);
          return {
            success: false,
            error_code: 'APPROVAL_NOT_FOUND',
            error_message: `No pending approval request found for traceStepId "${traceStepId}". It may have expired or already been decided.`,
          };
        }

        // ===== 审批闭环：自动执行原 action =====
        const pending = pendingActions.get(traceStepId);
        if (pending) {
          try {
            const actionToExecute = decision === 'modify' && modifiedAction
              ? modifiedAction
              : pending.action;
            const sessionManager = (fastify as any).browserSessionManager;
            const elementRegistry = (fastify as any).elementRegistry;
            const page = sessionManager?.getActivePage?.(pending.sessionId);
            if (page) {
              const executor = ActionExecutor.createForPage(
                page,
                pending.sessionId,
                pending.pageId,
                { elementRegistry },
              );
              const actionResult = await executor.executeRaw(
                actionToExecute as any,
                `action_post_approval_${traceStepId}`,
                traceStepId,
              );
              pendingActions.delete(traceStepId);

              // SSE: approval_resolved + step_success
              eventBus.emit(pending.sessionId, {
                type: 'approval_resolved',
                runId: pending.sessionId,
                traceStepId,
                decision: decision === 'modify' ? 'approved' : 'approved',
                comment,
                timestamp: new Date().toISOString(),
              });
              eventBus.emit(pending.sessionId, {
                type: 'browser_step_success',
                runId: pending.sessionId,
                stepIndex: 0,
                actionType: String((actionToExecute as any).type),
                durationMs: actionResult.durationMs,
                urlChanged: actionResult.pageChanges?.urlChanged || false,
                newUrl: actionResult.pageChanges?.newUrl,
                newTitle: actionResult.pageChanges?.newTitle,
                screenshotRef: actionResult.screenshotRef,
                timestamp: new Date().toISOString(),
              });

              reply.status(200);
              return {
                success: true,
                traceStepId,
                message: decision === 'modify'
                  ? 'Modified action approved and executed successfully.'
                  : 'Action approved and executed successfully.',
                status: decision === 'modify' ? 'modified_and_executed' : 'approved_and_executed',
              };
            }
          } catch (execErr: any) {
            fastify.log.warn({ err: execErr.message }, 'Post-approval execution failed');
          }
        }

        reply.status(200);
        return {
          success: true,
          traceStepId,
          message: decision === 'modify'
            ? 'Modified action approved. It can now be executed.'
            : 'Action approved. It can now be executed.',
          status: decision === 'modify' ? 'modified' : 'approved',
        };
      }

      // decision === 'deny'
      const entry = approvalStore.deny(traceStepId, comment);

      if (!entry) {
        reply.status(404);
        return {
          success: false,
          error_code: 'APPROVAL_NOT_FOUND',
          error_message: `No approval request found for traceStepId "${traceStepId}".`,
        };
      }

      // SSE: approval_resolved (denied)
      const pending = pendingActions.get(traceStepId);
      if (pending) {
        pendingActions.delete(traceStepId);
        eventBus.emit(pending.sessionId, {
          type: 'approval_resolved',
          runId: pending.sessionId,
          traceStepId,
          decision: 'denied',
          comment,
          timestamp: new Date().toISOString(),
        });
      }

      reply.status(200);
      return {
        success: true,
        traceStepId,
        message: 'Action denied by user.',
        status: 'denied',
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, traceStepId }, 'Failed to process approval');

      reply.status(500);
      return {
        success: false,
        error_code: 'APPROVAL_ERROR',
        error_message: `Failed to process approval: ${message}`,
      };
    }
  });

  /**
   * POST /api/browser/approvals/grant — Grant a pre-approval token
   *
   * Request body:
   *   {
   *     "sessionId": "sess_xxx",
   *     "scope": "domain",
   *     "value": "example.com",
   *     "durationMs": 3600000
   *   }
   *
   * Success response:
   *   {
   *     "success": true,
   *     "token": "abc123...",
   *     "expiresAt": 1234567890
   *   }
   */
  fastify.post<{
    Body: GrantApprovalRequest;
    Reply: GrantApprovalResponse | ErrorResponse;
  }>('/api/browser/approvals/grant', async (request, reply) => {
    const { sessionId, scope, value, durationMs } = request.body;

    if (!sessionId) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "sessionId" is required',
      };
    }

    if (!scope || !['domain', 'action', 'global'].includes(scope)) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "scope" must be one of: domain, action, global',
      };
    }

    if (typeof value !== 'string' || value.length === 0) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "value" is required and must be a non-empty string',
      };
    }

    try {
      const token = fastify.safetyGuard.grantApprovalToken(
        sessionId,
        scope,
        value,
        durationMs,
        'user',
      );
      const entry = fastify.safetyGuard.listApprovalTokens(sessionId).find((t) => t.token === token);
      const expiresAt = entry?.expiresAt || Date.now() + (durationMs || 30 * 60 * 1000);

      log.info({ sessionId, scope, value, token }, 'Granted pre-approval token');

      reply.status(200);
      return { success: true, token, expiresAt };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, sessionId }, 'Failed to grant approval token');

      reply.status(500);
      return {
        success: false,
        error_code: 'GRANT_ERROR',
        error_message: `Failed to grant approval token: ${message}`,
      };
    }
  });

  /**
   * POST /api/browser/approvals/revoke — Revoke a pre-approval token
   *
   * Request body:
   *   {
   *     "token": "abc123..."
   *   }
   *
   * Success response:
   *   {
   *     "success": true,
   *     "revoked": true
   *   }
   */
  fastify.post<{
    Body: RevokeApprovalRequest;
    Reply: RevokeApprovalResponse | ErrorResponse;
  }>('/api/browser/approvals/revoke', async (request, reply) => {
    const { token } = request.body;

    if (!token) {
      reply.status(400);
      return {
        success: false,
        error_code: 'INVALID_PARAMETER',
        error_message: 'Parameter "token" is required',
      };
    }

    try {
      const revoked = fastify.safetyGuard.revokeApprovalToken(token);
      log.info({ token, revoked }, 'Revoked pre-approval token');

      reply.status(200);
      return { success: true, revoked };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, token }, 'Failed to revoke approval token');

      reply.status(500);
      return {
        success: false,
        error_code: 'REVOKE_ERROR',
        error_message: `Failed to revoke approval token: ${message}`,
      };
    }
  });

  /**
   * GET /api/browser/approvals/tokens/:sessionId — List active pre-approval tokens
   *
   * Response:
   *   {
   *     "success": true,
   *     "sessionId": "xxx",
   *     "tokens": [ ... ],
   *     "total": 1
   *   }
   */
  fastify.get<{
    Params: { sessionId: string };
    Reply: TokensListResponse | ErrorResponse;
  }>('/api/browser/approvals/tokens/:sessionId', async (request, reply) => {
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
      const tokens = fastify.safetyGuard.listApprovalTokens(sessionId);

      reply.status(200);
      return {
        success: true,
        sessionId,
        tokens,
        total: tokens.length,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, sessionId }, 'Failed to list approval tokens');

      reply.status(500);
      return {
        success: false,
        error_code: 'LIST_TOKENS_ERROR',
        error_message: `Failed to list approval tokens: ${message}`,
      };
    }
  });

  /**
   * GET /api/browser/approvals/:sessionId — List pending approvals for a session
   *
   * Response:
   *   {
   *     "success": true,
   *     "sessionId": "xxx",
   *     "pending": [
   *       {
   *         "traceStepId": "step_xxx",
   *         "actionType": "click",
   *         "riskLevel": "high",
   *         "reason": "...",
   *         "createdAt": 1234567890,
   *         "expiresAt": 1234567890,
   *         "timeoutMsRemaining": 240000
   *       }
   *     ],
   *     "total": 1
   *   }
   */
  fastify.get<{
    Params: { sessionId: string };
    Reply: PendingListResponse | ErrorResponse;
  }>('/api/browser/approvals/:sessionId', async (request, reply) => {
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
      const pending = approvalStore.listPending(sessionId);
      const now = Date.now();

      const items = pending.map((entry: ApprovalEntry) => ({
        traceStepId: entry.traceStepId,
        actionType: entry.action.type,
        riskLevel: entry.request.riskLevel,
        reason: entry.request.reason,
        createdAt: entry.createdAt,
        expiresAt: entry.expiresAt,
        timeoutMsRemaining: Math.max(0, entry.expiresAt - now),
      }));

      reply.status(200);
      return {
        success: true,
        sessionId,
        pending: items,
        total: items.length,
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      log.error({ err: message, sessionId }, 'Failed to list pending approvals');

      reply.status(500);
      return {
        success: false,
        error_code: 'LIST_ERROR',
        error_message: `Failed to list approvals: ${message}`,
      };
    }
  });
}
