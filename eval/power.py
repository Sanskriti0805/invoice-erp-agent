"""Sample the GPU's power draw while a run is going, so energy per invoice is measured, not guessed.

Uses `nvidia-smi`, which reports the board's draw in watts. It covers the GPU only: not the CPU,
the screen, or the Odoo containers. The README says so next to the number.
"""
import subprocess
import threading
import time


class GpuPower:
    def __init__(self, interval_ms: int = 500):
        self.interval_ms = interval_ms
        self.samples: list[tuple[float, float]] = []      # (perf_counter time, watts)
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self):
        try:
            self._proc = subprocess.Popen(
                ["nvidia-smi", "--query-gpu=power.draw", "--format=csv,noheader,nounits",
                 "-lms", str(self.interval_ms)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except FileNotFoundError:
            return self
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()
        return self

    def _read(self):
        for line in self._proc.stdout:
            try:
                self.samples.append((time.perf_counter(), float(line.strip())))
            except ValueError:
                pass

    def __exit__(self, *exc):
        if self._proc:
            self._proc.terminate()

    def watt_hours(self, t0: float, t1: float) -> float | None:
        """Energy between two perf_counter times, by summing sample x interval."""
        pts = [w for t, w in self.samples if t0 <= t <= t1]
        if not pts:
            return None
        return sum(pts) / len(pts) * (t1 - t0) / 3600

    def mean_watts(self, t0: float, t1: float) -> float | None:
        pts = [w for t, w in self.samples if t0 <= t <= t1]
        return sum(pts) / len(pts) if pts else None
