/**
 * LocatorResolver.ts
 *
 * 将 Agent 层传递的 ElementTarget 解析为 Playwright 的 Locator 对象。
 * 支持多种定位策略的优先级链式回退，并支持策略升级机制（retry escalation）。
 * 支持 iframe 内元素定位：根据元素的 frameId / frameUrl / frameName 自动路由到对应 frame。
 *
 * 定位策略优先级（从高到低）：
 *   element_id -> role+name -> selectorHint -> text -> xpathHint -> bbox coordinate
 *
 * element_id 反查：从当前 snapshot 的 elementMap 或 ElementRegistry 中查找对应的定位信息。
 *
 * coordinate（坐标点击）作为最后的兜底策略，会在返回结果中标记 high_risk_coordinates 警告。
 */

import { Page, Frame, Locator } from 'playwright-core';

// ============================================================
// 类型定义
// ============================================================

/** 支持的元素定位策略类型 */
export type TargetKind = 'element_id' | 'role' | 'text' | 'selector' | 'coordinate' | 'a11y_ref';

/** 元素目标描述，由 Agent 层传递 */
export interface ElementTarget {
  kind: TargetKind;
  /** element_id 策略使用的元素 ID */
  id?: string;
  /** role 策略使用的 ARIA role */
  role?: string;
  /** role 策略配合使用的可访问名称 */
  name?: string;
  /** text 策略使用的文本内容 */
  text?: string;
  /** selector 策略使用的 CSS/XPath 选择器 */
  selector?: string;
  /** coordinate 策略使用的屏幕坐标 */
  x?: number;
  /** coordinate 策略使用的屏幕坐标 */
  y?: number;
  /** iframe 标识（如 frame_0），用于在指定 iframe 中定位元素 */
  frameId?: string;
}

/** 定位结果，包含解析后的 Locator 及相关元信息 */
export interface ResolveResult {
  /** 解析后的 Playwright Locator 对象；若使用 coordinate 策略则为 null */
  locator: Locator | null;
  /** 实际使用的定位策略 */
  strategyUsed: TargetKind;
  /** 定位过程中的警告信息 */
  warnings: string[];
  /** 是否使用了高风险兜底策略 */
  highRiskCoordinates: boolean;
  /** 原始定位信息（用于日志和调试） */
  detail?: Record<string, any>;
}

/** 重试策略配置 */
export interface RetryPolicy {
  /** 最大重试次数（默认 2） */
  maxRetries: number;
  /** 退避延迟基数（毫秒，默认 1000） */
  backoffMs: number;
  /** 是否在重试时升级定位策略（使用更宽松的定位方式） */
  escalateStrategy: boolean;
}

/** 当前 snapshot 中的元素映射，用于 element_id 和 a11y_ref 查找 */
export interface ElementMapEntry {
  id: string;
  internalIndex?: number;
  role: string;
  name?: string;
  text?: string;
  tag?: string;
  selectorHint?: string;
  xpathHint?: string;
  selector?: string;
  bbox: [number, number, number, number];
  visible?: boolean;
  enabled?: boolean;
  /** iframe 标识（如 frame_0） */
  frameId?: string;
  /** iframe 的 URL */
  frameUrl?: string;
  /** iframe 的 name 属性 */
  frameName?: string;
}

// ============================================================
// 常量
// ============================================================

/** 策略优先级链（从高到低） */
const STRATEGY_CHAIN: TargetKind[] = [
  'element_id',
  'role',
  'text',
  'selector',
  'coordinate',
];

/** frame 查找超时（毫秒） */
const FRAME_LOOKUP_TIMEOUT_MS = 5000;

// ============================================================
// LocatorResolver 类
// ============================================================

