"""Live view: one stream from the appliance for everyone who watches a camera.

A viewer always gets the newest picture, so a slow phone skips some instead of
falling behind, and never slows down anyone else.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from typing import Protocol

from .client import ApplianceError

log = logging.getLogger(__name__)
MAX_VIEWERS = 8
MAX_FEEDS = 2  # different cameras or sizes at the same time, for one old appliance
MAX_SECONDS = 600
PATIENCE = 20.0  # seconds without a new picture


class Source(Protocol):
    """Where the pictures come from. `cancel` may be called from another thread, and
    ends the iteration soon after."""

    def __iter__(self) -> Iterator[bytes]: ...
    def cancel(self) -> None: ...


class _Feed:
    def __init__(self, source: Source) -> None:
        self.source = source
        self.viewers = 0
        self.number = 0
        self.picture = b""
        self.ended = False
        self.error: ApplianceError | None = None


class Viewer:
    """One person who watches. `paused` tells that the time was up, in contrast to a
    camera that stopped."""

    def __init__(self, live: Live, feed: _Feed) -> None:
        self._live, self._feed = live, feed
        self._until, self._seen = live.clock() + MAX_SECONDS, 0
        self._open, self.paused = True, False

    def __iter__(self) -> Iterator[bytes]:
        return self

    def __next__(self) -> bytes:
        feed = self._feed
        if self._live.clock() >= self._until:
            self.paused = True
            raise StopIteration
        with self._live.changed:
            self._live.changed.wait_for(lambda: feed.ended or feed.number != self._seen, PATIENCE)
            if feed.number != self._seen:
                self._seen = feed.number
                return feed.picture
        raise feed.error or ApplianceError("the camera stopped sending pictures")

    def close(self) -> None:
        if self._open:
            self._open = False
            self._live.leave(self._feed)


class Live:
    def __init__(
        self, source: Callable[[str, str], Source], clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._source, self.clock = source, clock
        self._feeds: dict[tuple[str, str], _Feed] = {}
        self._watching = 0  # also those whose feed has ended, until they leave
        self.changed = threading.Condition()

    def watch(self, camera: str, resolution: str) -> Viewer:
        """New pictures until the viewer is closed, or ten minutes are over. Raises
        ApplianceError if there is no room for another viewer."""
        key = (camera, resolution)
        with self.changed:
            feed = self._feeds.get(key)
            if self._watching >= MAX_VIEWERS:
                raise ApplianceError("too many people are watching already")
            if feed is None:
                if len(self._feeds) >= MAX_FEEDS:
                    raise ApplianceError("others are watching in two other sizes already")
                feed = self._feeds[key] = _Feed(self._source(camera, resolution))
                threading.Thread(
                    target=self._run, args=(feed,), name="live-view", daemon=True
                ).start()
            feed.viewers += 1
            self._watching += 1
            return Viewer(self, feed)

    def leave(self, feed: _Feed) -> None:
        with self.changed:
            feed.viewers -= 1
            self._watching -= 1
            if feed.viewers:
                return
            self._forget(feed)  # the next viewer gets a stream of their own
        feed.source.cancel()

    def _forget(self, feed: _Feed) -> None:
        for key in [k for k, f in self._feeds.items() if f is feed]:
            del self._feeds[key]

    def _run(self, feed: _Feed) -> None:
        try:
            for picture in feed.source:
                with self.changed:
                    feed.picture = picture
                    feed.number += 1
                    self.changed.notify_all()
        except ApplianceError as exc:
            feed.error = exc
        except Exception:
            if feed.viewers:  # otherwise it was cut off on purpose
                log.exception("live view failed")
            feed.error = ApplianceError("live view failed")
        finally:
            with self.changed:
                feed.ended = True
                self._forget(feed)
                self.changed.notify_all()
