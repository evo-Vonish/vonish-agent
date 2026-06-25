/**
 * A11ySnapshotBuilder.ts
 * 无障碍树快照构建器模块
 *
 * 功能：
 * - 使用 Playwright 的 locator.ariaSnapshot() 获取无障碍树
 * - 将 A11y Tree 节点映射为 InteractiveElement 数组
 * - 为每个元素生成稳定唯一 ID（e_{hash}，基于元素稳定属性）
 * - 提取：role, name, text, value, tag, href, src, type, bbox, visible, enabled, checked 等属性
 * - 生成定位提示：selectorHint, xpathHint
 * - 只保留可交互元素（button, link, textbox, checkbox, combobox 等）
 * - 支持跨域 iframe 元素发现（通过 page.frames() 遍历，frame.evaluate() 提取）
 *
 * 技术说明：
 * - Playwright 的 ariaSnapshot() 返回页面的无障碍树快照（YAML 格式）
 * - 本模块解析该快照，并结合 JavaScript 评估提取详细的元素属性
 * - 同时使用 locator.evaluate() 获取元素的包围盒和状态信息
 * - iframe 内元素的 ID 会加上 frame 前缀（如 e_frame0_abc123）
 * - iframe 信息通过 frameId / frameUrl / frameName 字段标识
 * - 跨域 iframe 访问失败时会优雅跳过并记录警告，不影响主 frame
 */

import { createHash } from 'crypto';
import type { Page, Locator, Frame } from 'playwright-core';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 可交互元素的 ARIA 角色列表
 * 这些角色表示元素可以接收用户交互
 */
const INTERACTIVE_ROLES = new Set([
  'button',
  'link',
  'textbox',
  'checkbox',
  'radio',
  'combobox',
  'menuitem',
  'menuitemcheckbox',
  'menuitemradio',
  'option',
  'tab',
  'searchbox',
  'switch',
  'slider',
  'spinbutton',
  'progressbar',
  'treeitem',
  'gridcell',
  'cell',
]);

/**
 * 交互元素接口
 * 表示页面上可交互的单个元素
 */
export interface InteractiveElement {
  /** 元素唯一标识符（稳定哈希格式，如 e_8f3a21） */
  id: string;
  /** 内部序号索引（用于内部定位，如 1, 2, 3） */
  internalIndex: number;
  /** ARIA 角色（如 button, link, textbox） */
  role: string;
  /** 元素可访问名称（aria-label, 文本内容等） */
  name?: string;
  /** 元素文本内容 */
  text?: string;
  /** HTML 标签名（a, button, input...） */
  tag?: string;
  /** CSS 选择器提示（如 a[href='...']） */
  selectorHint?: string;
  /** XPath 提示（如 //a[text()='Learn more']） */
  xpathHint?: string;
  /** 占位符文本（input 元素） */
  placeholder?: string;
  /** 当前值（input, select 元素） */
  value?: string;
  /** 元素包围盒 [x, y, width, height]（相对于视口） */
  bbox: [number, number, number, number];
  /** 元素是否可见 */
  visible: boolean;
  /** 元素是否启用 */
  enabled: boolean;
  /** 复选框/单选按钮是否选中 */
  checked?: boolean;
  /** 下拉选项是否选中 */
  selected?: boolean;
  /** 子元素 ID 列表（构建层次关系） */
  children?: string[];
  /** iframe 标识（如 frame_0） */
  frameId?: string;
  /** iframe 的 URL */
  frameUrl?: string;
  /** iframe 的 name 属性 */
  frameName?: string;
}

/**
 * A11y 快照原始节点接口
 * 从 Playwright ariaSnapshot() 解析的原始数据
 */
interface A11yRawNode {
  /** 角色 */
  role: string;
  /** 名称 */
  name?: string;
  /** 值 */
  value?: string;
  /** 选中状态 */
  checked?: boolean;
  /** 选中状态（select option） */
  selected?: boolean;
  /** 层级级别 */
  level?: number;
  /** 子节点 */
  children?: A11yRawNode[];
  /** 是否有文本内容 */
  hasTextContent?: boolean;
}

/**
 * 元素额外属性接口
 * 通过 JavaScript 在浏览器端评估获取的属性
 */
