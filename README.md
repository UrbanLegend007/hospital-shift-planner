# Hospital Shift Planner

A console application that searches for schedules of doctors' shifts. It uses all processor cores at the same
time and can be paused, continued, restarted or stopped while it is calculating.

School project, SPŠE Ječná. Author: Lukáš Urbanec, urbanec@spsejecna.cz

Complete documentation: [doc/documentation.md](doc/documentation.md)

## How to run it

1. Install Python 3.10 or newer (nothing else is needed, no libraries are installed).
2. Double-click `bin/start.bat`, or run `python src/main.py` in the project folder.
3. Double-click `bin/run_tests.bat` to run the automatic tests.

## First steps

```
> load 2                 choose the scenario 2_availability
> set mode LIMIT 10      find ten schedules (or: ALL, TIMEOUT 30)
> start
> status                 what is every worker doing
> show 1                 print the first schedule
> open                   show the results as a web page
> explain                how many schedules exist, or why there is none
> quit
```

## Own scenario

1. `new exam` creates `scenarios/exam.json` from the template and opens it in Notepad.
2. Change the doctors, days and rules, delete the rules you do not need and save the file.
3. `start`. When the rules change later: `edit`, save the file and `restart`.

All rules with examples are described in [chapter 7 of the documentation](doc/documentation.md#7-configuration-and-data-format).
