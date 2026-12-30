# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""Prepares a scenario for fast searching.

A schedule is stored as one whole number. Each of its bits answers one yes/no question, for example
"does Adam work on Monday night?". Adding a team to a schedule is then just the operation "|" (or)
and counting the shifts of a doctor means counting the ones on selected places.
"""
import random
from itertools import combinations

from scenario import ScenarioError


class RosterProblem:
    """The scenario translated into choices: for every shift a list of (team, checks)."""

    def __init__(self, scenario, hardest_days_first=True):
        self.scenario = scenario
        self.slots = list(scenario.slots)  # the order in which the shifts are filled
        all_units = sorted({unit for slot in self.slots for unit in scenario.units_of(*slot)})
        self.unit_numbers = {unit: number for number, unit in enumerate(all_units)}

        teams = {slot: self._allowed_teams(slot) for slot in self.slots}
        if hardest_days_first:
            # A day with few possible teams is the first to fail, so trying it first saves the most time.
            teams_of_day = {day: sum(len(teams[slot]) for slot in self.slots if slot[0] == day) for day in scenario.days}
            self.slots.sort(key=lambda slot: (teams_of_day[slot[0]], slot))
        self.choices = [self._choices_at(position, teams[slot]) for position, slot in enumerate(self.slots)]
        if any(minimum > len(units) for _, units, minimum, _ in scenario.limits):
            self.choices[0] = []  # a doctor has to work more than he is available, so no schedule exists

    def bits(self, doctor, units):
        """The number with ones exactly on the places that belong to this doctor and these units."""
        number_of_doctors = len(self.scenario.doctor_names)
        return sum(1 << (self.unit_numbers[unit] * number_of_doctors + doctor) for unit in units)

    def _allowed_teams(self, slot):
        """All groups of doctors that may work together on one shift."""
        team_rules, partner_rules = self.scenario.team_rules[slot], self.scenario.partner_rules[slot]
        everybody = set(range(len(self.scenario.doctor_names)))
        sizes = [(minimum, maximum) for group, minimum, maximum in team_rules if group == everybody]
        if not sizes:
            raise ScenarioError(f"no 'team' rule says how many doctors are needed on {self.scenario.slot_name(*slot)}")
        available = [doctor for doctor in everybody if (doctor, *slot) not in self.scenario.unavailable]
        smallest_size = max(minimum for minimum, _ in sizes)
        largest_size = min(len(available), *(maximum for _, maximum in sizes))
        return [team for size in range(smallest_size, largest_size + 1) for team in combinations(available, size)
                if all(minimum <= len(group & set(team)) <= maximum for group, minimum, maximum in team_rules)
                and all(doctor not in team or partners & set(team) for doctor, partners in partner_rules)]

    def _choices_at(self, position, teams):
        """For every team prepare its bits and the limits that have to be checked after adding it."""
        slot = self.slots[position]
        units_here = self.scenario.units_of(*slot)
        units_later = {unit for later_slot in self.slots[position + 1:] for unit in self.scenario.units_of(*later_slot)}
        limits_here = []
        for doctor, units, minimum, maximum in self.scenario.limits:
            if units & units_here:
                # What is missing to the minimum can still be worked later, but only on units that are still open.
                minimum_now = minimum - len(units & units_later)
                limits_here.append((doctor, (self.bits(doctor, units), minimum_now, maximum)))

        # Without shuffling, the first schedules would give most shifts to the first doctors in the file.
        teams = random.Random(position).sample(teams, len(teams))
        # Teams that break the fewest wishes are tried first. If they are equal, the team with fewer qualified
        # doctors goes first, because the qualified ones may be needed on other shifts.
        teams.sort(key=lambda team: (sum((doctor, *slot) in self.scenario.unwanted for doctor in team),
                                     sum(len(self.scenario.doctor_labels[doctor]) for doctor in team)))
        bits_of_doctors = [self.bits(doctor, units_here) for doctor in range(len(self.scenario.doctor_names))]
        choices = []
        for team in teams:
            team_bits = sum(bits_of_doctors[doctor] for doctor in team)
            # The number of shifts changes only for members of the team, but a minimum can be missed by anybody.
            checks = [check for doctor, check in limits_here if doctor in team or check[1] > 0]
            choices.append((team_bits, checks))
        return choices

    # ---------- information for people ----------

    def team_names(self, schedule, slot):
        """Names of the doctors who work on this shift."""
        unit = ("shifts", *slot)
        return [name for doctor, name in enumerate(self.scenario.doctor_names) if schedule & self.bits(doctor, [unit])]

    def count_broken_wishes(self, schedule):
        """How many times a doctor works on a shift that he does not like."""
        return sum(bool(schedule & self.bits(doctor, [("shifts", *slot)])) for doctor, *slot in self.scenario.unwanted)

    def shifts_without_break(self):
        """Neighbouring shifts that the rules allow to be worked by one doctor (a possible ethical problem)."""
        slots, found = self.scenario.slots, []
        for first, second in zip(slots, slots[1:]):
            units = self.scenario.units_of(*first) | self.scenario.units_of(*second)
            for doctor, name in enumerate(self.scenario.doctor_names):
                available = not {(doctor, *first), (doctor, *second)} & self.scenario.unavailable
                forbidden = any(len(units & limited_units) > maximum
                                for limited, limited_units, _, maximum in self.scenario.limits if limited == doctor)
                if available and not forbidden:
                    found.append(f"{name}: {self.scenario.slot_name(*first)} + {self.scenario.slot_name(*second)}")
        return found