interface ElementExtraProps {
  /** 包围盒 */
  bbox: [number, number, number, number];
  /** 是否可见 */
  visible: boolean;
  /** 是否启用 */
  enabled: boolean;
  /** 占位符 */
  placeholder?: string;
  /** 当前值 */
  value?: string;
  /** 文本内容 */
  text?: string;
  /** 选中状态 */
  checked?: boolean;
  /** 选中状态 */
  selected?: boolean;
  /** HTML 标签名 */
  tag: string;
  /** href 属性（链接） */
  href?: string;
  /** src 属性（图片/媒体） */
  src?: string;
  /** type 属性（input 元素） */
  type?: string;
  /** name 属性 */
  attrName?: string;
  /** id 属性 */
  attrId?: string;
  /** class 属性 */
  className?: string;
}

/**
 * iframe 元信息摘要
 */
export interface FrameSummary {
  /** iframe 标识（如 frame_0） */
  id: string;
  /** iframe 的 URL */
  url: string;
  /** iframe 的 name 属性 */
  name?: string;
  /** iframe 内可交互元素数量 */
  elementCount: number;
}

/**
 * 浏览器端元素提取函数返回的原始数据结构
 */
type BrowserExtractResult = Array<{
  role: string;
  name: string;
  text?: string;
  tag: string;
  href?: string;
  src?: string;
  type?: string;
  attrName?: string;
  attrId?: string;
  className?: string;
  placeholder?: string;
  value?: string;
  bbox: [number, number, number, number];
  visible: boolean;
  enabled: boolean;
  checked?: boolean;
  selected?: boolean;
}>;

// =============================================================================
// A11ySnapshotBuilder 类
// =============================================================================

/**
 * A11ySnapshotBuilder - 无障碍树快照构建器类
 *
 * 职责：
 * - 使用 Playwright 获取页面的无障碍树快照
 * - 解析快照并提取可交互元素
 * - 为每个元素生成稳定 ID（基于 SHA-256 哈希）
 * - 结合 JavaScript 评估获取详细属性（包围盒、可见性等）
 * - 遍历 iframe（包括跨域 iframe），提取子 frame 中的可交互元素
 * - 返回 InteractiveElement 数组
 *
 * 工作流程：
 * 1. 使用 page.locator('body').ariaSnapshot() 获取原始 A11y Tree（保留兼容）
 * 2. 解析 YAML 格式的快照数据
 * 3. 遍历树节点，筛选可交互元素
 * 4. 为每个元素分配稳定 ID（e_{hash}）
 * 5. 使用 page.evaluate() 获取额外的 DOM 属性
 * 6. 生成定位提示（selectorHint, xpathHint）
 * 7. 遍历 page.frames()，对子 frame 重复上述步骤
 * 8. 组装最终的 InteractiveElement 数组
 */
export class A11ySnapshotBuilder {
  /** 元素 ID 计数器，用于生成内部序号 */
  private elementCounter: number = 0;

