/**
 * @fileoverview VonishAgent Browser Runtime — Approval Store
 *
 * In-memory store for approval requests with automatic timeout handling.
 * Every approval request has a 5-minute TTL; after that it is auto-denied.
 *
 * Interfaces:
 *   create(request)     – register a new approval request
 *   get(traceStepId)    – lookup a request by traceStepId
 *   approve(traceStepId)– mark a request as approved
 *   deny(traceStepId)   – mark a request as denied
 *   listPending(sessionId)– list all pending requests for a session
 *
 * @module safety/ApprovalStore
 */

import type { ApprovalRequest, AgentAction } from '../types';

/**
 * Stored approval entry
 * @interface ApprovalEntry
 */
export interface ApprovalEntry {
  /** Trace Step ID */
  traceStepId: string;
  /** Session ID */
  sessionId: string;
  /** The action being requested */
  action: AgentAction;
  /** Original approval request payload */
  request: ApprovalRequest;
  /** Current status */
  status: 'pending' | 'approved' | 'denied' | 'expired';
  /** When the request was created */
  createdAt: number;
  /** When the request expires (auto-deny) */
  expiresAt: number;
  /** When a decision was made (if any) */
  decidedAt?: number;
  /** Optional comment on the decision */
  comment?: string;
  /** Optional error message for expired/denied */
  errorMessage?: string;
}

/**
 * Configuration for ApprovalStore
 * @interface ApprovalStoreConfig
 */
export interface ApprovalStoreConfig {
  /** Default timeout in ms (default: 5 minutes) */
  defaultTimeoutMs?: number;
  /** Cleanup interval in ms (default: 30 seconds) */
  cleanupIntervalMs?: number;
}

/**
 * ApprovalStore — In-memory approval request storage
 *
 * Key features:
 * - Automatic TTL: pending requests expire after 5 minutes
 * - Session-scoped: listPending filters by sessionId
 * - Thread-safe: all operations are synchronous (single event loop)
 */
export class ApprovalStore {
  private readonly store: Map<string, ApprovalEntry> = new Map();
  private readonly defaultTimeoutMs: number;
  private cleanupTimer: ReturnType<typeof setInterval> | null = null;

  constructor(config?: ApprovalStoreConfig) {
    this.defaultTimeoutMs = config?.defaultTimeoutMs || 5 * 60 * 1000; // 5 minutes
    const cleanupIntervalMs = config?.cleanupIntervalMs || 30 * 1000; // 30 seconds

    // Start background cleanup timer
    this.cleanupTimer = setInterval(() => {
      this.runCleanup();
    }, cleanupIntervalMs);

    // Ensure timer doesn't block process exit
    if (this.cleanupTimer.unref) {
      this.cleanupTimer.unref();
    }
  }

  /**
   * Register a new approval request
   *
   * @param {ApprovalRequest} request - The approval request from SafetyGuard
   * @param {string} sessionId - The browser session ID
   * @returns {ApprovalEntry} The stored entry
   */
  create(request: ApprovalRequest, sessionId: string): ApprovalEntry {
    const now = Date.now();
    const expiresAt = now + this.defaultTimeoutMs;

    const entry: ApprovalEntry = {
      traceStepId: request.traceStepId,
      sessionId,
      action: request.action,
      request,
      status: 'pending',
      createdAt: now,
      expiresAt,
    };

    this.store.set(request.traceStepId, entry);
    return entry;
  }

  /**
   * Lookup an approval entry by traceStepId
   *
   * @param {string} traceStepId - The trace step ID
   * @returns {ApprovalEntry | undefined} The entry, or undefined if not found
   */
  get(traceStepId: string): ApprovalEntry | undefined {
    const entry = this.store.get(traceStepId);
    if (!entry) return undefined;

    // Auto-expire if overdue
    if (entry.status === 'pending' && Date.now() > entry.expiresAt) {
      entry.status = 'expired';
      entry.errorMessage = 'Approval request timed out (5 minutes)';
    }

    return entry;
  }

