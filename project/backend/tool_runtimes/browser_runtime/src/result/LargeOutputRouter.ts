/**
 * @fileoverview VonishAgent Browser Runtime — Large Output Router
 *
 * 处理大页面元素列表的截断与存储。
 * 当可交互元素超过阈值时，只返回前 N 个 + 摘要，
 * 完整数据存入 Result Store，通过 ref 按需获取。
 *
 * 核心原则：
 * - Tool Result 中最多返回 100 个元素
 * - 超过 100 个时，返回前 50 个 + 摘要提示
 * - 完整元素列表存入 Result Store，返回 ref
 * - 绝不将大列表塞进 LLM 上下文
 *
 * @module result/LargeOutputRouter
 */

import type { InteractiveElement } from '../observe/A11ySnapshotBuilder';
import type { ResultStoreClient } from './ResultStoreClient';

// =============================================================================
// 常量配置
// =============================================================================

/** 元素列表最大返回数量（硬上限） */
export const MAX_ELEMENTS_IN_RESULT = 100;

/** 大页面截断后返回的元素数量 */
export const TRUNCATED_ELEMENTS_COUNT = 50;

/** 大列表阈值：超过此数量触发截断 */
export const LARGE_LIST_THRESHOLD = 100;

// =============================================================================
// 类型定义
// =============================================================================

/**
 * 截断后的元素列表结果
 */
export interface TruncatedElementsResult {
  /** 截断后的元素列表（最多 50 个） */
  elements: InteractiveElement[];
  /** 元素总数 */
  totalCount: number;
  /** 是否被截断 */
  truncated: boolean;
  /** 完整列表的 Result Store ref（如果截断） */
  fullListRef?: string;
  /** 摘要提示文本 */
  summary: string;
}

/**
 * 大输出路由结果（用于 Snapshot 响应）
 */
export interface LargeOutputRouteResult {
  /** 路由后的元素列表 */
  elements: InteractiveElement[];
  /** 是否被截断 */
  truncated: boolean;
  /** 总数 */
  totalCount: number;
  /** 完整数据 ref（如果被截断） */
  fullDataRef?: string;
  /** 摘要文本 */
  summary?: string;
}

// =============================================================================
// LargeOutputRouter 类
// =============================================================================

/**
 * LargeOutputRouter — 大输出路由器
 *
 * 职责：
 * 1. 判断元素列表是否超过阈值
 * 2. 截断大列表，只保留前 N 个元素
 * 3. 将完整列表存入 Result Store
 * 4. 生成摘要提示（"共 237 个元素，显示前 50 个"）
 * 5. 确保 Tool Result 不超过上下文安全限制
 */
export class LargeOutputRouter {
  /** Result Store 客户端 */
  private readonly resultStore: ResultStoreClient;

  /** 截断阈值 */
  private readonly threshold: number;

  /** 截断后返回的数量 */
  private readonly truncatedCount: number;

  /**
   * 创建 LargeOutputRouter 实例
   * @param resultStore - Result Store 客户端
   * @param threshold - 大列表阈值（默认 100）
   * @param truncatedCount - 截断后返回数量（默认 50）
   */
  constructor(
    resultStore: ResultStoreClient,
    threshold: number = LARGE_LIST_THRESHOLD,
    truncatedCount: number = TRUNCATED_ELEMENTS_COUNT,
  ) {
    this.resultStore = resultStore;
    this.threshold = threshold;
    this.truncatedCount = truncatedCount;
  }

  /**
   * 路由元素列表 — 核心方法
   *
   * 如果元素数量超过阈值：
   * 1. 截取前 truncatedCount 个元素
   * 2. 将完整列表存入 Result Store
   * 3. 返回截断列表 + ref + 摘要
   *
   * 如果未超过阈值：
   * - 直接返回全部元素
   *
   * @param elements - 完整元素列表
   * @param snapshotId - 关联的快照 ID
   * @returns LargeOutputRouteResult
   */
  async routeElements(
    elements: InteractiveElement[],
    snapshotId: string,
  ): Promise<LargeOutputRouteResult> {
    const totalCount = elements.length;

    // 未超过阈值，直接返回
    if (totalCount <= this.threshold) {
      return {
        elements,
        truncated: false,
        totalCount,
      };
    }

    // 超过阈值，需要截断
    const truncatedElements = elements.slice(0, this.truncatedCount);

    // 将完整列表存入 Result Store
    const fullListRef = await this.storeFullElements(elements, snapshotId);

    // 生成摘要
    const summary = `共 ${totalCount} 个可交互元素，显示前 ${this.truncatedCount} 个。完整列表可通过 ref "${fullListRef}" 获取。`;

    return {
      elements: truncatedElements,
      truncated: true,
      totalCount,
      fullDataRef: fullListRef,
      summary,
    };
  }

