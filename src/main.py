# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""Console application: reads commands of the user and passes them to the other parts of the program."""
import multiprocessing
import os
import shutil
import subprocess
import sys
import traceback
import webbrowser
from pathlib import Path

from explainer import explain
from roster_problem import RosterProblem
from run_log import RunLog, describe_old_logs
from scenario import Scenario, load_json
from schedule_report import as_text, schedule_table, totals_table, write_web_page
from search_coordinator import SearchCoordinator, read_mode

PROJECT_FOLDER = Path(__file__).resolve().parent.parent
SCENARIO_FOLDER = PROJECT_FOLDER / "scenarios"
LOG_FOLDER = PROJECT_FOLDER / "logs"
RESULT_FOLDER = PROJECT_FOLDER / "results"
HELP = """
  load [NAME]        choose a scenario by a part of its name (without a name: list all scenarios)
  new NAME           create a scenario from the template and open it in Notepad
  edit               open the current scenario in Notepad (changes are used by start and restart)
  set [NAME VALUE]   change a setting: set mode ALL | set mode LIMIT 10 | set mode TIMEOUT 30 | set workers 4
  start              start searching for schedules
  status             show what the search and every worker are doing
  pause, resume      interrupt the search and continue
  restart            stop the search, read the scenario again and start from the beginning
  explain            count the schedules by another method, or find the rules that make them impossible
  show [NUMBER]      print a found schedule
  open               open the kept schedules as a web page (for reading and printing)
  history            show how the previous runs of the application ended
  quit               stop everything and close the application"""


def check_settings(settings):
    """Raise an error when a setting has a wrong value, and replace 0 workers by the number of processor cores."""
    read_mode(settings["mode"])
    for name, lowest, highest in (("workers", 0, 60), ("tasks_per_worker", 1, 1000), ("saved_schedules", 1, 100_000)):
        if not lowest <= settings[name] <= highest:
            raise ValueError(f"{name} must be from {lowest} to {highest}")
    return {**settings, "mode": settings["mode"].upper(), "workers": settings["workers"] or min(os.cpu_count(), 60)}


