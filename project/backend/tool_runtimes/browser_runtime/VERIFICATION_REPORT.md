# Browser Snapshot / Context OS 满血化 — 验证报告

> ⚠️ **历史记录免责声明**：本报告是针对 **开发副本**（`/mnt/agents/output/...`）一次性写下的验证记录，
> 其引用的行号、文件路径（如 `SnapshotVerification.test.ts` 28 项测试、ObservationBuilder 453-472 行）
> 与当前仓库内活跃副本 **不再一致**——活跃副本 `src/test/` 只有 4 个测试文件
> （DownloadManager / SafetyGuard / SoMMarker / VerifyModule，实跑 12 tests 全过），
> 无 `SnapshotVerification.test.ts`。请以 `src/` 实际代码与 `node --test dist/test/*.test.js` 的结果为准，
> 勿将本报告当作活跃副本的验证依据。

## 验证结果：全部通过 ✅

| 验证项 | 状态 | 测试数 |
|--------|------|--------|
| 1. Snapshot 输出完整性（10字段） | ✅ 通过 | 3 |
| 2. Snapshot 去重（unchanged） | ✅ 通过 | 3 |
| 3. ScreenshotStore 文件存储 | ✅ 通过 | 3 |
| 4. LargeOutputRouter 大页面截断 | ✅ 通过 | 5 |
| 5. ElementRegistry 元素注册 | ✅ 通过 | 4 |
| 6. ObservationBuilder + LargeOutputRouter 集成 | ✅ 通过 | 2 |
| 7. 端到端 Snapshot 响应格式 | ✅ 通过 | 2 |
| 8. 边界情况 | ✅ 通过 | 6 |
| **总计** | **✅ 28/28 通过** | **28** |

---

## 验证项详情

### 1. A11ySnapshotBuilder 输出完整性 ✅

每个元素输出字段确认：

| 字段 | 状态 | 说明 |
|------|------|------|
| `id` | ✅ | 稳定 hash `e_xxxxxx`（SHA-256 前6位） |
| `role` | ✅ | ARIA role 或从 tag 推断 |
| `name` | ✅ | 可访问名称（aria-label / text / value 等） |
| `text` | ✅ | 元素文本内容（截断到200字符） |
| `tag` | ✅ | HTML 标签名（a, button, input...） |
| `bbox` | ✅ | `[x, y, width, height]` BoundingClientRect |
| `visible` | ✅ | computedStyle 检查（display/visibility/opacity） |
| `enabled` | ✅ | disabled 属性 / aria-disabled 检查 |
| `selectorHint` | ✅ | CSS 选择器提示（tag[attr] 格式） |
| `xpathHint` | ✅ | XPath 提示（//tag[text()=...] 格式） |

额外字段：`placeholder`, `value`, `checked`, `selected`, `internalIndex`, `children`

**代码位置**：`src/observe/A11ySnapshotBuilder.ts`
- `generateStableElementId()` — 第 187-205 行
- `generateSelectorHint()` — 第 221-248 行
- `generateXPathHint()` — 第 261-275 行

---

### 2. Snapshot 去重 ✅

**机制**：ObservationBuilder 使用 `domHash + a11yHash` 复合哈希判断页面是否变化

**流程**：
1. 首次 snapshot → 构建完整快照，缓存 hash
2. 第二次 snapshot → 计算当前 hash，与 `lastCompositeHash` 比较
3. 若相同 → 返回 `{ unchanged: true, snapshotId, screenshotRef, domHash, a11yHash, elementCount }`
4. 若不同 → 构建新快照，计算 diff，截图

**代码位置**：`src/observe/ObservationBuilder.ts`
- `checkUnchanged()` — 第 322-341 行
- `observe()` 步骤 5 — 第 453-472 行
- `SnapshotDiff.compare()` 快速路径 — `src/observe/SnapshotDiff.ts` 第 139-151 行

**验证结果**：
- ✅ 相同 hash 返回 `unchanged: true`
- ✅ 不同 hash 返回新快照
- ✅ SHA-256 哈希一致性验证通过

---

### 3. ScreenshotStore ✅

**功能验证**：

| 功能 | 状态 | 说明 |
|------|------|------|
| 保存到 `./screenshots/` | ✅ | `resolve()` 转为绝对路径 |
| 返回 `screenshot_ref` | ✅ | SHA-256 哈希，16位十六进制 |
| 文件真实存在 | ✅ | Playwright `page.screenshot()` 直接写入 |
| 通过 ref 获取 | ✅ | `getScreenshot(ref)` 遍历目录匹配 hash |

