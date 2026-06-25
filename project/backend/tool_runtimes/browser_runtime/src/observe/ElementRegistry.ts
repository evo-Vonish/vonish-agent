/**
 * ElementRegistry.ts
 * 元素注册表模块
 *
 * 功能：
 * - 管理 snapshot -> elements 的映射关系
 * - 支持按 snapshotId + elementId 反查元素
 * - 提供元素定位提示（locator hints）
 * - 用于 element_id 反查和定位策略降级
 *
 * 设计原则：
 * - 每个 snapshot 有一个独立的元素映射表
 * - 元素 ID 使用稳定哈希格式（e_xxxxxx），可跨 snapshot 保持一致
 * - 支持自动清理过期 snapshot（可选）
 */

import type { InteractiveElement } from '../types';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 元素定位目标
 * 用于 LocatorResolver 的定位策略
 */
export interface ElementTarget {
  kind: 'element_id' | 'role' | 'text' | 'selector' | 'coordinate' | 'a11y_ref';
  id?: string;
  role?: string;
  name?: string;
  text?: string;
  selector?: string;
  x?: number;
  y?: number;
  /** iframe 标识（如 frame_0），用于在指定 iframe 中定位元素 */
  frameId?: string;
}

/**
 * 元素注册表配置
 */
export interface ElementRegistryOptions {
  /** 最大保留 snapshot 数量（默认 100） */
  maxSnapshots?: number;
  /** 是否启用自动清理（默认 true） */
  autoCleanup?: boolean;
}

// =============================================================================
// ElementRegistry 类
// =============================================================================

/**
 * ElementRegistry - 元素注册表类
 *
 * 职责：
 * - 注册 snapshot 的元素列表
 * - 按 snapshotId + elementId 反查元素
 * - 提供元素定位提示（locator hints）
 * - 管理 snapshot 生命周期（自动清理过期 snapshot）
 *
 * 使用方式：
 * ```typescript
 * const registry = new ElementRegistry();
 * registry.register('snap_123', elements);
 * const el = registry.lookup('snap_123', 'e_8f3a21');
 * const hints = registry.getLocatorHints('snap_123', 'e_8f3a21');
 * ```
 */
export class ElementRegistry {
  /** snapshotId -> (elementId -> InteractiveElement) 的映射 */
  private snapshots: Map<string, Map<string, InteractiveElement>>;
  /** snapshotId 访问顺序记录（用于 LRU 清理） */
  private accessOrder: string[];
  /** 最大保留 snapshot 数量 */
  private maxSnapshots: number;
  /** 是否启用自动清理 */
  private autoCleanup: boolean;

  /**
   * 创建 ElementRegistry 实例
   * @param options - 注册表配置（可选）
   */
  constructor(options?: ElementRegistryOptions) {
    this.snapshots = new Map();
    this.accessOrder = [];
    this.maxSnapshots = options?.maxSnapshots ?? 100;
    this.autoCleanup = options?.autoCleanup ?? true;
  }

  /**
   * 注册 snapshot 的元素列表
   *
   * 将元素列表注册到指定的 snapshot 下，建立 elementId -> element 的映射。
   * 如果 snapshot 已存在，会覆盖原有数据。
   *
   * @param snapshotId - 快照唯一 ID
   * @param elements - 交互元素列表
   */
  register(snapshotId: string, elements: InteractiveElement[]): void {
    if (!snapshotId) {
      throw new Error('snapshotId 不能为空');
    }

    const elementMap = new Map<string, InteractiveElement>();

    for (const el of elements) {
      // 以稳定 ID 为 key 注册
      elementMap.set(el.id, el);
    }

    this.snapshots.set(snapshotId, elementMap);

    // 更新访问顺序
    this.updateAccessOrder(snapshotId);

    // 自动清理
    if (this.autoCleanup) {
      this.cleanup();
    }
  }

  /**
   * 按 snapshotId + elementId 反查元素
   *
   * 从注册表中查找指定 snapshot 下的指定元素。
   *
   * @param snapshotId - 快照唯一 ID
   * @param elementId - 元素稳定 ID（如 e_8f3a21）
   * @returns 对应的 InteractiveElement，未找到返回 undefined
   */
  lookup(snapshotId: string, elementId: string): InteractiveElement | undefined {
    if (!snapshotId || !elementId) {
      return undefined;
    }

    this.updateAccessOrder(snapshotId);

    const elementMap = this.snapshots.get(snapshotId);
    if (!elementMap) {
      return undefined;
    }

    return elementMap.get(elementId);
  }

