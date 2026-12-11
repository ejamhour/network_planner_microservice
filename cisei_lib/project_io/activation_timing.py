"""Opt-in request-local activation timings; no checkpoint or planning state."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

_current = ContextVar('activation_timings', default=None)


@contextmanager
def collect_activation_timings(enabled):
    collector = {'rows': {}, 'stack': []} if enabled else None
    token = _current.set(collector)
    started = perf_counter()
    result = {}
    try:
        yield result
    finally:
        if collector is not None:
            result.update(elapsed_seconds=perf_counter() - started,
                          stages=list(collector['rows'].values()))
        _current.reset(token)


@contextmanager
def activation_stage(label):
    collector = _current.get()
    if collector is None:
        yield
        return
    path = (*collector['stack'], label)
    row = collector['rows'].setdefault(path, {'stage': label, 'depth': len(path)-1,
                                            'calls': 0, 'elapsed_seconds': 0.0})
    collector['stack'].append(label)
    started = perf_counter()
    try:
        yield
    finally:
        row['elapsed_seconds'] += perf_counter() - started
        row['calls'] += 1
        collector['stack'].pop()


def timed_activation(label):
    def decorate(function):
        @wraps(function)
        def measured(*args, **kwargs):
            with activation_stage(label):
                return function(*args, **kwargs)
        return measured
    return decorate
