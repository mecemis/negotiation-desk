"""JSON schemas that every provider accepts."""

from typing import Any

from pydantic import BaseModel

_DROPPED = {"default", "$schema", "$defs"}


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Inlines references, requires every property and allows no others."""
    raw = model.model_json_schema()
    definitions = raw.get("$defs", {})

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return clean(definitions[node["$ref"].rsplit("/", 1)[-1]])
        properties = node.get("properties")
        cleaned = {k: clean(v) for k, v in node.items() if k not in _DROPPED and k != "properties"}
        if isinstance(properties, dict):
            cleaned["properties"] = {name: _untitled(clean(value)) for name, value in properties.items()}
            cleaned |= {"required": list(properties), "additionalProperties": False}
        return cleaned

    schema: dict[str, Any] = clean(raw)
    return {"title": model.__name__, "description": f"A {model.__name__} object.", **schema}


def _untitled(node: Any) -> Any:
    return {k: v for k, v in node.items() if k != "title"} if isinstance(node, dict) else node
