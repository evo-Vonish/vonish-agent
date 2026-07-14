"""VonishAgent DOCX Artifact Engine.

The engine generates native editable DOCX from DocDesignSpec/DocIR, validates
and auto-repairs structural issues, supports CanvasPage visual bookends, can
render LibreOffice page previews when available, and can patch only stable
CanvasPage design tokens on generated documents. Flowing Word body content is
intentionally regenerated from the complete DocSpec rather than patched in
place.
"""
