"""Unit tests for file operation tools."""
import asyncio
import tempfile
import pytest
from pathlib import Path

from tools.context import ToolContext
from tools.file_tools import (
    ApplyPatchTool,
    DeleteFileTool,
    EditFileTool,
    ReadFileTool,
    WriteFileTool,
)


@pytest.fixture
def ctx():
    """Create a test ToolContext with a temporary workspace."""
    workspace = tempfile.mkdtemp()
    return ToolContext(conversation_id="test", workspace_root=workspace, user_id="user")


@pytest.mark.anyio
async def test_write_file(ctx):
    """Test writing a file."""
    tool = WriteFileTool()
    result = await tool.execute(ctx, path="test.md", content="# Hello")
    assert result.success
    assert result.diff is not None


@pytest.mark.anyio
async def test_read_file(ctx):
    """Test reading a file after writing."""
    # Write first
    await WriteFileTool().execute(ctx, path="test.md", content="# Hello")
    result = await ReadFileTool().execute(ctx, path="test.md")
    assert result.success
    assert "Hello" in result.output


@pytest.mark.anyio
async def test_edit_file_exact(ctx):
    """Test exact match edit."""
    await WriteFileTool().execute(ctx, path="test.md", content="# Hello World")
    result = await EditFileTool().execute(ctx, path="test.md", old_text="Hello World", new_text="Hi Agent")
    assert result.success


@pytest.mark.anyio
async def test_edit_file_multi_match_fails(ctx):
    """Test that multi-match edit fails."""
    await WriteFileTool().execute(ctx, path="multi.txt", content="hello a\nhello b")
    result = await EditFileTool().execute(ctx, path="multi.txt", old_text="hello", new_text="hi")
    assert not result.success


@pytest.mark.anyio
async def test_path_escape_blocked(ctx):
    """Test path traversal is blocked."""
    result = await ReadFileTool().execute(ctx, path="../../etc/passwd")
    assert not result.success


@pytest.mark.anyio
async def test_delete_workspace_blocked(ctx):
    """Test deleting workspace files is blocked."""
    result = await DeleteFileTool().execute(ctx, path=".workspace/config.json")
    assert not result.success


@pytest.mark.anyio
async def test_compare_and_swap_rejects_stale_write(ctx):
    await WriteFileTool().execute(ctx, path="cas.txt", content="v1")
    read = await ReadFileTool().execute(ctx, path="cas.txt")
    stale_hash = read.metadata["content_hash"]
    await WriteFileTool().execute(ctx, path="cas.txt", content="v2", expected_hash=stale_hash)

    rejected = await WriteFileTool().execute(
        ctx,
        path="cas.txt",
        content="stale",
        expected_hash=stale_hash,
    )
    assert not rejected.success
    assert "FILE_VERSION_CONFLICT" in (rejected.error or "")
    assert Path(ctx.workspace_root, "cas.txt").read_text(encoding="utf-8") == "v2"


@pytest.mark.anyio
async def test_edit_preserves_utf8_bom(ctx):
    path = Path(ctx.workspace_root, "bom.txt")
    path.write_bytes(b"\xef\xbb\xbf" + "你好 old".encode("utf-8"))
    read = await ReadFileTool().execute(ctx, path="bom.txt")

    edited = await EditFileTool().execute(
        ctx,
        path="bom.txt",
        old_text="old",
        new_text="new",
        expected_hash=read.metadata["content_hash"],
    )
    assert edited.success
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert path.read_text(encoding="utf-8-sig") == "你好 new"


@pytest.mark.anyio
async def test_edit_preserves_gb18030(ctx):
    path = Path(ctx.workspace_root, "legacy.txt")
    path.write_bytes("中文 old".encode("gb18030"))
    read = await ReadFileTool().execute(ctx, path="legacy.txt")

    edited = await EditFileTool().execute(
        ctx,
        path="legacy.txt",
        old_text="old",
        new_text="new",
        expected_hash=read.metadata["content_hash"],
    )
    assert edited.success
    assert path.read_bytes().decode("gb18030") == "中文 new"


@pytest.mark.anyio
async def test_parallel_cas_allows_only_one_edit(ctx):
    await WriteFileTool().execute(ctx, path="race.txt", content="base")
    read = await ReadFileTool().execute(ctx, path="race.txt")
    expected_hash = read.metadata["content_hash"]

    first, second = await asyncio.gather(
        EditFileTool().execute(
            ctx,
            path="race.txt",
            old_text="base",
            new_text="first",
            expected_hash=expected_hash,
        ),
        EditFileTool().execute(
            ctx,
            path="race.txt",
            old_text="base",
            new_text="second",
            expected_hash=expected_hash,
        ),
    )
    assert sum(result.success for result in (first, second)) == 1
    failed = first if not first.success else second
    assert "FILE_VERSION_CONFLICT" in (failed.error or "")


@pytest.mark.anyio
async def test_apply_patch_uses_expected_hashes(ctx):
    await WriteFileTool().execute(ctx, path="patch.txt", content="old")
    read = await ReadFileTool().execute(ctx, path="patch.txt")
    patch = "--- a/patch.txt\n+++ b/patch.txt\n@@ -1 +1 @@\n-old\n+new\n"

    applied = await ApplyPatchTool().execute(
        ctx,
        patch=patch,
        expected_hashes={"patch.txt": read.metadata["content_hash"]},
    )
    assert applied.success
    assert Path(ctx.workspace_root, "patch.txt").read_text(encoding="utf-8") == "new"
