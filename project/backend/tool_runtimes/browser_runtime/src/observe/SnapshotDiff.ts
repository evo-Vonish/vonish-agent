/**
 * SnapshotDiff.ts
 * 快照差异比较模块
 *
 * 功能：
 * - 比较两个 BrowserSnapshot，计算元素级别的差异
 * - 返回 added / removed / modified 的元素列表
 * - 使用 element id（e1, e2, e3...）进行元素匹配
 * - 基于 domHash/a11yHash 的快速比较：如果哈希相同，直接返回空 diff
 * - 提供属性级别的变更详情（old / new 值）
 *
 * 算法说明：
 * 1. 快速路径：如果 domHash 和 a11yHash 都相同，说明页面未变化，返回空数组
 * 2. 构建元素映射：将两个 snapshot 的元素列表转为 Map<id, element>
 * 3. 检测新增元素：在 current 中但不在 previous 中的元素
 * 4. 检测删除元素：在 previous 中但不在 current 中的元素
 * 5. 检测修改元素：id 相同但属性有变化的元素
 */

import type { BrowserSnapshot, InteractiveElement } from '../types';

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 差异操作类型
 * - 'added': 新添加的元素
 * - 'removed': 被删除的元素
 * - 'modified': 属性被修改的元素
 */
export type DiffOp = 'added' | 'removed' | 'modified';

/**
 * 单个元素的差异记录
 */
export interface SnapshotDiffEntry {
  /** 差异操作类型 */
  op: DiffOp;
  /** 元素唯一标识符（如 e1, e2） */
  id: string;
  /** 元素角色（仅 added/modified 时有值） */
  role?: string;
  /** 元素名称（仅 added/modified 时有值） */
  name?: string;
  /** 属性级别的变更详情（仅 modified 时有值） */
  changes?: Record<string, { old: unknown; new: unknown }>;
}

/**
 * 差异比较结果
 */
export interface DiffResult {
  /** 是否发生变化 */
  hasChanges: boolean;
  /** 差异条目列表 */
  diffs: SnapshotDiffEntry[];
  /** 新增元素数量 */
  addedCount: number;
  /** 删除元素数量 */
  removedCount: number;
  /** 修改元素数量 */
  modifiedCount: number;
}

// =============================================================================
// SnapshotDiff 类
// =============================================================================

/**
 * SnapshotDiff - 浏览器快照差异比较类
 *
 * 职责：
 * - 比较两个 BrowserSnapshot 对象的差异
 * - 检测元素的增删改变化
 * - 提供属性级别的变更详情
 * - 基于哈希的快速比较优化
 *
 * 使用场景：
 * - ObservationBuilder 在生成 snapshot 时对比上一次结果
 * - 前端展示页面变化
 * - 调试和追踪页面状态变迁
 */
export class SnapshotDiff {
  /**
   * 参与比较的属性列表
   * 只有这些属性的变化会被检测为 "修改"
   */
  private static readonly COMPARE_PROPS: Array<keyof InteractiveElement> = [
    'role',
    'name',
    'text',
    'placeholder',
    'value',
    'bbox',
    'visible',
    'enabled',
    'checked',
    'selected',
  ];