class Application:
    def __init__(self):
        self.settings = check_settings(load_json(PROJECT_FOLDER / "config.json"))
        self.scenario_path = PROJECT_FOLDER / self.settings.pop("scenario")
        self.log = RunLog(LOG_FOLDER)
        self.coordinator = None  # the current or the last search
        self.explainer = None  # the process that prepares an explanation
        self.web_page = None  # the file with the last results
        self.commands = {"help": self.help, "load": self.load, "new": self.new, "edit": self.edit, "set": self.set,
                         "start": self.start, "status": self.status, "pause": self.pause, "resume": self.resume,
                         "restart": self.restart, "explain": self.explain, "show": self.show, "open": self.open,
                         "history": self.history}

    def run(self):
        """Read commands until the user quits. Nothing is calculated before the command start."""
        print("HOSPITAL SHIFT PLANNER")
        for description in describe_old_logs(LOG_FOLDER, self.log.name, 1):
            print(f"Previous run: {description}")
        command = "help"
        while command != "quit":
            self._execute(command)
            try:
                command = input("> ").strip().lower()
            except (EOFError, KeyboardInterrupt):  # closed input or Ctrl+C
                command = "quit"
        self._stop_search("STOPPED by the user")
        if self.explainer:
            self.explainer.terminate()
        self.log.close()

    def _execute(self, command):
        """Run one command. A mistake must never end the whole application."""
        name, _, argument = command.partition(" ")
        if name not in self.commands:
            print("Unknown command, type help.")
            return
        self.log.write(f"command: {command}")
        try:
            self.commands[name](argument.strip())
        except ValueError as error:  # a mistake of the user
            print(f"Error: {error}")
            self.log.write(f"error: {error}")
        except Exception as error:  # everything else, the details are stored for a later analysis
            print(f"Unexpected error: {error!r}. Details are in the folder logs.")
            self.log.write(traceback.format_exc())

    # ---------- preparation ----------

    def help(self, _):
        print(HELP)
        self.set("")

    def load(self, name):
        paths = sorted(SCENARIO_FOLDER.glob("*.json"))
        matching = [path for path in paths if name in path.stem.lower()]
        if not name or len(matching) != 1:
            print("Choose one scenario by a part of its name:", *[f"  {path.stem}" for path in matching or paths], sep="\n")
            return
        self.scenario_path = matching[0]  # also a file with a mistake can be chosen, so that it can be edited
        scenario = self._read_problem().scenario
        print(f"Loaded: {scenario.title} ({len(scenario.doctor_names)} doctors, {len(scenario.days)} days)")

    def new(self, name):
        path = SCENARIO_FOLDER / f"{name}.json"
        if not name or path.exists():
            raise ValueError("write a name that is not used yet, for example: new exam")
        shutil.copy(SCENARIO_FOLDER / "0_template.json", path)
        self.scenario_path = path
        print(f"Created {path}. Edit it, save it and type start.")
        self.edit("")

    def edit(self, _):
        subprocess.Popen(["notepad.exe", str(self.scenario_path)])

    def set(self, text):
        name, _, value = text.partition(" ")
        if name:
            if name not in self.settings:
                raise ValueError(f"unknown setting '{name}'")
            value = type(self.settings[name])(value)  # numbers stay numbers and texts stay texts
            self.settings = check_settings({**self.settings, name: value})
            print("The change will be used by the next start or restart.")
        print(f"Scenario: {self.scenario_path.stem} | Settings:",
              ", ".join(f"{name} = {value}" for name, value in self.settings.items()))

    def _read_problem(self):
        """Read the scenario, check it and warn about rules that are dangerous for doctors and patients."""
        problem = RosterProblem(Scenario(load_json(self.scenario_path)))
        risky_pairs = problem.shifts_without_break()
        if risky_pairs:
            print(f"WARNING: one doctor may work two shifts without a break, for example {risky_pairs[0]} "
                  f"(possible cases: {len(risky_pairs)}).")
        return problem

    # ---------- control of the search ----------

    def _is_searching(self):
        return self.coordinator is not None and self.coordinator.is_active()

    def start(self, _):
        if self._is_searching():
            raise ValueError("the search is already running, use pause, resume, restart or status")
        self._start_search(self._read_problem())

    def _start_search(self, problem):
        self.coordinator = SearchCoordinator(problem, self.settings, self.log, self._search_ended)
        self.coordinator.start()
        print(f"Search started: {problem.scenario.title} | mode {self.settings['mode']} | {self.settings['workers']} workers")

    def _search_ended(self, coordinator):
        """Called from the collecting thread when the search ends for any reason."""
        summary = f"{coordinator.result}. Schedules found: {coordinator.found_count:,}. Time: {coordinator.seconds:.1f} s."
        print(f"\n{summary}")
        if coordinator.schedules:
            path = RESULT_FOLDER / f"{self.log.name}_{coordinator.started_at:%H-%M-%S}.html"
            write_web_page(coordinator.problem, coordinator.schedules, summary, path)
            self.web_page = path
            print(f"Kept schedules: {len(coordinator.schedules)}. Use show or open.")
        else:
            print("Use explain to find out whether any schedule exists and which rules prevent it.")
        print("> ", end="", flush=True)

    def _stop_search(self, reason):
        if self._is_searching():
            self.coordinator.stop(reason)
            self.coordinator.collector.join(timeout=5)

    def status(self, _):
        print(self.coordinator.status_text() if self.coordinator else "Nothing has been started yet.")

    def pause(self, _):
        if not self._is_searching() or not self.coordinator.may_run.is_set():
            raise ValueError("there is no running search")
        self.coordinator.pause()
        print("Paused. Use resume to continue.")

    def resume(self, _):
        if not self._is_searching() or self.coordinator.may_run.is_set():
            raise ValueError("there is no paused search")
        self.coordinator.resume()
        print("The search continues.")

    def restart(self, _):
        problem = self._read_problem()  # first of all: a mistake in the file must not destroy the running search
        self._stop_search("STOPPED by restart")
        self._start_search(problem)

    # ---------- results ----------

    def explain(self, _):
        data = load_json(self.scenario_path)
        RosterProblem(Scenario(data))  # only a check, mistakes in the file are reported here
        if self.explainer:
            self.explainer.terminate()  # an older explanation is not needed any more
        context = multiprocessing.get_context("spawn")
        self.explainer = context.Process(target=explain, args=(data,), name="rule-explainer", daemon=True)
        self.explainer.start()
        print("Preparing the explanation, other commands can be used in the meantime...")

    def show(self, text):
        number = int(text or 1)
        kept = self.coordinator.schedules if self.coordinator else []
        if not 1 <= number <= len(kept):
            raise ValueError(f"schedule {number} is not available, kept schedules: {len(kept)}")
        problem, schedule = self.coordinator.problem, kept[number - 1]
        print(f"Schedule {number}", as_text(schedule_table(problem, schedule)), "",
              as_text(totals_table(problem, schedule)), "",
              f"Broken wishes of doctors: {problem.count_broken_wishes(schedule)}", sep="\n")

    def open(self, _):
        if not self.web_page:
            raise ValueError("the page is created when a search ends with at least one schedule")
        webbrowser.open(self.web_page.as_uri())

    def history(self, _):
        print(*describe_old_logs(LOG_FOLDER, self.log.name, 10) or ["No previous runs."], sep="\n")


if __name__ == "__main__":  # worker processes import this file too, but they must not start the application
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or newer is required.")
    try:
        Application().run()
    except (KeyError, TypeError, ValueError, OSError) as start_error:
        sys.exit(f"The application cannot start, check config.json: {start_error!r}")