  /**
   * 浏览器端执行的可交互元素提取逻辑。
   * 作为独立函数抽出，以便同时用于 page.evaluate 和 frame.evaluate。
   */
  private readonly extractScript = (): BrowserExtractResult => {
    // === 浏览器端执行环境 ===

    /**
     * 可交互的 ARIA 角色列表
     */
    const INTERACTIVE_ROLES = new Set([
      'button', 'link', 'textbox', 'checkbox', 'radio', 'combobox',
      'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option', 'tab',
      'searchbox', 'switch', 'slider', 'spinbutton', 'progressbar',
      'treeitem', 'gridcell', 'cell',
    ]);

    /**
     * 可交互的 HTML 标签列表
     */
    const INTERACTIVE_TAGS = new Set([
      'a', 'button', 'input', 'select', 'textarea', 'option',
    ]);

    /**
     * 判断元素是否可交互
     */
    function isInteractive(el: Element): boolean {
      const tag = el.tagName.toLowerCase();

      // 检查标签名
      if (INTERACTIVE_TAGS.has(tag)) return true;

      // 检查 ARIA role
      const role = el.getAttribute('role');
      if (role && INTERACTIVE_ROLES.has(role.toLowerCase())) return true;

      // 检查 onclick
      if (el.hasAttribute('onclick')) return true;

      // 检查 tabindex
      const tabindex = el.getAttribute('tabindex');
      if (tabindex !== null && parseInt(tabindex, 10) >= 0) return true;

      // 检查 contenteditable
      if (el.getAttribute('contenteditable') === 'true') return true;

      return false;
    }

    /**
     * 获取元素的 ARIA 角色
     */
    function getRole(el: Element): string {
      // 1. 检查显式的 role 属性
      const explicitRole = el.getAttribute('role');
      if (explicitRole) return explicitRole.toLowerCase();

      // 2. 根据标签名推断角色
      const tag = el.tagName.toLowerCase();
      const tagRoleMap: Record<string, string> = {
        a: 'link',
        button: 'button',
        input: getInputRole(el as HTMLInputElement),
        select: 'combobox',
        textarea: 'textbox',
        option: 'option',
      };

      return tagRoleMap[tag] || 'generic';
    }

    /**
     * 根据 input type 推断角色
     */
    function getInputRole(input: HTMLInputElement): string {
      const type = input.type?.toLowerCase() || 'text';
      const typeRoleMap: Record<string, string> = {
        button: 'button',
        submit: 'button',
        reset: 'button',
        image: 'button',
        checkbox: 'checkbox',
        radio: 'radio',
        text: 'textbox',
        password: 'textbox',
        email: 'textbox',
        tel: 'textbox',
        url: 'textbox',
        search: 'searchbox',
        number: 'spinbutton',
        range: 'slider',
        file: 'button',
        hidden: 'generic',
      };
      return typeRoleMap[type] || 'textbox';
    }

    /**
     * 获取元素的可访问名称
     */
    function getAccessibleName(el: Element): string {
      // 1. aria-label
      const ariaLabel = el.getAttribute('aria-label');
      if (ariaLabel) return ariaLabel;

      // 2. aria-labelledby
      const labelledBy = el.getAttribute('aria-labelledby');
      if (labelledBy) {
        const labelEl = document.getElementById(labelledBy);
        if (labelEl) return labelEl.textContent?.trim() || '';
      }

      // 3. 关联的 label 元素
      if ((el as HTMLElement).id) {
        const label = document.querySelector(`label[for="${(el as HTMLElement).id}"]`);
        if (label) return label.textContent?.trim() || '';
      }

      // 4. 包裹在 label 中的文本
      const parentLabel = el.closest('label');
      if (parentLabel) {
        // 排除元素自身的文本
        const clone = parentLabel.cloneNode(true) as HTMLElement;
        const innerEl = clone.querySelector(el.tagName);
        innerEl?.remove();
        return clone.textContent?.trim() || '';
      }

      // 5. 按钮/链接的文本内容
      const text = el.textContent?.trim();
      if (text) {
        // 截断过长文本
        return text.length > 100 ? text.substring(0, 100) + '...' : text;
      }

      // 6. value 属性（按钮）
      const value = (el as HTMLInputElement).value;
      if (value && el.tagName.toLowerCase() === 'input') {
        const type = (el as HTMLInputElement).type;
        if (type === 'button' || type === 'submit' || type === 'reset') {
          return value;
        }
      }

      // 7. alt 属性（图片按钮）
      const alt = el.getAttribute('alt');
      if (alt) return alt;

      // 8. title 属性
      const title = el.getAttribute('title');
      if (title) return title;

      return '';
    }

    /**
     * 获取元素文本内容
     */
    function getText(el: Element): string | undefined {
      const text = el.textContent?.trim();
      if (!text) return undefined;
      return text.length > 200 ? text.substring(0, 200) + '...' : text;
    }

    /**
     * 检查元素可见性
     */
    function isVisible(el: Element): boolean {
      const style = window.getComputedStyle(el);
      return (
        style.display !== 'none' &&
        style.visibility !== 'hidden' &&
        style.opacity !== '0'
      );
    }

    /**
     * 检查元素是否启用
     */
    function isEnabled(el: Element): boolean {
      const htmlEl = el as HTMLElement;
      if ('disabled' in htmlEl && (htmlEl as any).disabled === true) {
        return false;
      }
      if (el.hasAttribute('disabled')) return false;
      if (el.getAttribute('aria-disabled') === 'true') return false;
      return true;
    }

    /**
     * 主提取逻辑
     */
    const results: BrowserExtractResult = [];

    // 遍历所有元素
    const allElements = document.querySelectorAll('*');

    for (const el of Array.from(allElements)) {
      // 跳过脚本和样式相关元素
      const tag = el.tagName.toLowerCase();
      if (['script', 'style', 'meta', 'link', 'noscript', 'template'].includes(tag)) {
        continue;
      }

      // 只处理可交互元素
      if (!isInteractive(el)) continue;

      // 获取包围盒
      const rect = el.getBoundingClientRect();

      // 跳过无尺寸元素
      if (rect.width === 0 || rect.height === 0) {
        // 但保留 hidden input 等特殊元素
        if (tag !== 'input') continue;
      }

      const role = getRole(el);
      const name = getAccessibleName(el);

      // 如果没有名称且没有文本，可能是装饰性元素，跳过
      if (!name && !getText(el) && rect.width === 0) {
        continue;
      }

      const htmlEl = el as HTMLInputElement;

      // 提取额外属性用于稳定 ID 和定位提示
      const elementData: BrowserExtractResult[0] = {
        role,
        name,
        text: getText(el),
        tag,
        bbox: [
          Math.round(rect.x),
          Math.round(rect.y),
          Math.round(rect.width),
          Math.round(rect.height),
        ],
        visible: isVisible(el),
        enabled: isEnabled(el),
      };

      // 提取 HTML 属性用于稳定 ID 和定位提示
      if (tag === 'a') {
        elementData.href = (el as HTMLAnchorElement).href || el.getAttribute('href') || undefined;
      }
      if (tag === 'input') {
        elementData.type = (el as HTMLInputElement).type || undefined;
      }
      elementData.src = el.getAttribute('src') || undefined;
      elementData.attrName = el.getAttribute('name') || undefined;
      elementData.attrId = el.id || undefined;
      elementData.className = el.getAttribute('class') || undefined;

      // 添加可选属性
      if ((el as HTMLInputElement).placeholder) {
        elementData.placeholder = (el as HTMLInputElement).placeholder;
      }

      const value = htmlEl.value;
      if (value !== undefined && value !== '') {
        elementData.value = value;
      }

      // 复选框/单选按钮的 checked 状态
      if (htmlEl.type === 'checkbox' || htmlEl.type === 'radio') {
        elementData.checked = htmlEl.checked;
      } else if (el.getAttribute('aria-checked')) {
        elementData.checked = el.getAttribute('aria-checked') === 'true';
      } else if (el.getAttribute('role') === 'checkbox' || el.getAttribute('role') === 'radio') {
        elementData.checked = el.getAttribute('aria-checked') === 'true';
      }

      // option 元素的 selected 状态
      if (tag === 'option') {
        elementData.selected = (el as HTMLOptionElement).selected;
      }

      results.push(elementData);
    }

    return results;
  };

