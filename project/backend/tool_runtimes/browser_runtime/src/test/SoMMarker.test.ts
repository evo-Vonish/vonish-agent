/**
 * SoMMarker.test.ts
 *
 * SoMMarker 单元测试
 */

import { describe, it, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, existsSync } from 'fs';
import { tmpdir } from 'os';
import { join } from 'path';
import sharp from 'sharp';

import { SoMMarker } from '../observe/SoMMarker';
import type { InteractiveElement } from '../observe/A11ySnapshotBuilder';

describe('SoMMarker', () => {
  let tmpDir: string;
  let marker: SoMMarker;

  before(() => {
    tmpDir = mkdtempSync(join(tmpdir(), 'som-test-'));
    marker = new SoMMarker();
  });

  after(() => {
    try {
      rmSync(tmpDir, { recursive: true, force: true });
    } catch {
      // ignore
    }
  });

  it('should produce a marked image with unchanged width/height', async () => {
    const width = 320;
    const height = 240;
    const originalPath = join(tmpDir, 'base.jpg');

    // 构造一张纯色测试图片
    await sharp({
      create: {
        width,
        height,
        channels: 3,
        background: { r: 240, g: 240, b: 240 },
      },
    })
      .jpeg({ quality: 85 })
      .toFile(originalPath);

    const elements: InteractiveElement[] = [
      {
        id: 'e_001',
        internalIndex: 1,
        role: 'button',
        name: 'Button A',
        bbox: [40, 60, 80, 30],
        visible: true,
        enabled: true,
      },
      {
        id: 'e_002',
        internalIndex: 2,
        role: 'link',
        name: 'Link B',
        bbox: [140, 100, 60, 20],
        visible: true,
        enabled: true,
      },
      // 不可见元素应被过滤
      {
        id: 'e_003',
        internalIndex: 3,
        role: 'button',
        name: 'Hidden',
        bbox: [0, 0, 10, 10],
        visible: false,
        enabled: true,
      },
    ];

    const result = await marker.mark(originalPath, elements);

    assert.ok(existsSync(result.filePath), 'marked image file should exist');
    assert.equal(result.markCount, 2, 'only visible elements should be marked');
    assert.ok(result.filename.startsWith('som_'));
    assert.ok(result.somScreenshotRef.length > 0);

    const meta = await sharp(result.filePath).metadata();
    assert.equal(meta.width, width);
    assert.equal(meta.height, height);
  });
});