export class LocatorResolver {
  /** Playwright Page 实例 */
  private page: Page;
  /** 当前 snapshot 的元素映射表（id -> entry） */
  private elementMap: Map<string, ElementMapEntry>;
  /** 默认重试策略 */
  private defaultRetryPolicy: RetryPolicy;
  /** 当前活跃 frame（由 browser_switch_frame 设置） */
  private activeFrame?: Frame;

  /**
   * 创建 LocatorResolver 实例
   * @param page - Playwright Page 实例
   * @param elementMap - 当前 snapshot 的元素映射表（可选，用于 element_id 查找）
   * @param retryPolicy - 重试策略配置（可选）
   */
  constructor(
    page: Page,
    elementMap?: Map<string, ElementMapEntry> | Record<string, ElementMapEntry>,
    retryPolicy?: Partial<RetryPolicy>,
  ) {
    this.page = page;
    this.elementMap = this.normalizeElementMap(elementMap);
    this.defaultRetryPolicy = {
      maxRetries: retryPolicy?.maxRetries ?? 2,
      backoffMs: retryPolicy?.backoffMs ?? 1000,
      escalateStrategy: retryPolicy?.escalateStrategy ?? true,
    };
  }

  /**
   * 规范化元素映射表，支持 Map 和普通对象两种输入
   */
  private normalizeElementMap(
    input?: Map<string, ElementMapEntry> | Record<string, ElementMapEntry>,
  ): Map<string, ElementMapEntry> {
    if (!input) return new Map();
    if (input instanceof Map) return input;
    const map = new Map<string, ElementMapEntry>();
    for (const [key, value] of Object.entries(input)) {
      map.set(key, value);
    }
    return map;
  }

  /**
   * 设置当前活跃 frame。
   * 当 ActionExecutor 执行 switch_frame 后调用，使后续未显式指定 frame 的策略可以回退到 active frame。
   *
   * @param frame - Playwright Frame 实例；传 undefined 表示切回主 frame
   */
  public setActiveFrame(frame: Frame | undefined): void {
    this.activeFrame = frame;
  }

  /**
   * 获取当前活跃 frame；未设置时返回 undefined，表示使用主 frame。
   */
  public getActiveFrame(): Frame | undefined {
    return this.activeFrame;
  }

