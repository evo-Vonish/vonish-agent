/**
 * DownloadManager.test.ts
 *
 * DownloadManager 单元测试
 * 覆盖 sessions/DownloadManager —— 即 server/routes/PageManager 实际使用的发货实现
 * （此前本测试指向已废弃的 downloads/DownloadManager，等于在测死代码）。
 */

import { describe, it, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, existsSync, writeFileSync } from 'fs';
import { tmpdir } from 'os';
import { join } from 'path';

import { DownloadManager } from '../sessions/DownloadManager';

/** 构造最小 Playwright Download mock：path() 指向一个真实临时文件 */
function makeMockDownload(opts: { srcPath: string; filename: string; url: string; content: string }) {
  writeFileSync(opts.srcPath, Buffer.from(opts.content));
  return {
    path: async () => opts.srcPath,
    suggestedFilename: () => opts.filename,
    url: () => opts.url,
    failure: async () => null,
  } as any;
}

describe('DownloadManager', () => {
  let tmpDir: string;
  let manager: DownloadManager;

  before(async () => {
    tmpDir = mkdtempSync(join(tmpdir(), 'dl-test-'));
    manager = new DownloadManager();
    await manager.initialize(join(tmpDir, 'store'));
  });

  after(() => {
    try {
      rmSync(tmpDir, { recursive: true, force: true });
    } catch {
      // ignore
    }
  });

  it('records a download, copies the file, and infers mime type', async () => {
    const mock = makeMockDownload({
      srcPath: join(tmpDir, 'src-report.pdf'),
      filename: 'report.pdf',
      url: 'https://example.com/report.pdf',
      content: 'mock pdf content',
    });

    const record = await manager.handleDownload('sess-dl-1', 'page-1', mock);

    assert.ok(record, 'handleDownload should return a record');
    assert.equal(record!.sessionId, 'sess-dl-1');
    assert.equal(record!.pageId, 'page-1');
    assert.equal(record!.filename, 'report.pdf');
    assert.equal(record!.mimeType, 'application/pdf');
    assert.ok(existsSync(record!.path), 'downloaded file should exist at record.path');
  });

  it('lists downloads (snake_case) and resolves path/content by downloadId', async () => {
    const mock = makeMockDownload({
      srcPath: join(tmpDir, 'src-data.csv'),
      filename: 'data.csv',
      url: 'https://example.com/data.csv',
      content: 'a,b,c',
    });

    const record = await manager.handleDownload('sess-dl-2', 'page-1', mock);
    assert.ok(record);

    const listed = manager.listDownloads('sess-dl-2');
    assert.equal(listed.length, 1);
    assert.equal(listed[0].download_id, record!.downloadId);
    assert.equal(listed[0].mime_type, 'text/csv');

    const resolved = manager.getDownloadPath(record!.downloadId);
    assert.equal(resolved, record!.path);

    const buf = await manager.readFile(record!.downloadId);
    assert.equal(buf?.toString('utf8'), 'a,b,c');
  });

  it('deletes a download record and its file', async () => {
    const mock = makeMockDownload({
      srcPath: join(tmpDir, 'src-del.txt'),
      filename: 'del.txt',
      url: 'https://example.com/del.txt',
      content: 'bye',
    });
    const record = await manager.handleDownload('sess-dl-3', 'page-1', mock);
    assert.ok(record);

    const ok = await manager.deleteDownload(record!.downloadId);
    assert.equal(ok, true);
    assert.equal(existsSync(record!.path), false);
    assert.equal(manager.getDownload(record!.downloadId), undefined);
  });
});