  /**
   * 快速截断（不存储到 Result Store）
   *
   * 用于不需要持久化的场景，只是简单地截断列表并添加摘要。
   *
   * @param elements - 完整元素列表
   * @returns TruncatedElementsResult
   */
  truncateElements(elements: InteractiveElement[]): TruncatedElementsResult {
    const totalCount = elements.length;

    if (totalCount <= this.threshold) {
      return {
        elements,
        totalCount,
        truncated: false,
        summary: `共 ${totalCount} 个可交互元素。`,
      };
    }

    const truncatedElements = elements.slice(0, this.truncatedCount);
    const summary = `共 ${totalCount} 个可交互元素，显示前 ${this.truncatedCount} 个（已截断）。`;

    return {
      elements: truncatedElements,
      totalCount,
      truncated: true,
      summary,
    };
  }

  /**
   * 将完整元素列表存入 Result Store
   * 使用 ResultStoreClient 的标准接口进行存储。
   *
   * @param elements - 完整元素列表
   * @param snapshotId - 关联的快照 ID
   * @returns 存储引用 ID
   */
  private async storeFullElements(
    elements: InteractiveElement[],
    snapshotId: string,
  ): Promise<string> {
    try {
      const refId = `elements_${snapshotId}`;

      // 使用 ResultStoreClient 的标准接口存储
      const storeResult = await this.resultStore.storeElementList(
        snapshotId,
        elements as unknown as Array<unknown>,
      );

      if (storeResult.success && storeResult.refId) {
        return storeResult.refId;
      }

      // 存储失败，返回本地 refId（客户端仍可尝试通过 elements/:ref 获取）
      return refId;
    } catch {
      // 存储失败不影响主流程，返回一个可识别的失败 ref
      return `elements_${snapshotId}_failed`;
    }
  }

  /**
   * 判断元素列表是否需要截断
   *
   * @param elements - 元素列表
   * @returns true 如果超过阈值
   */
  needsTruncation(elements: InteractiveElement[] | number): boolean {
    const count = typeof elements === 'number' ? elements : elements.length;
    return count > this.threshold;
  }

  /**
   * 获取截断统计信息
   *
   * @param totalCount - 元素总数
   * @returns 统计信息对象
   */
  getStats(totalCount: number): {
    threshold: number;
    truncatedCount: number;
    totalCount: number;
    willTruncate: boolean;
    remainingCount: number;
  } {
    const willTruncate = totalCount > this.threshold;
    return {
      threshold: this.threshold,
      truncatedCount: this.truncatedCount,
      totalCount,
      willTruncate,
      remainingCount: willTruncate ? totalCount - this.truncatedCount : 0,
    };
  }
}

// =============================================================================
// 静态工具函数（无需实例化即可使用）
// =============================================================================

/**
 * 快速截断元素列表
 * 纯函数，不依赖 Result Store。
 *
 * @param elements - 完整元素列表
 * @param maxCount - 最大返回数量（默认 100）
 * @returns 截断后的列表
 */
export function truncateElementList(
  elements: InteractiveElement[],
  maxCount: number = MAX_ELEMENTS_IN_RESULT,
): InteractiveElement[] {
  if (elements.length <= maxCount) return elements;
  return elements.slice(0, maxCount);
}

/**
 * 生成元素列表摘要
 *
 * @param totalCount - 元素总数
 * @param shownCount - 显示数量
 * @param truncated - 是否被截断
 * @returns 摘要文本
 */
export function generateElementSummary(
  totalCount: number,
  shownCount: number,
  truncated: boolean,
): string {
  if (!truncated) {
    return `共 ${totalCount} 个可交互元素。`;
  }
  return `共 ${totalCount} 个可交互元素，显示前 ${shownCount} 个（已截断，完整数据通过 Result Store ref 获取）。`;
}

/**
 * 创建 LargeOutputRouter 的工厂函数
 *
 * @param resultStore - Result Store 客户端
 * @returns LargeOutputRouter 实例
 */
export function createLargeOutputRouter(
  resultStore: ResultStoreClient,
): LargeOutputRouter {
  return new LargeOutputRouter(resultStore);
}

export default LargeOutputRouter;
