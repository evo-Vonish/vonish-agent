/**
 * @fileoverview VonishAgent Browser Runtime — 安全守卫主类
 *
 * 预执行安全检查的核心模块，负责：
 * 1. 加载并执行安全规则（硬编码 fallback + YAML 配置覆盖）
 * 2. 综合评估操作风险等级
 * 3. 决定操作是否允许执行
 * 4. 生成安全检查结果和审批请求
 * 5. 管理用户预授权 Token（域名 / Action / 全局）
 *
 * YAML 规则支持热更新，默认 fail-closed：加载失败时保留硬编码规则。
 *
 * @module safety/SafetyGuard
 */

import fs from 'fs';
import path from 'path';
import crypto from 'crypto';
import yaml from 'js-yaml';
import type {
  AgentAction,
  SafetyResult,
  SafetyRule,
  RiskLevel,
  ApprovalRequest,
  ElementTarget,
} from '../types';
import { RiskClassifier, type RiskClassification } from './RiskClassifier';
import { ApprovalRequestBuilder } from './ApprovalRequestBuilder';

/**
 * 用户预授权 Token
 * @interface ApprovalToken
 */
export interface ApprovalToken {
  /** Token 字符串 */
  token: string;
  /** 所属会话 */
  sessionId: string;
  /** 授权范围 */
  scope: 'domain' | 'action' | 'global';
  /** 范围值：domain 为 hostname，action 为 actionType */
  value: string;
  /** 过期时间戳 */
  expiresAt: number;
  /** 授权人标识 */
  grantedBy: string;
}

/**
 * 安全检查上下文
 * @interface SafetyCheckContext
 */
export interface SafetyCheckContext {
  /** 当前页面 URL */
  currentUrl?: string;
  /** 页面标题 */
  pageTitle?: string;
  /** 会话 ID */
  sessionId?: string;
  /** 页面 ID */
  pageId?: string;
  /** 当前截图引用（用于审批请求） */
  screenshotRef?: string;
  /** 当前 trace step ID */
  traceStepId?: string;
  /** 用户预授权 Token */
  approvalToken?: string;
}

/**
 * 安全检查完整结果
 * @interface SafetyCheckOutput
 */
export interface SafetyCheckOutput {
  /** 安全检查基础结果 */
  result: SafetyResult;
  /** 风险分类详情 */
  riskClassification: RiskClassification;
  /** 审批请求（高风险时） */
  approvalRequest?: ApprovalRequest;
  /** 拦截原因（被阻断时） */
  blockReason?: string;
}

/**
 * YAML 中读取的原始规则结构
 * @interface RawSafetyRule
 */
interface RawSafetyRule {
  id: string;
  category: 'block' | 'confirm';
  patterns: {
    urlPattern?: string;
    elementPattern?: string;
    actionType?: string;
    formFields?: string[];
  };
  message: string;
}

/**
 * SafetyGuard — 安全守卫
 *
 * 每次 Action 执行前调用，执行完整的安全检查流程：
 *   1. 风险分级（RiskClassifier）
 *   2. 规则匹配（硬编码 + YAML）
 *   3. 预授权过滤（确认类规则可跳过）
 *   4. 综合评估
 *   5. 生成结果或审批请求
 */
export class SafetyGuard {
  /** 当前生效的安全规则（硬编码 + YAML 覆盖） */
  private rules: SafetyRule[];
  /** 风险分级器 */
  private readonly riskClassifier: RiskClassifier;
  /** 审批请求构建器 */
  private readonly approvalBuilder: ApprovalRequestBuilder;
  /** 用户预授权 Token 存储 */
  private readonly approvalTokens: Map<string, ApprovalToken>;
  /** YAML 规则文件路径 */
  private readonly yamlPath: string;
  /** YAML 热更新防抖定时器 */
  private yamlReloadTimer?: ReturnType<typeof setTimeout>;

  constructor() {
    // ==========================================
    // 1. 加载默认硬编码规则（fail-closed fallback）
    // ==========================================
    this.rules = this.buildDefaultRules();

    this.riskClassifier = new RiskClassifier();
    this.approvalBuilder = new ApprovalRequestBuilder();
    this.approvalTokens = new Map();

    // ==========================================
    // 2. 加载 YAML 规则覆盖
    // ==========================================
    this.yamlPath = path.resolve(
      process.cwd(),
      process.env.SAFETY_RULES_PATH || './config/safety-rules.yaml',
    );
    this.loadYamlRules();

    // ==========================================
    // 3. 启动 YAML 热更新监听
    // ==========================================
    this.startYamlWatcher();
  }

