"""Unit tests for the design-surface workspace tail-note renderer.

Covers api.chat._design_context_note — a pure function that renders the Design
workspace snapshot (pages inventory + events) into an ephemeral message-tail
system note. No HTTP client needed; these exercise the function directly.

The two section labels ("[Design 工作区状态]" / "[工作区事件]") are load-bearing:
DESIGN_MODE_RULES in prompt_blocks.py references them verbatim, so the shape
assertions here guard against drift.
"""
import time

from api.chat import _design_context_note


def test_full_render_shape():
    """Full render: both labels, ▶-first ordering, KB formatting, relative time."""
    now = time.time() * 1000
    ctx = {
        # Input order deliberately puts the non-active page first, so a passing
        # test proves the active page is re-sorted to the front.
        "pages": [
            {
                "id": "page_def",
                "title": "设计裁决画布",
                "has_html": False,
                "updated_at": now - 2285_000,  # 38分钟前
            },
            {
                "id": "page_abc",
                "title": "未命名页面",
                "has_html": True,
                "html_bytes": 12595,  # -> 12.3KB
                "updated_at": now - 190_000,  # 3分钟前
            },
        ],
        "active_page_id": "page_abc",
        "events": [
            "用户导入了 HTML 文件「report.html」→ 新页面「report」(45.1KB)，"
            "源文件已保存到会话工作区 uploads/report.html —— 请先读取该文件了解内容再响应相关请求。"
        ],
    }

    expected = (
        "[Design 工作区状态]\n"
        "页面清单（共 2 页）：\n"
        "- ▶ 「未命名页面」 id=page_abc · 有内容 (12.3KB) · 更新于 3分钟前\n"
        "- 「设计裁决画布」 id=page_def · 空白 · 更新于 38分钟前\n"
        "\n"
        "[工作区事件]\n"
        "- 用户导入了 HTML 文件「report.html」→ 新页面「report」(45.1KB)，"
        "源文件已保存到会话工作区 uploads/report.html —— 请先读取该文件了解内容再响应相关请求。"
    )

    assert _design_context_note(ctx) == expected


def test_active_marker_only_on_active_page():
    """The ▶ marker appears on exactly one line (the active page)."""
    ctx = {
        "pages": [
            {"id": "a", "title": "A", "has_html": False},
            {"id": "b", "title": "B", "has_html": False},
        ],
        "active_page_id": "b",
    }
    note = _design_context_note(ctx)
    assert note.count("▶") == 1
    # Active page 'b' sorts first even though it was given second.
    lines = note.splitlines()
    assert lines[2] == "- ▶ 「B」 id=b · 空白"
    assert lines[3] == "- 「A」 id=a · 空白"


def test_relative_time_bins():
    """刚刚 / N分钟前 / N小时前 / N天前 buckets."""
    now = time.time() * 1000

    def rel(offset_ms):
        note = _design_context_note(
            {"pages": [{"id": "x", "title": "T", "has_html": False, "updated_at": now - offset_ms}]}
        )
        return note.splitlines()[2]

    assert rel(10_000).endswith("· 更新于 刚刚")
    assert rel(300_000).endswith("· 更新于 5分钟前")
    assert rel(2 * 3600 * 1000 + 30_000).endswith("· 更新于 2小时前")
    assert rel(3 * 86400 * 1000 + 60_000).endswith("· 更新于 3天前")


def test_updated_at_fragment_omitted_when_invalid():
    """Missing/invalid updated_at drops the '· 更新于 …' fragment (never raises)."""
    for bad in ({"id": "x", "title": "T", "has_html": True, "html_bytes": 1024},
                {"id": "y", "title": "T", "has_html": True, "html_bytes": 1024, "updated_at": None},
                {"id": "z", "title": "T", "has_html": True, "html_bytes": 1024, "updated_at": "nope"},
                {"id": "w", "title": "T", "has_html": True, "html_bytes": 1024, "updated_at": -5}):
        note = _design_context_note({"pages": [bad]})
        assert "更新于" not in note
        assert "有内容 (1.0KB)" in note


def test_empty_and_malformed_return_none():
    """None / empty / malformed inputs render to None without raising."""
    assert _design_context_note(None) is None
    assert _design_context_note({}) is None
    assert _design_context_note("not a dict") is None
    assert _design_context_note({"pages": []}) is None
    assert _design_context_note({"pages": "not-a-list", "events": "not-a-list"}) is None
    # Pages missing id or title are dropped; with no valid page and no event -> None.
    assert _design_context_note({"pages": [{"id": "x"}]}) is None
    assert _design_context_note({"pages": [{"title": "only-title"}]}) is None
    assert _design_context_note({"pages": ["notadict", 3, None]}) is None