  /**
   * 解析 ElementTarget 为 Playwright Locator
   *
   * 按照策略链优先级依次尝试定位，若 escalateStrategy 为 true，
   * 则在失败时降级到下一级策略继续尝试。
   *
   * 如果 target 或对应 elementMapEntry 包含 frame 信息，会自动在对应 iframe 中定位。
   * 若找不到目标 frame，返回 FRAME_NOT_FOUND 错误。
   *
   * @param target - 元素目标描述
   * @param timeout - 定位超时时间（毫秒，默认 5000）
   * @param retryPolicy - 本次解析使用的重试策略（可选，覆盖默认值）
   * @returns ResolveResult 定位结果
   */
  public async resolve(
    target: ElementTarget,
    timeout: number = 5000,
    retryPolicy?: Partial<RetryPolicy>,
  ): Promise<ResolveResult> {
    const policy: RetryPolicy = {
      ...this.defaultRetryPolicy,
      ...retryPolicy,
    };

    const warnings: string[] = [];
    let strategyIndex = STRATEGY_CHAIN.indexOf(target.kind);

    if (strategyIndex === -1) {
      warnings.push(`未知的定位策略: ${target.kind}，使用默认策略链`);
      strategyIndex = 0;
    }

    // 最多尝试 (maxRetries + 1) 次
    const maxAttempts = Math.min(policy.maxRetries + 1, STRATEGY_CHAIN.length - strategyIndex);

    for (let attempt = 0; attempt < maxAttempts; attempt++) {
      const currentStrategy = STRATEGY_CHAIN[strategyIndex + attempt];
      const attemptNumber = attempt + 1;

      try {
        const result = await this.tryStrategy(currentStrategy, target, timeout);

        if (result.locator !== null) {
          // 检查 locator 是否实际存在于页面中
          try {
            const count = await result.locator.count();
            if (count > 0) {
              // 如果不是使用首选策略，记录警告
              if (attempt > 0 && policy.escalateStrategy) {
                warnings.push(
                  `策略降级: 从 ${target.kind} 降级到 ${currentStrategy} (第${attemptNumber}次尝试)`,
                );
              }
              return {
                ...result,
                warnings: [...result.warnings, ...warnings],
              };
            }
            // locator count 为 0，元素未找到，继续尝试
            warnings.push(`策略 ${currentStrategy}: 未匹配到元素，继续尝试`);
          } catch (countErr) {
            // count() 调用失败，继续尝试
            warnings.push(`策略 ${currentStrategy}: 元素计数失败 (${(countErr as Error).message})`);
          }
        }

        // coordinate 策略返回 null locator，作为特殊兜底处理
        if (currentStrategy === 'coordinate') {
          if (target.x !== undefined && target.y !== undefined) {
            warnings.push(`使用坐标兜底策略: (${target.x}, ${target.y})`);
            return {
              locator: null,
              strategyUsed: 'coordinate',
              warnings: [...result.warnings, ...warnings],
              highRiskCoordinates: true,
              detail: { x: target.x, y: target.y },
            };
          }
          warnings.push('coordinate 策略缺少 x/y 坐标');
        }
      } catch (err) {
        const errorMessage = (err as Error).message;
        warnings.push(`策略 ${currentStrategy} 执行失败: ${errorMessage}`);

        // 如果还有下一次尝试，按退避时间等待
        if (attempt < maxAttempts - 1 && policy.backoffMs > 0) {
          const delay = policy.backoffMs * (attempt + 1);
          await this.sleep(delay);
        }
      }
    }

    // 所有策略均失败
    return {
      locator: null,
      strategyUsed: target.kind,
      warnings: [
        ...warnings,
        `所有可用策略均已尝试(${maxAttempts}次)，未能定位到元素`,
      ],
      highRiskCoordinates: false,
    };
  }

  /**
   * 尝试单一策略定位
   * @param strategy - 当前使用的定位策略
   * @param target - 元素目标描述
   * @param timeout - 超时时间
   * @returns ResolveResult（不含重试警告）
   */
  private async tryStrategy(
    strategy: TargetKind,
    target: ElementTarget,
    timeout: number,
  ): Promise<ResolveResult> {
    const warnings: string[] = [];

    switch (strategy) {
      case 'element_id': {
        return await this.resolveByElementId(target, timeout);
      }

      case 'a11y_ref': {
        return await this.resolveByA11yRef(target, timeout);
      }

      case 'role': {
        return await this.resolveByRole(target, timeout);
      }

      case 'text': {
        return await this.resolveByText(target, timeout);
      }

      case 'selector': {
        return await this.resolveBySelector(target, timeout);
      }

      case 'coordinate': {
        // coordinate 作为兜底策略，不返回 locator
        return {
          locator: null,
          strategyUsed: 'coordinate',
          warnings,
          highRiskCoordinates: true,
          detail: {
            x: target.x,
            y: target.y,
          },
        };
      }

      default: {
        return {
          locator: null,
          strategyUsed: strategy,
          warnings: [`不支持定位策略: ${strategy}`],
          highRiskCoordinates: false,
        };
      }
    }
  }