  /**
   * Approve a pending request
   *
   * @param {string} traceStepId - The trace step ID
   * @param {string} [comment] - Optional approval comment
   * @returns {ApprovalEntry | null} The updated entry, or null if not found/expired
   */
  approve(traceStepId: string, comment?: string): ApprovalEntry | null {
    const entry = this.store.get(traceStepId);
    if (!entry) return null;

    // Cannot approve expired requests
    if (entry.status === 'expired' || Date.now() > entry.expiresAt) {
      entry.status = 'expired';
      entry.errorMessage = 'Approval request timed out';
      return null;
    }

    // Cannot approve already-decided requests
    if (entry.status !== 'pending') {
      return null;
    }

    entry.status = 'approved';
    entry.decidedAt = Date.now();
    entry.comment = comment;
    return entry;
  }

  /**
   * Deny a pending request
   *
   * @param {string} traceStepId - The trace step ID
   * @param {string} [comment] - Optional denial comment
   * @returns {ApprovalEntry | null} The updated entry, or null if not found
   */
  deny(traceStepId: string, comment?: string): ApprovalEntry | null {
    const entry = this.store.get(traceStepId);
    if (!entry) return null;

    if (entry.status !== 'pending' && entry.status !== 'expired') {
      return null;
    }

    entry.status = 'denied';
    entry.decidedAt = Date.now();
    entry.comment = comment;
    entry.errorMessage = comment || 'Action denied by user';
    return entry;
  }

  /**
   * List all pending approval requests for a session
   *
   * @param {string} sessionId - The browser session ID
   * @returns {ApprovalEntry[]} Pending entries (excluding expired)
   */
  listPending(sessionId: string): ApprovalEntry[] {
    const now = Date.now();
    const results: ApprovalEntry[] = [];

    for (const entry of this.store.values()) {
      if (entry.sessionId !== sessionId) continue;

      // Auto-expire overdue entries
      if (entry.status === 'pending' && now > entry.expiresAt) {
        entry.status = 'expired';
        entry.errorMessage = 'Approval request timed out (5 minutes)';
        continue;
      }

      if (entry.status === 'pending') {
        results.push(entry);
      }
    }

    return results;
  }

  /**
   * Check if a request has been approved
   *
   * @param {string} traceStepId - The trace step ID
   * @returns {boolean} True if approved
   */
  isApproved(traceStepId: string): boolean {
    const entry = this.get(traceStepId);
    return entry?.status === 'approved';
  }

  /**
   * Check if a request has been denied or expired
   *
   * @param {string} traceStepId - The trace step ID
   * @returns {boolean} True if denied or expired
   */
  isDeniedOrExpired(traceStepId: string): boolean {
    const entry = this.get(traceStepId);
    return entry?.status === 'denied' || entry?.status === 'expired';
  }

  /**
   * Get denial reason (if any)
   *
   * @param {string} traceStepId - The trace step ID
   * @returns {string | undefined} The denial reason
   */
  getDenialReason(traceStepId: string): string | undefined {
    const entry = this.get(traceStepId);
    return entry?.errorMessage || entry?.comment;
  }

  /**
   * Cleanup all entries for a session
   *
   * @param {string} sessionId - The session ID
   */
  cleanupForSession(sessionId: string): void {
    for (const [key, entry] of this.store.entries()) {
      if (entry.sessionId === sessionId) {
        this.store.delete(key);
      }
    }
  }

  /**
   * Get total count of stored entries (for debugging)
   *
   * @returns {number} Entry count
   */
  size(): number {
    return this.store.size;
  }

  /**
   * Destroy the store and stop the cleanup timer
   */
  destroy(): void {
    if (this.cleanupTimer) {
      clearInterval(this.cleanupTimer);
      this.cleanupTimer = null;
    }
    this.store.clear();
  }

  /**
   * Background cleanup: mark expired pending requests
   * @private
   */
  private runCleanup(): void {
    const now = Date.now();
    for (const entry of this.store.values()) {
      if (entry.status === 'pending' && now > entry.expiresAt) {
        entry.status = 'expired';
        entry.errorMessage = 'Approval request timed out (5 minutes)';
      }
    }
  }
}

/**
 * Global ApprovalStore singleton
 */
export const approvalStore = new ApprovalStore();

export default ApprovalStore;
