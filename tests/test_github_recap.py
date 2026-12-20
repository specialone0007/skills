"""Tests for skills/github-recap/scripts/gather.py.

Only the part that turns GitHub's answers into stats is tested here: it is pure, so the tests
feed it made-up answers and need no network, no gh and no sign-in. Standard library only:

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import datetime
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('gather', ROOT / 'skills' / 'github-recap' / 'scripts' / 'gather.py')
gather = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gather)

PLUS3 = datetime.timezone(datetime.timedelta(hours=3))


def to_plus3(ts):
    return datetime.datetime.fromisoformat(ts.replace('Z', '+00:00')).astimezone(PLUS3)


def calendar(counts, start='2026-01-01', first_weekday=4):
    """Contribution days from a list of counts; 1 January 2026 is a Thursday (weekday 4)."""
    day = datetime.date.fromisoformat(start)
    return [{'date': (day + datetime.timedelta(i)).isoformat(), 'weekday': (first_weekday + i) % 7,
             'contributionCount': n} for i, n in enumerate(counts)]


def raw(**over):
    base = {'login': 'octocat', 'name': 'Mona', 'year': 2026, 'days': calendar([1, 2, 0, 0, 0, 3, 4, 5, 0, 1]),
            'total': 16, 'private': 4, 'repos': [], 'commits': [], 'pr_total': 0, 'merged_total': 0,
            'pr_files': [], 'language_prs': 0, 'review': {'commented_prs': 0, 'reviewed_others': 0},
            'new_repos': 0, 'releases': 0, 'notes': []}
    base.update(over)
    return base


class CalendarTests(unittest.TestCase):
    def test_streak_break_and_active_days(self):
        s = gather.compute(raw(), to_plus3, '2026-12-31')
        self.assertEqual(s['active_days'], 6)
        self.assertEqual(s['streak'], 3)
        self.assertEqual(s['longest_break'], {'days': 3, 'from': '2026-01-03', 'to': '2026-01-05'})
        self.assertEqual(s['days_so_far'], 10)

    def test_days_after_today_are_left_out(self):
        s = gather.compute(raw(), to_plus3, '2026-01-04')
        self.assertEqual(s['days_so_far'], 4)
        self.assertEqual(s['as_of'], '2026-01-04')

    def test_a_past_year_is_as_of_its_last_day(self):
        s = gather.compute(raw(), to_plus3, '2027-01-10')
        self.assertEqual(s['as_of'], '2026-12-31')

    def test_weekend_share_and_busiest_weekday(self):
        # Thursday 1 + 5, Wednesday 4, Tuesday 3, Friday 2, Saturday 10 January 1: 1 of 16 on a weekend
        s = gather.compute(raw(), to_plus3, '2026-12-31')
        self.assertEqual(s['busiest_weekday'], 4)
        self.assertEqual(s['weekend_share'], 6)

    def test_an_empty_year_does_not_divide_by_zero(self):
        s = gather.compute(raw(days=calendar([0, 0, 0]), total=0, private=0), to_plus3, '2026-12-31')
        self.assertEqual(s['weekend_share'], 0)
        self.assertEqual(s['active_days'], 0)
        self.assertEqual(s['longest_break']['days'], 3)
        self.assertIsNone(s['peak_hour'])


class CommitTests(unittest.TestCase):
    REPOS = [{'full': 'octocat/app', 'name': 'app', 'private': True},
             {'full': 'octocat/site', 'name': 'site', 'private': False}]

    def test_hours_use_the_time_zone_and_keep_the_local_year(self):
        commits = [
            ['2025-12-31T22:30:00Z', 'feat: new year', 'octocat/app'],   # 01:30 on 1 January, local
            ['2026-12-31T21:30:00Z', 'fix: old year', 'octocat/app'],    # 00:30 on 1 January 2027, local
            ['2026-03-01T13:00:00Z', 'fix(ui)!: button', 'octocat/site'],
            ['2026-03-02T13:10:00Z', 'Merge branch main', 'octocat/site'],
        ]
        s = gather.compute(raw(repos=self.REPOS, commits=commits), to_plus3, '2026-12-31')
        self.assertEqual(s['commits_read'], 3)
        self.assertEqual(s['hours'][1], 1)
        self.assertEqual(s['hours'][16], 2)
        self.assertEqual(s['peak_hour'], 16)
        self.assertEqual(s['second_peak'], 1)
        self.assertEqual(s['types'], {'feat': 1, 'fix': 1})

    def test_second_peak_needs_a_different_part_of_the_day(self):
        commits = [['2026-03-01T13:00:00Z', 'x', 'octocat/app'], ['2026-03-01T14:00:00Z', 'x', 'octocat/app']]
        s = gather.compute(raw(repos=self.REPOS, commits=commits), to_plus3, '2026-12-31')
        self.assertEqual(s['peak_hour'], 16)
        self.assertIsNone(s['second_peak'])

    def test_top_repos_carry_their_private_flag(self):
        commits = [['2026-03-01T13:00:00Z', 'x', 'octocat/app']] * 3 + [['2026-03-01T13:00:00Z', 'x', 'octocat/site']]
        s = gather.compute(raw(repos=self.REPOS, commits=commits), to_plus3, '2026-12-31')
        self.assertEqual(s['top_repos'], [{'name': 'app', 'private': True, 'commits': 3},
                                          {'name': 'site', 'private': False, 'commits': 1}])
        self.assertEqual(s['repos_with_commits'], 2)


class LanguageTests(unittest.TestCase):
    def test_lines_added_by_file_type_skip_generated_and_vendored_files(self):
        files = [[['src/app.ts', '300'], ['src/view.tsx', '100'], ['README.md', '50'], ['tool.py', '100'],
                  ['node_modules/x/index.js', '9000'], ['dist/app.min.js', '500'], ['Makefile', '20']]]
        s = gather.compute(raw(pr_files=files, language_prs=1), to_plus3, '2026-12-31')
        self.assertEqual(s['language_lines'], 500)
        self.assertEqual(s['languages'], [{'name': 'TypeScript', 'share': 80, 'lines': 400},
                                          {'name': 'Python', 'share': 20, 'lines': 100}])

    def test_promotion_pull_requests_are_not_the_authors_code(self):
        self.assertTrue(gather.is_promote({'headRefName': 'staging', 'title': 'Ship it'}))
        self.assertTrue(gather.is_promote({'headRefName': 'feat/x', 'title': 'Release 1.2'}))
        self.assertFalse(gather.is_promote({'headRefName': 'feat/x', 'title': 'Add login'}))


def shape(**over):
    """Stats for a busy but unremarkable year: nothing in it stands out on its own."""
    hours = [0] * 24
    for h in range(9, 18):
        hours[h] = 6                              # 54 commits in office hours
    hours[19] = hours[20] = 10                    # and some evenings, so it is not nine-to-five
    base = {'hours': hours, 'commits_read': 74, 'weekend_share': 20, 'contributions': 400, 'merged': 10,
            'review': {'commented_prs': 0, 'reviewed_others': 0}, 'streak': 9, 'repos_with_commits': 4,
            'top_repos': [{'name': 'app', 'private': False, 'commits': 30}], 'months': [33] * 12,
            'days_so_far': 365, 'active_days': 120}
    base.update(over)
    return base


class PersonaTests(unittest.TestCase):
    def name(self, types=None, **over):
        return gather.persona(shape(**over), types or {})['name']

    def test_nothing_standing_out_is_the_steady_hand(self):
        self.assertEqual(self.name(), 'The Steady Hand')

    def test_a_quiet_year_is_a_fresh_start(self):
        p = gather.persona(shape(active_days=3, contributions=6, commits_read=2, hours=[1] + [0] * 22 + [1]), {})
        self.assertEqual(p['name'], 'The Fresh Start')
        self.assertIn('6 contributions', p['line'])

    def test_when_and_what_make_one_name(self):
        hours = [0] * 24
        hours[1], hours[2], hours[16] = 400, 300, 1300
        p = gather.persona(shape(hours=hours, commits_read=2000, merged=990, streak=98, repos_with_commits=32), {})
        self.assertEqual(p['name'], 'The Night Shipper')
        self.assertEqual(p['line'], '990 pull requests merged. 35% of my commits came between 10\u00a0pm and 5\u00a0am.')

    def test_counts_and_shares_compare_on_one_scale(self):
        # a 60-day streak is halfway between notable and standout; 18 repos is under halfway
        self.assertEqual(self.name(streak=60, repos_with_commits=18), 'The Marathoner')
        self.assertEqual(self.name(streak=40, repos_with_commits=30), 'The Explorer')

    def test_every_habit_has_its_own_name(self):
        self.assertEqual(self.name(review={'reviewed_others': 80}), 'The Reviewer')
        self.assertEqual(self.name(top_repos=[{'name': 'app', 'private': True, 'commits': 70}]), 'The Specialist')
        self.assertEqual(self.name(months=[300] + [9] * 11), 'The Sprinter')
        self.assertEqual(self.name({'fix': 30, 'feat': 10}), 'The Fixer')
        self.assertEqual(self.name({'feat': 30, 'fix': 10}), 'The Builder')
        self.assertEqual(self.name({'refactor': 12, 'feat': 14, 'fix': 14}), 'The Polisher')
        self.assertEqual(self.name({'test': 12, 'feat': 14, 'fix': 14}), 'The Tester')
        self.assertEqual(self.name({'docs': 12, 'feat': 14, 'fix': 14}), 'The Writer')

    def test_a_time_of_day_alone_names_a_coder(self):
        hours = [0] * 24
        hours[6], hours[7], hours[12] = 20, 20, 60
        self.assertEqual(self.name(hours=hours, commits_read=100), 'The Early-Bird Coder')
        self.assertEqual(self.name(weekend_share=45), 'The Weekend Coder')
        office = [0] * 24
        office[10], office[14] = 50, 50
        self.assertEqual(self.name(hours=office, commits_read=100, weekend_share=5), 'The Nine-to-Five Coder')

    def test_small_samples_do_not_name_a_habit(self):
        # two night commits are not a night owl, and ten tagged commits are not a fixer
        self.assertEqual(self.name({'fix': 10}, hours=[2] + [0] * 23, commits_read=2), 'The Steady Hand')


if __name__ == '__main__':
    unittest.main()