def test_page_cap_and_overflow_line():
    """31 pages -> 30 listed + a single '…另有 1 页未列出' overflow line."""
    pages = [{"id": f"p{i}", "title": f"T{i}", "has_html": False} for i in range(31)]
    note = _design_context_note({"pages": pages})
    lines = note.splitlines()

    assert lines[0] == "[Design 工作区状态]"
    assert lines[1] == "页面清单（共 31 页）："
    # Header (2) + 30 page rows + 1 overflow row = 33 lines total.
    page_rows = [ln for ln in lines if ln.startswith("- ")]
    assert len(page_rows) == 30
    assert lines[-1] == "…另有 1 页未列出"


def test_events_cap_and_trim():
    """11 events -> 10 kept; each event truncated to 300 chars."""
    events = [f"事件{i}" for i in range(11)]
    events.append("y" * 500)  # extra long one (won't be reached given the cap)
    ctx = {"pages": [{"id": "x", "title": "T", "has_html": False}], "events": events}
    note = _design_context_note(ctx)
    event_lines = note.split("[工作区事件]\n", 1)[1].splitlines()
    assert len(event_lines) == 10
    assert event_lines[0] == "- 事件0"
    assert "事件10" not in note  # the 11th event is dropped by the cap

    # A single over-long event is trimmed to 300 chars of content.
    long_ctx = {
        "pages": [{"id": "x", "title": "T", "has_html": False}],
        "events": ["z" * 500],
    }
    long_note = _design_context_note(long_ctx)
    assert ("- " + "z" * 300) in long_note
    assert "z" * 301 not in long_note


def test_events_section_omitted_when_empty():
    """No valid events -> the [工作区事件] section is absent entirely."""
    ctx = {"pages": [{"id": "x", "title": "T", "has_html": True, "html_bytes": 2048}]}
    note = _design_context_note(ctx)
    assert "[Design 工作区状态]" in note
    assert "[工作区事件]" not in note

    # Non-string / blank events are not valid and don't create the section.
    ctx2 = {
        "pages": [{"id": "x", "title": "T", "has_html": False}],
        "events": ["", "   ", 42, None],
    }
    note2 = _design_context_note(ctx2)
    assert "[工作区事件]" not in note2


# ── ActiveWorkspaceContext block ─────────────────────────────────────────────


def test_active_block_full_render_with_selection():
    """(a) Active + selection: all three lines in order, between pages and events."""
    ctx = {
        "pages": [
            {"id": "page_abc", "title": "未命名页面", "has_html": True, "html_bytes": 2048},
        ],
        "active_page_id": "page_abc",
        "active": {
            "page_id": "page_abc",
            "title": "未命名页面",
            "revision": 4,
            "design_mode": "edit",
            "selection": {
                "design_id": "d7",
                "tag": "h1",
                "dom_path": "body > main > h1",
                "text": "季度业绩概览",
            },
        },
        "events": ["用户在画布上点选了标题。"],
    }

    note = _design_context_note(ctx)
    assert note is not None
    lines = note.splitlines()

    # Locate the active block; it sits after the page list and before events.
    loc_idx = lines.index("当前主工作位置：页面「未命名页面」(id=page_abc, 修订 4) · 视图: edit")
    # Preceded by a blank separator line (blank-line-led block).
    assert lines[loc_idx - 1] == ""
    assert lines[loc_idx + 1] == (
        '当前选中元素：h1 [data-design-id=d7] · body > main > h1 · 文本 "季度业绩概览"'
    )
    assert lines[loc_idx + 2] == (
        "工作规则：除非用户明确要求跨页面对比、迁移或合并，所有修改默认只针对当前主工作位置的页面。"
    )
    # The active block precedes the events section.
    assert loc_idx < lines.index("[工作区事件]")


def test_active_block_without_selection_omits_selected_line():
    """(b) Active without a selection: no 当前选中元素 line, rules line still present."""
    ctx = {
        "pages": [{"id": "p1", "title": "P", "has_html": False}],
        "active_page_id": "p1",
        "active": {
            "page_id": "p1",
            "title": "P",
            "revision": 1,
            "design_mode": "comment",
            "selection": None,
        },
    }
    note = _design_context_note(ctx)
    assert note is not None
    assert "当前主工作位置：页面「P」(id=p1, 修订 1) · 视图: comment" in note
    assert "当前选中元素" not in note
    assert (
        "工作规则：除非用户明确要求跨页面对比、迁移或合并，所有修改默认只针对当前主工作位置的页面。"
        in note
    )


