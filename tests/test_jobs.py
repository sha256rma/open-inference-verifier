"""Work that goes on while pages are open."""
import threading
import time

from oiv.studio.jobs import Jobs


def until(true, seconds=5.0):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never came true"
        time.sleep(0.005)


def test_work_is_done_at_once_without_threads():
    jobs = Jobs(threaded=False)
    job = jobs.start("verify", "session-1", lambda job: job.tell("Half way", done=5) or "the result")
    assert job.state == "done" and job.result == "the result" and job.said == "Half way" and job.view == {"done": 5}
    assert jobs.get(job.id) is job and jobs.get("nothing") is None


def test_a_page_sees_how_far_it_has_come():
    jobs, go = Jobs(threaded=True), threading.Event()

    def work(job):
        job.tell("Loading", done=0, total=2)
        go.wait(5)
        job.tell(done=2)
        return 7

    job = jobs.start("verify", "session-1", work)
    until(lambda: job.view.get("total") == 2)
    assert job.state == "running" and job.busy and job.said == "Loading"
    go.set()
    until(lambda: not job.busy)
    assert job.state == "done" and job.result == 7 and job.view == {"done": 2, "total": 2} and job.said == "Loading"


def test_work_that_breaks_says_why():
    def work(job):
        raise ValueError("the file is gone")

    job = Jobs(threaded=False).start("verify", "session-1", work)
    assert job.state == "failed" and isinstance(job.error, ValueError) and not job.busy


def test_work_can_be_asked_to_stop():
    jobs = Jobs(threaded=True)
    job = jobs.start("ask", "host", lambda job: job.stop.wait(5))
    assert job.busy
    jobs.stop(job.id)
    until(lambda: not job.busy)
    assert job.state == "done" and job.stop.is_set()
    jobs.stop("nothing")


def test_the_same_work_is_started_once():
    jobs, go = Jobs(threaded=True), threading.Event()
    first = jobs.start("verify", "session-1", lambda job: go.wait(5))
    assert jobs.start("verify", "session-1", lambda job: None) is first, "a second press joins the first"
    other = jobs.start("verify", "session-2", lambda job: go.wait(5))
    assert other is not first
    assert jobs.latest("verify", "session-1") is first and jobs.latest("build", "session-1") is None
    go.set()
    until(lambda: not first.busy and not other.busy)
    again = jobs.start("verify", "session-1", lambda job: None)
    assert again is not first
    assert jobs.busy() == [] or all(job.busy for job in jobs.busy())


def test_old_work_is_let_go():
    jobs = Jobs(threaded=False, keep=3)
    made = [jobs.start("verify", f"session-{n}", lambda job: n) for n in range(5)]
    assert [jobs.get(job.id) is not None for job in made] == [False, False, True, True, True]


def test_work_that_runs_is_never_let_go():
    jobs, go = Jobs(threaded=True, keep=1), threading.Event()
    long = jobs.start("live", "gate", lambda job: go.wait(5))
    for n in range(3):
        until(lambda: not jobs.start("verify", f"s-{n}", lambda job: None).busy)
    assert jobs.get(long.id) is long
    go.set()
