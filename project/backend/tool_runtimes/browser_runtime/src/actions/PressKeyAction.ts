/**
 * PressKeyAction.ts
 *
 * 处理按键（press_key）操作的 Action Handler。
 *
 * 功能特性：
 * - 支持标准按键：Enter, Escape, Tab, Backspace, ArrowUp/Down/Left/Right
 * - 支持组合键：Ctrl+A, Ctrl+C, Ctrl+V, Ctrl+X, Ctrl+Z
 * - 危险组合拦截：Alt+F4, Ctrl+W, Ctrl+Shift+W, Ctrl+Q, Ctrl+N, Ctrl+T
 * - 支持在目标元素上聚焦后按键
 * - 使用 Playwright 的 page.keyboard.press()
 * - 完善的错误分类和恢复建议
 *
 * @module actions/PressKeyAction
 */

import { Page, errors as playwrightErrors } from 'playwright-core';
import { LocatorResolver, ElementTarget } from './LocatorResolver';

// ============================================================
// 类型定义
// ============================================================

/** 支持的按键类型 */
export type SupportedKey =
  | 'Enter'
  | 'Escape'
  | 'Tab'
  | 'Backspace'
  | 'Delete'
  | 'ArrowUp'
  | 'ArrowDown'
  | 'ArrowLeft'
  | 'ArrowRight'
  | 'Home'
  | 'End'
  | 'PageUp'
  | 'PageDown'
  | 'Space'
  | 'F1' | 'F2' | 'F3' | 'F4' | 'F5' | 'F6' | 'F7' | 'F8' | 'F9' | 'F10' | 'F11' | 'F12'
  | string; // 允许其他按键，但会记录警告

/** 组合键描述 */
export interface KeyCombo {
  /** 基础按键 */
  key: string;
  /** 修饰键 */
  modifiers?: ('Control' | 'Alt' | 'Shift' | 'Meta')[];
}

/** PressKey Action 的参数结构 */
export interface PressKeyActionParams {
  /** 要按的键（支持组合键如 'Control+a', 'Enter'） */
  key: string;
  /** 目标元素（可选，指定则先聚焦再按键） */
  target?: ElementTarget;
  /** 按键次数（默认 1） */
  times?: number;
  /** 每次按键间隔（毫秒，默认 100） */
  delay?: number;
  /** 操作超时时间（毫秒，默认 5000） */
  timeout?: number;
}

/** Action 执行结果 */
export interface PressKeyActionResult {
  /** 是否执行成功 */
  success: boolean;
  /** 执行耗时（毫秒） */
  durationMs: number;
  /** 实际发送的按键 */
  keySent: string;
  /** 警告信息列表 */
  warnings: string[];
  /** 错误信息（执行失败时） */
  error?: {
    code: string;
    message: string;
    recoverable: boolean;
    suggestedAction?: string;
  };
}

// ============================================================
// 常量
// ============================================================

/** 默认超时时间（毫秒） */
const DEFAULT_TIMEOUT = 5000;

/** 默认按键间隔（毫秒） */
const DEFAULT_DELAY = 100;

/** 标准错误码定义 */
const ERROR_CODES = {
  ELEMENT_NOT_FOUND: 'ELEMENT_NOT_FOUND',
  ELEMENT_NOT_VISIBLE: 'ELEMENT_NOT_VISIBLE',
  ACTION_TIMEOUT: 'ACTION_TIMEOUT',
  DANGEROUS_KEY_BLOCKED: 'DANGEROUS_KEY_BLOCKED',
  INVALID_KEY: 'INVALID_KEY',
  UNKNOWN_ERROR: 'UNKNOWN_ERROR',
} as const;

/** 被拦截的危险组合键列表 */
const BLOCKED_COMBOS: Array<{ keys: string[]; reason: string }> = [
  { keys: ['alt+f4', 'alt+F4'], reason: 'Alt+F4 会关闭浏览器窗口，已被拦截' },
  { keys: ['control+w', 'ctrl+w', 'Control+w', 'Control+W'], reason: 'Ctrl+W 会关闭标签页，已被拦截' },
  { keys: ['control+shift+w', 'ctrl+shift+w', 'Control+Shift+w', 'Control+Shift+W'], reason: 'Ctrl+Shift+W 会关闭所有标签页，已被拦截' },
  { keys: ['control+q', 'ctrl+q', 'Control+q', 'Control+Q'], reason: 'Ctrl+Q 会退出浏览器，已被拦截' },
  { keys: ['control+n', 'ctrl+n', 'Control+n', 'Control+N'], reason: 'Ctrl+N 会打开新窗口，已被拦截' },
  { keys: ['control+t', 'ctrl+t', 'Control+t', 'Control+T'], reason: 'Ctrl+T 会打开新标签页，已被拦截' },
];

