"""Notebook feedback for a single server request, with no polling or extra batches."""
from contextlib import contextmanager
from html import escape
from threading import Event, Thread, current_thread, main_thread
from time import monotonic

from IPython import get_ipython
from IPython.display import display
from ipywidgets import HTML


@contextmanager
def activity(widget, label, *, interval=1.0):
    started = monotonic()
    stop = Event()

    def update():
        elapsed = int(monotonic() - started)
        widget.value = (f'<div role="status"><progress aria-label="{escape(label)}"></progress> '
                        f'{escape(label)} · {elapsed} s</div>')

    def tick():
        while not stop.wait(interval):
            update()

    update()
    timer = Thread(target=tick, daemon=True)
    timer.start()
    try:
        yield
    finally:
        stop.set()
        timer.join()
        widget.value = ""


@contextmanager
def metric_progress(level):
    # Panels own their status widget and invoke the SDK in a worker thread.
    if current_thread() is not main_thread() or getattr(get_ipython(), "kernel", None) is None:
        yield
        return
    label = "Preparando dados dos enlaces"
    if level is not None:
        label += f" · nível {level}"
    widget = HTML()
    try:
        with activity(widget, label):
            display(widget)
            yield
    finally:
        widget.close()
