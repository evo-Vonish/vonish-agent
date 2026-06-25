/**
 * @fileoverview VonishAgent Browser Runtime — 风险分级器
 *
 * 根据 URL、元素文本、Action 类型对操作进行风险分级。
 * 采用四级分类体系：
 *   - safe (绿色): 只读操作，无风险
 *   - needs_approval (黄色): 需要确认的操作
 *   - high_risk (橙色): 高风险操作，需人工审批
 *   - blocked (红色): 绝对禁止的操作
 *
 * 所有规则硬编码，不依赖 prompt 或外部配置。
 *
 * @module safety/RiskClassifier
 */

import type { AgentAction, RiskLevel, ElementTarget } from '../types';

/**
 * 风险分类上下文
 * @interface RiskContext
 */
export interface RiskContext {
  /** 当前页面 URL */
  currentUrl?: string;
  /** 目标元素文本 */
  elementText?: string;
  /** 目标元素 role */
  elementRole?: string;
  /** 元素关联的表单字段类型 */
  formFieldType?: string;
  /** Action 类型 */
  actionType: string;
}

/**
 * 风险分类结果
 * @interface RiskClassification
 */
export interface RiskClassification {
  /** 风险等级 */
  riskLevel: RiskLevel;
  /** 触发原因描述 */
  reason: string;
  /** 触发的规则 ID 列表 */
  triggeredRules: string[];
}

/**
 * 内部规则定义
 * @interface InternalRiskRule
 */
interface InternalRiskRule {
  /** 规则 ID */
  id: string;
  /** 风险等级 */
  level: 'blocked' | 'high_risk' | 'needs_approval' | 'safe';
  /** 匹配条件 */
  matcher: (ctx: RiskContext) => boolean;
  /** 触发原因 */
  reason: string;
}

/**
 * RiskClassifier — 风险分级器
 *
 * 对每一次浏览器操作进行静态风险分析，
 * 基于 URL 模式、元素特征、Action 类型综合评估风险等级。
 */
export class RiskClassifier {
  /** 硬编码的风险规则列表 */
  private readonly rules: InternalRiskRule[];

  constructor() {
    // 所有规则按优先级排序：blocked > high_risk > needs_approval > safe
    this.rules = [
      // ========================================
      // BLOCKED (红色) — 绝对禁止
      // ========================================

      {
        id: 'block-payment',
        level: 'blocked',
        matcher: (ctx) => {
          if (!ctx.currentUrl) return false;
          return /(checkout|payment|paypal|stripe)/i.test(ctx.currentUrl);
        },
        reason: 'Payment pages are blocked for security',
      },
      {
        id: 'block-password',
        level: 'blocked',
        matcher: (ctx) => {
          if (ctx.formFieldType) {
            const blockedTypes = ['password', 'passwd', 'pwd', 'current-password', 'new-password'];
            return blockedTypes.includes(ctx.formFieldType.toLowerCase());
          }
          return false;
        },
        reason: 'Password input is blocked',
      },

      // ========================================
      // HIGH_RISK (橙色) — 高风险，需审批
      // ========================================

      {
        id: 'high-risk-external-auth',
        level: 'high_risk',
        matcher: (ctx) => {
          if (!ctx.currentUrl) return false;
          return /(oauth|authorize|login.*redirect|auth)/i.test(ctx.currentUrl);
        },
        reason: 'This will authenticate with an external service',
      },
      {
        id: 'high-risk-delete',
        level: 'high_risk',
        matcher: (ctx) => {
          if (ctx.elementText) {
            return /(delete|remove|trash|清空|删除)/i.test(ctx.elementText);
          }
          if (ctx.actionType === 'click' && ctx.elementRole) {
            return /(delete|remove|trash)/i.test(ctx.elementRole);
          }
          return false;
        },
        reason: 'This action may delete content',
      },

      // ========================================
      // NEEDS_APPROVAL (黄色) — 需要确认
      // ========================================

      {
        id: 'confirm-submit',
        level: 'needs_approval',
        matcher: (ctx) => {
          // 表单提交操作
          return ctx.actionType === 'submit';
        },
        reason: 'This will submit a form',
      },
      {
        id: 'confirm-upload',
        level: 'needs_approval',
        matcher: (ctx) => {
          return ctx.actionType === 'upload';
        },
        reason: 'This will upload a file',
      },
      {
        id: 'confirm-send',
        level: 'needs_approval',
        matcher: (ctx) => {
          if (ctx.elementText) {
            return /(send|post|submit.*message|发送|提交)/i.test(ctx.elementText);
          }
          return false;
        },
        reason: 'This will send a message',
      },
      {
        id: 'confirm-form-post',
        level: 'needs_approval',
        matcher: (ctx) => {
          // 点击提交按钮
          if (ctx.actionType === 'click' && ctx.elementRole) {
            const submitRoles = ['button', 'submit'];
            const isSubmitRole = submitRoles.some(r => ctx.elementRole?.toLowerCase().includes(r));
            const isSubmitText = ctx.elementText
              ? /(submit|send|post|确认|提交|发送)/i.test(ctx.elementText)
              : false;
            return isSubmitRole && isSubmitText;
          }
          return false;
        },
        reason: 'This will submit data',
      },

      // ========================================
      // SAFE (绿色) — 安全操作
      // ========================================

      {
        id: 'safe-readonly',
        level: 'safe',
        matcher: (ctx) => {
          const safeActions = ['screenshot', 'wait', 'snapshot', 'observe'];
          return safeActions.includes(ctx.actionType);
        },
        reason: 'Read-only operation',
      },
    ];
  }

