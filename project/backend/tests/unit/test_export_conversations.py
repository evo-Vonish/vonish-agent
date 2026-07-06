"""Unit tests for conversation export formatting (api/conversations.py).

Covers the export bug fixes:
- _anonymize path regexes must not destroy surrounding content (FIX C)
- _message_plain_text prefers bounded segment texts over run-on top-level text (FIX B)
- message-level thinking renders only when the message has no segments (FIX A)
- durations render as rounded ints (FIX D)
- execution step results render under includeToolResult (FIX F)
- system_event marker rows render gated by includeSystemEvents (FIX E)
"""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

from api.conversations import (
    ExportRequest,
    _anonymize,
    _append_execution_step_md,
    _format_duration_ms,
    _format_md,
    _message_plain_text,
)

CONV_ID = "11111111-2222-3333-4444-555555555555"


def _opts(**overrides):
    opts = ExportRequest().model_dump()
    opts.update(overrides)
    return opts


def _conversation():
    return SimpleNamespace(
        id=CONV_ID,
        title="测试会话",
        model="deepseek-v4-pro",
        created_at=datetime(2026, 7, 1, tzinfo=timezone.utc),
        metadata_={},
    )


def _message(role="assistant", content=None, thinking=None):
    return SimpleNamespace(
        role=role,
        content=content if content is not None else [],
        thinking_content=thinking,
        created_at=datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc),
    )


# ── FIX C: anonymizer must not destroy content ──────────────────────────────


def test_anonymize_json_block_keeps_closing_quote_and_comma():
    payload = json.dumps(
        {"path": "C:\\Users\\19808\\Documents\\report_final.docx", "size": 1024},
        ensure_ascii=False,
        indent=2,
    )
    out = _anonymize(payload, CONV_ID)
    assert "report_final" not in out
    assert '"<LOCAL_PATH>"' in out
    # The block must still be valid JSON — the regex must not eat quotes/commas.
    parsed = json.loads(out)
    assert parsed == {"path": "<LOCAL_PATH>", "size": 1024}


def test_anonymize_leaves_https_urls_untouched():
    text = "见 https://anthropic.com/news/claude-fable-5 页面"
    assert _anonymize(text, CONV_ID) == text


def test_anonymize_backtick_workspace_path_keeps_cjk_tail():
    text = "产物在 `F:\\workspaces\\proj-1\\out\\report.md` 里，稍后 workspaces/ 目录会统一清理。"
    out = _anonymize(text, CONV_ID)
    assert out == "产物在 `<LOCAL_WORKSPACE_PATH>` 里，稍后 workspaces/ 目录会统一清理。"


def test_anonymize_lazy_bridge_across_prose_is_gone():
    # Old regex's lazy .+? bridged from an earlier drive path across prose to a
    # later "workspaces/", swallowing the whole sentence.
    text = "打开 D:\\data\\input.csv 之后，把结果放进 workspaces/out 目录。"
    out = _anonymize(text, CONV_ID)
    assert "<LOCAL_WORKSPACE_PATH>" not in out
    assert "之后，把结果放进 workspaces/out 目录。" in out
    assert "<LOCAL_PATH>" in out  # the drive path itself is still masked


def test_anonymize_still_masks_plain_paths():
    assert _anonymize("C:\\Users\\19808\\Documents\\notes.txt", CONV_ID) == "<LOCAL_PATH>"
    assert (
        _anonymize("F:/workspaces/abc-123/report.md", CONV_ID)
        == "<LOCAL_WORKSPACE_PATH>"
    )


def test_anonymize_masks_cjk_username_and_filename():
    # CJK path segments must be fully redacted — no 李明/报告 leaking after <LOCAL_PATH>
    out = _anonymize("C:\\Users\\李明\\Desktop\\报告.docx", CONV_ID)
    assert out == "<LOCAL_PATH>"


def test_anonymize_cjk_prefix_hits_workspace_rule():
    assert (
        _anonymize("F:\\项目\\workspaces\\abc\\file.txt", CONV_ID)
        == "<LOCAL_WORKSPACE_PATH>"
    )


def test_anonymize_cjk_path_keeps_following_prose():
    # a space or a fullwidth comma must still terminate the path match,
    # so prose after the path survives
    out = _anonymize("已保存到 C:\\Users\\李明\\结果.txt 请查收", CONV_ID)
    assert out == "已保存到 <LOCAL_PATH> 请查收"

    out = _anonymize("打开 C:\\Users\\李明\\报告.docx，然后总结要点。", CONV_ID)
    assert out == "打开 <LOCAL_PATH>，然后总结要点。"


# ── FIX B: prefer bounded segment texts over run-on top-level text ──────────


