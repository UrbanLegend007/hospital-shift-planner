# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""Explains the result: how many schedules exist, or which rules make every schedule impossible.

It uses a different method than the workers. The workers list the schedules one by one, the explainer
only counts them, so it is also an independent check that the workers did not miss anything.
"""
import json
import signal

from roster_problem import RosterProblem
from scenario import Scenario
from search import next_schedules

MOST_GROUPS = 50_000  # with more groups the calculation would take too much time and memory


def count_schedules(data):
    """Return the exact number of schedules, or None when the scenario is too complex to be counted.

    Many partial schedules look the same to all rules that are still to be checked, so they can be completed
    in the same number of ways. Only one example of each such group is kept, together with the group size.
    """
    problem = RosterProblem(Scenario(data), hardest_days_first=False)
    units_of_slots = [problem.scenario.units_of(*slot) for slot in problem.slots]
    groups = {0: (0, 1)}  # what the rules see -> (example of a schedule, size of the group)
    for position, choices_here in enumerate(problem.choices):
        past = set().union(*units_of_slots[:position + 1])
        future = set().union(*units_of_slots[position + 1:])
        open_limits, begun_units = set(), 0
        for doctor, units, _, _ in problem.scenario.limits:
            if units & past and units & future:  # only such a limit can influence how to continue
                open_limits.add(problem.bits(doctor, units))
                # A day or a weekend that has already begun must not be counted again by its next shift.
                begun_units |= problem.bits(doctor, units & past & future)
        new_groups = {}
        for example, size in groups.values():
            for schedule in next_schedules(example, choices_here):
                key = (schedule & begun_units, *((schedule & bits).bit_count() for bits in open_limits))
                known_example, known_size = new_groups.get(key, (schedule, 0))
                new_groups[key] = (known_example, known_size + size)
        if len(new_groups) > MOST_GROUPS:
            return None
        groups = new_groups
    return sum(size for _, size in groups.values())


def find_conflicting_rules(data):
    """Leave out one rule after another. A rule whose absence does not help is not a part of the conflict."""
    conflict = list(data["rules"])
    for rule in data["rules"]:
        remaining = [other for other in conflict if other is not rule]
        if rule["rule"] != "team" and count_schedules({**data, "rules": remaining}) == 0:
            conflict = remaining
    return conflict


def explain(data):
    """Main function of the explaining process. It prints the answer directly to the console."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    number = count_schedules(data)
    if number is None:
        print("\nExplanation: this scenario is too complex to be counted exactly, use start to search it.", flush=True)
    elif number > 0:
        print(f"\nExplanation: exactly {number:,} schedules exist for these rules.", flush=True)
    else:
        print("\nExplanation: NO schedule exists. Looking for the rules that cause it...", flush=True)
        print("These rules cannot be fulfilled together, at least one of them has to be changed:")
        for rule in find_conflicting_rules(data):
            print("  -", json.dumps(rule, ensure_ascii=False), flush=True)