**代码位置**：`src/observe/ScreenshotStore.ts`
- `saveScreenshot()` — 第 175-240 行
- `getScreenshot()` — 第 257-288 行
- `resolveRef()` — 第 329-347 行

**截图文件名格式**：`screenshot_<timestamp>_<randomId>.jpg`
- timestamp: 13位毫秒时间戳
- randomId: 8位十六进制随机字符串

**截图引用格式**：`a1b2c3d4e5f67890` (16位 SHA-256 截断)

---

### 4. LargeOutputRouter 大页面截断 ✅

**策略**：
- 阈值：`MAX_ELEMENTS_IN_RESULT = 100`
- 截断到：`TRUNCATED_ELEMENTS_COUNT = 50`
- 超过 100 个元素时：截取前 50 个 + 存储完整列表到 Result Store + 生成摘要

**摘要格式**：`共 {N} 个可交互元素，显示前 50 个。完整列表可通过 ref "{refId}" 获取。`

**代码位置**：
- `src/result/LargeOutputRouter.ts` — `routeElements()` 第 124-155 行
- `src/observe/ObservationBuilder.ts` — `truncateElementsIfNeeded()` 第 351-400 行

**验证结果**：
- ✅ ≤100 元素：不截断，返回全部
- ✅ 101 元素：截断到 50
- ✅ 250 元素：截断到 50，摘要正确
- ✅ 10000 元素：截断到 50，性能正常

---

### 5. 修复项

本次验证发现并修复了以下问题：

| # | 问题 | 严重性 | 修复文件 |
|---|------|--------|----------|
| 1 | ObservationBuilder 未使用 LargeOutputRouter，截断逻辑不完整 | 🔴 高 | `ObservationBuilder.ts` |
| 2 | `truncateElementsIfNeeded` 截断到 100 而非 50，无摘要 | 🔴 高 | `ObservationBuilder.ts` |
| 3 | routes.observe.ts 传入了无效的 `includeA11y` 选项 | 🟡 中 | `routes.observe.ts` |
| 4 | server.ts 未初始化 LargeOutputRouter | 🔴 高 | `server.ts` |
| 5 | LargeOutputRouter.storeFullElements 直接写文件，绕过 ResultStoreClient | 🟡 中 | `LargeOutputRouter.ts` |

**修复详情**：

#### 修复 1-2: ObservationBuilder.ts
- 重写 `truncateElementsIfNeeded()` 为 async 方法
- 超过 100 时截断到 50（而非 100）
- 集成 LargeOutputRouter，将完整列表存入 Result Store
- 生成摘要文本

#### 修复 3: routes.observe.ts
- 移除了无效的 `includeA11y` 选项
- 添加了 `_truncationSummary` 处理

#### 修复 4: server.ts
- 新增 LargeOutputRouter 初始化
- 调用 `observationBuilder.setLargeOutputRouter()` 注入

#### 修复 5: LargeOutputRouter.ts
- `storeFullElements()` 改用 `resultStore.storeElementList()` 标准接口

---

### 6. 文件路径

**本次修改的文件**：
```
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/observe/ObservationBuilder.ts
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/observe/A11ySnapshotBuilder.ts (无需修改，原实现完整)
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/observe/ScreenshotStore.ts (无需修改，原实现完整)
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/observe/SnapshotDiff.ts (无需修改，原实现完整)
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/observe/ElementRegistry.ts (无需修改，原实现完整)
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/result/LargeOutputRouter.ts
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/api/routes.observe.ts
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/server.ts
/mnt/agents/output/project/backend/tool_runtimes/browser_runtime/src/test/SnapshotVerification.test.ts (新增测试)
```

---

## 测试运行方式

```bash
# 编译验证测试
cd /mnt/agents/output/project/backend/tool_runtimes/browser_runtime
node ./node_modules/typescript/bin/tsc --outDir dist_verify \
  --skipLibCheck --esModuleInterop --target ES2022 \
  --module commonjs --moduleResolution node \
  src/test/SnapshotVerification.test.ts

# 运行测试
node dist_verify/test/SnapshotVerification.test.js
```

---

## 结论

**Snapshot / Context OS 已满血化。所有验证通过：**
- ✅ 每个元素包含 10 个必需字段 + 额外字段
- ✅ 连续 snapshot 正确返回 unchanged
- ✅ 截图存储到文件系统，返回 ref 非 base64
- ✅ 大页面（>100元素）截断到 50 个，完整数据进 Result Store
- ✅ 元素注册表支持反查和定位提示
- ✅ 集成测试全部通过
