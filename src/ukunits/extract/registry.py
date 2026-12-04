"""Pick an extractor by name, so choosing between implementations is configuration, not code.

Each factory receives the shared dependencies it may need as keyword arguments and
ignores the rest. Extractors register themselves with `@register("<name>")`.
"""

from __future__ import annotations

from collections.abc import Callable

from .base import UnitExtractor

Factory = Callable[..., UnitExtractor]
_FACTORIES: dict[str, Factory] = {}


def register(name: str) -> Callable[[Factory], Factory]:
    def deco(factory: Factory) -> Factory:
        _FACTORIES[name] = factory
        return factory

    return deco


def available() -> list[str]:
    return sorted(_FACTORIES)


def build(name: str, **deps) -> UnitExtractor:
    if name not in _FACTORIES:
        raise KeyError(f"unknown extractor {name!r}; available: {available()}")
    extractor = _FACTORIES[name](**deps)
    if not isinstance(extractor, UnitExtractor):
        raise TypeError(f"{name!r} factory did not return a UnitExtractor")
    return extractor
