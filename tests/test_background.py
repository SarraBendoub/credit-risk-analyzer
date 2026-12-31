"""The work of the local LLM, done while the screen stays usable."""

import time
from threading import Event

from credit_risk.ui.background import Work, Workshop

KEY = ("question", 1)


def finished(works: Workshop) -> Work:
    for _ in range(200):
        if work := works.take(KEY):
            return work
        time.sleep(0.01)
    raise AssertionError("the work did not finish")


def test_a_work_tells_its_step_then_gives_its_result_once():
    works, told, ready = Workshop(), Event(), Event()

    def call(follow):
        follow("search_notes")
        told.set()
        ready.wait(5)
        return "answer"

    assert works.start(KEY, call, about="the question")
    assert told.wait(5)
    assert works.running(KEY).step == "search_notes"
    assert works.take(KEY) is None  # not finished
    assert not works.start(KEY, call)  # one at a time for a document
    assert works.start(("question", 2), lambda follow: "other")  # another document
    ready.set()
    work = finished(works)
    assert (work.about, work.result, work.error) == ("the question", "answer", None)
    assert works.take(KEY) is None
    assert works.start(KEY, call)  # free again


def test_a_failure_is_told_and_does_not_stay_running():
    works = Workshop()

    def call(follow):
        raise RuntimeError("Is Ollama running?")

    works.start(KEY, call)
    assert finished(works).error == "Is Ollama running?"
