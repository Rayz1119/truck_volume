# -*- coding: utf-8 -*-
"""At-most-once-per-interval vision inference with a ring buffer and thermal guard.

Usage on the board (after camera + RKNN wrappers are available):

    from vision_ring import VisionRingWorker

    worker = VisionRingWorker(
        capture_fn=camera.grab,          # returns a frame / None
        infer_fn=state_model.predict,    # frame -> result dict
        ring_size=30,                    # 30 recent frames at most
        interval_s=1.0,                  # infer at most once per second
        hot_c=75.0,                      # pause above 75 C
        cool_c=65.0,                     # resume below 65 C
    )
    worker.start()
    result = worker.latest_result()
    worker.stop()

The capture thread only pushes the newest frame into RingBuffer; the worker
thread reads only the latest frame and runs inference once per interval.  If
inference is slower than capture, old frames are overwritten rather than
queued.  When the board is hot, inference is skipped until it cools down.
"""
import glob
import logging
import threading
import time

from ring_buffer import RingBuffer

log = logging.getLogger(__name__)


class ThermalGuard:
    """Read the hottest thermal zone and latch hot/cool states.

    hot_c / cool_c are degrees Celsius.  If no thermal zone is readable
    (e.g. on a development PC), the guard reports "not hot".
    """

    def __init__(self, hot_c=75.0, cool_c=65.0,
                 pattern='/sys/class/thermal/thermal_zone*/temp'):
        self.hot_c = float(hot_c)
        self.cool_c = float(cool_c)
        self.pattern = pattern
        self._hot = False

    def read_temperature(self):
        temps = []
        for path in glob.glob(self.pattern):
            try:
                with open(path, 'r') as fp:
                    raw = fp.read().strip()
                if not raw:
                    continue
                v = float(raw)
                if v > 1000.0:          # millidegrees Celsius
                    v /= 1000.0
                if v > 0:
                    temps.append(v)
            except Exception:
                continue
        return max(temps) if temps else None

    def is_hot(self, temp=None):
        if temp is None:
            temp = self.read_temperature()
        if temp is None:
            return self._hot
        if temp >= self.hot_c:
            self._hot = True
        elif temp <= self.cool_c:
            self._hot = False
        return self._hot


class VisionRingWorker:
    def __init__(self, capture_fn, infer_fn, ring_size=30, interval_s=1.0,
                 hot_c=75.0, cool_c=65.0, on_result=None, logger=None,
                 capture_idle_sleep=0.02, capture_interval_s=0.2):
        if interval_s <= 0:
            raise ValueError('interval_s must be > 0')
        self._capture_fn = capture_fn
        self._infer_fn = infer_fn
        self._ring = RingBuffer(ring_size)
        self._interval_s = float(interval_s)
        self._capture_idle_sleep = float(capture_idle_sleep)
        self._capture_interval_s = max(0.0, float(capture_interval_s))
        self._on_result = on_result
        self._log = logger or log
        self._thermal = ThermalGuard(hot_c=hot_c, cool_c=cool_c)
        self._stop_event = threading.Event()
        self._started = False
        self._capture_thread = None
        self._worker_thread = None
        self._last_seq = 0
        self._result_lock = threading.Lock()
        self._result = None
        self._last_result_time = 0.0
        self._last_infer_ms = 0.0
        self._infer_ok = 0
        self._infer_errors = 0
        self._capture_errors = 0
        self._hot_skips = 0
        self._last_hot_log = 0.0

    # ---- lifecycle -------------------------------------------------
    def start(self):
        if self._started:
            return
        self._started = True
        self._stop_event.clear()
        self._capture_thread = threading.Thread(
            target=self._capture_loop, name='vision-capture', daemon=True)
        self._worker_thread = threading.Thread(
            target=self._worker_loop, name='vision-worker', daemon=True)
        self._capture_thread.start()
        self._worker_thread.start()

    def stop(self, timeout=3.0):
        self._stop_event.set()
        for t in (self._capture_thread, self._worker_thread):
            if t is not None and t.is_alive():
                t.join(timeout)

    # ---- threads ---------------------------------------------------
    def _capture_loop(self):
        while not self._stop_event.is_set():
            t0 = time.monotonic()
            try:
                frame = self._capture_fn()
            except Exception:
                self._capture_errors += 1
                self._log.warning('vision capture failed', exc_info=True)
                self._stop_event.wait(0.5)
                continue
            if frame is not None:
                self._ring.push(frame)
            # Limit capture loop rate: a non-blocking capture_fn returning
            # immediately must not spin the CPU / heat the board.
            elapsed = time.monotonic() - t0
            wait = self._capture_interval_s - elapsed
            if wait > 0:
                self._stop_event.wait(wait)
            elif frame is None:
                self._stop_event.wait(self._capture_idle_sleep)

    def _worker_loop(self):
        while not self._stop_event.is_set():
            if self._stop_event.wait(self._interval_s):
                break
            temp = self._thermal.read_temperature()
            if self._thermal.is_hot(temp):
                self._hot_skips += 1
                now = time.monotonic()
                if now - self._last_hot_log > 60.0:
                    self._last_hot_log = now
                    self._log.warning(
                        'vision inference paused: temperature %.1f C >= %.1f C',
                        temp if temp is not None else -1.0, self._thermal.hot_c)
                continue
            latest = self._ring.latest_with_seq()
            if latest is None:
                continue
            seq, frame = latest
            if seq == self._last_seq:
                continue
            self._last_seq = seq
            t0 = time.monotonic()
            try:
                result = self._infer_fn(frame)
            except Exception:
                self._infer_errors += 1
                self._log.warning('vision inference failed', exc_info=True)
                continue
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            with self._result_lock:
                self._result = result
                self._last_result_time = time.time()
                self._last_infer_ms = elapsed_ms
                self._infer_ok += 1
            if self._on_result is not None:
                try:
                    self._on_result(result)
                except Exception:
                    self._log.warning('vision on_result failed', exc_info=True)

    # ---- readers ---------------------------------------------------
    def latest_result(self):
        with self._result_lock:
            return self._result

    def status(self):
        temp = self._thermal.read_temperature()
        with self._result_lock:
            result = {
                'temperature_c': temp,
                'hot': self._thermal.is_hot(temp),
                'last_infer_ms': self._last_infer_ms,
                'last_result_time': self._last_result_time,
                'infer_ok': self._infer_ok,
                'infer_errors': self._infer_errors,
                'hot_skips': self._hot_skips,
                'capture_errors': self._capture_errors,
            }
        result.update(self._ring.stats())
        return result
