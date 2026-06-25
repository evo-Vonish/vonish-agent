/**
 * @fileoverview VonishAgent Browser Runtime — 审批请求构建器
 *
 * 当风险分级器判定操作风险等级为 high 或 critical 时，
 * 本模块负责构建标准化的 ApprovalRequest 对象。
 *
 * 审批请求包含：
 *   - 操作上下文（Action、URL、元素信息）
 *   - 风险评估详情
 *   - 当前状态截图引用
 *   - 建议操作（approve / deny / modify）
 *   - 超时时间（默认 5 分钟后自动拒绝）
 *
 * @module safety/ApprovalRequestBuilder
 */

import type { AgentAction, ApprovalRequest, RiskLevel, ElementTarget } from '../types';

/**
 * 构建审批请求的上下文信息
 * @interface ApprovalContext
 */
export interface ApprovalContext {
  /** Trace Step ID */
  traceStepId: string;
  /** 需要审批的 Action */
  action: AgentAction;
  /** 风险等级 */
  riskLevel: 'high' | 'critical';
  /** 风险原因 */
  reason: string;
  /** 触发的规则 ID 列表 */
  triggeredRules: string[];
  /** 当前页面截图引用（可选） */
  screenshotRef?: string;
  /** 建议操作 */
  suggestedAction?: 'approve' | 'deny' | 'modify';
  /** 自定义超时时间（毫秒） */
  timeoutMs?: number;
}

/**
 * 审批请求构建选项
 * @interface ApprovalRequestOptions
 */
export interface ApprovalRequestOptions {
  /** 默认超时时间（毫秒） */
  defaultTimeoutMs: number;
}

/**
 * ApprovalRequestBuilder — 审批请求构建器
 *
 * 将风险分级结果转换为标准化的审批请求对象，
 * 供前端 ApprovalDialog 组件展示给用户。
 */
export class ApprovalRequestBuilder {
  /** 默认超时：5 分钟 */
  private readonly defaultTimeoutMs: number;

  /**
   * 创建 ApprovalRequestBuilder 实例
   * @param {Partial<ApprovalRequestOptions>} options - 可选配置
   */
  constructor(options?: Partial<ApprovalRequestOptions>) {
    this.defaultTimeoutMs = options?.defaultTimeoutMs || 5 * 60 * 1000; // 5 分钟
  }

  /**
   * 根据风险等级和 Action 类型推断建议操作
   *
   * 规则：
   * - goto 到外部认证页面 → modify（建议修改 URL）
   * - delete/remove 操作 → deny（默认拒绝）
   * - 其他高风险 → approve（可审批通过）
   *
   * @param {AgentAction} action - Action
   * @param {string} riskLevel - 风险等级
   * @param {string[]} triggeredRules - 触发的规则
   * @returns {'approve' | 'deny' | 'modify'} 建议操作
   */
  private inferSuggestedAction(
    action: AgentAction,
    riskLevel: RiskLevel | 'high' | 'critical',
    triggeredRules: string[],
  ): 'approve' | 'deny' | 'modify' {
    // blocked 级别 → deny
    if (riskLevel === 'blocked') {
      return 'deny';
    }

    // 删除类操作 → deny
    if (triggeredRules.some((r) => r.includes('delete') || r.includes('remove'))) {
      return 'deny';
    }

    // 外部认证 → modify（建议修改操作）
    if (
      action.type === 'goto' &&
      triggeredRules.some((r) => r.includes('external-auth') || r.includes('auth'))
    ) {
      return 'modify';
    }

    // 文件上传 → approve（通常安全但需要确认）
    if (triggeredRules.some((r) => r.includes('upload'))) {
      return 'approve';
    }

    // 发送消息 → approve（需要确认内容）
    if (triggeredRules.some((r) => r.includes('send'))) {
      return 'approve';
    }

    // 表单提交 → approve（常见操作）
    if (triggeredRules.some((r) => r.includes('submit'))) {
      return 'approve';
    }

    // 默认
    return 'approve';
  }

