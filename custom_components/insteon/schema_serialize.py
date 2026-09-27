"""Serialize config schemas for the Insteon panel.

Home Assistant Core 2026.9 dropped the ``voluptuous-serialize`` package.
The core Insteon integration now converts schemas with ``probatio.to_field_list``.
Older cores still ship ``voluptuous_serialize``.
"""

from __future__ import annotations

from typing import Any

try:
    from probatio import to_field_list
except ImportError:  # Home Assistant < 2026.9

    import voluptuous_serialize

    def to_field_list(schema: Any, custom_serializer: Any = None) -> list[Any]:
        """Match ``probatio.to_field_list`` using the removed package."""
        if custom_serializer is None:
            return voluptuous_serialize.convert(schema)
        return voluptuous_serialize.convert(
            schema, custom_serializer=custom_serializer
        )


def serialize_schema(schema: Any, custom_serializer: Any = None) -> Any:
    """Return the frontend field list for a voluptuous schema."""
    if custom_serializer is None:
        return to_field_list(schema)
    return to_field_list(schema, custom_serializer=custom_serializer)
