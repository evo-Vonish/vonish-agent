"""Shared patch-application dispatch skeleton.

Extracted from the *shape* of ``ppt_engine/patch.py::apply_patch`` (element
lookup by id, per-op handler dispatch, defensive "one bad op never corrupts
the rest of the patch"). ppt_engine's concrete per-op handlers
(``_apply_replace_text``, ``_apply_move``, ``_apply_set_image`` ...) are
pptx-shape-specific and are NOT moved here; each format module builds its own
handler table and registers it with a :class:`PatchDispatcher`.

Usage from a format module::

    from artifact_engine_shared.patch_dispatch import PatchDispatcher

    dispatcher = PatchDispatcher()

    @dispatcher.register("replace_text")
    def _replace_text(el, op):
        el.text = op.value or ""

    @dispatcher.register("insert_paragraph_after")   # docx-only op
    def _insert_after(el, op):
        ...

    def apply_patch(doc_ir, patch):
        new_ir = doc_ir.model_copy(deep=True)
        dispatcher.apply(new_ir, patch, find_element=my_find_element,
                         remove_element=my_remove_element)
        return new_ir

Each format keeps its own element-lookup/removal functions (the IR shapes
differ too much to share that part), but the "iterate ops, dispatch by name,
swallow single-op failures, treat 'delete' specially" control flow is common
and lives here.
"""
from __future__ import annotations

from typing import Any, Callable, Optional, TypeVar

from .schema_base import ElementPatch, PatchOperation

ElementT = TypeVar("ElementT")
IRType = TypeVar("IRType")

# A handler mutates one element in place given the operation.
OpHandler = Callable[[ElementT, PatchOperation], None]


class PatchDispatcher:
    """Registry of ``op name -> handler`` plus the apply-loop control flow.

    One instance per format (docx_engine and xlsx_engine each build their
    own, with their own registered op names — the registries are NOT
    shared/global, so a docx-only op can never accidentally fire against an
    xlsx IR).
    """

    def __init__(self) -> None:
        self._handlers: dict[str, OpHandler] = {}

    def register(self, op_name: str) -> Callable[[OpHandler], OpHandler]:
        """Decorator: ``@dispatcher.register("replace_text")``."""
        def _wrap(fn: OpHandler) -> OpHandler:
            self._handlers[op_name] = fn
            return fn
        return _wrap

    def register_fn(self, op_name: str, fn: OpHandler) -> None:
        """Non-decorator registration (e.g. when building the table from a dict)."""
        self._handlers[op_name] = fn

    @property
    def known_ops(self) -> set[str]:
        return set(self._handlers)

    def apply(
        self,
        ir: IRType,
        patch: ElementPatch,
        *,
        find_element: Callable[[IRType, str], Optional[ElementT]],
        remove_element: Optional[Callable[[IRType, str], bool]] = None,
    ) -> IRType:
        """Apply every operation in ``patch`` to ``ir`` IN PLACE and return it.

        Callers should pass an already-copied ``ir`` (e.g.
        ``ir.model_copy(deep=True)``) if the original must stay untouched —
        this function does not copy, to stay agnostic of the IR's copy API.

        ``op.op == "delete"`` is handled specially via ``remove_element`` (if
        given) rather than routed through the handler table, matching
        ppt_engine's behaviour: deletion removes the element from its parent
        container rather than mutating it. Unknown ops and single-op
        exceptions are swallowed (logged nowhere by design — callers that
        want visibility should validate ``patch.operations`` against
        ``known_ops`` before calling ``apply``).
        """
        for op in patch.operations:
            try:
                if op.op == "delete":
                    if remove_element is not None:
                        remove_element(ir, op.target)
                    continue
                el = find_element(ir, op.target)
                if el is None:
                    continue
                handler = self._handlers.get(op.op)
                if handler is None:
                    continue  # unknown op -> skip
                handler(el, op)
            except Exception:
                # A single bad op must never corrupt the rest of the patch.
                continue
        return ir


__all__ = ["PatchDispatcher", "OpHandler"]