  /**
   * 确定本次定位应该在哪个上下文（Page 或 Frame）中执行。
   *
   * 优先级：
   * 1. target.frameId 显式指定
   * 2. elementMapEntry 中的 frameId / frameUrl / frameName
   * 3. 当前 activeFrame（由 switch_frame 设置）
   * 4. 默认使用 page（主 frame）
   *
   * 如果根据 frame 信息找不到对应 frame，抛出 FRAME_NOT_FOUND 错误。
   */
  private async resolveSearchContext(
    target: ElementTarget,
    entry?: ElementMapEntry,
  ): Promise<Page | Frame> {
    // 1. target 显式 frameId
    if (target.frameId) {
      const frame = this.findFrame({ frameId: target.frameId });
      if (!frame) {
        throw new Error(`FRAME_NOT_FOUND: 找不到 frame "${target.frameId}"`);
      }
      return frame;
    }

    // 2. entry 中的 frame 信息
    if (entry?.frameId || entry?.frameUrl || entry?.frameName) {
      const frame = this.findFrame({
        frameId: entry.frameId,
        frameUrl: entry.frameUrl,
        frameName: entry.frameName,
      });
      if (!frame) {
        const hint = entry.frameId || entry.frameUrl || entry.frameName;
        throw new Error(`FRAME_NOT_FOUND: 找不到元素所在的 frame "${hint}"`);
      }
      return frame;
    }

    // 3. 当前活跃 frame
    if (this.activeFrame) {
      return this.activeFrame;
    }

    // 4. 默认主 frame
    return this.page;
  }

  /**
   * 在 page.frames() 中查找匹配的 Frame。
   *
   * 匹配规则（按优先级）：
   * - frameId: 通过保存的 url/name 关联查找（frameId 本身不是 Playwright 原生 ID）
   * - frameUrl: 精确匹配或正则匹配（若 frameUrl 是正则字符串）
   * - frameName: 精确匹配 frame.name()
   */
  private findFrame(hint: {
    frameId?: string;
    frameUrl?: string;
    frameName?: string;
  }): Frame | undefined {
    const frames = this.page.frames();
    const mainFrame = this.page.mainFrame();

    // 先尝试通过 URL 精确匹配
    if (hint.frameUrl) {
      const exact = frames.find((f) => f.url() === hint.frameUrl);
      if (exact && exact !== mainFrame) return exact;

      // 尝试正则匹配（兼容 switch_frame 的 frame_url_pattern）
      try {
        const regex = new RegExp(hint.frameUrl);
        const matched = frames.find((f) => regex.test(f.url()));
        if (matched && matched !== mainFrame) return matched;
      } catch {
        // 不是合法正则，忽略
      }
    }

    // 通过 name 匹配
    if (hint.frameName) {
      const matched = frames.find((f) => f.name() === hint.frameName);
      if (matched && matched !== mainFrame) return matched;
    }

    // 通过 frameId 推测匹配：frameId 形如 frame_0，可结合 frames 顺序辅助
    // 但 frameId 是我们自定义的，Playwright 并不持久化；最可靠的是用 url/name。
    if (hint.frameId && hint.frameId.startsWith('frame_')) {
      // 如果 frameUrl / frameName 都没提供，只能按子 frame 顺序做兜底
      const childFrames = frames.filter((f) => f !== mainFrame);
      const index = parseInt(hint.frameId.replace('frame_', ''), 10);
      if (!Number.isNaN(index) && index >= 0 && index < childFrames.length) {
        return childFrames[index];
      }
    }

    return undefined;
  }