/** 常见按键标准化映射 */
const KEY_NORMALIZATION: Record<string, string> = {
  // 别名映射
  'return': 'Enter',
  'esc': 'Escape',
  'space': 'Space',
  'del': 'Delete',
  'ins': 'Insert',
  'up': 'ArrowUp',
  'down': 'ArrowDown',
  'left': 'ArrowLeft',
  'right': 'ArrowRight',
  'pageup': 'PageUp',
  'pagedown': 'PageDown',
  'ctrl': 'Control',
  'cmd': 'Meta',
  'command': 'Meta',
  'option': 'Alt',
  'opt': 'Alt',
  'pgup': 'PageUp',
  'pgdn': 'PageDown',
};

// ============================================================
// PressKeyAction 类
// ============================================================

export class PressKeyAction {
  /** Playwright Page 实例 */
  private page: Page;
  /** 元素定位解析器（可选 — 仅在需要定位目标元素时使用） */
  private resolver: LocatorResolver;

  /**
   * 创建 PressKeyAction 实例
   * @param page - Playwright Page 实例
   * @param resolver - LocatorResolver 实例
   */
  constructor(page: Page, resolver: LocatorResolver) {
    this.page = page;
    this.resolver = resolver;
  }

  /**
   * 执行按键操作
   *
   * 执行流程：
   * 1. 安全检查：拦截危险组合键
   * 2. 标准化按键名称
   * 3. 如果指定了 target，解析并聚焦目标元素
   * 4. 使用 page.keyboard.press() 发送按键
   * 5. 支持多次按键和间隔控制
   *
   * @param params - PressKey 操作参数
   * @returns PressKeyActionResult 执行结果
   *
   * @example
   * ```typescript
   * // 按 Enter
   * await pressKeyAction.execute({ key: 'Enter' });
   *
   * // 按 Ctrl+A（全选）
   * await pressKeyAction.execute({ key: 'Control+a' });
   *
   * // 在输入框中按 Tab
   * await pressKeyAction.execute({
   *   key: 'Tab',
   *   target: { kind: 'role', role: 'textbox', name: 'Username' },
   * });
   *
   * // 连续按 3 次 Backspace
   * await pressKeyAction.execute({ key: 'Backspace', times: 3, delay: 50 });
   * ```
   */
  public async execute(params: PressKeyActionParams): Promise<PressKeyActionResult> {
    const startTime = Date.now();
    const warnings: string[] = [];
    const timeout = params.timeout ?? DEFAULT_TIMEOUT;
    const times = Math.max(1, params.times ?? 1);
    const delay = params.delay ?? DEFAULT_DELAY;

    try {
      // ---- Step 1: 安全检查 — 拦截危险组合键 ----
      const safetyCheck = this.checkDangerousCombo(params.key);
      if (safetyCheck.blocked) {
        const durationMs = Date.now() - startTime;
        return {
          success: false,
          durationMs,
          keySent: params.key,
          warnings: [...warnings, safetyCheck.reason || 'Blocked dangerous key combination'],
          error: {
            code: ERROR_CODES.DANGEROUS_KEY_BLOCKED,
            message: safetyCheck.reason || 'Blocked dangerous key combination',
            recoverable: false,
            suggestedAction: '使用安全的方式替代此操作',
          },
        };
      }

      // ---- Step 2: 标准化按键名称 ----
      const normalizedKey = this.normalizeKey(params.key);
      if (normalizedKey !== params.key) {
        warnings.push(`按键名称标准化: "${params.key}" -> "${normalizedKey}"`);
      }

      // ---- Step 3: 如果指定了 target，解析并聚焦目标元素 ----
      if (params.target) {
        const resolveResult = await this.resolver.resolve(params.target, timeout);
        warnings.push(...resolveResult.warnings);

        if (resolveResult.locator) {
          // 聚焦到目标元素
          await resolveResult.locator.focus({ timeout });
          warnings.push(`已聚焦到目标元素（strategy: ${resolveResult.strategyUsed}）`);
        } else {
          warnings.push('未能定位到目标元素，在页面层面执行按键');
        }
      }

      // ---- Step 4: 发送按键（支持多次） ----
      for (let i = 0; i < times; i++) {
        await this.page.keyboard.press(normalizedKey as any, { delay });
        if (times > 1 && i < times - 1) {
          await this.page.waitForTimeout(delay);
        }
      }

      const durationMs = Date.now() - startTime;
      return {
        success: true,
        durationMs,
        keySent: normalizedKey,
        warnings: times > 1 ? [...warnings, `连续发送 ${times} 次 "${normalizedKey}"`] : warnings,
      };

    } catch (err) {
      const durationMs = Date.now() - startTime;
      const errorInfo = this.classifyError(err as Error);

      return {
        success: false,
        durationMs,
        keySent: params.key,
        warnings,
        error: errorInfo,
      };
    }
  }

