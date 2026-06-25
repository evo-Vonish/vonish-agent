/**
 * VerifyModule.test.ts
 *
 * VerifyModule 单元测试
 * - 使用 node:test + assert（Node.js 内置）
 * - 通过 ts-node 执行：npx ts-node --transpile-only src/test/VerifyModule.test.ts
 */

import { describe, it, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync } from 'fs';
import { tmpdir } from 'os';
import { join } from 'path';
import { PNG } from 'pngjs';
import { createHash } from 'crypto';

import { ScreenshotStore } from '../observe/ScreenshotStore';
import { VerifyModule } from '../actions/VerifyModule';

// -----------------------------------------------------------------------------
// Helpers
// -----------------------------------------------------------------------------

function makeSolidPng(width: number, height: number, rgba: [number, number, number, number]): Buffer {
  const png = new PNG({ width, height });
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const idx = (png.width * y + x) << 2;
      png.data[idx] = rgba[0];
      png.data[idx + 1] = rgba[1];
      png.data[idx + 2] = rgba[2];
      png.data[idx + 3] = rgba[3];
    }
  }
  return PNG.sync.write(png);
}

function refForPath(p: string): string {
  return createHash('sha256').update(p).digest('hex').slice(0, 16);
}

// -----------------------------------------------------------------------------
// Tests
// -----------------------------------------------------------------------------

describe('VerifyModule', () => {
  let tmpDir: string;
  let store: ScreenshotStore;

  before(() => {
    tmpDir = mkdtempSync(join(tmpdir(), 'verify-test-'));
    // 通过存储路径构造 ScreenshotStore（hack：保存目录为 storageDir）
    store = new ScreenshotStore(tmpDir);
  });

  after(() => {
    try {
      rmSync(tmpDir, { recursive: true, force: true });
    } catch {
      // ignore
    }
  });

  describe('compareScreenshots', () => {
    it('should return diffRatio === 0 for two identical PNGs', async () => {
      const buf = makeSolidPng(40, 30, [255, 0, 0, 255]);
      const path1 = join(tmpDir, 'red1.png');
      const path2 = join(tmpDir, 'red2.png');
      writeFileSync(path1, buf);
      writeFileSync(path2, buf);

      const ref1 = refForPath(path1);
      const ref2 = refForPath(path2);

      // ScreenshotStore 通过 ref 解析路径时依赖目录中的 .png 文件
      const module = new VerifyModule({} as any, store);
      const result = await module.compareScreenshots(ref1, ref2);

      assert.equal(result.screenshotCompare, true);
      assert.equal(result.diffRatio, 0);
    });

    it('should return diffRatio > 0.9 for red vs green PNGs', async () => {
      const redBuf = makeSolidPng(40, 30, [255, 0, 0, 255]);
      const greenBuf = makeSolidPng(40, 30, [0, 255, 0, 255]);
      const path1 = join(tmpDir, 'red.png');
      const path2 = join(tmpDir, 'green.png');
      writeFileSync(path1, redBuf);
      writeFileSync(path2, greenBuf);

      const ref1 = refForPath(path1);
      const ref2 = refForPath(path2);

      const module = new VerifyModule({} as any, store);
      const result = await module.compareScreenshots(ref1, ref2);

      assert.equal(result.screenshotCompare, true);
      assert.ok(result.diffRatio > 0.9, `expected diffRatio > 0.9, got ${result.diffRatio}`);
    });
  });

  describe('verify with selectors', () => {
    it('should pass when expectedSelector is visible', async () => {
      const page = {
        locator: () => ({
          isVisible: async () => true,
        }),
      } as any;

      const module = new VerifyModule(page, store);
      const result = await module.verify(
        { type: 'click', target: { kind: 'selector', selector: '#btn' } },
        {
          actionSuccess: true,
          expectedSelector: '#success',
          pageChanges: { urlChanged: false, domHashChanged: true },
        },
      );

      assert.equal(result.success, true);
      assert.equal(result.level, 'expected_element');
      assert.equal(result.details.expectedSelector, '#success');
    });

    it('should fail when errorSelector is visible', async () => {
      const page = {
        locator: (selector: string) => ({
          isVisible: async () => selector === '#error',
        }),
      } as any;

      const module = new VerifyModule(page, store);
      const result = await module.verify(
        { type: 'click', target: { kind: 'selector', selector: '#btn' } },
        {
          actionSuccess: true,
          errorSelector: '#error',
          pageChanges: { urlChanged: false, domHashChanged: true },
        },
      );

      assert.equal(result.success, false);
      assert.equal(result.level, 'expected_element');
      assert.equal(result.details.errorSelector, '#error');
    });
  });
});