def test_message_plain_text_prefers_segment_texts():
    content = [
        {"type": "text", "text": "第一段第二段"},  # run-on streamed accumulation
        {
            "type": "segments",
            "segments": [
                {"type": "text", "content": "第一段"},
                {"type": "tool", "tool": {"name": "read_file"}},
                {"type": "text", "content": "第二段"},
            ],
        },
    ]
    assert _message_plain_text(_message(content=content)) == "第一段\n\n第二段"


def test_message_plain_text_falls_back_to_top_level_text():
    content = [
        {"type": "text", "text": "只有顶层文本"},
        {
            "type": "segments",
            "segments": [{"type": "tool", "tool": {"name": "read_file"}}],
        },
    ]
    assert _message_plain_text(_message(content=content)) == "只有顶层文本"


def test_text_segments_not_double_rendered_in_export():
    content = [
        {"type": "text", "text": "第一段第二段"},
        {
            "type": "segments",
            "segments": [
                {"type": "text", "content": "第一段"},
                {"type": "text", "content": "第二段"},
            ],
        },
    ]
    md = _format_md(_conversation(), [_message(content=content)], _opts())
    assert md.count("第一段") == 1
    assert md.count("第二段") == 1


# ── FIX A: message-level thinking only when no segments ─────────────────────


def test_thinking_rendered_once_when_segments_exist():
    content = [
        {"type": "text", "text": "答复"},
        {
            "type": "segments",
            "segments": [{"type": "thinking", "content": "推理内容"}],
        },
    ]
    md = _format_md(
        _conversation(), [_message(content=content, thinking="推理内容")], _opts()
    )
    assert md.count("#### Thinking") == 1
    assert md.count("推理内容") == 1


def test_thinking_rendered_when_no_segments():
    content = [{"type": "text", "text": "答复"}]
    md = _format_md(
        _conversation(), [_message(content=content, thinking="推理内容")], _opts()
    )
    assert md.count("#### Thinking") == 1
    assert "推理内容" in md


# ── FIX D: durations render as rounded ints ─────────────────────────────────


def test_format_duration_ms_rounds_floats():
    assert _format_duration_ms(1234.5678) == "1235ms"
    assert _format_duration_ms(42) == "42ms"
    assert _format_duration_ms("87.9") == "88ms"


def test_format_duration_ms_tolerates_non_numeric():
    assert _format_duration_ms("fast") == "fastms"


def test_execution_duration_rendered_rounded():
    content = [
        {
            "type": "segments",
            "segments": [
                {
                    "type": "execution",
                    "execution": {
                        "title": "处理回合",
                        "durationMs": 1500.75,
                        "steps": [
                            {"type": "tool_call", "title": "step", "durationMs": 33.3}
                        ],
                    },
                }
            ],
        }
    ]
    md = _format_md(_conversation(), [_message(content=content)], _opts())
    assert "- 耗时: 1501ms" in md
    assert "- 耗时: 33ms" in md
    assert "1500.75" not in md


# ── FIX F: includeToolResult renders execution step results ─────────────────


def test_step_result_preview_rendered_with_include_tool_result():
    lines: list[str] = []
    step = {
        "type": "tool_call",
        "title": "web_search",
        "status": "completed",
        "metadata": {"result_preview": '{"hits": 3}'},
    }
    _append_execution_step_md(lines, step, _conversation(), _opts())
    text = "\n".join(lines)
    assert "- 结果:" in text
    assert '{"hits": 3}' in text


def test_step_full_result_preferred_over_preview():
    lines: list[str] = []
    step = {
        "type": "tool_call",
        "title": "web_search",
        "status": "completed",
        "metadata": {"result": "FULL", "result_preview": "PREVIEW"},
    }
    _append_execution_step_md(lines, step, _conversation(), _opts())
    text = "\n".join(lines)
    assert "FULL" in text
    assert "PREVIEW" not in text


def test_step_result_skipped_when_option_off_or_metadata_absent():
    lines: list[str] = []
    step = {
        "type": "tool_call",
        "title": "web_search",
        "status": "completed",
        "metadata": {"result": "FULL"},
    }
    _append_execution_step_md(
        lines, step, _conversation(), _opts(includeToolResult=False)
    )
    assert "- 结果:" not in "\n".join(lines)

    lines = []
    old_step = {"type": "tool_call", "title": "old", "status": "completed"}
    _append_execution_step_md(lines, old_step, _conversation(), _opts())
    assert "- 结果:" not in "\n".join(lines)


# ── FIX E: system_event marker rendering in export ──────────────────────────


def test_system_event_marker_rendered_with_system_events():
    # Neutral wording: the manual 继续任务 button also sends internal_continue=true,
    # so the marker must not claim the resume was automatic.
    marker = _message(
        role="system_event",
        content=[{"type": "text", "text": "[继续执行] 上一回合中断，继续执行任务"}],
    )
    md = _format_md(_conversation(), [marker], _opts())
    assert "[继续执行]" in md

    md_off = _format_md(
        _conversation(), [marker], _opts(includeSystemEvents=False)
    )
    assert "[继续执行]" not in md_off
