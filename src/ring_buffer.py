# -*- coding: utf-8 -*-
"""Thread-safe fixed-size ring buffer.

push() appends the newest item and overwrites the oldest one when full.
No unbounded history is kept, so a slow consumer cannot grow memory.
"""
import threading
from collections import deque


class RingBuffer:
    def __init__(self, maxlen=30):
        maxlen = int(maxlen)
        if maxlen <= 0:
            raise ValueError('maxlen must be > 0')
        self._maxlen = maxlen
        self._items = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._seq = 0
        self._dropped = 0

    @property
    def maxlen(self):
        return self._maxlen

    def __len__(self):
        with self._lock:
            return len(self._items)

    def push(self, item):
        """Append item; return its sequence number (starts at 1)."""
        with self._lock:
            if len(self._items) == self._maxlen:
                self._dropped += 1
            self._seq += 1
            self._items.append((self._seq, item))
            return self._seq

    def latest(self):
        with self._lock:
            if not self._items:
                return None
            return self._items[-1][1]

    def latest_with_seq(self):
        """Return (seq, item), or None when empty."""
        with self._lock:
            if not self._items:
                return None
            return self._items[-1]

    def snapshot(self):
        """Return a list of (seq, item) from oldest to newest."""
        with self._lock:
            return list(self._items)

    def clear(self):
        with self._lock:
            self._items.clear()

    def stats(self):
        with self._lock:
            return {
                'size': len(self._items),
                'maxlen': self._maxlen,
                'seq': self._seq,
                'dropped': self._dropped,
            }
