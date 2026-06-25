/**
 * DomCompressor.ts
 * DOM 压缩器模块
 *
 * 功能：
 * - 遍历页面 DOM，只保留可交互元素
 * - 过滤掉不需要的节点：script, style, meta, 注释, 空白文本节点
 * - 识别可交互元素：a, button, input, select, textarea,
 *   有 onclick 属性的元素，有 role='button' 的元素等
 * - 可选按可见性过滤（只保留视口内元素）
 * - 返回压缩后的元素列表，包含标签名、属性、文本内容等信息
 *
 * 使用场景：
 * - ObservationBuilder 在生成 snapshot 时辅助识别页面元素
 * - 与 A11ySnapshotBuilder 互补，提供基于 DOM 的元素列表
 */

import type { Page } from 'playwright-core';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 压缩后的 DOM 元素接口
 * 包含元素的标签名、属性、文本内容和位置信息
 */
export interface CompressedElement {
  /** 元素标签名（小写） */
  tag: string;
  /** 元素唯一标识符（在压缩结果中的索引） */
  index: number;
  /** 元素文本内容（去空白） */
  text?: string;
  /** 元素属性集合 */
  attributes: Record<string, string>;
  /** 元素在页面中的包围盒（相对于视口） */
  bbox?: [number, number, number, number];
  /** 元素是否可见 */
  visible: boolean;
  /** 元素是否启用 */
  enabled: boolean;
  /** 子元素索引列表（构建父子关系） */
  children: number[];
}

/**
 * DOM 压缩选项
 */
export interface DomCompressionOptions {
  /** 是否只保留视口内的可见元素（默认 false） */
  viewportOnly?: boolean;
  /** 是否包含元素的包围盒信息（默认 true） */
  includeBoundingBox?: boolean;
  /** 是否包含禁用元素（默认 true） */
  includeDisabled?: boolean;
  /** 自定义可交互标签名列表（在默认列表基础上追加） */
  extraInteractiveTags?: string[];
  /** 自定义可交互 role 列表 */
  extraInteractiveRoles?: string[];
}

// =============================================================================
// DomCompressor 类
// =============================================================================

/**
 * DomCompressor - DOM 压缩器类
 *
 * 职责：
 * - 在页面上下执行 JavaScript，提取和压缩可交互元素
 * - 过滤掉不相关的 DOM 节点
 * - 计算元素包围盒和可见性
 * - 返回结构化的元素列表
 *
 * 实现方式：
 * - 使用 Playwright 的 page.evaluate() 在浏览器端执行压缩逻辑
 * - 压缩逻辑完全在浏览器端运行，减少数据传输
 */
export class DomCompressor {
  /**
   * 默认可交互的 HTML 标签名列表
   * 这些标签对应的元素通常可以接收用户交互
   */
  private static readonly INTERACTIVE_TAGS: ReadonlySet<string> = new Set([
    'a',        // 链接
    'button',   // 按钮
    'input',    // 输入框
    'select',   // 下拉选择
    'textarea', // 文本域
    'option',   // 选项
    'label',    // 标签（可点击关联控件）
  ]);

  /**
   * 默认可交互的 ARIA role 列表
   * 这些 role 表示元素具有交互性
   */
  private static readonly INTERACTIVE_ROLES: ReadonlySet<string> = new Set([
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
  ]);

  /**
   * 需要过滤掉的标签名列表
   * 这些标签的内容不参与交互，应当被忽略
   */
  private static readonly FILTERED_TAGS: ReadonlySet<string> = new Set([
    'script',
    'style',
    'meta',
    'link',
    'noscript',
    'template',
    'iframe',
    'object',
    'embed',
  ]);

