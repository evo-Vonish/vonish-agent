"""jsonschema 校验封装（Draft202012）。"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import List

from jsonschema import Draft202012Validator

_SCHEMA_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                            "schema", "ArtifactIR.schema.json")


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    with open(_SCHEMA_PATH, "r", encoding="utf-8") as f:
        schema = json.load(f)
    return Draft202012Validator(schema)


def validate_ir(ir: dict) -> List[str]:
    """返回错误消息列表（空表示通过）。"""
    errors = []
    for err in _validator().iter_errors(ir):
        errors.append("%s @ %s" % (err.message, list(err.path)))
    return errors


def load_schema() -> dict:
    with open(_SCHEMA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)
