"""A small JSON-schema validator for structured tutor replies.

Only the keywords the tutor schemas use are supported. Validation is strict on
purpose: a reply that does not follow the schema falls back to plain text
instead of being half-trusted.
"""
from __future__ import annotations

TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}


class SchemaError(ValueError):
    pass


def validate(value, schema, path: str = "$") -> None:
    """Raise :class:`SchemaError` when ``value`` does not match ``schema``."""
    if not isinstance(schema, dict):
        raise SchemaError(f"{path}: schema must be an object")
    expected = schema.get("type")
    if expected is not None:
        python_type = TYPES.get(expected)
        if python_type is None:
            raise SchemaError(f"{path}: unsupported schema type {expected!r}")
        if expected in ("number", "integer") and isinstance(value, bool):
            raise SchemaError(f"{path}: expected {expected}")
        if not isinstance(value, python_type):
            raise SchemaError(f"{path}: expected {expected}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: value is not one of the allowed options")
    if isinstance(value, str) and "maxLength" in schema and len(value) > schema["maxLength"]:
        raise SchemaError(f"{path}: text is too long")
    if isinstance(value, (int, float)) and "minimum" in schema and value < schema["minimum"]:
        raise SchemaError(f"{path}: number is too small")
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise SchemaError(f"{path}: too many items")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                validate(item, item_schema, f"{path}[{index}]")
    if isinstance(value, dict):
        required = schema.get("required") or []
        for key in required:
            if key not in value:
                raise SchemaError(f"{path}: missing {key!r}")
        properties = schema.get("properties") or {}
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(properties)
            if extra:
                raise SchemaError(f"{path}: unexpected keys {sorted(extra)}")
        for key, sub_schema in properties.items():
            if key in value:
                validate(value[key], sub_schema, f"{path}.{key}")


def is_valid(value, schema) -> bool:
    try:
        validate(value, schema)
    except SchemaError:
        return False
    return True