def test_active_block_selection_without_design_id_omits_bracket():
    """Selection with a null design_id drops the [data-design-id=…] bracket."""
    ctx = {
        "pages": [{"id": "p1", "title": "P", "has_html": False}],
        "active_page_id": "p1",
        "active": {
            "page_id": "p1",
            "title": "P",
            "revision": 2,
            "design_mode": "edit",
            "selection": {
                "design_id": None,
                "tag": "p",
                "dom_path": "body > p",
                "text": "段落",
            },
        },
    }
    note = _design_context_note(ctx)
    assert '当前选中元素：p · body > p · 文本 "段落"' in note
    assert "data-design-id" not in note


def test_active_block_design_mode_omitted_when_missing():
    """视图 fragment is dropped when design_mode is absent/blank."""
    ctx = {
        "pages": [{"id": "p1", "title": "P", "has_html": False}],
        "active_page_id": "p1",
        "active": {"page_id": "p1", "title": "P", "revision": 3, "selection": None},
    }
    note = _design_context_note(ctx)
    assert "当前主工作位置：页面「P」(id=p1, 修订 3)" in note
    assert "· 视图" not in note


def test_active_block_revision_omitted_when_invalid():
    """修订 fragment dropped from the active line for missing/invalid revisions."""
    for bad in (None, "nope", -1, True):
        ctx = {
            "pages": [{"id": "p1", "title": "P", "has_html": False}],
            "active_page_id": "p1",
            "active": {"page_id": "p1", "title": "P", "revision": bad, "design_mode": "edit"},
        }
        note = _design_context_note(ctx)
        assert "当前主工作位置：页面「P」(id=p1) · 视图: edit" in note
        assert "修订" not in note.split("[工作区事件]", 1)[0].split("当前主工作位置")[1]


def test_page_revision_fragment_renders():
    """(c) A page.revision surfaces as '· 修订 N' after the size fragment."""
    ctx = {
        "pages": [
            {"id": "p1", "title": "P", "has_html": True, "html_bytes": 1024, "revision": 7},
        ],
    }
    note = _design_context_note(ctx)
    assert "- 「P」 id=p1 · 有内容 (1.0KB) · 修订 7" in note

    # Invalid/missing page revision -> fragment omitted (byte-for-byte legacy shape).
    for bad in ({"id": "p2", "title": "Q", "has_html": False},
                {"id": "p3", "title": "Q", "has_html": False, "revision": None},
                {"id": "p4", "title": "Q", "has_html": False, "revision": "x"},
                {"id": "p5", "title": "Q", "has_html": False, "revision": True}):
        assert "修订" not in _design_context_note({"pages": [bad]})


def test_legacy_payload_without_active_is_unchanged():
    """(d) A payload with no active/revision renders exactly as pre-change."""
    ctx = {
        "pages": [
            {"id": "page_abc", "title": "未命名页面", "has_html": True, "html_bytes": 12595},
            {"id": "page_def", "title": "设计裁决画布", "has_html": False},
        ],
        "active_page_id": "page_abc",
        "events": ["用户新建了页面。"],
    }
    expected = (
        "[Design 工作区状态]\n"
        "页面清单（共 2 页）：\n"
        "- ▶ 「未命名页面」 id=page_abc · 有内容 (12.3KB)\n"
        "- 「设计裁决画布」 id=page_def · 空白\n"
        "\n"
        "[工作区事件]\n"
        "- 用户新建了页面。"
    )
    note = _design_context_note(ctx)
    assert note == expected
    assert "当前主工作位置" not in note
    assert "修订" not in note


def test_malformed_active_skips_block_but_note_still_renders():
    """(e) Malformed active (string / no page_id) -> block skipped, note intact."""
    base_pages = [{"id": "p1", "title": "P", "has_html": True, "html_bytes": 1024}]

    for bad_active in (
        "not-a-dict",
        42,
        [],
        {},                        # dict but no page_id
        {"page_id": None},         # explicit null page_id
        {"page_id": ""},           # empty page_id
        {"title": "P", "revision": 1},  # page_id absent
    ):
        ctx = {"pages": list(base_pages), "active_page_id": "p1", "active": bad_active}
        note = _design_context_note(ctx)
        assert note is not None
        assert "[Design 工作区状态]" in note
        assert "当前主工作位置" not in note
        assert "工作规则" not in note
