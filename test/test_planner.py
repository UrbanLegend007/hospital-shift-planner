# Author: Lukáš Urbanec, SPŠE Ječná (school project, created with the help of the AI assistant Claude)
"""Automatic tests. Expected results were calculated by hand or by a separately written simple program."""
import itertools
import sys
import time
import unittest
from pathlib import Path

PROJECT_FOLDER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_FOLDER / "src"))

from explainer import count_schedules, find_conflicting_rules
from roster_problem import RosterProblem
from scenario import Scenario, ScenarioError, load_json
from search import explore, split_into_tasks
from search_coordinator import SearchCoordinator


class SilentLog:
    """Replaces the real log, so the tests do not create any files."""

    def write(self, text):
        pass

    def save_to_disk(self):
        pass


def load_example(number):
    return load_json(next((PROJECT_FOLDER / "scenarios").glob(f"{number}_*.json")))


def small_scenario(doctors, days, shifts, *rules):
    """A scenario that starts on Monday; doctors are written as one text."""
    return {"title": "test", "first_day": "2027-01-04", "number_of_days": days, "shifts": shifts,
            "doctors": {name: "" for name in doctors}, "rules": list(rules)}


def find_all(data):
    """Search the whole scenario in one process and return all schedules."""
    problem = RosterProblem(Scenario(data))
    schedules = []
    for task in split_into_tasks(problem.choices, 20):
        unfinished = [task]
        while unfinished:
            found, _ = explore(problem.choices, unfinished, 1000)
            schedules += found
    return problem, schedules


def start_search(data, mode, workers=2):
    settings = {"mode": mode, "workers": workers, "tasks_per_worker": 32, "saved_schedules": 200}
    coordinator = SearchCoordinator(RosterProblem(Scenario(data)), settings, SilentLog(), lambda _: None)
    coordinator.start()
    return coordinator


class RulesTest(unittest.TestCase):
    def test_two_doctors_give_the_schedules_written_by_hand(self):
        problem, schedules = find_all(load_example(1))
        names = {tuple(problem.team_names(schedule, slot)[0][0] for slot in problem.scenario.slots) for schedule in schedules}
        self.assertEqual(names, {tuple("ABAB"), tuple("ABBA"), tuple("BAAB"), tuple("BABA")})

    def test_every_possible_combination_is_judged_correctly(self):
        """Try all 3^6 = 729 combinations and compare those that fulfil the rules with the result of the search."""
        data = small_scenario("ABC", 3, "day, night", {"rule": "team", "exactly": 1},
                              {"rule": "limit", "maximum": 1, "per": "day"},
                              {"rule": "rest", "after": "night", "forbidden": "day"},
                              {"rule": "unavailable", "doctors": "A", "days": "Mon"},
                              {"rule": "limit", "doctors": "B", "minimum": 2})
        expected = set()
        for day1, night1, day2, night2, day3, night3 in itertools.product("ABC", repeat=6):
            once_a_day = day1 != night1 and day2 != night2 and day3 != night3
            rested = night1 != day2 and night2 != day3
            enough_work = [day1, night1, day2, night2, day3, night3].count("B") >= 2
            if once_a_day and rested and enough_work and "A" not in (day1, night1):
                expected.add((day1, night1, day2, night2, day3, night3))
        problem, schedules = find_all(data)
        found = [tuple(problem.team_names(schedule, slot)[0] for slot in problem.scenario.slots) for schedule in schedules]
        self.assertEqual(set(found), expected)
        self.assertEqual(len(found), len(expected), "some schedule was found twice")

    def test_each_kind_of_rule(self):
        """One shift a day and a voluntary team, so the numbers can be checked with a pencil."""
        anybody = {"rule": "team", "minimum": 0, "maximum": 2}
        cases = [  # doctors, days, rule, expected number of schedules
            ("A", 4, {"rule": "limit", "maximum": 2, "per": "3 days"}, 13),  # never three days in a row
            ("A", 7, {"rule": "limit", "minimum": 2, "per": "week"}, 2 ** 7 - 1 - 7),
            ("A", 14, {"rule": "limit", "count": "weekends", "maximum": 1}, 2 ** 10 * (1 + 2 * 3)),  # one free weekend
            ("A", 4, {"rule": "rest", "after": "day", "forbidden": "day", "next_days": 2}, 1 + 4 + 1),
            ("A", 7, {"rule": "unavailable", "days": "weekend", "except": "7"}, 2 ** 6),
            ("AB", 1, {"rule": "only_with", "doctors": "A", "partners": "B"}, 3),
            ("AB", 1, {"rule": "team", "doctors": "A, B", "maximum": 1}, 3),
            ("AB", 2, {"rule": "prefers", "doctors": "A", "shifts": "day"}, 4 ** 2),  # a wish forbids nothing
        ]
        for doctors, days, rule, expected in cases:
            with self.subTest(rule=rule):
                data = small_scenario(doctors, days, "day", anybody, rule)
                self.assertEqual(len(find_all(data)[1]), expected)
                self.assertEqual(count_schedules(data), expected)

    def test_mistakes_are_reported(self):
        team = {"rule": "team", "exactly": 1}
        for rule in ({"rule": "holiday"}, {"rule": "limit", "maximun": 3}, {"rule": "limit"},
                     {"rule": "unavailable", "doctors": "X"}, {"rule": "unavailable", "days": "Monday"},
                     {"rule": "limit", "minimum": 3, "maximum": 2}, {"rule": "limit", "maximum": 1, "per": "month"},
                     {"rule": "only_with", "doctors": "A"}):
            with self.subTest(rule=rule), self.assertRaises(ScenarioError):
                RosterProblem(Scenario(small_scenario("AB", 7, "day, night", team, rule)))
        with self.assertRaises(ScenarioError):
            RosterProblem(Scenario(small_scenario("AB", 7, "day, night")))  # nobody said how many doctors are needed