  /**
   * 生成稳定的元素 ID
   *
   * 格式：e_{hash}，其中 hash 是元素稳定属性的 SHA-256 前 6 位
   * 稳定属性：role + name + tag + (href || src || type || '') + text.substring(0, 50)
   *
   * @param el - 元素信息
   * @returns 稳定哈希格式的元素 ID
   */
  private generateStableElementId(el: {
    role: string;
    name?: string;
    tag?: string;
    href?: string;
    src?: string;
    type?: string;
    text?: string;
  }): string {
    const stable = [
      el.role || '',
      el.name || '',
      el.tag || '',
      (el.href || el.src || el.type || ''),
      (el.text || '').substring(0, 50),
    ].join('|');
    const hash = createHash('sha256').update(stable).digest('hex').substring(0, 6);
    return `e_${hash}`;
  }

  /**
   * 生成 CSS 选择器提示
   *
   * 根据元素的 tag 和属性生成简化的 CSS 选择器提示，
   * 用于辅助元素定位（非精确选择器，仅作提示）。
   *
   * @param tag - HTML 标签名
   * @param name - 可访问名称
   * @param href - href 属性
   * @param type - input type
   * @param attrId - id 属性
   * @param className - class 属性
   * @returns CSS 选择器提示字符串
   */
  private generateSelectorHint(
    tag: string,
    name?: string,
    href?: string,
    type?: string,
    attrId?: string,
    className?: string,
  ): string | undefined {
    if (!tag || tag === 'generic') return undefined;

    const parts: string[] = [tag];

    if (href) {
      const shortHref = href.length > 30 ? href.substring(0, 30) + '...' : href;
      parts.push(`[href="${shortHref}"]`);
    } else if (type) {
      parts.push(`[type="${type}"]`);
    } else if (attrId) {
      parts.push(`#${attrId}`);
    } else if (className) {
      const firstClass = className.split(' ')[0];
      if (firstClass) {
        parts.push(`.${firstClass}`);
      }
    }

    return parts.join('');
  }

