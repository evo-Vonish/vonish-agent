/**
 * ResearchFetchAggregator.ts
 * 研究 Fetch 失败降噪聚合器
 *
 * 问题：深度研究中 fetch 失败会红灯刷屏，打断整轮研究
 * 方案：同一轮失败聚合为摘要，不逐个报错
 *
 * 输出格式：
 *   ✅ 成功 8 个 | ⚠️ 失败 2 个（展开查看）
 *
 * 不输出：
 *   ❌ Fetch https://example.com/page1 — Timeout
 *   ❌ Fetch https://example.com/page2 — 404
 *   ❌ Fetch https://example.com/page3 — DNS Error
 */

export interface FetchAttempt {
  url: string;
  success: boolean;
  error?: string;
  durationMs?: number;
  statusCode?: number;
}

export interface FetchRoundSummary {
  total: number;
  success: number;
  failed: number;
  /** 聚合后的失败摘要（按错误类型分组） */
  failuresByType: Map<string, string[]>;
  /** 是否需要展开查看详情 */
  hasFailures: boolean;
  /**  human-readable 摘要 */
  summary: string;
}

export class ResearchFetchAggregator {
  private attempts: FetchAttempt[] = [];
  private roundStarted = false;

  /** 开始新一轮 fetch */
  startRound(): void {
    this.attempts = [];
    this.roundStarted = true;
  }

  /** 记录一次 fetch 结果 */
  record(attempt: FetchAttempt): void {
    if (!this.roundStarted) {
      this.startRound();
    }
    this.attempts.push(attempt);
  }

  /** 批量记录 */
  recordBatch(attempts: FetchAttempt[]): void {
    if (!this.roundStarted) {
      this.startRound();
    }
    this.attempts.push(...attempts);
  }

  /** 结束本轮并生成摘要 */
  endRound(): FetchRoundSummary {
    this.roundStarted = false;

    const total = this.attempts.length;
    const success = this.attempts.filter(a => a.success).length;
    const failed = total - success;

    // 按错误类型分组
    const failuresByType = new Map<string, string[]>();
    for (const a of this.attempts) {
      if (!a.success && a.error) {
        // 归类错误类型
        const errorType = this.categorizeError(a.error, a.statusCode);
        const list = failuresByType.get(errorType) || [];
        list.push(a.url);
        failuresByType.set(errorType, list);
      }
    }

    // 生成 human-readable 摘要
    const parts: string[] = [];
    if (success > 0) {
      parts.push(`成功 ${success} 个`);
    }
    if (failed > 0) {
      parts.push(`失败 ${failed} 个`);
    }
    let summary = parts.join(' | ');

    // 添加失败类型细分
    if (failuresByType.size > 0) {
      const failureDetails: string[] = [];
      for (const [type, urls] of failuresByType) {
        failureDetails.push(`${type} (${urls.length})`);
      }
      summary += `\n失败详情: ${failureDetails.join(', ')}`;
    }

    return {
      total,
      success,
      failed,
      failuresByType,
      hasFailures: failed > 0,
      summary,
    };
  }

  /** 错误分类 */
  private categorizeError(error: string, statusCode?: number): string {
    if (statusCode) {
      if (statusCode >= 500) return '服务器错误';
      if (statusCode === 404) return '页面不存在';
      if (statusCode === 403) return '访问被拒绝';
      if (statusCode >= 400) return '客户端错误';
    }
    const lower = error.toLowerCase();
    if (lower.includes('timeout')) return '超时';
    if (lower.includes('econnrefused') || lower.includes('refused')) return '连接拒绝';
    if (lower.includes('enotfound') || lower.includes('dns')) return 'DNS 解析失败';
    if (lower.includes('cert') || lower.includes('ssl') || lower.includes('tls')) return '证书错误';
    if (lower.includes('reset') || lower.includes('econnreset')) return '连接重置';
    return '网络错误';
  }

  /** 获取当前轮次的实时摘要（不结束本轮） */
  getLiveSummary(): string {
    const total = this.attempts.length;
    const success = this.attempts.filter(a => a.success).length;
    const failed = total - success;
    if (failed === 0) {
      return `研究中... 成功 ${success}/${total}`;
    }
    return `研究中... 成功 ${success} | 失败 ${failed}（${total} 个已完成）`;
  }

  /** 重置 */
  reset(): void {
    this.attempts = [];
    this.roundStarted = false;
  }
}

// 模块级单例
export const fetchAggregator = new ResearchFetchAggregator();