class ExplainerTest(unittest.TestCase):
    def test_number_of_schedules_of_the_examples(self):
        self.assertEqual(count_schedules(load_example(1)), 4)
        self.assertEqual(count_schedules(load_example(2)), 4_066_278)
        self.assertEqual(count_schedules(load_example(3)), 32_563_086_696_000)

    def test_staff_shortage_is_explained(self):
        data = load_example(5)
        self.assertEqual(find_all(data)[1], [])
        conflict = find_conflicting_rules(data)
        self.assertEqual([rule["rule"] for rule in conflict], ["team", "unavailable", "limit"])
        self.assertEqual(conflict[1]["note"], "Conference on Friday")


class ParallelSearchTest(unittest.TestCase):
    def test_more_workers_find_every_schedule_exactly_once(self):
        for workers in (1, 3):
            coordinator = start_search(load_example(2), "ALL", workers)
            coordinator.collector.join(timeout=60)
            self.assertEqual(coordinator.found_count, 4_066_278)
            self.assertTrue(coordinator.result.startswith("COMPLETE"))

    def test_limit_returns_the_exact_number_of_different_schedules(self):
        coordinator = start_search(load_example(3), "LIMIT 10")
        coordinator.collector.join(timeout=60)
        self.assertEqual((coordinator.found_count, len(set(coordinator.schedules))), (10, 10))

    def test_timeout_ends_the_search(self):
        coordinator = start_search(load_example(3), "TIMEOUT 1")
        coordinator.collector.join(timeout=10)
        self.assertFalse(coordinator.is_active())
        self.assertLess(coordinator.seconds, 2)

    def test_pause_stops_all_workers_and_stop_works_during_the_pause(self):
        coordinator = start_search(load_example(4), "ALL")
        time.sleep(1.5)
        coordinator.pause()
        time.sleep(0.5)
        found_in_pause = coordinator.found_count
        time.sleep(1)
        self.assertEqual(coordinator.found_count, found_in_pause)
        coordinator.resume()
        time.sleep(0.5)
        self.assertGreater(coordinator.found_count, found_in_pause)
        coordinator.pause()
        coordinator.stop("test")
        coordinator.collector.join(timeout=5)
        self.assertFalse(any(worker.is_alive() for worker in coordinator.workers))

    def test_killed_worker_is_noticed(self):
        coordinator = start_search(load_example(4), "ALL")
        time.sleep(1)
        coordinator.workers[0].kill()
        coordinator.collector.join(timeout=10)
        self.assertTrue(coordinator.result.startswith("INCOMPLETE"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
