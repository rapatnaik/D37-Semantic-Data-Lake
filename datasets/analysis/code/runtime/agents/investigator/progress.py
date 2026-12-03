"""Plain-text progress on stderr, including heartbeats for long waits."""
from contextlib import contextmanager
import sys
import threading
import time


class Progress:
    def __init__(self, *, enabled=False, verbose=False, stream=None, interval=30):
        self.enabled = enabled
        self.verbose = verbose
        self.stream = stream if stream is not None else sys.stderr
        self.interval = interval
        self.started = time.monotonic()
        self.stage = 'setup'
        self.lock = threading.Lock()

    def emit(self, stage, message, *, detail=False):
        if detail and not self.verbose:
            return
        self.stage = stage
        if not self.enabled:
            return
        elapsed = int(time.monotonic() - self.started)
        with self.lock:
            print(f'[{elapsed // 60:02d}:{elapsed % 60:02d}] {stage.capitalize()}: '
                  + str(message).replace('\n', ' '), file=self.stream, flush=True)

    @contextmanager
    def waiting(self, stage, message, *, detail=False):
        self.emit(stage, message, detail=detail)
        if not self.enabled or (detail and not self.verbose):
            yield
            return
        stop = threading.Event()
        started = time.monotonic()
        def heartbeat():
            while not stop.wait(self.interval):
                elapsed = int(time.monotonic() - started)
                self.emit(stage, f'Still working — {elapsed}s in this step')
        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()
