# Hospital Shift Planner - documentation

| | |
|---|---|
| Author | Lukáš Urbanec |
| Contact | urbanec@spsejecna.cz |
| School | Střední průmyslová škola elektrotechnická, Praha 2, Ječná 30 |
| Type of work | School project |
| Date | 30 December 2026 |
| Version | 1.0 |

## Contents

1. [Requirements](#1-requirements)
2. [Architecture](#2-architecture)
3. [How the application runs](#3-how-the-application-runs)
4. [Parallel search](#4-parallel-search)
5. [Interfaces, dependencies and libraries](#5-interfaces-dependencies-and-libraries)
6. [Installation and use](#6-installation-and-use)
7. [Configuration and data format](#7-configuration-and-data-format)
8. [Error states](#8-error-states)
9. [Logs and analysis after a crash](#9-logs-and-analysis-after-a-crash)
10. [Testing](#10-testing)
11. [Limits and known problems](#11-limits-and-known-problems)
12. [Versions](#12-versions)
13. [Authorship, licence and legal notes](#13-authorship-licence-and-legal-notes)

## 1. Requirements

The user is a person who plans shifts in a small hospital. The application has to:

| Number | Requirement | Where it is solved |
|---|---|---|
| R1 | plan day and night shifts for different hospitals, doctors, qualifications and rules | `scenario.py`, files in `scenarios` |
| R2 | search with real parallel processing, the number of processes can be set | `worker.py`, `search_coordinator.py` |
| R3 | find all schedules, a limited number of them, or search for a limited time | setting `mode` |
| R4 | start only after a command and react to commands during the calculation | `main.py` |
| R5 | show the state of the search and of every worker | command `status` |
| R6 | pause, resume, restart and quit including all processes | `search_coordinator.py` |
| R7 | keep records that can be analysed even after a crash | `run_log.py`, folder `logs` |
| R8 | show results that are understandable to doctors | `schedule_report.py`, commands `show`, `open` |
| R9 | explain why no schedule exists | `explainer.py`, command `explain` |

```mermaid
flowchart LR
    planner(["Planner"])
    subgraph application["Hospital Shift Planner"]
        prepare("Prepare a scenario")
        search("Search for schedules")
        control("Pause, resume, restart, stop")
        watch("Watch the workers")
        results("Read and print schedules")
        explain("Explain the result")
    end
    doctor(["Doctor"])
    planner --- prepare
    planner --- search
    planner --- control
    planner --- watch
    planner --- results
    planner --- explain
    doctor --- results
```

## 2. Architecture

Every file has one task. The arrows mean "uses".

```mermaid
classDiagram
    class Application {
        main.py
        commands
        run()
        start() pause() resume() restart()
        status() show() open() explain()
    }
    class Scenario {
        scenario.py
        slots, limits, unwanted
        team_rules, partner_rules, unavailable
    }
    class RosterProblem {
        roster_problem.py
        slots, choices
        team_names(schedule, slot)
        shifts_without_break()
    }
    class SearchCoordinator {
        search_coordinator.py
        next_task, may_run, must_stop, reports
        start() pause() resume() stop()
        status_text()
    }
    class Worker {
        worker.py
        run_worker()
    }
    class Search {
        search.py
        next_schedules()
        split_into_tasks()
        explore()
    }
    class Explainer {
        explainer.py
        count_schedules()
        find_conflicting_rules()
    }
    class RunLog {
        run_log.py
        write() save_to_disk()
    }
    class ScheduleReport {
        schedule_report.py
        schedule_table() write_web_page()
    }
    Application --> SearchCoordinator
    Application --> Explainer
    Application --> ScheduleReport
    Application --> RunLog
    Application --> RosterProblem
    RosterProblem --> Scenario
    SearchCoordinator --> "1..60" Worker
    SearchCoordinator --> RunLog
    SearchCoordinator --> Search
    Worker --> Search
    Explainer --> Search
    Explainer --> RosterProblem
```

Used principles:

* **Coordinator and workers (master - worker).** One object gives out the work, more processes do it.
* **Producer and consumer.** Workers put messages into a queue, one thread of the application reads them.
* **Command.** Every command of the user is one method, all of them are in the dictionary `commands`.

### Data

A *slot* is one shift of one day, for example Monday night. All rules are translated into two things:

1. **Allowed teams** of every slot. Rules about team size, qualification, absence and cooperation are solved here.
2. **Limits**: "this doctor works at least *minimum* and at most *maximum* of these units". A unit is a shift, a day
   or a weekend. For example "no day shift after a night shift" means at most 1 of these two shifts.

A schedule is one whole number. Every bit answers one question, for example "does Adam work on Monday night?".
Adding a team is the operation *or* and counting the shifts of a doctor means counting ones on selected places.

The application does not use any database or network.

## 3. How the application runs

### Processes and threads on the computer

```mermaid
flowchart TB
    subgraph computer["Computer"]
        subgraph application["Process: application"]
            main["Thread MainThread: commands of the user"]
            collector["Thread report-collector: receives reports"]
        end
        workers["Processes search-worker-1 to search-worker-N"]
        explainer["Process rule-explainer (only after explain)"]
        files[("scenarios, logs, results")]
    end
    main -- "may_run, must_stop" --> workers
    workers -- "reports" --> collector
    main --> explainer
    main & collector --> files
```

### Searching, pause and end

```mermaid
sequenceDiagram
    actor User
    participant Main as MainThread
    participant Collector as report-collector
    participant Worker as search-worker-1..N
    User->>Main: start
    Main->>Main: read the scenario, split the search into tasks
    Main->>Worker: start processes
    Main->>Collector: start thread
    loop until no task is left
        Worker->>Worker: take the next task (with a lock)
        Worker->>Collector: report (state, steps, found schedules)
    end
    User->>Main: pause
    Main->>Worker: clear may_run
    Worker->>Collector: report (paused)
    User->>Main: resume
    Main->>Worker: set may_run
    Worker->>Collector: report (finished)
    Collector->>User: result, web page with schedules
```

### States of one search

```mermaid
stateDiagram-v2
    [*] --> Running: start
    Running --> Paused: pause
    Paused --> Running: resume
    Running --> Ended: everything searched, limit, timeout or crash
    Running --> Ended: restart, quit
    Paused --> Ended: restart, quit
    Ended --> [*]
```

A restart ends the current search and creates a new one, which reads the scenario file again.

### One worker

```mermaid
flowchart TD
    begin([start]) --> stopped{must_stop?}
    stopped -- yes --> finish([report finished])
    stopped -- no --> take["take the number of the next task (lock)"]
    take --> left{is there a task?}
    left -- no --> finish
    left -- yes --> pause{may_run?}
    pause -- no --> sleep["report paused, sleep until may_run is set"] --> done
    pause -- yes --> steps["make at most 2000 search steps"] --> report["send a report"] --> done{"task finished or must_stop?"}
    done -- no --> pause
    done -- yes --> stopped
```

## 4. Parallel search

**Dividing the work.** The coordinator fills the first few slots in all correct ways. Every such beginning is one task.
Two tasks differ in at least one chosen team, so they can never produce the same schedule. There are more tasks
than workers (32 for each worker), so a worker that finishes early simply takes another one.

**Tools for synchronisation.**

| Tool | Purpose | What would happen without it |
|---|---|---|
| `next_task` with a lock | gives every task to exactly one worker | two workers could read the same number and do the same work twice |
| event `may_run` | pause and resume | the search could not be paused |
| event `must_stop` | ordinary end of all workers | processes would have to be killed in the middle of their work |
| queue `reports` | messages from workers to the application | processes do not share memory, the results would stay in the workers |
| thread `report-collector` | reads the queue all the time | the user could not type commands during the search |
| lock in `RunLog` | only one thread writes at a time | records of two threads could be mixed |

**Search in one worker** is a depth-first search. It fills one slot after another, checks the limits after every step
and leaves a way as soon as a rule is broken. Days with the fewest possible teams are filled first.

**Problems found during the development.**

* `Event.wait()` could block the whole application: when a sleeping worker was killed, `Event.set()` waited for its
  answer forever. Paused workers therefore check `is_set()` ten times per second and sleep in between.
* `must_stop` alone does not end paused workers, `may_run` has to be set as well to wake them up.
* Sending every found schedule through the queue slowed the search down. Only the schedules that will be kept are sent,
  the others are only counted.
* If the application is killed, nobody would stop the workers. Every worker checks that the application still exists.

## 5. Interfaces, dependencies and libraries

* Python 3.10 or newer (tested with 3.11, 3.12 and 3.13). Only its standard library is used:
  `multiprocessing`, `threading`, `queue`, `json`, `itertools`, `random`, `datetime`, `pathlib`, `webbrowser` and others.
* No third-party libraries and no external services.
* Input: JSON files ([RFC 8259](https://www.rfc-editor.org/rfc/rfc8259)) in UTF-8. Output: HTML 5 page and text log.
* The commands `new` and `edit` use Windows Notepad. On other systems the file can be edited in any text editor.

## 6. Installation and use

1. Install Python 3.10 or newer from [python.org](https://www.python.org/downloads/). Check it by `py --version`.
2. Copy the project folder to the computer.
3. Double-click `bin/start.bat`. The application prints the list of commands and waits.

| Command | Meaning |
|---|---|
| `load [NAME]` | choose a scenario by a part of its name, for example `load 2` |
| `new NAME` | create a scenario from the template and open it in Notepad |
| `edit` | open the current scenario in Notepad |
| `set [NAME VALUE]` | show or change settings, for example `set mode LIMIT 10` |
| `start` | start the search |
| `status` | show the state of the search and of every worker |
| `pause`, `resume` | interrupt the search and continue |
| `restart` | read the scenario again and search from the beginning |
| `explain` | count the schedules by another method, or find the rules that cannot be fulfilled together |
| `show [NUMBER]` | print one found schedule and the numbers of shifts of all doctors |
| `open` | open the kept schedules as a web page, it can be printed for the doctors |
| `history` | show how the previous runs ended |
| `quit` | stop everything and close the application |

Results of the search:

| Message | Meaning |
|---|---|
| `COMPLETE - these are all existing schedules` | everything was searched |
| `COMPLETE - no schedule fulfils all the rules` | everything was searched, no schedule exists |
| `LIMIT REACHED` | the wanted number was found |
| `TIME IS UP` | the time limit ended the search, more schedules may exist |
| `STOPPED` | the user ended the search |
| `INCOMPLETE` | a worker crashed, the result must not be considered complete |

### Command explain

The workers list schedules one by one. The command `explain` uses a different method: it goes through the shifts
and joins all partial schedules that look the same to the remaining rules, because they can be completed in the same
number of ways. It only counts them, so it can count even numbers with many digits.

* If schedules exist, it prints their exact number. It is an independent check that the search was complete.
* If no schedule exists, it leaves out the rules one after another and prints the smallest group of rules
  that cannot be fulfilled together. The planner then knows what has to be changed.

## 7. Configuration and data format

### Application settings - config.json

| Item | Allowed values | Meaning |
|---|---|---|
| `scenario` | path to a file | scenario chosen after the start |
| `mode` | `ALL`, `LIMIT n`, `TIMEOUT s` | all schedules, at most *n* schedules, at most *s* seconds (pauses are not counted) |
| `workers` | 0 to 60 | number of processes, 0 = number of processor cores |
| `tasks_per_worker` | 1 to 1000 | how many tasks are prepared for one worker (at least) |
| `saved_schedules` | 1 to 100000 | how many schedules are kept for the user in the modes ALL and TIMEOUT, the others are only counted |

All items are required. The command `set` changes a setting only until the application is closed.

### Scenario - files in the folder scenarios

| Item | Required | Meaning |
|---|---|---|
| `title` | yes | name of the scenario |
| `first_day` | yes | date in the form `2027-01-04` |
| `number_of_days` | yes | length of the plan |
| `shifts` | yes | names of shifts in one day in the order of time, for example `day, night` |
| `doctors` | yes | name of a doctor: his qualifications separated by commas (can be empty) |
| `rules` | yes | list of rules |
| `weekday_names` | no | seven names from Monday to Sunday, for example `Po, Út, St, Čt, Pá, So, Ne` |

### Items common to all rules

| Item | Without it | Possible values, more of them are separated by commas |
|---|---|---|
| `doctors` | all doctors | names, qualifications, `all` |
| `days` | all days | `Mon`, `weekday`, `weekend`, `week2`, number of the day in the plan `22`, date `2027-01-15` |
| `except` | nothing | days that are left out |
| `shifts` | all shifts | names of shifts |
| `note` | - | any text for people |

A week begins on Monday. If the plan begins on another day, `week1` is shorter. All rules have to be fulfilled at the
same time. Every shift needs a `team` rule for all doctors, which says how many doctors are needed.

### Rules

| Rule | Meaning | Example |
|---|---|---|
| `team` | number of the chosen doctors on one shift: `minimum`, `maximum` or `exactly` | `{"rule": "team", "exactly": 2}` |
| | at least one surgeon | `{"rule": "team", "doctors": "surgery", "minimum": 1}` |
| | two doctors never together | `{"rule": "team", "doctors": "Eva, Filip", "maximum": 1}` |
| `only_with` | works only with one of the partners | `{"rule": "only_with", "doctors": "David", "partners": "Adam, Gabriela"}` |
| `unavailable` | holiday, conference, does not work at that time | `{"rule": "unavailable", "doctors": "Adam", "days": "Mon, Wed"}` |
| `limit` | number of shifts of one doctor in every period `per` | `{"rule": "limit", "doctors": "Eva", "maximum": 3, "per": "week"}` |
| | one shift a day | `{"rule": "limit", "maximum": 1, "per": "day"}` |
| | no two nights in a row | `{"rule": "limit", "shifts": "night", "maximum": 1, "per": "2 days"}` |
| | at most three working days in a row | `{"rule": "limit", "count": "days", "maximum": 3, "per": "4 days"}` |
| | one free weekend out of four | `{"rule": "limit", "count": "weekends", "maximum": 3}` |
| `rest` | after one shift the other one is forbidden for `next_days` days (default 1) | `{"rule": "rest", "after": "night", "forbidden": "day"}` |
| `prefers` | wish, other shifts are tried last | `{"rule": "prefers", "doctors": "Ivan", "shifts": "night"}` |
| `avoids` | wish, these shifts are tried last | `{"rule": "avoids", "doctors": "Eva", "days": "weekend"}` |

`per` can be `all` (the whole plan, default), `day`, `week`, or for example `4 days` (any four days in a row).
`count` can be `shifts` (default), `days` or `weekends`. Days and weekends are always counted whole.

### Output

The web page `results/<start of the application>_<start of the search>.html` contains the result, all kept schedules
and the number of day, night and weekend shifts of every doctor. Schedules with the fewest broken wishes are first.

## 8. Error states

| Situation | Reaction of the application | What to do |
|---|---|---|
| mistake in a scenario (typing error, unknown doctor, wrong date) | prints the rule and the reason, a running search continues | correct the file and use `start` or `restart` |
| wrong command or setting | prints an explanation | use `help` |
| mistake in `config.json` | the application does not start and prints the reason | correct the file |
| the rules exclude each other | the result is 0 schedules | use `explain` |
| rules allow two shifts without a break | prints a warning, the search is possible | add the rule `rest` or `limit` with `per` `day` |
| a worker crashes | the other workers end, the result is `INCOMPLETE` | use `restart` |
| the application or the system is killed | workers end by themselves, the log stays on the disk | start again, see the log |
| two applications run at once | both work, each has its own log and results, they share the processor | - |
| unexpected error | a short message, details are written to the log | look into the folder `logs` |

The warning about shifts without a break exists because such a plan would be dangerous for doctors and patients,
even if it fulfils all the entered rules.

## 9. Logs and analysis after a crash

Every start of the application creates the file `logs/<date>_<time>_<process number>.log`. One record is one line:

```
time | thread | event
2026-12-30 10:15:02.123456 | MainThread | search-worker-1 started as process 4120
2026-12-30 10:15:02.456789 | report-collector | search-worker-1: working, task 5, steps 12000, found 340
```

It contains all commands, the start and the end of every process, changes of tasks and states of workers, kept schedules
and errors. During the search the records are stored to the disk every second, so a restart of the operating system can
destroy only the last second. A log without the last line `application closed correctly` belongs to a run that crashed.
The application reports it after the next start and in the command `history`.

## 10. Testing

Automatic tests are in `test/test_planner.py` (run `bin/run_tests.bat`). All 11 tests passed on 30 December 2026.

| Test | Verified requirement |
|---|---|
| two doctors: comparison with four schedules written by hand | R1, correctness |
| all 729 combinations of a small scenario are judged by simple conditions | correctness, completeness, no duplicates |
| each kind of rule: numbers that can be calculated with a pencil | R1 |
| mistakes in rules are reported | error states |
| numbers of schedules of examples 1, 2 and 3 calculated by the explainer | R9, completeness |
| staff shortage is explained by the right rules | R9 |
| one and three workers find the same number of schedules | R2, R3 |
| LIMIT 10 returns exactly ten different schedules | R3 |
| TIMEOUT ends the search | R3 |
| pause, resume, stop during a pause | R4, R6 |
| a killed worker is noticed | R6 |

Results of the examples:

| Scenario | Result |
|---|---|
| 1 two doctors | 4 schedules |
| 2 availability | 4,066,278 schedules |
| 3 qualifications | ten schedules found, 32,563,086,696,000 exist |
| 4 four weeks | a schedule found in less than one second |
| 5 staff shortage | no schedule exists: three doctors are at the conference on Friday and the other three cannot fill four places |

The numbers for the examples 2 and 3 were also confirmed by two small programs written separately from the application.
Further manual tests: about 6,800 random small scenarios compared with trying all combinations, killing workers and
the application at random moments, repeated restarts, and two applications running at once.

Time of the complete search of the example 2 on a computer with two cores: one worker about 4 s, two workers about 2 s
(including the start of the processes).

## 11. Limits and known problems

* The number of schedules grows extremely fast. The mode ALL cannot finish scenarios with billions of schedules
  in a reasonable time, use LIMIT or TIMEOUT for them and `explain` for the exact number.
* In very tight plans for several weeks the search may take long even for the first schedule. If nothing is found for
  a while, `explain` often proves that no schedule exists. Very complex scenarios cannot be counted by `explain`.
* The number of possible teams limits the size of the hospital. Thirty doctors with three on a shift work well,
  teams of five or more doctors out of twenty need a lot of memory.
* The limit is reached by the first schedules found, so they can be similar to each other.
* Wishes only influence the order of searching. The result does not have to be the best possible one.
* A crashed worker is not replaced, the search has to be restarted.
* Rules of the type "if A happens, then B has to happen" are supported only as `only_with` and `rest`.

## 12. Versions

| Version | Date | Changes |
|---|---|---|
| 1.0 | 30 December 2026 | first complete version |

Open problems are listed in chapter 11.

## 13. Authorship, licence and legal notes

* The source code, scenarios, tests and documentation were created with the help of the AI assistant Claude (Anthropic)
  according to the assignment. The author is responsible for the result.
* The project contains no copied code, graphics or libraries of other authors. Python is distributed under the PSF licence.
* The project may be used, changed and shared for study at the school. Any other use needs the consent of the author.
* The rules of planning are only a model. The application does not check labour law and must not be used for real planning
  in a hospital without a professional check. The scenarios contain only invented persons.