  /**
   * 压缩页面 DOM，提取可交互元素
   *
   * 流程：
   * 1. 在页面上下执行压缩 JavaScript
   * 2. 遍历 DOM 树，识别可交互元素
   * 3. 过滤 script/style/meta 等无关节点
   * 4. 计算每个元素的包围盒和可见性
   * 5. 返回压缩后的元素列表
   *
   * @param page - Playwright Page 实例
   * @param options - 压缩选项
   * @returns CompressedElement 数组
   */
  async compress(
    page: Page,
    options: DomCompressionOptions = {}
  ): Promise<CompressedElement[]> {
    try {
      const {
        viewportOnly = false,
        includeBoundingBox = true,
        includeDisabled = true,
        extraInteractiveTags = [],
        extraInteractiveRoles = [],
      } = options;

      // 在浏览器端执行压缩逻辑
      const elements = await page.evaluate(
        (opts: {
          viewportOnly: boolean;
          includeBoundingBox: boolean;
          includeDisabled: boolean;
          extraInteractiveTags: string[];
          extraInteractiveRoles: string[];
          interactiveTags: string[];
          interactiveRoles: string[];
          filteredTags: string[];
        }) => {
          // === 浏览器端执行环境 ===

          const results: Array<{
            tag: string;
            index: number;
            text?: string;
            attributes: Record<string, string>;
            bbox?: [number, number, number, number];
            visible: boolean;
            enabled: boolean;
            children: number[];
          }> = [];

          const interactiveTagSet = new Set([
            ...opts.interactiveTags,
            ...opts.extraInteractiveTags,
          ]);
          const interactiveRoleSet = new Set([
            ...opts.interactiveRoles,
            ...opts.extraInteractiveRoles,
          ]);
          const filteredTagSet = new Set(opts.filteredTags);

          let elementIndex = 0;

          /**
           * 判断元素是否可交互
           */
          function isInteractive(el: Element): boolean {
            const tagName = el.tagName.toLowerCase();

            // 1. 检查标签名
            if (interactiveTagSet.has(tagName)) return true;

            // 2. 检查 onclick 属性
            if (el.hasAttribute('onclick')) return true;
            if ((el as HTMLElement).onclick != null) return true;

            // 3. 检查 role 属性
            const role = el.getAttribute('role');
            if (role && interactiveRoleSet.has(role.toLowerCase())) return true;

            // 4. 检查 contenteditable
            if (el.getAttribute('contenteditable') === 'true') return true;

            // 5. 检查 tabindex（非负值的 tabindex 表示元素可聚焦）
            const tabindex = el.getAttribute('tabindex');
            if (tabindex !== null && parseInt(tabindex, 10) >= 0) return true;

            // 6. 检查事件监听器（通过标记属性判断）
            // 注意：无法直接检测 addEventListener 添加的监听器
            // 但通过检查常见的事件属性可以覆盖大部分情况
            const eventAttrs = [
              'onclick', 'ondblclick', 'onmousedown', 'onmouseup',
              'onmouseenter', 'onmouseleave', 'onmouseover', 'onmouseout',
              'onkeydown', 'onkeyup', 'onkeypress', 'onfocus', 'onblur',
              'onchange', 'onsubmit', 'onreset', 'onselect', 'oninput',
            ];
            for (const attr of eventAttrs) {
              if (el.hasAttribute(attr)) return true;
            }

            return false;
          }

          /**
           * 判断元素是否应当被过滤
           */
          function shouldFilter(el: Element): boolean {
            const tagName = el.tagName.toLowerCase();

            // 过滤 script, style, meta 等标签
            if (filteredTagSet.has(tagName)) return true;

            // 过滤注释节点（在 TreeWalker 中不会遇到 Element 类型的注释）
            // 过滤 SVG 和 MATH 命名空间中的元素（除非它们是可交互的）
            if (el.namespaceURI?.includes('svg') && !isInteractive(el)) return true;

            return false;
          }

          /**
           * 判断元素是否在视口内
           */
          function isInViewport(rect: DOMRect): boolean {
            return (
              rect.top < window.innerHeight &&
              rect.bottom > 0 &&
              rect.left < window.innerWidth &&
              rect.right > 0
            );
          }

          /**
           * 提取元素属性
           */
          function extractAttributes(el: Element): Record<string, string> {
            const attrs: Record<string, string> = {};
            for (const attr of Array.from(el.attributes)) {
              // 排除过长属性值（防止数据膨胀）
              if (attr.value.length > 500) {
                attrs[attr.name] = attr.value.substring(0, 500) + '...';
              } else {
                attrs[attr.name] = attr.value;
              }
            }
            return attrs;
          }

          /**
           * 获取可见文本内容
           */
          function getVisibleText(el: Element): string | undefined {
            const text = el.textContent?.trim();
            // 过滤过长文本
            if (text && text.length > 200) {
              return text.substring(0, 200) + '...';
            }
            return text || undefined;
          }

          /**
           * 遍历 DOM 树提取可交互元素
           */
          function traverse(root: Element): void {
            // 使用 TreeWalker 高效遍历 DOM 树
            const walker = document.createTreeWalker(
              root,
              NodeFilter.SHOW_ELEMENT
            );

            let node: Node | null;
            while ((node = walker.nextNode())) {
              const el = node as Element;

              // 跳过应当被过滤的元素及其子树
              if (shouldFilter(el)) {
                continue;
              }

              // 只处理可交互元素
              if (!isInteractive(el)) {
                continue;
              }

              // 获取包围盒
              const rect = el.getBoundingClientRect();

              // 跳过不可见元素（宽高为 0）
              if (rect.width === 0 || rect.height === 0) {
                continue;
              }

              // 如果要求只保留视口内元素，进行过滤
              if (opts.viewportOnly && !isInViewport(rect)) {
                continue;
              }

              // 检查元素可见性
              const style = window.getComputedStyle(el);
              const visible =
                style.display !== 'none' &&
                style.visibility !== 'hidden' &&
                style.opacity !== '0';

              // 检查元素是否启用
              const htmlEl = el as HTMLElement;
              const enabled = !(
                htmlEl.hasAttribute?.('disabled') ||
                (htmlEl as HTMLInputElement).disabled === true
              );

              // 如果不包含禁用元素，跳过
              if (!opts.includeDisabled && !enabled) {
                continue;
              }

              const currentIndex = elementIndex++;

              const compressedEl: typeof results[0] = {
                tag: el.tagName.toLowerCase(),
                index: currentIndex,
                text: getVisibleText(el),
                attributes: extractAttributes(el),
                visible,
                enabled,
                children: [],
              };

              // 添加包围盒信息
              if (opts.includeBoundingBox) {
                compressedEl.bbox = [
                  Math.round(rect.x),
                  Math.round(rect.y),
                  Math.round(rect.width),
                  Math.round(rect.height),
                ];
              }

              results.push(compressedEl);
            }
          }

          // 从 body 开始遍历
          if (document.body) {
            traverse(document.body);
          }

          return results;
        },
        {
          viewportOnly,
          includeBoundingBox,
          includeDisabled,
          extraInteractiveTags,
          extraInteractiveRoles,
          interactiveTags: Array.from(DomCompressor.INTERACTIVE_TAGS),
          interactiveRoles: Array.from(DomCompressor.INTERACTIVE_ROLES),
          filteredTags: Array.from(DomCompressor.FILTERED_TAGS),
        }
      );

      return elements;
    } catch (error) {
      throw new Error(
        `DomCompressor.compress 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }

  /**
   * 快速获取可交互元素数量
   *
   * 比 compress() 更轻量的方法，只返回数量不返回详细信息。
   *
   * @param page - Playwright Page 实例
   * @returns 可交互元素数量
   */
  async countInteractiveElements(page: Page): Promise<number> {
    try {
      const count = await page.evaluate(() => {
        const interactiveTags = new Set([
          'a', 'button', 'input', 'select', 'textarea', 'option', 'label',
        ]);
        const interactiveRoles = new Set([
          'button', 'link', 'textbox', 'checkbox', 'radio', 'combobox',
        ]);

        const allElements = document.querySelectorAll('*');
        let count = 0;

        for (const el of Array.from(allElements)) {
          const tag = el.tagName.toLowerCase();

          // 过滤脚本和样式
          if (['script', 'style', 'meta', 'link', 'noscript'].includes(tag)) {
            continue;
          }

          // 检查是否可交互
          if (interactiveTags.has(tag)) {
            count++;
            continue;
          }

          if (el.hasAttribute('onclick')) {
            count++;
            continue;
          }

          const role = el.getAttribute('role');
          if (role && interactiveRoles.has(role.toLowerCase())) {
            count++;
            continue;
          }

          const tabindex = el.getAttribute('tabindex');
          if (tabindex !== null && parseInt(tabindex, 10) >= 0) {
            count++;
          }
        }

        return count;
      });

      return count;
    } catch (error) {
      throw new Error(
        `DomCompressor.countInteractiveElements 失败: ${
          error instanceof Error ? error.message : String(error)
        }`
      );
    }
  }
}

/**
 * 全局 DomCompressor 单例实例
 */
export const domCompressor = new DomCompressor();