  /**
   * 构建默认硬编码安全规则
   *
   * 这些规则作为 fallback，在 YAML 加载失败时仍然生效。
   *
   * @returns {SafetyRule[]} 默认规则列表
   */
  private buildDefaultRules(): SafetyRule[] {
    return [
      {
        id: 'block-payment',
        category: 'block',
        patterns: { urlPattern: /(checkout|payment|paypal|stripe)/i },
        message: 'Payment pages are blocked for security',
      },
      {
        id: 'block-password',
        category: 'block',
        patterns: {
          formFields: ['password', 'passwd', 'pwd', 'current-password', 'new-password'],
        },
        message: 'Password input is blocked',
      },
      {
        id: 'confirm-delete',
        category: 'confirm',
        patterns: { elementPattern: /(delete|remove|trash|清空|删除)/i },
        message: 'This action may delete content. Confirm?',
      },
      {
        id: 'confirm-submit',
        category: 'confirm',
        patterns: { actionType: 'submit' },
        message: 'This will submit a form. Confirm?',
      },
      {
        id: 'confirm-external-auth',
        category: 'confirm',
        patterns: { urlPattern: /(oauth|authorize|login.*redirect|auth)/i },
        message: 'This will authenticate with an external service. Confirm?',
      },
      {
        id: 'confirm-upload',
        category: 'confirm',
        patterns: { actionType: 'upload' },
        message: 'File upload requires approval',
      },
      {
        id: 'confirm-send',
        category: 'confirm',
        patterns: { elementPattern: /(send|post message|发送)/i },
        message: 'Sending message requires approval',
      },
      {
        id: 'confirm-logout',
        category: 'confirm',
        patterns: { elementPattern: /(log out|sign out|退出)/i },
        message: 'Logout requires approval',
      },
    ];
  }

  /**
   * 从文件系统加载 YAML 规则并覆盖默认规则
   *
   * 规则覆盖策略：
   * - YAML 中与默认规则同 id 的规则，替换默认规则
   * - YAML 中新增的规则，追加到规则列表末尾
   * - 加载失败时保留当前规则，确保 fail-closed
   */
  private loadYamlRules(): void {
    if (!fs.existsSync(this.yamlPath)) {
      // 文件不存在时静默跳过，使用默认规则
      return;
    }

    try {
      const content = fs.readFileSync(this.yamlPath, 'utf8');
      const doc = yaml.load(content) as { rules?: RawSafetyRule[] } | null | undefined;

      if (!doc || !Array.isArray(doc.rules)) {
        console.warn(
          `[SafetyGuard] YAML rule file loaded but "rules" array is missing: ${this.yamlPath}`,
        );
        return;
      }

      const normalized = this.normalizeRawRules(doc.rules);
      this.applyRuleOverlay(normalized);

      console.info(
        `[SafetyGuard] Loaded ${normalized.length} rule(s) from ${this.yamlPath}`,
      );
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      console.error(
        `[SafetyGuard] Failed to load YAML rules from ${this.yamlPath}: ${message}. Falling back to built-in rules.`,
      );
    }
  }

  /**
   * 将 YAML 原始规则转换为内部 SafetyRule 格式
   *
   * - 字符串正则模式会编译为 RegExp（默认 flags: i）
   * - 无效规则会被跳过并打印警告
   *
   * @param {RawSafetyRule[]} rawRules - YAML 原始规则
   * @returns {SafetyRule[]} 规范化后的规则
   */
  private normalizeRawRules(rawRules: RawSafetyRule[]): SafetyRule[] {
    const result: SafetyRule[] = [];

    for (const raw of rawRules) {
      if (!raw.id || !raw.category || !raw.patterns || !raw.message) {
        console.warn(`[SafetyGuard] Skipping invalid YAML rule: missing required fields`);
        continue;
      }

      if (raw.category !== 'block' && raw.category !== 'confirm') {
        console.warn(`[SafetyGuard] Skipping YAML rule "${raw.id}": invalid category`);
        continue;
      }

      const patterns: SafetyRule['patterns'] = {};

      try {
        if (raw.patterns.urlPattern) {
          patterns.urlPattern = new RegExp(raw.patterns.urlPattern, 'i');
        }
        if (raw.patterns.elementPattern) {
          patterns.elementPattern = new RegExp(raw.patterns.elementPattern, 'i');
        }
        if (raw.patterns.actionType) {
          patterns.actionType = raw.patterns.actionType;
        }
        if (Array.isArray(raw.patterns.formFields)) {
          patterns.formFields = raw.patterns.formFields.map((f) => String(f));
        }
      } catch (err) {
        console.warn(`[SafetyGuard] Skipping YAML rule "${raw.id}": invalid pattern`);
        continue;
      }

      result.push({
        id: raw.id,
        category: raw.category,
        patterns,
        message: raw.message,
      });
    }

    return result;
  }

