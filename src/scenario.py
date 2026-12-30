# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""Reads a scenario file: the hospital, its doctors, the planned days and the rules.

Every rule is translated into one of these simple records:
  * team_rules, partner_rules, unavailable - who may work together on one shift,
  * limits - "this doctor works at least MINIMUM and at most MAXIMUM of these units",
  * unwanted - shifts that a doctor does not like; they are allowed, but tried last.
"""
import json
from datetime import date, timedelta

COMMON_ITEMS = {"rule", "note", "doctors", "days", "except"}
ALLOWED_ITEMS = {
    "team": COMMON_ITEMS | {"shifts", "minimum", "maximum", "exactly"},
    "limit": COMMON_ITEMS | {"shifts", "minimum", "maximum", "exactly", "count", "per"},
    "unavailable": COMMON_ITEMS | {"shifts"},
    "only_with": COMMON_ITEMS | {"shifts", "partners"},
    "rest": COMMON_ITEMS | {"after", "forbidden", "next_days"},
    "prefers": COMMON_ITEMS | {"shifts"},
    "avoids": COMMON_ITEMS | {"shifts"},
}
UNLIMITED = 1_000_000


class ScenarioError(ValueError):
    """The scenario contains a mistake that the user has to correct."""


def load_json(path):
    """Read a JSON file and translate technical errors into understandable ones."""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise ScenarioError(f"file {path} cannot be read ({error.strerror})")
    except ValueError as error:
        raise ScenarioError(f"file {path.name} is not valid JSON: {error}")


def split_names(text):
    """'Mon, Wed' -> ['Mon', 'Wed']"""
    return [name.strip() for name in text.split(",") if name.strip()]


def select(text, labels_of_items):
    """Return the numbers of all items that carry at least one of the labels written in the text."""
    wanted = set(split_names(text))
    unknown = wanted - set().union(*labels_of_items)
    if unknown or not wanted:
        raise ScenarioError(f"unknown name '{', '.join(sorted(unknown))}'")
    return [number for number, labels in enumerate(labels_of_items) if wanted & labels]


def read_bounds(rule):
    """Read the minimum and the maximum of a rule; 'exactly' sets both of them."""
    if not {"minimum", "maximum", "exactly"} & set(rule):
        raise ScenarioError("missing minimum, maximum or exactly")
    minimum = int(rule.get("exactly", rule.get("minimum", 0)))
    maximum = int(rule.get("exactly", rule.get("maximum", UNLIMITED)))
    if not 0 <= minimum <= maximum:
        raise ScenarioError("minimum must not be negative or greater than maximum")
    return minimum, maximum


class Scenario:
    """The planning task as described by the user. Doctors, days and shifts are numbered from zero."""

    def __init__(self, data):
        try:
            self.title = data["title"]
            self.first_day = date.fromisoformat(data["first_day"])
            self.days = range(int(data["number_of_days"]))
            self.shift_names = split_names(data["shifts"])
            self.weekday_names = split_names(data.get("weekday_names", "Mon, Tue, Wed, Thu, Fri, Sat, Sun"))
            self.doctor_names = list(data["doctors"])
            # A doctor can be selected by the name, by a qualification or by the word "all".
            self.doctor_labels = [{"all", name, *split_names(qualifications)}
                                  for name, qualifications in data["doctors"].items()]
            # Limits need to know who is unavailable, so the "unavailable" rules are processed first.
            rules = sorted(data["rules"], key=lambda rule: rule.get("rule") != "unavailable")
        except KeyError as error:
            raise ScenarioError(f"the scenario has no item {error}")
        except (ValueError, TypeError, AttributeError) as error:
            raise ScenarioError(f"the scenario contains a wrong value: {error}")
        if not self.days or not self.shift_names or not self.doctor_names or len(self.weekday_names) != 7:
            raise ScenarioError("the scenario needs at least one day, shift and doctor, and seven weekday names")

        self.shift_labels = [{"all", name} for name in self.shift_names]
        self.day_labels = [self._labels_of_day(day) for day in self.days]
        self.slots = [(day, shift) for day in self.days for shift in range(len(self.shift_names))]
        self.unavailable = set()  # (doctor, day, shift)
        self.team_rules = {slot: [] for slot in self.slots}  # (group of doctors, minimum, maximum)
        self.partner_rules = {slot: [] for slot in self.slots}  # (doctor, his possible partners)
        self.limits = []  # (doctor, units, minimum, maximum)
        self.unwanted = set()  # (doctor, day, shift), it is only a wish
        for rule in rules:
            self._add_rule(rule)

    # ---------- days and names ----------

    def _week_of(self, day):
        """Number of the calendar week (Monday to Sunday) counted from the beginning of the plan."""
        return (self.first_day.weekday() + day) // 7

    def _labels_of_day(self, day):
        """All names that select this day in a rule, for example: all, 1, 2027-01-04, Mon, weekday, week1."""
        current = self.first_day + timedelta(days=day)
        part_of_week = "weekend" if current.weekday() >= 5 else "weekday"
        return {"all", str(day + 1), current.isoformat(), self.weekday_names[current.weekday()],
                part_of_week, f"week{self._week_of(day) + 1}"}

    def slot_name(self, day, shift):
        """'Mon 4.1. night'"""
        current = self.first_day + timedelta(days=day)
        return f"{self.weekday_names[current.weekday()]} {current.day}.{current.month}. {self.shift_names[shift]}"

    def units_of(self, day, shift):
        """Everything that can be counted when a doctor works on this shift."""
        units = {("shifts", day, shift), ("days", day)}
        if "weekend" in self.day_labels[day]:
            units.add(("weekends", self._week_of(day)))
        return units

    # ---------- rules ----------

    def _add_rule(self, rule):
        """Check one rule and store it. The error message always shows the whole rule."""
        try:
            kind = rule.get("rule")
            if kind not in ALLOWED_ITEMS:
                raise ScenarioError(f"unknown rule '{kind}', use one of: {', '.join(ALLOWED_ITEMS)}")
            if set(rule) - ALLOWED_ITEMS[kind]:
                raise ScenarioError(f"unknown item '{', '.join(set(rule) - ALLOWED_ITEMS[kind])}'")
            doctors = select(rule.get("doctors", "all"), self.doctor_labels)
            days = select(rule.get("days", "all"), self.day_labels)
            if "except" in rule:
                excluded_days = select(rule["except"], self.day_labels)
                days = [day for day in days if day not in excluded_days]
            shifts = select(rule.get("shifts", "all"), self.shift_labels)
            slots = [(day, shift) for day in days for shift in shifts]
            add = {"team": self._add_team, "limit": self._add_limit, "unavailable": self._add_unavailable,
                   "only_with": self._add_only_with, "rest": self._add_rest,
                   "prefers": self._add_prefers, "avoids": self._add_avoids}[kind]
            add(rule, doctors, slots)
        except KeyError as error:
            raise ScenarioError(f"missing item {error} in the rule {json.dumps(rule, ensure_ascii=False)}")
        except (ScenarioError, ValueError, TypeError, AttributeError) as error:
            raise ScenarioError(f"{error} in the rule {json.dumps(rule, ensure_ascii=False)}")

    def _add_unavailable(self, rule, doctors, slots):
        self.unavailable |= {(doctor, *slot) for doctor in doctors for slot in slots}

    def _add_team(self, rule, doctors, slots):
        for slot in slots:
            self.team_rules[slot].append((set(doctors), *read_bounds(rule)))

    def _add_only_with(self, rule, doctors, slots):
        partners = set(select(rule["partners"], self.doctor_labels))
        for slot in slots:
            self.partner_rules[slot] += [(doctor, partners - {doctor}) for doctor in doctors]

    def _add_prefers(self, rule, doctors, slots):
        """Who prefers some shifts does not want the other shifts of the same days."""
        chosen_days = {day for day, _ in slots}
        self.unwanted |= {(doctor, *slot) for doctor in doctors for slot in self.slots
                          if slot[0] in chosen_days and slot not in slots}

    def _add_avoids(self, rule, doctors, slots):
        self.unwanted |= {(doctor, *slot) for doctor in doctors for slot in slots}

    def _add_rest(self, rule, doctors, slots):
        """A doctor may work only one shift of each pair: 'after' today and 'forbidden' on a following day."""
        worked_shifts = select(rule["after"], self.shift_labels)
        forbidden_shifts = select(rule["forbidden"], self.shift_labels)
        for day in sorted({day for day, _ in slots}):
            for next_day in self.days[day + 1: day + 1 + int(rule.get("next_days", 1))]:
                for worked in worked_shifts:
                    for forbidden in forbidden_shifts:
                        pair = {("shifts", day, worked), ("shifts", next_day, forbidden)}
                        self.limits += [(doctor, pair, 0, 1) for doctor in doctors]

    def _add_limit(self, rule, doctors, slots):
        counted = rule.get("count", "shifts")
        if counted not in ("shifts", "days", "weekends"):
            raise ScenarioError("'count' must be shifts, days or weekends")
        minimum, maximum = read_bounds(rule)
        for period in self._periods(rule.get("per", "all")):
            chosen_slots = [slot for slot in slots if slot[0] in period]
            chosen_units = {unit for slot in chosen_slots for unit in self.units_of(*slot) if unit[0] == counted}
            if any(chosen_units & self.units_of(*slot) for slot in self.slots if slot not in chosen_slots):
                raise ScenarioError("days and weekends can be counted only whole, but the rule selects just a part of them")
            for doctor in doctors if chosen_slots else []:
                units = {unit for slot in chosen_slots if (doctor, *slot) not in self.unavailable
                         for unit in self.units_of(*slot) if unit in chosen_units}
                self.limits.append((doctor, units, minimum, maximum))

    def _periods(self, text):
        """Divide the plan into periods: 'all', 'day', 'week' or for example '4 days' (any 4 days in a row)."""
        if text == "all":
            return [self.days]
        if text == "day":
            return [[day] for day in self.days]
        if text == "week":
            number_of_weeks = self._week_of(self.days[-1]) + 1
            return [[day for day in self.days if self._week_of(day) == week] for week in range(number_of_weeks)]
        length, word = text.split()
        if word != "days" or int(length) < 1:
            raise ScenarioError("'per' must be all, day, week or for example 4 days")
        return [self.days[start:start + int(length)] for start in range(max(1, len(self.days) - int(length) + 1))]
