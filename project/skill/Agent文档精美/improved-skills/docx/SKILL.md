# DOCX Skill — VonishAgent Artifact Engine

## 路由

当用户要求创建或重做 Word 文档、报告、白皮书、正式 memo、方案书、交付文档时使用本 skill。

实际落地必须使用后端 DOCX Artifact Engine：

1. 调用 `list_document_options`，读取可用 theme_id 和 section templates。
2. 先规划文档结构、书挡页、视觉系统、图表/配图节奏。
3. 调用 `generate_document` 生成 `.docx`。
4. 根据 validation_report 修复结构错误和质量警告。

不要手写 `python-docx` 或旧 OpenXML/C# 脚本，除非用户明确要求底层实验。

## 必读文件

- `procedure.yaml`：执行步骤图。
- `validators.yaml`：质量门槛。
- `recovery.yaml`：失败修复。
- `design_tokens.yaml`：视觉系统决策参考，不是固定配色清单。

## 快速执行流程

```text
S1 解析需求和素材
S2 规划文档结构与视觉系统
S3 调用 list_document_options
S4 准备 sections：cover-page / report-section / table / figure / closing-summary
S5 调用 generate_document
S6 检查 validation_report
S7 必要时重生成修复
S8 交付并打开到 Workbench
```

## 优先级速查

| 级别 | 规则示例 | 不通过时 |
|------|----------|----------|
| P0 | 文件可生成、无占位符、表格行列一致、标题层级不跳级 | 禁止作为完成品交付 |
| P1 | 非信件文档有封面和结尾页；内容覆盖用户要求 | 修复或说明 |
| P2 | 封面/结尾不是纯文本；长文有表格/图/diagram；非默认模板感 | 尽量修复 |
| P3 | 页眉页脚、页码、首行缩进、表格细节 | 不阻塞 |

## 精美度检查清单

- [ ] 非信件类文档有 `cover-page` 起始页和 `closing-summary` 末尾页。
- [ ] 封面与结尾页有设计变化和视觉呼应，不只是标题和日期。
- [ ] 封面/结尾可使用图片、图表、diagram 或清晰的视觉锚点。
- [ ] 不使用默认 Word 观感，除非用户明确要求 plain/default。
- [ ] 不把 theme_id 当作设计方案；theme_id 只是渲染底座。
- [ ] 长报告不做纯段落堆叠，数据/流程/对比内容应有表格、图表、diagram 或配图。
- [ ] 表格有真实 caption，图片/图表/diagram 有 caption 或说明。
- [ ] 段落不过密，单段超过 600 字符需要拆分。
- [ ] 无 TODO、待补充、Lorem ipsum、模板占位符。

## section template 用法

- `cover-page`：标题、subtitle、meta、author/date，可带 image/chart/diagram。
- `toc-static`：静态目录。
- `report-section`：普通正文。
- `three-line-table`：内容本身是表格时使用。
- `figure-with-caption`：图片、图表、diagram。
- `quote-block`：强调引用。
- `code-block`：代码或配置片段。
- `closing-summary`：结论、建议、下一步，可带最终视觉。
- `letter-header` / `letter-body`：正式信函。