  /**
   * 检查是否为危险组合键
   *
   * 对比输入的按键字符串与 BLOCKED_COMBOS 列表，
   * 如果匹配则返回阻断信息和原因。
   *
   * @param key - 按键字符串（如 'Control+a', 'Alt+F4'）
   * @returns 安全检查结果
   */
  private checkDangerousCombo(key: string): { blocked: boolean; reason?: string } {
    const lowerKey = key.toLowerCase().trim();

    for (const combo of BLOCKED_COMBOS) {
      for (const blockedKey of combo.keys) {
        if (lowerKey === blockedKey.toLowerCase()) {
          return { blocked: true, reason: combo.reason };
        }
      }
    }

    return { blocked: false };
  }

  /**
   * 标准化按键名称
   *
   * 将常见的按键别名转换为 Playwright 支持的标准名称。
   * 例如：'return' -> 'Enter', 'esc' -> 'Escape', 'ctrl' -> 'Control'
   *
   * 对于组合键（含 + 号），分别标准化每个部分。
   *
   * @param key - 原始按键字符串
   * @returns 标准化后的按键字符串
   */
  private normalizeKey(key: string): string {
    // 处理组合键（含 + 号）
    if (key.includes('+')) {
      const parts = key.split('+');
      const normalizedParts = parts.map((part) => {
        const trimmed = part.trim();
        const lower = trimmed.toLowerCase();
        return KEY_NORMALIZATION[lower] ?? trimmed;
      });
      return normalizedParts.join('+');
    }

    // 单键
    const lower = key.trim().toLowerCase();
    return KEY_NORMALIZATION[lower] ?? key.trim();
  }

  /**
   * 获取所有被拦截的危险组合键列表
   *
   * 用于外部展示或文档生成。
   *
   * @returns 被拦截的组合键及原因列表
   */
  public static getBlockedCombos(): Array<{ keys: string[]; reason: string }> {
    return [...BLOCKED_COMBOS];
  }

  /**
   * 对 Playwright 错误进行分类
   *
   * @param err - Playwright 抛出的错误
   * @returns 标准化的错误信息
   */
  private classifyError(err: Error): {
    code: string;
    message: string;
    recoverable: boolean;
    suggestedAction?: string;
  } {
    const errorMessage = err.message || '';

    // 超时错误
    if (err instanceof playwrightErrors.TimeoutError || errorMessage.includes('timeout')) {
      return {
        code: ERROR_CODES.ACTION_TIMEOUT,
        message: `按键操作超时: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '增加 timeout 参数或检查页面状态',
      };
    }

    // 无效按键
    if (errorMessage.includes('Unknown key') || errorMessage.includes('invalid key')) {
      return {
        code: ERROR_CODES.INVALID_KEY,
        message: `不支持的按键: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '使用 Playwright 支持的按键名称',
      };
    }

    // 元素未找到
    if (errorMessage.includes('could not find') || errorMessage.includes('resolved to')) {
      return {
        code: ERROR_CODES.ELEMENT_NOT_FOUND,
        message: `未找到目标元素: ${errorMessage}`,
        recoverable: true,
        suggestedAction: '尝试使用更宽松的定位策略',
      };
    }

    // 未知错误
    return {
      code: ERROR_CODES.UNKNOWN_ERROR,
      message: `按键操作失败: ${errorMessage}`,
      recoverable: false,
      suggestedAction: '检查页面状态或联系技术支持',
    };
  }
}

export default PressKeyAction;
