"""Work of the local LLM done while the analyst keeps using the screen.

Streamlit runs the whole page again at each click, which would stop a long call: the call
runs in its own thread, and the page looks at it from time to time. The work is kept by the
server, so it also survives a refresh of the page.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock, Thread
from typing import Any


@dataclass
class Work:
    about: Any  # what the page needs to use the result, such as the question
    step: str | None = None  # what is being done now, as the call tells it
    result: Any = None
    error: str | None = None
    done: bool = False
    started: float = field(default_factory=time.monotonic)

    @property
    def seconds(self) -> int:
        return int(time.monotonic() - self.started)


class Workshop:
    """The works in progress, one at most for each key."""

    def __init__(self) -> None:
        self.works: dict[tuple, Work] = {}
        self.lock = Lock()

    def start(self, key: tuple, call: Callable[[Callable[[str], None]], Any], about=None) -> bool:
        """Run `call` in the background; it is given a function to tell its steps with.
        False when a work with this key is not finished and taken yet."""
        with self.lock:
            if key in self.works:
                return False
            work = self.works[key] = Work(about)

        def follow(step: str) -> None:
            work.step = step

        def run() -> None:
            try:
                work.result = call(follow)
            except Exception as error:  # told to the analyst: nobody else would see it
                work.error = str(error) or type(error).__name__
            finally:
                work.done = True

        Thread(target=run, daemon=True).start()
        return True

    def running(self, key: tuple) -> Work | None:
        work = self.works.get(key)
        return work if work and not work.done else None

    def take(self, key: tuple) -> Work | None:
        """A finished work, given once."""
        with self.lock:
            work = self.works.get(key)
            return self.works.pop(key) if work and work.done else None


@lru_cache
def workshop() -> Workshop:
    """The one of the server, the same from one run of the page to the next."""
    return Workshop()
