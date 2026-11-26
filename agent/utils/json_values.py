"""JSON values, and the one way to rewrite every string inside one."""

from collections.abc import Callable

from pydantic import TypeAdapter

type Json = str | int | float | bool | None | list[Json] | dict[str, Json]
JSON: TypeAdapter[Json] = TypeAdapter(Json)
JSON_OBJECT: TypeAdapter[dict[str, Json]] = TypeAdapter(dict[str, Json])


def map_strings(value: Json, change: Callable[[str], str]) -> Json:
    """The same structure, with `change` applied to every string in it."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [map_strings(item, change) for item in value]
    if isinstance(value, dict):
        return {key: map_strings(item, change) for key, item in value.items()}
    return value
