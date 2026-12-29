"""Public evolution API."""

__all__ = [
    "HERE",
    "ENGINES",
    "AdrsSearch",
    "configure",
    "worker_context",
    "global_migrations",
    "adrs",
    "build_search",
]


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(name)
    from . import search

    return getattr(search, name)