  /**
   * 通过 element_id 解析 Locator
   *
   * 从当前 snapshot 的元素映射表中查找元素信息，
   * 按优先级使用定位信息（优先级从高到低）：
   *   1. role + name（ARIA 角色 + 名称，最稳定）
   *   2. selectorHint（CSS 选择器提示）
   *   3. xpathHint（XPath 提示）
   *   4. text（文本内容）
   *   5. bbox coordinate（包围盒坐标兜底，高风险）
   *
   * 如果元素包含 frame 信息，会在对应 iframe 中定位；找不到 frame 时返回 FRAME_NOT_FOUND。
   */
  private async resolveByElementId(target: ElementTarget, timeout: number): Promise<ResolveResult> {
    const warnings: string[] = [];
    const elementId = target.id || target.text;

    if (!elementId) {
      return {
        locator: null,
        strategyUsed: 'element_id',
        warnings: ['element_id 策略缺少 id 字段'],
        highRiskCoordinates: false,
      };
    }

    const entry = this.elementMap.get(elementId);
    if (!entry) {
      return {
        locator: null,
        strategyUsed: 'element_id',
        warnings: [`元素 ID "${elementId}" 不在当前 snapshot 映射表中`],
        highRiskCoordinates: false,
      };
    }

    // 确定搜索上下文（page 或 frame）
    let context: Page | Frame;
    try {
      context = await this.resolveSearchContext(target, entry);
      if (context !== this.page) {
        warnings.push(`在 iframe 中定位元素: ${(context as Frame).url()}`);
      }
    } catch (err) {
      const message = (err as Error).message;
      return {
        locator: null,
        strategyUsed: 'element_id',
        warnings: [message],
        highRiskCoordinates: false,
        detail: { elementId, entry, frameNotFound: true },
      };
    }

    let locator: Locator | null = null;

    // 优先级 1: 使用 role + name 组合（最稳定，不易因页面结构变化而失效）
    if (!locator && entry.role) {
      const roleOptions: { name?: string | RegExp; exact?: boolean } = {};
      if (entry.name) {
        roleOptions.name = entry.name;
        roleOptions.exact = true;
      }
      try {
        locator = context.getByRole(entry.role as any, roleOptions).first();
        const count = await locator.count();
        if (count > 0) {
          warnings.push(`使用 role 定位: ${entry.role}${entry.name ? ` + name: ${entry.name}` : ''}`);
        } else {
          warnings.push(`role 定位未匹配: ${entry.role}${entry.name ? ` + name: ${entry.name}` : ''}，尝试下一策略`);
          locator = null;
        }
      } catch {
        warnings.push(`role 定位失败: ${entry.role}，尝试下一策略`);
        locator = null;
      }
    }

    // 优先级 2: 使用元素记录中的 selectorHint（CSS 选择器提示）
    if (!locator && entry.selectorHint) {
      try {
        locator = context.locator(entry.selectorHint).first();
        const count = await locator.count();
        if (count > 0) {
          warnings.push(`使用 selectorHint: ${entry.selectorHint}`);
        } else {
          warnings.push(`selectorHint 未匹配: ${entry.selectorHint}，尝试下一策略`);
          locator = null;
        }
      } catch {
        warnings.push(`selectorHint 无效: ${entry.selectorHint}，尝试下一策略`);
        locator = null;
      }
    }

    // 优先级 3: 使用 xpathHint
    if (!locator && entry.xpathHint) {
      try {
        // xpathHint 以 // 开头，作为 XPath 选择器使用
        if (entry.xpathHint.startsWith('//')) {
          locator = context.locator(`xpath=${entry.xpathHint}`).first();
        } else {
          locator = context.locator(entry.xpathHint).first();
        }
        const count = await locator.count();
        if (count > 0) {
          warnings.push(`使用 xpathHint: ${entry.xpathHint}`);
        } else {
          warnings.push(`xpathHint 未匹配: ${entry.xpathHint}，尝试下一策略`);
          locator = null;
        }
      } catch {
        warnings.push(`xpathHint 无效: ${entry.xpathHint}，尝试下一策略`);
        locator = null;
      }
    }

    // 优先级 4: 使用精确 selector（向后兼容）
    if (!locator && entry.selector) {
      try {
        locator = context.locator(entry.selector).first();
        const count = await locator.count();
        if (count > 0) {
          warnings.push(`使用 selector: ${entry.selector}`);
        } else {
          warnings.push(`selector 未匹配: ${entry.selector}，尝试下一策略`);
          locator = null;
        }
      } catch {
        warnings.push(`selector 无效: ${entry.selector}，尝试下一策略`);
        locator = null;
      }
    }

    // 优先级 5: 使用文本定位
    if (!locator && (entry.text || entry.name)) {
      const textToUse = entry.text || entry.name;
      try {
        locator = context.getByText(textToUse!, { exact: true }).first();
        const count = await locator.count();
        if (count > 0) {
          warnings.push(`使用 text 定位: ${textToUse}`);
        } else {
          // 尝试模糊匹配
          locator = context.getByText(textToUse!, { exact: false }).first();
          const fuzzyCount = await locator.count();
          if (fuzzyCount > 0) {
            warnings.push(`使用 text 模糊定位: ${textToUse}`);
          } else {
            warnings.push(`text 定位未匹配: ${textToUse}，尝试下一策略`);
            locator = null;
          }
        }
      } catch {
        warnings.push(`text 定位失败: ${textToUse}，尝试下一策略`);
        locator = null;
      }
    }

    // 优先级 6: 使用 bbox coordinate 兜底（高风险坐标点击）
    if (!locator && entry.bbox) {
      const [x, y, w, h] = entry.bbox;
      const centerX = x + w / 2;
      const centerY = y + h / 2;
      warnings.push(`使用 bbox coordinate 兜底: (${centerX}, ${centerY})`);
      return {
        locator: null,
        strategyUsed: 'element_id',
        warnings,
        highRiskCoordinates: true,
        detail: { elementId, entry, x: centerX, y: centerY },
      };
    }

    if (locator) {
      locator = locator.first();
    }

    return {
      locator,
      strategyUsed: 'element_id',
      warnings,
      highRiskCoordinates: false,
      detail: { elementId, entry },
    };
  }

