"""Elapsed-time feedback for notebook opening, without changing project operations."""
from contextlib import contextmanager
from threading import Event, Thread
from time import monotonic
from ..context import get_context


class OpeningProgress:
    def __init__(self, *, heartbeat_seconds=10.0, debug=None):
        self.debug = get_context().debug if debug is None else debug
        self.started = monotonic()
        self.timings = []
        self.heartbeat_seconds = heartbeat_seconds

    @contextmanager
    def stage(self, label):
        started = monotonic()
        if self.debug:
            print(f'Opening: {label}… (total {started - self.started:.1f}s)', flush=True)
        stopped = Event()
        def heartbeat():
            while not stopped.wait(self.heartbeat_seconds):
                now = monotonic()
                print(f'Still {label.lower()}… {now - started:.1f}s in this stage '
                      f'(total {now - self.started:.1f}s)', flush=True)
        thread = Thread(target=heartbeat, daemon=True) if self.debug else None
        if thread is not None:
            thread.start()
        outcome = 'failed'
        try:
            yield
            outcome = 'completed'
        finally:
            stopped.set()
            if thread is not None:
                thread.join()
            now = monotonic()
            self.timings.append({'stage': label, 'state': outcome, 'elapsed_seconds': now - started})
            if self.debug or outcome == 'failed':
                print(f'{"Finished" if outcome == "completed" else "Failed"}: {label} — '
                      f'{now - started:.1f}s (total {now - self.started:.1f}s)', flush=True)

    def finish(self, project):
        project.opening_timings = list(self.timings)
        project.opening_elapsed_seconds = monotonic() - self.started
        if self.debug:
            print(f'Ready. Project opening took {project.opening_elapsed_seconds:.1f}s. '
                  'No construction or metric calculation was started.', flush=True)
        else:
            print('Ready. The project is open.', flush=True)


def prepare_worker(project, progress):
    """Separate worker startup from activation using the existing read-only route."""
    client = getattr(project, '_client', None)
    if client is not None:
        with progress.stage('Connect to the Networking session'):
            client.connect()
        with progress.stage('Start or check the Networking worker'):
            client._worker_request('get', '/projects/active')


def show_activation_timings(report, progress):
    if not progress.debug or not report.get('activation_timings'):
        return
    timings = report['activation_timings']
    print(f"Activation server breakdown — {timings['elapsed_seconds']:.1f}s total; nested durations overlap:", flush=True)
    for row in timings['stages']:
        calls = f" ({row['calls']} calls)" if row['calls'] > 1 else ''
        print(f"  {'  ' * row['depth']}{row['stage']}: {row['elapsed_seconds']:.3f}s{calls}", flush=True)
