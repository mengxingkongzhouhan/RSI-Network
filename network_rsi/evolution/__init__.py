"""Public evolution API."""

__all__ = [
    "HERE",
    "PROFILES",
    "ENGINES",
    "Profile",
    "configure",
    "offline_controller",
    "offline_router",
    "offline_candidate",
    "duplicate_weight",
    "worker_context",
    "global_migrations",
    "adrs",
    "build_search",
]


def __getattr__(name):
    # Loading feedback or trials alone must not require the C++ prompt headers.
    if name not in __all__:
        raise AttributeError(name)
    from . import search

    return getattr(search, name)
