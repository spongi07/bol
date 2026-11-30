"""Decoder for Nuxt 3 ``__NUXT_DATA__`` payloads (the "devalue" format).

The payload is a flat JSON array. Index 0 is the root value; inside objects and
arrays, integers point to other positions in the array. A handful of tagged
arrays (``["Reactive", 5]``, ``["Date", "..."]``) wrap values.
"""

from __future__ import annotations

import json
from typing import Any

_WRAPPERS = {"Reactive", "ShallowReactive", "Ref", "ShallowRef", "NuxtError", "Island"}
_EMPTY = {"EmptyRef", "EmptyShallowRef"}


def revive(payload: list[Any]) -> Any:
    """Turn a devalue array into plain Python objects."""
    cache: dict[int, Any] = {}

    def ref(i: int) -> Any:
        if i < 0:  # devalue uses negative numbers for undefined/NaN/etc.
            return None
        if i in cache:
            return cache[i]
        value = payload[i]
        if isinstance(value, list):
            if value and isinstance(value[0], str):
                tag = value[0]
                if tag in _WRAPPERS:
                    cache[i] = None
                    out = ref(value[1]) if len(value) > 1 else None
                    cache[i] = out
                    return out
                if tag in _EMPTY:
                    cache[i] = None
                    return None
                if tag == "Date":
                    cache[i] = value[1]
                    return value[1]
                if tag == "Set":
                    out_set: list[Any] = []
                    cache[i] = out_set
                    out_set.extend(ref(x) for x in value[1:])
                    return out_set
                if tag == "Map":
                    out_map: dict[Any, Any] = {}
                    cache[i] = out_map
                    items = value[1:]
                    for k, v in zip(items[::2], items[1::2]):
                        out_map[ref(k)] = ref(v)
                    return out_map
            out_list: list[Any] = []
            cache[i] = out_list
            out_list.extend(_child(x) for x in value)
            return out_list
        if isinstance(value, dict):
            out_dict: dict[str, Any] = {}
            cache[i] = out_dict
            for k, v in value.items():
                out_dict[k] = _child(v)
            return out_dict
        cache[i] = value
        return value

    def _child(x: Any) -> Any:
        if isinstance(x, int) and not isinstance(x, bool):
            return ref(x)
        return x

    return ref(0)


def extract_from_html(html: str) -> Any | None:
    """Find the ``__NUXT_DATA__`` script in a page and decode it."""
    marker = 'id="__NUXT_DATA__"'
    start = html.find(marker)
    if start < 0:
        return None
    start = html.find(">", start) + 1
    end = html.find("</script>", start)
    if start <= 0 or end < 0:
        return None
    return revive(json.loads(html[start:end]))


def encode(value: Any) -> list[Any]:
    """Encode plain Python data into devalue format (used by the tests)."""
    out: list[Any] = []

    def add(v: Any) -> int:
        idx = len(out)
        out.append(None)
        if isinstance(v, dict):
            out[idx] = {k: add(x) for k, x in v.items()}
        elif isinstance(v, list):
            out[idx] = [add(x) for x in v]
        else:
            out[idx] = v
        return idx

    add(value)
    return out