  /**
   * 构建审批原因描述文本
   *
   * 将规则触发原因组织为易读的多行文本。
   *
   * @param {AgentAction} action - Action
   * @param {string[]} triggeredRules - 触发的规则 ID
   * @param {string} baseReason - 基础原因
   * @returns {string} 完整原因描述
   */
  private buildReason(
    action: AgentAction,
    triggeredRules: string[],
    baseReason: string,
  ): string {
    const parts: string[] = [baseReason];

    // 添加 Action 类型描述
    parts.push(`Action type: ${action.type}`);

    // 添加目标信息（如果有）
    if ('target' in action && action.target && typeof action.target === 'object') {
      const target = action.target as ElementTarget;
      const targetDesc = target.id
        ? `element_id=${target.id}`
        : target.text
          ? `text="${target.text}"`
          : target.selector
            ? `selector="${target.selector}"`
            : target.role
              ? `role="${target.role}"`
              : 'unknown target';
      parts.push(`Target: ${targetDesc}`);
    }

    // 添加触发的规则
    if (triggeredRules.length > 0) {
      parts.push(`Rules triggered: ${triggeredRules.join(', ')}`);
    }

    return parts.join('\n');
  }

  /**
   * 计算超时时间
   * @param {number} [timeoutMs] - 自定义超时
   * @returns {string} ISO 格式的超时时间
   */
  private calculateTimeout(timeoutMs?: number): string {
    const ms = timeoutMs || this.defaultTimeoutMs;
    return new Date(Date.now() + ms).toISOString();
  }

  /**
   * 构建审批请求
   *
   * 当风险等级为 high_risk 或 blocked 时调用，
   * 生成完整的 ApprovalRequest 对象供前端展示。
   *
   * @param {ApprovalContext} context - 审批上下文
   * @returns {ApprovalRequest} 审批请求对象
   * @throws {Error} 如果 riskLevel 不是 high 或 critical
   */
  build(context: ApprovalContext): ApprovalRequest {
    // 验证风险等级
    if (context.riskLevel !== 'high' && context.riskLevel !== 'critical') {
      throw new Error(
        `Cannot build approval request for risk level "${context.riskLevel}". ` +
          'Only "high" and "critical" levels require approval.',
      );
    }

    // 推断建议操作
    const suggestedAction =
      context.suggestedAction ||
      this.inferSuggestedAction(
        context.action,
        context.riskLevel,
        context.triggeredRules,
      );

    // 构建完整原因
    const reason = this.buildReason(
      context.action,
      context.triggeredRules,
      context.reason,
    );

    // 计算超时时间
    const timeoutAt = this.calculateTimeout(context.timeoutMs);

    return {
      traceStepId: context.traceStepId,
      action: context.action,
      riskLevel: context.riskLevel,
      reason,
      screenshot: context.screenshotRef,
      suggestedAction,
      timeoutAt,
    };
  }

  /**
   * 快速构建审批请求（简化版）
   *
   * @param {string} traceStepId - Trace Step ID
   * @param {AgentAction} action - Action
   * @param {RiskLevel} riskLevel - 风险等级
   * @param {string} reason - 原因
   * @param {string} [screenshotRef] - 截图引用
   * @returns {ApprovalRequest} 审批请求
   */
  buildQuick(
    traceStepId: string,
    action: AgentAction,
    riskLevel: RiskLevel,
    reason: string,
    screenshotRef?: string,
  ): ApprovalRequest {
    // 将 RiskLevel 映射到审批等级: high_risk/blocked/needs_approval → high
    const normalizedLevel: 'high' | 'critical' = 'high';

    return this.build({
      traceStepId,
      action,
      riskLevel: normalizedLevel as 'high' | 'critical',
      reason,
      triggeredRules: [],
      screenshotRef,
    });
  }
}

/**
 * 全局 ApprovalRequestBuilder 单例
 */
export const approvalRequestBuilder = new ApprovalRequestBuilder();

export default ApprovalRequestBuilder;
