"""Clients and checks for the NodeNorm and NameRes services."""


def _freeze(value):
    """Return a hashable stand-in for *value*, recursing into containers.

    Lists and tuples keep their order, because NameRes and NodeNorm receive
    them in that order; sets do not have one to keep.
    """
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(v) for v in value)
    if isinstance(value, dict):
        return frozenset((k, _freeze(v)) for k, v in value.items())
    return value


def params_key(params: dict) -> frozenset:
    """The cache-key form of a request's keyword parameters.

    ``frozenset(params.items())`` raises ``TypeError: unhashable type: 'list'``
    as soon as one value is a list, and NameRes takes several of its filters as
    lists (``biolink_types`` on ``/bulk-lookup``, a repeated ``biolink_type``
    on ``/lookup``). So the values are frozen first.
    """
    return frozenset((k, _freeze(v)) for k, v in params.items())