  /**
   * 比较两个 BrowserSnapshot，返回差异结果
   *
   * 比较流程：
   * 1. 快速路径检查：如果 domHash 和 a11yHash 相同，返回空结果
   * 2. 构建元素映射表（Map<id, element>）
   * 3. 检测新增、删除、修改的元素
   * 4. 汇总统计信息
   *
   * @param previous - 上一次快照（可为 null，表示首次）
   * @param current - 当前快照
   * @returns DiffResult 包含差异列表和统计信息
   */
  static compare(
    previous: BrowserSnapshot | null,
    current: BrowserSnapshot
  ): DiffResult {
    try {
      // ===== 步骤 1：快速路径 =====
      // 如果 previous 为 null（首次快照），所有元素都是新增的
      if (!previous) {
        const diffs: SnapshotDiffEntry[] = current.elements.map((el) => ({
          op: 'added' as const,
          id: el.id,
          role: el.role,
          name: el.name,
        }));
        return {
          hasChanges: diffs.length > 0,
          diffs,
          addedCount: diffs.length,
          removedCount: 0,
          modifiedCount: 0,
        };
      }

      // 如果两个哈希都相同，页面完全未变化
      if (
        previous.domHash === current.domHash &&
        previous.a11yHash === current.a11yHash
      ) {
        return {
          hasChanges: false,
          diffs: [],
          addedCount: 0,
          removedCount: 0,
          modifiedCount: 0,
        };
      }

      // ===== 步骤 2：构建元素映射表 =====
      const prevMap = this.buildElementMap(previous.elements);
      const currMap = this.buildElementMap(current.elements);

      const diffs: SnapshotDiffEntry[] = [];

      // ===== 步骤 3a：检测新增元素 =====
      // 在 current 中存在但在 previous 中不存在的元素
      for (const [id, currEl] of currMap.entries()) {
        if (!prevMap.has(id)) {
          diffs.push({
            op: 'added',
            id,
            role: currEl.role,
            name: currEl.name,
          });
        }
      }

      // ===== 步骤 3b：检测删除元素 =====
      // 在 previous 中存在但在 current 中不存在的元素
      for (const [id, prevEl] of prevMap.entries()) {
        if (!currMap.has(id)) {
          diffs.push({
            op: 'removed',
            id,
            role: prevEl.role,
            name: prevEl.name,
          });
        }
      }

      // ===== 步骤 3c：检测修改元素 =====
      // id 相同但属性有变化的元素
      for (const [id, currEl] of currMap.entries()) {
        const prevEl = prevMap.get(id);
        if (!prevEl) continue; // 新增元素已在上面处理

        const changes = this.compareElementProperties(prevEl, currEl);
        if (changes) {
          diffs.push({
            op: 'modified',
            id,
            role: currEl.role,
            name: currEl.name,
            changes,
          });
        }
      }

      // ===== 步骤 4：汇总统计 =====
      return {
        hasChanges: diffs.length > 0,
        diffs,
        addedCount: diffs.filter((d) => d.op === 'added').length,
        removedCount: diffs.filter((d) => d.op === 'removed').length,
        modifiedCount: diffs.filter((d) => d.op === 'modified').length,
      };
    } catch (error) {
      // 异常保护：如果比较过程出错，返回全部元素作为新增
      console.error(`SnapshotDiff.compare 发生错误:`, error);
      const diffs: SnapshotDiffEntry[] = current.elements.map((el) => ({
        op: 'added' as const,
        id: el.id,
        role: el.role,
        name: el.name,
      }));
      return {
        hasChanges: true,
        diffs,
        addedCount: diffs.length,
        removedCount: 0,
        modifiedCount: 0,
      };
    }
  }

  /**
   * 快速检查两个快照是否相同（基于哈希）
   *
   * 比 compare() 更轻量的方法，只返回是否变化，不计算具体差异。
   *
   * @param previous - 上一次快照
   * @param current - 当前快照
   * @returns true 如果有变化，false 如果完全相同
   */
  static hasChanged(
    previous: BrowserSnapshot | null,
    current: BrowserSnapshot
  ): boolean {
    if (!previous) {
      return true;
    }
    return (
      previous.domHash !== current.domHash ||
      previous.a11yHash !== current.a11yHash
    );
  }

  /**
   * 构建元素映射表
   *
   * 将 InteractiveElement 数组转换为 Map，key 为元素 id，value 为元素对象。
   * 便于 O(1) 时间复杂度的元素查找。
   *
   * @param elements - 交互元素数组
   * @returns Map<elementId, InteractiveElement>
   */
  private static buildElementMap(
    elements: InteractiveElement[]
  ): Map<string, InteractiveElement> {
    const map = new Map<string, InteractiveElement>();
    for (const el of elements) {
      map.set(el.id, el);
    }
    return map;
  }

  /**
   * 比较两个元素的属性差异
   *
   * 只比较 COMPARE_PROPS 中定义的属性。
   * 对于数组类型（如 bbox），使用 JSON 序列化后比较。
   *
   * @param prev - 上一次元素状态
   * @param curr - 当前元素状态
   * @returns 属性变更记录（如果有变化），或 null（如果无变化）
   */
  private static compareElementProperties(
    prev: InteractiveElement,
    curr: InteractiveElement
  ): Record<string, { old: unknown; new: unknown }> | null {
    const changes: Record<string, { old: unknown; new: unknown }> = {};
    let hasChanges = false;

    for (const prop of this.COMPARE_PROPS) {
      const oldVal = prev[prop];
      const newVal = curr[prop];

      // 比较值是否相等（使用 JSON 序列化处理数组和对象）
      if (!this.valuesEqual(oldVal, newVal)) {
        changes[prop] = {
          old: oldVal ?? null,
          new: newVal ?? null,
        };
        hasChanges = true;
      }
    }

    return hasChanges ? changes : null;
  }

  /**
   * 比较两个值是否相等
   *
   * 处理以下情况：
   * - undefined 视为 null
   * - 数组使用 JSON 序列化后比较
   * - 基本类型使用 === 比较
   *
   * @param a - 第一个值
   * @param b - 第二个值
   * @returns true 如果相等
   */
  private static valuesEqual(a: unknown, b: unknown): boolean {
    // 处理 undefined/null 等价
    if (a === undefined) a = null;
    if (b === undefined) b = null;

    // 两者都为 null
    if (a === null && b === null) return true;

    // 只有一个为 null
    if (a === null || b === null) return false;

    // 类型不同
    if (typeof a !== typeof b) return false;

    // 数组类型：使用 JSON 序列化比较
    if (Array.isArray(a) && Array.isArray(b)) {
      return JSON.stringify(a) === JSON.stringify(b);
    }

    // 基本类型：直接使用 ===
    return a === b;
  }
}
