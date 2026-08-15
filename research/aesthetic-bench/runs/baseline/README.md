# runs/baseline/ — R0 基线产物归档

本目录存放 **R0 基线**:当前设计 agent、**不加载任何审美 skill** 时,在 18 题冻结题库上的产出与分数。它是后续所有审美改进 A/B 的对照原点。

产出与填充流程见 `../../baseline-plan.md`。布局:

```
runs/baseline/
  manifest.json                 # 基线元数据(baseline-manifest@1.0)
  <model>/                      # 每个被测模型一个子目录(如 deepseek-v4-pro/)
    b01.html … b18.html         # 18 份自包含 HTML(权威归档,只增不改)
    transcripts/                # 每题会话记录
    renders/                    # R1:headless Chromium 渲染的 fold/full PNG
    digests/                    # R1:确定性 checker 的源码摘要(source-digest@1.0)
    scores/                     # R1:判官打分(judge-record@1.0)
    calibration.json            # R1:owner 盲校准
    summary.json                # R1:四轴均分 + 每题分 + 不确定度
```

当前状态:**空**(待 R1 运行器就绪后按 `baseline-plan.md` 填充)。HTML 一经归档即冻结,不得覆盖;改跑法请开新 `run_id`。
