# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""The work of one search process. Every worker is a separate process, so the operating system
can run each of them on a different processor core at the same time."""
import multiprocessing
import os
import signal
import time
import traceback
from dataclasses import dataclass

from search import explore

STEPS_PER_REPORT = 2000  # how often a worker reports its progress and looks whether it should pause or stop
SECONDS_BETWEEN_CHECKS = 0.1  # how often a paused worker checks whether it may continue


@dataclass
class WorkerReport:
    """A message from a worker to the coordinator."""
    worker: str
    state: str  # starting, working, paused, finished or failed
    task: int = 0
    steps: int = 0  # all steps made by this worker
    found_total: int = 0  # all schedules found by this worker
    found: list = ()  # new schedules that should be kept for the user
    partial_schedule: tuple = (0, 0)  # what the worker is just trying
    error: str = ""


def leave_if_application_died():
    """If the main application was killed, the worker must not stay in the computer forever."""
    if not multiprocessing.parent_process().is_alive():
        os._exit(1)


def run_worker(choices, tasks, most_kept, next_task, may_run, must_stop, reports):
    """Take a task, search it completely and repeat until there are no tasks or the search is stopped."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is handled only by the main application
    name = multiprocessing.current_process().name
    task = steps = found_total = 0
    try:
        while not must_stop.is_set():
            with next_task.get_lock():  # only one worker at a time may read and increase the number
                task = next_task.value
                next_task.value += 1
            if task >= len(tasks):
                break
            unfinished = [tasks[task]]
            while unfinished and not must_stop.is_set():
                leave_if_application_died()
                current = unfinished[-1]
                if not may_run.is_set():
                    reports.put(WorkerReport(name, "paused", task, steps, found_total, [], current))
                    # Not may_run.wait(): if a waiting process was killed, may_run.set() would wait for it forever.
                    while not may_run.is_set():
                        leave_if_application_died()
                        time.sleep(SECONDS_BETWEEN_CHECKS)
                    continue  # the search may have been stopped during the pause, so check it again
                found, new_steps = explore(choices, unfinished, STEPS_PER_REPORT)
                steps += new_steps
                # Copying of millions of schedules between processes would be slow, the rest is only counted.
                kept = found[:max(0, most_kept - found_total)]
                found_total += len(found)
                reports.put(WorkerReport(name, "working", task, steps, found_total, kept, current))
        reports.put(WorkerReport(name, "finished", task, steps, found_total))
    except Exception:
        reports.put(WorkerReport(name, "failed", task, steps, found_total, error=traceback.format_exc()))
