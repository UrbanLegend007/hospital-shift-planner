# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""Controls the workers: starts them, pauses them, stops them and collects what they find.

Tools for communication between the processes:
  next_task  shared number with a lock - every task is given to exactly one worker
  may_run    event - set: workers search, cleared: workers sleep (pause)
  must_stop  event - set: workers end
  reports    queue - messages from the workers to the application
"""
import multiprocessing
import queue
import threading
import time
from datetime import datetime

from search import split_into_tasks
from worker import WorkerReport, run_worker

MOST_KEPT_BY_LIMIT = 10_000  # with a huge limit the other schedules are only counted
SECONDS_TO_STOP = 3  # a worker that does not end by itself in this time is terminated


def read_mode(text):
    """'ALL' -> ('ALL', 0), 'LIMIT 10' -> ('LIMIT', 10), 'TIMEOUT 2.5' -> ('TIMEOUT', 2.5)"""
    name, _, number = text.strip().upper().partition(" ")
    if name == "ALL" and not number:
        return name, 0
    if name == "LIMIT" and number.isdigit() and int(number) > 0:
        return name, int(number)
    if name == "TIMEOUT" and float(number or 0) > 0:
        return name, float(number)
    raise ValueError("mode must be ALL, LIMIT <number of schedules> or TIMEOUT <seconds>")


class SearchCoordinator:
    """One search from its start to its end. A restart creates a new coordinator."""

    def __init__(self, problem, settings, log, on_finish):
        self.problem = problem
        self.log = log
        self.on_finish = on_finish  # function called when the search ends
        self.mode_text = settings["mode"]
        self.mode, self.goal = read_mode(self.mode_text)
        self.tasks = split_into_tasks(problem.choices, settings["workers"] * settings["tasks_per_worker"])
        self.most_kept = min(self.goal, MOST_KEPT_BY_LIMIT) if self.mode == "LIMIT" else settings["saved_schedules"]
        self.schedules = []  # found schedules kept for the user
        self.found_count = 0  # number of all found schedules
        self.seconds = 0.0  # time of searching without pauses
        self.result = ""  # why the search ended
        self.started_at = None  # date and time
        self.stopped_at = None  # seconds of the monotonic clock

        # Synchronisation between processes. "spawn" starts workers in the same way on every operating system.
        context = multiprocessing.get_context("spawn")
        self.next_task = context.Value("q", 0)
        self.may_run = context.Event()
        self.must_stop = context.Event()
        self.reports = context.Queue()
        self.workers = [context.Process(target=run_worker, name=f"search-worker-{number + 1}", daemon=True,
                                        args=(problem.choices, self.tasks, self.most_kept, self.next_task,
                                              self.may_run, self.must_stop, self.reports))
                        for number in range(settings["workers"])]
        self.last_reports = {worker.name: WorkerReport(worker.name, "starting") for worker in self.workers}
        self.collector = threading.Thread(target=self._collect_reports, name="report-collector", daemon=True)

    # ---------- commands of the user (called from the main thread) ----------

    def start(self):
        self.started_at = datetime.now()
        self.log.write(f"search started: {self.problem.scenario.title}, mode {self.mode_text}, "
                       f"{len(self.workers)} workers, {len(self.tasks)} tasks")
        self.may_run.set()
        for worker in self.workers:
            worker.start()
            self.log.write(f"{worker.name} started as process {worker.pid}")
        self.collector.start()

    def is_active(self):
        return self.collector.is_alive()

    def pause(self):
        self.log.write("pause")
        self.may_run.clear()

    def resume(self):
        self.log.write("resume")
        self.may_run.set()

    def stop(self, reason):
        if self.must_stop.is_set():
            return  # the search is already ending for another reason
        self.log.write(f"stopping the search: {reason}")
        self.result = reason
        self.stopped_at = time.monotonic()
        self.must_stop.set()
        self.may_run.set()  # wake up paused workers, otherwise they would never notice that they should end

    # ---------- collecting of reports (runs in its own thread) ----------

    def _collect_reports(self):
        """Receive reports until all workers end. The main thread stays free for the commands of the user."""
        previous_time = saved_time = time.monotonic()
        try:
            while self._some_worker_is_active():
                try:
                    self._process_report(self.reports.get(timeout=0.1))
                except queue.Empty:
                    pass  # no news, but the time and the state of the processes still have to be checked
                now = time.monotonic()
                if self.may_run.is_set():
                    self.seconds += now - previous_time
                previous_time = now
                if now - saved_time > 1:  # after a power failure at most one second of records is missing
                    self.log.save_to_disk()
                    saved_time = now
                self._stop_when_goal_is_reached()
        except Exception as error:
            self.stop(f"INCOMPLETE - internal error: {error!r}")
        for worker in self.workers:
            worker.join(timeout=0.5)
            if worker.is_alive():
                worker.terminate()
        if not self.result:  # nobody stopped the search, so the workers searched all tasks to the end
            self.result = "COMPLETE - these are all existing schedules" if self.found_count else \
                "COMPLETE - no schedule fulfils all the rules"
        self.log.write(f"search ended: {self.result}, schedules found: {self.found_count}, time {self.seconds:.1f} s")
        self.log.save_to_disk()
        self.on_finish(self)

    def _some_worker_is_active(self):
        """Also recognises workers that crashed and those that do not react to stopping."""
        if self.stopped_at and time.monotonic() - self.stopped_at > SECONDS_TO_STOP:
            return False
        active = [worker for worker in self.workers if self.last_reports[worker.name].state not in ("finished", "failed")]
        for worker in active:
            if worker.exitcode:  # None: still running, 0: ended correctly, anything else: crashed
                self._process_report(WorkerReport(worker.name, "failed", error=f"process ended with code {worker.exitcode}"))
        return bool(active)

    def _process_report(self, report):
        previous = self.last_reports[report.worker]
        self.last_reports[report.worker] = report
        if (report.state, report.task) != (previous.state, previous.task):
            self.log.write(f"{report.worker}: {report.state}, task {report.task + 1}, steps {report.steps}, "
                           f"found {report.found_total} {report.error}")
        if report.state == "failed":
            self.stop(f"INCOMPLETE - {report.worker} crashed, use the command restart")
        self.found_count += report.found_total - previous.found_total
        if self.mode == "LIMIT":
            self.found_count = min(self.found_count, self.goal)  # more workers can exceed the limit at the same moment
        for schedule in report.found[:self.most_kept - len(self.schedules)]:
            self.schedules.append(schedule)
            self.log.write(f"schedule {len(self.schedules)}: {self._describe(schedule)}")

    def _stop_when_goal_is_reached(self):
        if self.mode == "LIMIT" and self.found_count >= self.goal:
            self.stop(f"LIMIT REACHED - {self.goal} schedules were wanted, more of them may exist")
        elif self.mode == "TIMEOUT" and self.seconds >= self.goal:
            self.stop("TIME IS UP - more schedules may exist")

    # ---------- information for the user ----------

    def _describe(self, schedule):
        scenario = self.problem.scenario
        return "; ".join(f"{scenario.slot_name(*slot)}: {', '.join(self.problem.team_names(schedule, slot))}"
                         for slot in scenario.slots)

    def status_text(self):
        """A table with the activity of the whole search and of every worker."""
        state = "ENDED" if not self.is_active() else "RUNNING" if self.may_run.is_set() else "PAUSED"
        steps = sum(report.steps for report in self.last_reports.values())
        lines = [f"{state} | mode {self.mode_text} | time {self.seconds:.1f} s | "
                 f"schedules found: {self.found_count:,}",
                 f"tasks taken: {min(self.next_task.value, len(self.tasks)):,} of {len(self.tasks):,} | "
                 f"steps: {steps:,} ({steps / max(self.seconds, 0.1):,.0f} per second)",
                 "", f"{'worker':<18}{'state':<10}{'task':>7}{'steps':>15}{'found':>13}   last tried shift"]
        for report in self.last_reports.values():
            schedule, position = report.partial_schedule
            task = activity = "-"
            if position > 0 and report.state in ("working", "paused"):
                slot = self.problem.slots[position - 1]
                task = report.task + 1
                activity = f"{self.problem.scenario.slot_name(*slot)}: {', '.join(self.problem.team_names(schedule, slot))}"
            lines.append(f"{report.worker:<18}{report.state:<10}{task:>7}{report.steps:>15,}"
                         f"{report.found_total:>13,}   {activity}")
        if self.is_active() and not self.found_count and self.seconds > 5:
            lines.append("Nothing found yet. The command 'explain' can tell whether any schedule exists.")
        return "\n".join(lines)
