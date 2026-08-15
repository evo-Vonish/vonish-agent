"""Composable execution pipeline around concrete tool handlers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol, TypeVar

from agent.runtime_v2.contracts import (
    NormalizedToolResult,
    ToolErrorCode,
    ToolExecutionStatus,
    classify_tool_error,
    make_tool_presentation,
)

TRequest = TypeVar("TRequest")
TResult = TypeVar("TResult")


class PipelineHook(Protocol):
    async def prepare(self, request: Any) -> Any: ...
    async def authorize(self, request: Any) -> None: ...
    async def guard(self, request: Any) -> None: ...
    async def around(
        self,
        request: Any,
        invoke: Callable[[Any], Awaitable[Any]],
    ) -> Any: ...
    async def postprocess(self, request: Any, result: Any) -> Any: ...
    async def on_error(self, request: Any, error: BaseException) -> None: ...
    async def finalize(
        self,
        request: Any,
        result: Any | None,
        error: BaseException | None,
    ) -> None: ...


class NoopHook:
    async def prepare(self, request: Any) -> Any:
        return request

    async def authorize(self, request: Any) -> None:
        return None

    async def guard(self, request: Any) -> None:
        return None

    async def around(
        self,
        request: Any,
        invoke: Callable[[Any], Awaitable[Any]],
    ) -> Any:
        return await invoke(request)

    async def postprocess(self, request: Any, result: Any) -> Any:
        return result

    async def on_error(self, request: Any, error: BaseException) -> None:
        return None

    async def finalize(
        self,
        request: Any,
        result: Any | None,
        error: BaseException | None,
    ) -> None:
        return None


class ToolExecutionPipeline:
    """Small stable seam for policy, telemetry, retries, and remote runners."""

    def __init__(self, hooks: list[PipelineHook] | None = None) -> None:
        self.hooks = hooks or []

    async def execute(
        self,
        request: TRequest,
        invoke: Callable[[TRequest], Awaitable[TResult]],
    ) -> TResult:
        current_request: Any = request
        result: Any | None = None
        error: BaseException | None = None
        entered: list[PipelineHook] = []
        try:
            for hook in self.hooks:
                prepare = getattr(hook, "prepare", None)
                if prepare is not None:
                    prepared = await prepare(current_request)
                    if prepared is not None:
                        current_request = prepared
                else:
                    before = getattr(hook, "before", None)
                    if before is not None:
                        await before(current_request)
                entered.append(hook)

            for hook in self.hooks:
                authorize = getattr(hook, "authorize", None)
                if authorize is not None:
                    await authorize(current_request)
            for hook in self.hooks:
                guard = getattr(hook, "guard", None)
                if guard is not None:
                    await guard(current_request)

            chained: Callable[[Any], Awaitable[Any]] = invoke
            for hook in reversed(self.hooks):
                around = getattr(hook, "around", None)
                if around is None:
                    continue
                downstream = chained

                async def _wrapped(
                    req: Any,
                    *,
                    _around=around,
                    _downstream=downstream,
                ) -> Any:
                    return await _around(req, _downstream)

                chained = _wrapped
            result = await chained(current_request)

            for hook in reversed(self.hooks):
                postprocess = getattr(hook, "postprocess", None)
                if postprocess is not None:
                    processed = await postprocess(current_request, result)
                    if processed is not None:
                        result = processed
                else:
                    after = getattr(hook, "after", None)
                    if after is not None:
                        await after(current_request, result)
            return result
        except BaseException as exc:
            error = exc
            # Observability/DLP hooks must see body failures, but a secondary
            # hook failure must never replace the authoritative body exception.
            for hook in reversed(entered):
                on_error = getattr(hook, "on_error", None)
                if on_error is not None:
                    try:
                        await on_error(current_request, exc)
                    except BaseException:
                        pass
            raise
        finally:
            finalize_error: BaseException | None = None
            for hook in reversed(entered):
                finalize = getattr(hook, "finalize", None)
                if finalize is not None:
                    try:
                        await finalize(current_request, result, error)
                    except BaseException as exc:
                        if error is None and finalize_error is None:
                            finalize_error = exc
            if finalize_error is not None:
                raise finalize_error


def normalize_tool_result(result: Any) -> NormalizedToolResult:
    """Convert the legacy ToolCallResult into the canonical V2 contract."""

    metadata = dict(getattr(result, "metadata", {}) or {})
    success = bool(getattr(result, "success", False))
    error_message = getattr(result, "error_message", None)
    requires_confirmation = bool(getattr(result, "requires_confirmation", False))
    payload = getattr(result, "result", None)
    if requires_confirmation:
        status = ToolExecutionStatus.BLOCKED
        error_code = ToolErrorCode.APPROVAL_REQUIRED
        retryable = False
    elif metadata.get("approval_rejected"):
        status = ToolExecutionStatus.SKIPPED
        error_code = ToolErrorCode.APPROVAL_REJECTED
        retryable = False
    elif metadata.get("budget_skipped") or (
        isinstance(payload, dict) and payload.get("skipped")
    ):
        status = ToolExecutionStatus.SKIPPED
        error_code = None
        retryable = False
    elif success:
        status = ToolExecutionStatus.SUCCEEDED
        error_code = None
        retryable = False
    else:
        explicit_code = str(getattr(result, "error_code", "") or "")
        try:
            error_code = ToolErrorCode(explicit_code) if explicit_code else None
        except ValueError:
            error_code = None
        classified_code, retryable = classify_tool_error(error_message)
        error_code = error_code or classified_code
        status = (
            ToolExecutionStatus.TIMED_OUT
            if error_code == ToolErrorCode.TIMEOUT
            else ToolExecutionStatus.CANCELLED
            if error_code == ToolErrorCode.CANCELLED
            else ToolExecutionStatus.UNKNOWN_OUTCOME
            if error_code == ToolErrorCode.UNKNOWN_OUTCOME
            else ToolExecutionStatus.FAILED
        )
    presentation = make_tool_presentation(
        tool_name=str(getattr(result, "tool_name", "")),
        success=success,
        result=payload,
        error_message=error_message,
        execution_time_ms=float(getattr(result, "execution_time_ms", 0.0) or 0.0),
    )
    return NormalizedToolResult(
        tool_name=str(getattr(result, "tool_name", "")),
        call_id=str(getattr(result, "call_id", "")),
        status=status,
        success=success,
        data=payload,
        error_code=error_code,
        error_message=error_message,
        retryable=retryable,
        execution_time_ms=float(getattr(result, "execution_time_ms", 0.0) or 0.0),
        attempts=int(getattr(result, "attempts", 1) or 1),
        presentation=presentation,
        metadata=metadata,
    )


_pipeline = ToolExecutionPipeline()


def get_tool_pipeline() -> ToolExecutionPipeline:
    return _pipeline