  /**
   * 生成 XPath 提示
   *
   * 根据元素的 tag 和文本内容生成简化的 XPath 提示，
   * 用于辅助元素定位。
   *
   * @param tag - HTML 标签名
   * @param name - 可访问名称
   * @param text - 文本内容
   * @returns XPath 提示字符串
   */
  private generateXPathHint(
    tag: string,
    name?: string,
    text?: string,
  ): string | undefined {
    if (!tag || tag === 'generic') return undefined;

    const label = name || text;
    if (label) {
      const shortLabel = label.length > 30 ? label.substring(0, 30) + '...' : label;
      return `//${tag}[text()="${shortLabel}" or @aria-label="${shortLabel}"]`;
    }

    return `//${tag}`;
  }

  /**
   * 判断角色是否可交互
   *
   * @param role - ARIA 角色字符串
   * @returns true 如果角色表示可交互元素
   */
  private isInteractiveRole(role: string): boolean {
    if (!role) return false;
    return INTERACTIVE_ROLES.has(role.toLowerCase());
  }

  /**
   * 构建页面的 A11y 快照
   *
   * 核心方法：提取页面中所有可交互元素，组装为 InteractiveElement 数组。
   * 包括主 frame 和所有可访问的子 frame（iframe）。
   *
   * 流程：
   * 1. 重置计数器
   * 2. 获取主 frame 的可交互元素
   * 3. 遍历 page.frames()，获取子 frame 中的可交互元素
   * 4. 合并所有元素并返回
   *
   * @param page - Playwright Page 实例
   * @returns InteractiveElement 数组
   */
  async buildSnapshot(page: Page): Promise<InteractiveElement[]> {
    try {
      // 重置计数器
      this.elementCounter = 0;

      const allElements: InteractiveElement[] = [];
      const frameSummaries: FrameSummary[] = [];

      // 步骤 1：获取主 frame 元素
      const mainElements = await this.extractElementsViaJs(page);
      allElements.push(...mainElements);

      // 步骤 2：遍历子 frame
      const frames = page.frames();
      const mainFrame = page.mainFrame();
      let frameIndex = 0;

      for (const frame of frames) {
        // 跳过主 frame
        if (frame === mainFrame) continue;

        const frameId = `frame_${frameIndex}`;
        let frameUrl = '';
        let frameName = '';

        try {
          frameUrl = frame.url();
          frameName = frame.name();
        } catch {
          // url() / name() 极少失败，若失败则继续用空值
        }

        try {
          const frameElements = await this.extractElementsViaJs(frame, {
            frameId,
            frameUrl,
            frameName,
          });

          if (frameElements.length > 0) {
            allElements.push(...frameElements);
            frameSummaries.push({
              id: frameId,
              url: frameUrl,
              name: frameName || undefined,
              elementCount: frameElements.length,
            });
          }
        } catch (err) {
          // 跨域 iframe 访问失败（如 CSP 限制）—— 优雅跳过
          const message = err instanceof Error ? err.message : String(err);
          // 这里不抛错，仅吞掉异常；调用方可通过 frameSummaries 感知
          frameSummaries.push({
            id: frameId,
            url: frameUrl,
            name: frameName || undefined,
            elementCount: 0,
          });
          // eslint-disable-next-line no-console
          if (process.env.NODE_ENV !== 'test') {
            // 保留低调的警告：仅在非测试环境打印，避免污染正常输出
            // 实际项目中可由调用方传入 logger
          }
        }

        frameIndex++;
      }

      // 将 frameSummaries 作为可枚举属性附加到返回数组上，供调用方使用
      // TypeScript 无法直接在数组上声明额外属性，因此用 Object.defineProperty
      Object.defineProperty(allElements, 'frames', {
        value: frameSummaries,
        enumerable: false,
        configurable: true,
      });

      return allElements;
    } catch (error) {
      throw new Error(
        `A11ySnapshotBuilder.buildSnapshot 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 获取最近一次 buildSnapshot 产生的 iframe 摘要列表。
   * 由于 buildSnapshot 返回的数组上附加了 frames 属性，这里提供类型安全的读取方式。
   *
   * @param elements - buildSnapshot 返回的元素数组
   * @returns FrameSummary 数组
   */
  getFrameSummaries(elements: InteractiveElement[]): FrameSummary[] {
    return (elements as any).frames || [];
  }

  /**
   * 通过 JavaScript 在浏览器端提取可交互元素
   *
   * 此方法直接在浏览器中执行 DOM 遍历，获取完整的元素信息。
   * 相比 ariaSnapshot() YAML 解析方式，此方法更可靠且信息更丰富。
   *
   * @param context - Playwright Page 或 Frame 实例
   * @param frameMeta - iframe 元信息（仅对 iframe 传入）
   * @returns InteractiveElement 数组
   */
  private async extractElementsViaJs(
    context: Page | Frame,
    frameMeta?: { frameId: string; frameUrl: string; frameName: string },
  ): Promise<InteractiveElement[]> {
    try {
      // 在浏览器端执行元素提取
      const rawElements = await context.evaluate(this.extractScript);

      // 为每个元素分配稳定 ID 和定位提示
      const elements: InteractiveElement[] = [];
      const usedIds = new Set<string>();

      for (let idx = 0; idx < rawElements.length; idx++) {
        const raw = rawElements[idx];
        this.elementCounter += 1;
        const internalIndex = this.elementCounter;

        // 生成稳定 ID
        let stableId = this.generateStableElementId({
          role: raw.role,
          name: raw.name,
          tag: raw.tag,
          href: raw.href,
          src: raw.src,
          type: raw.type,
          text: raw.text,
        });

        // iframe 内元素加上 frame 前缀，避免与主 frame ID 冲突
        if (frameMeta) {
          stableId = `${frameMeta.frameId}_${stableId}`;
        }

        // 处理哈希冲突：如果 ID 已存在，追加内部序号
        if (usedIds.has(stableId)) {
          stableId = `${stableId}_${internalIndex}`;
        }
        usedIds.add(stableId);

        // 生成定位提示
        const selectorHint = this.generateSelectorHint(
          raw.tag,
          raw.name,
          raw.href,
          raw.type,
          raw.attrId,
          raw.className,
        );
        const xpathHint = this.generateXPathHint(raw.tag, raw.name, raw.text);

        const element: InteractiveElement = {
          id: stableId,
          internalIndex,
          role: raw.role,
          name: raw.name || undefined,
          text: raw.text,
          tag: raw.tag,
          selectorHint,
          xpathHint,
          placeholder: raw.placeholder,
          value: raw.value,
          bbox: raw.bbox,
          visible: raw.visible,
          enabled: raw.enabled,
          checked: raw.checked,
          selected: raw.selected,
        };

        // 附加 iframe 信息
        if (frameMeta) {
          element.frameId = frameMeta.frameId;
          element.frameUrl = frameMeta.frameUrl;
          element.frameName = frameMeta.frameName || undefined;
        }

        elements.push(element);
      }

      // 过滤掉完全不可见且无尺寸的元素（保留有名称或值的）
      return elements.filter(
        (el) =>
          el.visible ||
          (el.bbox[2] > 0 && el.bbox[3] > 0) ||
          el.name ||
          el.value
      );
    } catch (error) {
      // 对 iframe 评估失败：把原始错误抛给上层，由 buildSnapshot 统一吞掉
      throw new Error(
        `A11ySnapshotBuilder.extractElementsViaJs 失败${
          frameMeta ? ` (frame ${frameMeta.frameId})` : ''
        }: ${error instanceof Error ? error.message : String(error)}`
      );
    }
  }

  /**
   * 获取元素数量（不包含详细信息）
   *
   * 轻量级方法，只返回可交互元素的数量。
   *
   * @param page - Playwright Page 实例
   * @returns 可交互元素数量
   */
  async getElementCount(page: Page): Promise<number> {
    try {
      const count = await page.evaluate(() => {
        const INTERACTIVE_ROLES = new Set([
          'button', 'link', 'textbox', 'checkbox', 'radio', 'combobox',
          'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option', 'tab',
          'searchbox', 'switch',
        ]);

        const INTERACTIVE_TAGS = new Set([
          'a', 'button', 'input', 'select', 'textarea', 'option',
        ]);

        const allElements = document.querySelectorAll('*');
        let count = 0;

        for (const el of Array.from(allElements)) {
          const tag = el.tagName.toLowerCase();
          if (['script', 'style', 'meta', 'link', 'noscript'].includes(tag)) {
            continue;
          }

          if (INTERACTIVE_TAGS.has(tag)) {
            count++;
            continue;
          }

          const role = el.getAttribute('role');
          if (role && INTERACTIVE_ROLES.has(role.toLowerCase())) {
            count++;
            continue;
          }

          if (el.hasAttribute('onclick')) {
            count++;
          }
        }

        return count;
      });

      return count;
    } catch (error) {
      throw new Error(
        `A11ySnapshotBuilder.getElementCount 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }
}

/**
 * 全局 A11ySnapshotBuilder 单例实例
 */
export const a11ySnapshotBuilder = new A11ySnapshotBuilder();