  /**
   * 从 AgentAction 中提取 action 类型字符串
   * @param {AgentAction} action - Action 对象
   * @returns {string} Action 类型
   */
  private getActionType(action: AgentAction): string {
    return action.type;
  }

  /**
   * 从 AgentAction 中提取目标元素信息
   * @param {AgentAction} action - Action 对象
   * @returns {Object} 元素信息
   */
  private extractElementInfo(action: AgentAction): {
    text?: string;
    role?: string;
    formFieldType?: string;
  } {
    let target: ElementTarget | undefined;

    switch (action.type) {
      case 'click':
      case 'fill':
      case 'press':
      case 'scroll':
      case 'select':
      case 'longPress':
        target = action.target;
        break;
      case 'drag':
        // 拖拽操作取 source 目标
        target = action.source;
        break;
      default:
        target = undefined;
    }

    if (!target) return {};

    return {
      text: target.text || target.name,
      role: target.role,
      formFieldType: target.role === 'textbox' || target.role === 'input' ? 'text' : undefined,
    };
  }

  /**
   * 对 Action 进行风险分级
   * @param {AgentAction} action - 要评估的 Action
   * @param {string} [currentUrl] - 当前页面 URL
   * @returns {RiskClassification} 风险分类结果
   */
  classify(action: AgentAction, currentUrl?: string): RiskClassification {
    const actionType = this.getActionType(action);
    const elementInfo = this.extractElementInfo(action);

    const ctx: RiskContext = {
      currentUrl,
      elementText: elementInfo.text,
      elementRole: elementInfo.role,
      formFieldType: elementInfo.formFieldType,
      actionType,
    };

    // 按优先级顺序匹配规则：blocked > high_risk > needs_approval
    const blockedRule = this.rules.find(
      (r) => r.level === 'blocked' && r.matcher(ctx),
    );
    if (blockedRule) {
      return {
        riskLevel: 'blocked',
        reason: blockedRule.reason,
        triggeredRules: [blockedRule.id],
      };
    }

    const highRiskRule = this.rules.find(
      (r) => r.level === 'high_risk' && r.matcher(ctx),
    );
    if (highRiskRule) {
      return {
        riskLevel: 'high_risk',
        reason: highRiskRule.reason,
        triggeredRules: [highRiskRule.id],
      };
    }

    const approvalRules = this.rules.filter(
      (r) => r.level === 'needs_approval' && r.matcher(ctx),
    );
    if (approvalRules.length > 0) {
      return {
        riskLevel: 'needs_approval',
        reason: approvalRules.map((r) => r.reason).join('; '),
        triggeredRules: approvalRules.map((r) => r.id),
      };
    }

    // 默认 safe
    return {
      riskLevel: 'safe',
      reason: 'No risk patterns matched',
      triggeredRules: [],
    };
  }

  /**
   * 快速检查是否被阻断
   * @param {AgentAction} action - Action
   * @param {string} [currentUrl] - 当前 URL
   * @returns {boolean} 是否被阻断
   */
  isBlocked(action: AgentAction, currentUrl?: string): boolean {
    const result = this.classify(action, currentUrl);
    return result.riskLevel === 'blocked';
  }

  /**
   * 快速检查是否需要审批
   * @param {AgentAction} action - Action
   * @param {string} [currentUrl] - 当前 URL
   * @returns {boolean} 是否需要审批
   */
  needsApproval(action: AgentAction, currentUrl?: string): boolean {
    const result = this.classify(action, currentUrl);
    return result.riskLevel === 'high_risk' || result.riskLevel === 'needs_approval';
  }

  /**
   * 仅对 URL 进行风险检查（用于导航前预检）
   * @param {string} url - 目标 URL
   * @returns {RiskClassification} 风险分类
   */
  classifyUrl(url: string): RiskClassification {
    const ctx: RiskContext = {
      currentUrl: url,
      actionType: 'goto',
    };

    // 检查 URL 级别的 blocked 规则
    const blockedRule = this.rules.find(
      (r) => r.level === 'blocked' && r.id === 'block-payment' && r.matcher(ctx),
    );
    if (blockedRule) {
      return {
        riskLevel: 'blocked',
        reason: blockedRule.reason,
        triggeredRules: [blockedRule.id],
      };
    }

    // 检查 URL 级别的外部认证
    const highRiskRule = this.rules.find(
      (r) => r.level === 'high_risk' && r.id === 'high-risk-external-auth' && r.matcher(ctx),
    );
    if (highRiskRule) {
      return {
        riskLevel: 'high_risk',
        reason: highRiskRule.reason,
        triggeredRules: [highRiskRule.id],
      };
    }

    return {
      riskLevel: 'safe',
      reason: 'URL is safe',
      triggeredRules: [],
    };
  }
}

/**
 * 全局 RiskClassifier 单例
 */
export const riskClassifier = new RiskClassifier();

export default RiskClassifier;