  /**
   * 获取元素的定位提示
   *
   * 根据元素信息生成一系列定位目标（ElementTarget），
   * 按优先级排列用于 LocatorResolver 的定位策略降级。
   *
   * 优先级：element_id -> role+name -> selectorHint -> text -> xpathHint -> bbox coordinate
   *
   * @param snapshotId - 快照唯一 ID
   * @param elementId - 元素稳定 ID（如 e_8f3a21）
   * @returns 定位目标数组，未找到返回空数组
   */
  getLocatorHints(snapshotId: string, elementId: string): ElementTarget[] {
    const el = this.lookup(snapshotId, elementId);
    if (!el) {
      return [];
    }

    const hints: ElementTarget[] = [];

    // 1. element_id（最高优先级）
    hints.push({
      kind: 'element_id',
      id: el.id,
    });

    // 2. role + name
    if (el.role) {
      hints.push({
        kind: 'role',
        role: el.role,
        name: el.name,
      });
    }

    // 3. selectorHint
    if (el.selectorHint) {
      hints.push({
        kind: 'selector',
        selector: el.selectorHint,
      });
    }

    // 4. text
    if (el.text || el.name) {
      hints.push({
        kind: 'text',
        text: el.text || el.name,
      });
    }

    // 5. xpathHint（作为 selector 策略传递）
    if (el.xpathHint) {
      hints.push({
        kind: 'selector',
        selector: el.xpathHint,
      });
    }

    // 6. bbox coordinate（最低优先级，兜底）
    if (el.bbox && el.bbox.length === 4) {
      const [x, y, w, h] = el.bbox;
      hints.push({
        kind: 'coordinate',
        x: x + w / 2, // 元素中心 X
        y: y + h / 2, // 元素中心 Y
      });
    }

    return hints;
  }

  /**
   * 获取指定 snapshot 的所有元素
   *
   * @param snapshotId - 快照唯一 ID
   * @returns 元素数组，未找到返回空数组
   */
  getElements(snapshotId: string): InteractiveElement[] {
    const elementMap = this.snapshots.get(snapshotId);
    if (!elementMap) {
      return [];
    }
    return Array.from(elementMap.values());
  }

  /**
   * 获取指定 snapshot 的元素数量
   *
   * @param snapshotId - 快照唯一 ID
   * @returns 元素数量
   */
  getElementCount(snapshotId: string): number {
    const elementMap = this.snapshots.get(snapshotId);
    return elementMap ? elementMap.size : 0;
  }

  /**
   * 检查指定 snapshot 是否已注册
   *
   * @param snapshotId - 快照唯一 ID
   * @returns true 如果 snapshot 已注册
   */
  hasSnapshot(snapshotId: string): boolean {
    return this.snapshots.has(snapshotId);
  }

  /**
   * 移除指定 snapshot
   *
   * @param snapshotId - 快照唯一 ID
   * @returns true 如果成功移除
   */
  removeSnapshot(snapshotId: string): boolean {
    const removed = this.snapshots.delete(snapshotId);
    if (removed) {
      this.accessOrder = this.accessOrder.filter((id) => id !== snapshotId);
    }
    return removed;
  }

  /**
   * 清空所有 snapshot
   */
  clear(): void {
    this.snapshots.clear();
    this.accessOrder = [];
  }

  /**
   * 获取已注册的 snapshot 数量
   */
  getSnapshotCount(): number {
    return this.snapshots.size;
  }

  /**
   * 获取所有 snapshot ID 列表
   */
  getSnapshotIds(): string[] {
    return Array.from(this.snapshots.keys());
  }

  /**
   * 更新访问顺序（LRU）
   * @param snapshotId - 被访问的 snapshot ID
   */
  private updateAccessOrder(snapshotId: string): void {
    this.accessOrder = this.accessOrder.filter((id) => id !== snapshotId);
    this.accessOrder.push(snapshotId);
  }

  /**
   * 自动清理过期 snapshot
   * 当 snapshot 数量超过 maxSnapshots 时，移除最久未访问的 snapshot
   */
  private cleanup(): void {
    while (this.snapshots.size > this.maxSnapshots) {
      const oldest = this.accessOrder.shift();
      if (oldest) {
        this.snapshots.delete(oldest);
      } else {
        break;
      }
    }
  }
}

/**
 * 全局 ElementRegistry 单例实例
 */
export const elementRegistry = new ElementRegistry();