  /**
   * 应用 YAML 规则覆盖
   *
   * @param {SafetyRule[]} overlay - YAML 规则
   */
  private applyRuleOverlay(overlay: SafetyRule[]): void {
    for (const rule of overlay) {
      const idx = this.rules.findIndex((r) => r.id === rule.id);
      if (idx >= 0) {
        this.rules[idx] = rule;
      } else {
        this.rules.push(rule);
      }
    }
  }

  /**
   * 启动 YAML 文件热更新监听
   *
   * 使用 fs.watchFile + 300ms 防抖，避免连续写入导致多次重载。
   */
  private startYamlWatcher(): void {
    try {
      fs.watchFile(this.yamlPath, { interval: 2000 }, () => {
        if (this.yamlReloadTimer) {
          clearTimeout(this.yamlReloadTimer);
        }
        this.yamlReloadTimer = setTimeout(() => {
          // 重载时先恢复默认规则，再应用 YAML，确保删除的 YAML 规则不会残留
          this.rules = this.buildDefaultRules();
          this.loadYamlRules();
        }, 300);
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      console.warn(`[SafetyGuard] Failed to watch YAML rules: ${message}`);
    }
  }

  /**
   * 停止 YAML 文件热更新监听
   *
   * 用于测试或应用关闭时释放资源，避免 watchFile 阻止进程退出。
   */
  stopYamlWatcher(): void {
    try {
      fs.unwatchFile(this.yamlPath);
    } catch {
      // ignore
    }
    if (this.yamlReloadTimer) {
      clearTimeout(this.yamlReloadTimer);
      this.yamlReloadTimer = undefined;
    }
  }

  // ==========================================
  // 用户预授权 Token API
  // ==========================================

  /**
   * 生成并注册一个预授权 Token
   *
   * @param {string} sessionId - 所属会话
   * @param {ApprovalToken['scope']} scope - 授权范围
   * @param {string} value - 范围值
   * @param {number} [durationMs] - 有效时长（毫秒，默认 30 分钟）
   * @param {string} grantedBy - 授权人标识
   * @returns {string} 生成的 Token
   */
  grantApprovalToken(
    sessionId: string,
    scope: ApprovalToken['scope'],
    value: string,
    durationMs?: number,
    grantedBy = 'user',
  ): string {
    const token = crypto.randomBytes(16).toString('hex');
    const expiresAt = Date.now() + (durationMs || 30 * 60 * 1000);

    this.approvalTokens.set(token, {
      token,
      sessionId,
      scope,
      value,
      expiresAt,
      grantedBy,
    });

    return token;
  }

  /**
   * 撤销预授权 Token
   *
   * @param {string} token - Token 字符串
   * @returns {boolean} 是否成功撤销
   */
  revokeApprovalToken(token: string): boolean {
    return this.approvalTokens.delete(token);
  }

  /**
   * 查询 session 下所有有效预授权 Token
   *
   * @param {string} sessionId - 会话 ID
   * @returns {ApprovalToken[]} 有效 Token 列表
   */
  listApprovalTokens(sessionId: string): ApprovalToken[] {
    const now = Date.now();
    const result: ApprovalToken[] = [];

    for (const entry of this.approvalTokens.values()) {
      if (entry.sessionId === sessionId && entry.expiresAt > now) {
        result.push(entry);
      }
    }

    return result;
  }

  /**
   * 检查当前操作是否在预授权范围内
   *
   * @param {string} sessionId - 会话 ID
   * @param {AgentAction} [action] - 当前 Action
   * @param {string} [url] - 当前页面 URL
   * @returns {boolean} 是否已预授权
   */
  isPreApproved(sessionId: string, action?: AgentAction, url?: string): boolean {
    const now = Date.now();

    for (const token of this.approvalTokens.values()) {
      if (token.sessionId !== sessionId || token.expiresAt <= now) {
        continue;
      }

      if (token.scope === 'global') {
        return true;
      }

      if (token.scope === 'action' && action && action.type === token.value) {
        return true;
      }

      if (token.scope === 'domain' && url) {
        try {
          const hostname = new URL(url).hostname;
          if (this.hostnameMatches(hostname, token.value)) {
            return true;
          }
        } catch {
          // URL 解析失败，跳过该 token
        }
      }
    }

    return false;
  }

  /**
   * 检查指定 Token 是否匹配当前上下文
   *
   * @param {ApprovalToken} token - Token 对象
   * @param {AgentAction} [action] - 当前 Action
   * @param {string} [url] - 当前 URL
   * @returns {boolean} 是否匹配
   */
  private tokenMatchesContext(
    token: ApprovalToken,
    action?: AgentAction,
    url?: string,
  ): boolean {
    if (token.scope === 'global') return true;
    if (token.scope === 'action' && action && action.type === token.value) return true;
    if (token.scope === 'domain' && url) {
      try {
        return this.hostnameMatches(new URL(url).hostname, token.value);
      } catch {
        return false;
      }
    }
    return false;
  }

  /**
   * 域名匹配（支持子域名）
   *
   * @param {string} hostname - 实际 hostname
   * @param {string} pattern - Token 中存储的 hostname
   * @returns {boolean} 是否匹配
   */
  private hostnameMatches(hostname: string, pattern: string): boolean {
    return hostname === pattern || hostname.endsWith('.' + pattern);
  }

  /**
   * 检查指定 session 在指定 URL 上是否有域名白名单预授权
   *
   * @param {string} sessionId - 会话 ID
   * @param {string} url - 当前 URL
   * @returns {boolean} 是否有域名预授权
   */
  private isDomainPreApproved(sessionId: string, url: string): boolean {
    const now = Date.now();

    for (const token of this.approvalTokens.values()) {
      if (
        token.sessionId === sessionId &&
        token.scope === 'domain' &&
        token.expiresAt > now
      ) {
        try {
          if (this.hostnameMatches(new URL(url).hostname, token.value)) {
            return true;
          }
        } catch {
          // ignore invalid url
        }
      }
    }

    return false;
  }

  /**
   * 执行完整的安全检查
   *
   * 检查流程：
   * 1. 风险分级
   * 2. 规则匹配
   * 3. 预授权处理（确认类规则可跳过，block 规则不可绕过）
   * 4. 综合评估并返回结果
   *
   * @param {AgentAction} action - 要检查的 Action
   * @param {SafetyCheckContext} [ctx] - 检查上下文
   * @returns {SafetyCheckOutput} 安全检查完整结果
   */
  check(action: AgentAction, ctx?: SafetyCheckContext): SafetyCheckOutput {
    // Step 1: 风险分级
    const riskClassification = this.riskClassifier.classify(action, ctx?.currentUrl);

    // Step 2: 规则匹配
    const triggeredRules = this.matchRules(action, ctx);

    // Step 3: 应用预授权过滤
    let effectiveTriggeredRules = triggeredRules;
    let effectiveClassifierRules = [...riskClassification.triggeredRules];
    let effectiveClassifierLevel = riskClassification.riskLevel;

    if (ctx) {
      // 3a: 显式 approvalToken 匹配
      if (ctx.approvalToken && ctx.sessionId) {
        const token = this.approvalTokens.get(ctx.approvalToken);
        if (
          token &&
          token.sessionId === ctx.sessionId &&
          token.expiresAt > Date.now() &&
          this.tokenMatchesContext(token, action, ctx.currentUrl)
        ) {
          // 过滤 matchRules 触发的 confirm 规则
          effectiveTriggeredRules = this.filterConfirmRulesByToken(
            triggeredRules,
            token,
            action,
            ctx.currentUrl,
          );

          // 过滤 RiskClassifier 触发的 confirm/needs_approval 规则
          effectiveClassifierRules = effectiveClassifierRules.filter((id) => {
            // RiskClassifier 规则 id 与 SafetyGuard 中 confirm 规则同名；保留 block / high_risk
            const rule = this.rules.find((r) => r.id === id);
            return rule?.category === 'block';
          });

          if (effectiveClassifierLevel === 'needs_approval' && effectiveClassifierRules.length === 0) {
            effectiveClassifierLevel = 'safe';
          }
        }
      }

      // 3b: 域名白名单预授权：将 needs_approval 降级为 safe
      const domainPreApproved =
        ctx.sessionId && ctx.currentUrl
          ? this.isDomainPreApproved(ctx.sessionId, ctx.currentUrl)
          : false;

      if (domainPreApproved) {
        effectiveTriggeredRules = effectiveTriggeredRules.filter((id) => {
          const rule = this.rules.find((r) => r.id === id);
          return rule?.category !== 'confirm';
        });

        effectiveClassifierRules = effectiveClassifierRules.filter((id) => {
          const rule = this.rules.find((r) => r.id === id);
          return rule?.category !== 'confirm';
        });

        if (effectiveClassifierLevel === 'needs_approval' && effectiveClassifierRules.length === 0) {
          effectiveClassifierLevel = 'safe';
        }
      }
    }

    const allTriggeredRules = [
      ...new Set([...effectiveClassifierRules, ...effectiveTriggeredRules]),
    ];

    // Step 4: 综合风险等级
    let finalRiskLevel = this.computeFinalRiskLevel(
      effectiveClassifierLevel,
      effectiveTriggeredRules,
    );

    // 域名白名单预授权：needs_approval -> safe（block 不可降级）
    if (
      finalRiskLevel === 'needs_approval' &&
      ctx?.sessionId &&
      ctx?.currentUrl &&
      this.isDomainPreApproved(ctx.sessionId, ctx.currentUrl)
    ) {
      finalRiskLevel = 'safe';
    }

    const passed = finalRiskLevel !== 'blocked';
    const approvalRequired = finalRiskLevel === 'high_risk' || finalRiskLevel === 'needs_approval';

    const safetyResult: SafetyResult = {
      passed,
      riskLevel: finalRiskLevel,
      rulesTriggered: allTriggeredRules,
      approvalRequired,
    };

    const output: SafetyCheckOutput = {
      result: safetyResult,
      riskClassification: {
        ...riskClassification,
        riskLevel: finalRiskLevel,
        triggeredRules: allTriggeredRules,
      },
    };

    // 被阻断：记录阻断原因
    if (!passed) {
      output.blockReason = riskClassification.reason;
    }

    // 高风险：生成审批请求
    if (approvalRequired && ctx && ctx.traceStepId) {
      try {
        const normalizedLevel: 'high' | 'critical' = 'high';

        output.approvalRequest = this.approvalBuilder.build({
          traceStepId: ctx.traceStepId!,
          action,
          riskLevel: normalizedLevel as 'high' | 'critical',
          reason: riskClassification.reason,
          triggeredRules: allTriggeredRules,
          screenshotRef: ctx.screenshotRef,
        });
      } catch {
        // 审批请求构建失败不影响安全检查本身
      }
    }

    return output;
  }

  /**
   * 根据 Token 过滤确认类规则（block 规则保留）
   *
   * @param {string[]} triggered - 触发规则 ID 列表
   * @param {ApprovalToken} token - 预授权 Token
   * @param {AgentAction} [action] - 当前 Action
   * @param {string} [url] - 当前 URL
   * @returns {string[]} 过滤后的规则 ID 列表
   */
  private filterConfirmRulesByToken(
    triggered: string[],
    token: ApprovalToken,
    action?: AgentAction,
    url?: string,
  ): string[] {
    if (!this.tokenMatchesContext(token, action, url)) {
      return triggered;
    }

    return triggered.filter((id) => {
      const rule = this.rules.find((r) => r.id === id);
      // block 规则永远不过滤
      return rule?.category === 'block';
    });
  }

  /**
   * 快速检查 — 仅返回是否通过（用于简单场景）
   * @param {AgentAction} action - Action
   * @param {string} [currentUrl] - 当前 URL
   * @returns {boolean} 是否通过安全检查
   */
  isAllowed(action: AgentAction, currentUrl?: string): boolean {
    const output = this.check(action, { currentUrl });
    return output.result.passed;
  }

  /**
   * URL 级别预检（用于 goto 操作前）
   * @param {string} url - 目标 URL
   * @returns {SafetyCheckOutput} 安全检查结果
   */
  checkUrl(url: string): SafetyCheckOutput {
    const mockAction: AgentAction = { type: 'goto', url };
    return this.check(mockAction, { currentUrl: url });
  }

  /**
   * 匹配安全规则
   *
   * 遍历所有规则，检查是否与当前 Action 和上下文匹配。
   * 返回所有触发的规则 ID 列表。
   *
   * @param {AgentAction} action - Action
   * @param {SafetyCheckContext} [ctx] - 上下文
   * @returns {string[]} 触发的规则 ID 列表
   */
  private matchRules(action: AgentAction, ctx?: SafetyCheckContext): string[] {
    const triggered: string[] = [];

    for (const rule of this.rules) {
      let matched = false;

      // 检查 URL 模式
      if (rule.patterns.urlPattern && ctx?.currentUrl) {
        if (rule.patterns.urlPattern.test(ctx.currentUrl)) {
          matched = true;
        }
      }

      // 检查元素文本模式
      if (rule.patterns.elementPattern && !matched) {
        const elementText = this.extractElementText(action);
        if (elementText && rule.patterns.elementPattern.test(elementText)) {
          matched = true;
        }
      }

      // 检查 Action 类型
      if (rule.patterns.actionType && !matched) {
        // submit 规则也匹配表单相关的 click
        if (rule.patterns.actionType === 'submit' && action.type === 'click') {
          // 点击提交按钮视为 submit
          const elementText = this.extractElementText(action);
          if (
            elementText &&
            /(submit|send|post|确认|提交|发送)/i.test(elementText)
          ) {
            matched = true;
          }
        }
        if (action.type === rule.patterns.actionType) {
          matched = true;
        }
      }

      // 检查表单字段
      if (rule.patterns.formFields && !matched) {
        const fieldType = this.extractFormFieldType(action);
        if (
          fieldType &&
          rule.patterns.formFields.some(
            (f) => f.toLowerCase() === fieldType.toLowerCase(),
          )
        ) {
          matched = true;
        }
      }

      if (matched) {
        triggered.push(rule.id);
      }
    }

    return triggered;
  }

  /**
   * 从 Action 中提取目标元素文本
   * @param {AgentAction} action - Action
   * @returns {string | undefined} 元素文本
   */
  private extractElementText(action: AgentAction): string | undefined {
    if ('target' in action && action.target && typeof action.target === 'object') {
      const t = action.target as ElementTarget;
      return t.text || t.name || undefined;
    }
    return undefined;
  }

  /**
   * 从 Action 中提取表单字段类型
   * @param {AgentAction} action - Action
   * @returns {string | undefined} 字段类型
   */
  private extractFormFieldType(action: AgentAction): string | undefined {
    if ('target' in action && action.target && typeof action.target === 'object') {
      const target = action.target as ElementTarget;
      if (target.role === 'textbox' || target.role === 'input') {
        return target.name || 'text';
      }
    }
    if (action.type === 'fill') return 'text';
    return undefined;
  }

  /**
   * 综合计算最终风险等级
   *
   * 优先级：blocked > high_risk > needs_approval > safe
   * 如果硬编码规则触发了 block 类规则，则强制提升为 blocked。
   *
   * @param {RiskLevel} classifierLevel - 分类器评估的等级
   * @param {string[]} triggeredRuleIds - 触发的硬编码规则 ID
   * @returns {RiskLevel} 最终风险等级
   */
  private computeFinalRiskLevel(
    classifierLevel: RiskLevel,
    triggeredRuleIds: string[],
  ): RiskLevel {
    // 检查是否有 block 类规则被触发
    const hasBlockRule = triggeredRuleIds.some((id) => {
      const rule = this.rules.find((r) => r.id === id);
      return rule?.category === 'block';
    });

    if (hasBlockRule) {
      return 'blocked';
    }

    // 取两者中较高的风险等级
    const priority: Record<RiskLevel, number> = {
      safe: 0,
      needs_approval: 1,
      high_risk: 2,
      blocked: 3,
    };

    // 检查硬编码 confirm 规则是否触发
    const hasConfirmRule = triggeredRuleIds.some((id) => {
      const rule = this.rules.find((r) => r.id === id);
      return rule?.category === 'confirm';
    });

    const ruleLevel: RiskLevel = hasConfirmRule ? 'needs_approval' : 'safe';

    return priority[classifierLevel] >= priority[ruleLevel]
      ? classifierLevel
      : ruleLevel;
  }

  /**
   * 获取所有当前生效的安全规则（用于调试和审计）
   * @returns {ReadonlyArray<SafetyRule>} 规则列表
   */
  getRules(): ReadonlyArray<SafetyRule> {
    return Object.freeze([...this.rules]);
  }
}

/**
 * 全局 SafetyGuard 单例
 */
export const safetyGuard = new SafetyGuard();

export default SafetyGuard;