  /**
   * 通过 a11y_ref（如 @e12）解析 Locator
   * 从元素映射表中查找对应 ID 的元素
   */
  private async resolveByA11yRef(target: ElementTarget, timeout: number): Promise<ResolveResult> {
    const warnings: string[] = [];
    const refId = target.id;

    if (!refId) {
      return {
        locator: null,
        strategyUsed: 'a11y_ref',
        warnings: ['a11y_ref 策略缺少 id 字段'],
        highRiskCoordinates: false,
      };
    }

    // a11y_ref 格式为 @e12 或 @e_8f3a21，去掉前缀 @
    const elementId = refId.startsWith('@') ? refId.slice(1) : refId;
    const entry = this.elementMap.get(elementId);

    if (!entry) {
      return {
        locator: null,
        strategyUsed: 'a11y_ref',
        warnings: [`a11y_ref "${refId}" 未找到对应元素`],
        highRiskCoordinates: false,
      };
    }

    // 复用 element_id 的解析逻辑
    return await this.resolveByElementId({ kind: 'element_id', id: elementId }, timeout);
  }

  /**
   * 通过 ARIA role + name 解析 Locator
   * 使用 Playwright 的 getByRole API
   */
  private async resolveByRole(target: ElementTarget, timeout: number): Promise<ResolveResult> {
    const warnings: string[] = [];
    const role = target.role;

    if (!role) {
      return {
        locator: null,
        strategyUsed: 'role',
        warnings: ['role 策略缺少 role 字段'],
        highRiskCoordinates: false,
      };
    }

    let context: Page | Frame;
    try {
      context = await this.resolveSearchContext(target);
    } catch (err) {
      const message = (err as Error).message;
      return {
        locator: null,
        strategyUsed: 'role',
        warnings: [message],
        highRiskCoordinates: false,
        detail: { role, name: target.name, frameNotFound: true },
      };
    }

    const roleOptions: { name?: string | RegExp; exact?: boolean } = {};
    if (target.name) {
      roleOptions.name = target.name;
      roleOptions.exact = true;
    }

    const locator = context.getByRole(role as any, roleOptions);

    return {
      locator,
      strategyUsed: 'role',
      warnings,
      highRiskCoordinates: false,
      detail: { role, name: target.name },
    };
  }

