# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""The search itself. It fills one shift after another and never continues with a schedule that breaks a rule.

A partial schedule is a pair (schedule, position): the bits of the teams chosen so far and
the number of the next shift that has to be filled.
"""


def next_schedules(schedule, choices_here):
    """Return all correct schedules that arise by adding one team to the next shift."""
    result = []
    for team_bits, checks in choices_here:
        extended = schedule | team_bits
        for bits, minimum, maximum in checks:
            if not minimum <= (extended & bits).bit_count() <= maximum:
                break  # the team breaks a limit, try the next team
        else:  # the loop was not interrupted, so no limit is broken
            result.append(extended)
    return result


def split_into_tasks(choices, wanted_tasks):
    """Divide the whole search into tasks. Two tasks always differ in an already chosen team,
    so they can never lead to the same schedule and no work is done twice."""
    tasks = [(0, 0)]
    for position, choices_here in enumerate(choices):
        if len(tasks) >= wanted_tasks:
            break
        tasks = [(extended, position + 1) for schedule, _ in tasks
                 for extended in next_schedules(schedule, choices_here)]
    return tasks


def explore(choices, unfinished, most_steps):
    """Make at most the given number of search steps, return the complete schedules found and the steps made.

    The list 'unfinished' is changed in place. The newest item is always processed first (depth-first search),
    therefore the list stays short even when there are billions of schedules.
    """
    found = []
    steps = 0
    while unfinished and steps < most_steps:
        steps += 1
        schedule, position = unfinished.pop()
        if position == len(choices):
            found.append(schedule)
        else:
            extended_schedules = next_schedules(schedule, choices[position])
            unfinished.extend((extended, position + 1) for extended in reversed(extended_schedules))
    return found, steps
