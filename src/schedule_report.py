# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""Shows schedules to people: as a table in the console and as a web page that can be printed for the doctors."""
from html import escape

STYLE = """body {font-family: sans-serif; margin: 2em} table {border-collapse: collapse; margin: 1em 0}
td, th {border: 1px solid #999; padding: 4px 10px; text-align: left} th {background: #e6eef5}
section {page-break-after: always}"""


def schedule_table(problem, schedule):
    """Rows of the schedule: a day and the names for each shift."""
    scenario = problem.scenario
    rows = [["", *scenario.shift_names]]
    for day in scenario.days:
        teams = [", ".join(problem.team_names(schedule, (day, shift))) for shift in range(len(scenario.shift_names))]
        rows.append([scenario.slot_name(day, 0).removesuffix(scenario.shift_names[0]).strip(), *teams])
    return rows


def totals_table(problem, schedule):
    """Rows with the number of shifts of every doctor, so everybody can see whether the schedule is fair."""
    scenario = problem.scenario
    teams = {slot: problem.team_names(schedule, slot) for slot in scenario.slots}
    rows = [["doctor", *scenario.shift_names, "weekend", "total"]]
    for name in scenario.doctor_names:
        worked = [slot for slot in scenario.slots if name in teams[slot]]
        by_shift = [sum(shift == number for _, shift in worked) for number in range(len(scenario.shift_names))]
        weekend = sum("weekend" in scenario.day_labels[day] for day, _ in worked)
        rows.append([name, *map(str, by_shift), str(weekend), str(len(worked))])
    return rows


def as_text(rows):
    """Align the columns of a table for the console."""
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows)


def as_html(rows):
    header, *body = [[escape(cell) for cell in row] for row in rows]
    lines = ["<table>", "<tr><th>" + "</th><th>".join(header) + "</th></tr>"]
    lines += ["<tr><td>" + "</td><td>".join(row) + "</td></tr>" for row in body]
    return "\n".join([*lines, "</table>"])


def write_web_page(problem, schedules, summary, path):
    """Save all kept schedules to one file. Schedules that break the fewest wishes are first."""
    path.parent.mkdir(exist_ok=True)
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{escape(problem.scenario.title)}</title>",
             f"<style>{STYLE}</style></head><body><h1>{escape(problem.scenario.title)}</h1><p>{escape(summary)}</p>"]
    for number, schedule in sorted(enumerate(schedules, 1), key=lambda item: problem.count_broken_wishes(item[1])):
        parts += [f"<section><h2>Schedule {number}</h2>", as_html(schedule_table(problem, schedule)),
                  as_html(totals_table(problem, schedule)), f"<p>Broken wishes of doctors: {problem.count_broken_wishes(schedule)}</p></section>"]
    path.write_text("\n".join([*parts, "</body></html>"]), encoding="utf-8")