  /**
   * 通过文本内容解析 Locator
   * 使用 Playwright 的 getByText API
   */
  private async resolveByText(target: ElementTarget, timeout: number): Promise<ResolveResult> {
    const warnings: string[] = [];
    const text = target.text;

    if (!text) {
      return {
        locator: null,
        strategyUsed: 'text',
        warnings: ['text 策略缺少 text 字段'],
        highRiskCoordinates: false,
      };
    }

    let context: Page | Frame;
    try {
      context = await this.resolveSearchContext(target);
    } catch (err) {
      const message = (err as Error).message;
      return {
        locator: null,
        strategyUsed: 'text',
        warnings: [message],
        highRiskCoordinates: false,
        detail: { text, frameNotFound: true },
      };
    }

    // 使用精确匹配优先，如未找到会自动回退到模糊匹配
    const locator = context.getByText(text, { exact: true });

    return {
      locator,
      strategyUsed: 'text',
      warnings,
      highRiskCoordinates: false,
      detail: { text },
    };
  }

  /**
   * 通过 CSS/XPath 选择器解析 Locator
   * 使用 Playwright 的 locator API
   */
  private async resolveBySelector(target: ElementTarget, timeout: number): Promise<ResolveResult> {
    const warnings: string[] = [];
    const selector = target.selector;

    if (!selector) {
      return {
        locator: null,
        strategyUsed: 'selector',
        warnings: ['selector 策略缺少 selector 字段'],
        highRiskCoordinates: false,
      };
    }

    let context: Page | Frame;
    try {
      context = await this.resolveSearchContext(target);
    } catch (err) {
      const message = (err as Error).message;
      return {
        locator: null,
        strategyUsed: 'selector',
        warnings: [message],
        highRiskCoordinates: false,
        detail: { selector, frameNotFound: true },
      };
    }

    // 支持 XPath 选择器（以 // 或 xpath= 开头）
    let finalSelector = selector;
    if (selector.startsWith('//')) {
      finalSelector = `xpath=${selector}`;
    }

    const locator = context.locator(finalSelector);

    return {
      locator,
      strategyUsed: 'selector',
      warnings,
      highRiskCoordinates: false,
      detail: { selector: finalSelector },
    };
  }

  /**
   * 使用坐标执行点击操作
   * 此方法直接操作 page.mouse，不通过 Locator
   * 标记为高风险操作
   */
  public async clickByCoordinate(x: number, y: number): Promise<void> {
    await this.page.mouse.click(x, y);
  }

  /**
   * 延迟辅助函数
   */
  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /**
   * 更新元素映射表（当 snapshot 刷新时调用）
   */
  public updateElementMap(
    elementMap: Map<string, ElementMapEntry> | Record<string, ElementMapEntry>,
  ): void {
    this.elementMap = this.normalizeElementMap(elementMap);
  }

  /**
   * 从元素列表构建映射表
   * 用于将 InteractiveElement[] 转换为 elementMap
   */
  public static buildElementMap(
    elements: Array<{
      id: string;
      internalIndex?: number;
      role: string;
      name?: string;
      text?: string;
      tag?: string;
      selectorHint?: string;
      xpathHint?: string;
      bbox: [number, number, number, number];
      visible?: boolean;
      enabled?: boolean;
      frameId?: string;
      frameUrl?: string;
      frameName?: string;
    }>,
  ): Map<string, ElementMapEntry> {
    const map = new Map<string, ElementMapEntry>();
    for (const el of elements) {
      map.set(el.id, {
        id: el.id,
        internalIndex: el.internalIndex,
        role: el.role,
        name: el.name,
        text: el.text,
        tag: el.tag,
        selectorHint: el.selectorHint,
        xpathHint: el.xpathHint,
        bbox: el.bbox,
        visible: el.visible,
        enabled: el.enabled,
        frameId: el.frameId,
        frameUrl: el.frameUrl,
        frameName: el.frameName,
      });
    }
    return map;
  }
}

export default LocatorResolver;
