/**
 * SafetyGuard.test.ts
 *
 * SafetyGuard YAML / Token 单元测试
 */

import { describe, it, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync } from 'fs';
import { tmpdir } from 'os';
import { join } from 'path';

import { SafetyGuard, safetyGuard } from '../safety/SafetyGuard';

describe('SafetyGuard', () => {
  let originalEnv: string | undefined;

  before(() => {
    originalEnv = process.env.SAFETY_RULES_PATH;
    // 模块加载时创建的全局单例也在监听 YAML，测试前统一停止，避免进程挂起
    safetyGuard.stopYamlWatcher();
  });

  after(() => {
    if (originalEnv === undefined) {
      delete process.env.SAFETY_RULES_PATH;
    } else {
      process.env.SAFETY_RULES_PATH = originalEnv;
    }
  });

  it('should load 8 default rules when no YAML is present', () => {
    process.env.SAFETY_RULES_PATH = join(tmpdir(), 'nonexistent-safety-rules.yaml');
    const guard = new SafetyGuard();
    guard.stopYamlWatcher();
    const rules = guard.getRules();
    assert.equal(rules.length, 8);
  });

  it('should load new rules from a temporary YAML file', () => {
    const tmpDir = mkdtempSync(join(tmpdir(), 'safety-test-'));
    const yamlPath = join(tmpDir, 'rules.yaml');
    writeFileSync(
      yamlPath,
      `rules:
  - id: confirm-test-custom
    category: confirm
    patterns:
      actionType: "click_som"
    message: "Custom rule from YAML"
`,
      'utf8',
    );

    process.env.SAFETY_RULES_PATH = yamlPath;
    const guard = new SafetyGuard();
    guard.stopYamlWatcher();
    const rules = guard.getRules();
    const ids = rules.map((r) => r.id);

    assert.ok(ids.includes('confirm-test-custom'), 'custom YAML rule should be present');
    assert.equal(rules.length, 9); // 8 defaults + 1 new

    try {
      rmSync(tmpDir, { recursive: true, force: true });
    } catch {
      // ignore
    }
  });

  it('should downgrade confirm rules when a pre-approval token is granted', () => {
    process.env.SAFETY_RULES_PATH = join(tmpdir(), 'nonexistent-safety-rules.yaml');
    const guard = new SafetyGuard();
    guard.stopYamlWatcher();

    // 未授权时 submit action 触发 confirm-submit
    const action = { type: 'submit' } as any;
    const before = guard.check(action, {
      currentUrl: 'https://example.com/form',
      sessionId: 'sess-001',
      traceStepId: 'step-1',
    });
    assert.ok(before.result.rulesTriggered.includes('confirm-submit'));
    assert.equal(before.result.riskLevel, 'needs_approval');

    // 授予全局 token
    const token = guard.grantApprovalToken('sess-001', 'global', '*');
    const after = guard.check(action, {
      currentUrl: 'https://example.com/form',
      sessionId: 'sess-001',
      traceStepId: 'step-2',
      approvalToken: token,
    });

    assert.equal(after.result.riskLevel, 'safe');
    assert.equal(after.result.rulesTriggered.includes('confirm-submit'), false);
  });

  it('should NOT bypass block rules even with a token', () => {
    process.env.SAFETY_RULES_PATH = join(tmpdir(), 'nonexistent-safety-rules.yaml');
    const guard = new SafetyGuard();
    guard.stopYamlWatcher();

    const action = { type: 'goto', url: 'https://stripe.com/checkout' } as any;

    // 先确认无 token 时会被 block
    const before = guard.check(action, {
      currentUrl: 'https://stripe.com/checkout',
      sessionId: 'sess-002',
      traceStepId: 'step-1',
    });
    assert.equal(before.result.riskLevel, 'blocked');

    // 授予全局 token
    const token = guard.grantApprovalToken('sess-002', 'global', '*');
    const after = guard.check(action, {
      currentUrl: 'https://stripe.com/checkout',
      sessionId: 'sess-002',
      traceStepId: 'step-2',
      approvalToken: token,
    });

    assert.equal(after.result.riskLevel, 'blocked');
    assert.equal(after.result.passed, false);
  });
});
