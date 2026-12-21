"""Tests for skills/github-recap/scripts/gather.py, the repo-name, tempo and number-roll rules in page.html and the time zone check in check.py.

Only the parts that turn GitHub's answers into stats, decide which repo names the video shows, set
how long each card lasts and decide how far each digit of a number spins are tested here: they are pure, so the tests feed them made-up answers
and need no network, no gh and no sign-in. Standard library only; the page.html tests run its rules
with node and are skipped where node is not installed:

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import datetime
import importlib.util
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('gather', ROOT / 'skills' / 'github-recap' / 'scripts' / 'gather.py')
gather = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gather)

SPEC = importlib.util.spec_from_file_location('check', ROOT / 'skills' / 'github-recap' / 'scripts' / 'check.py')
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)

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

    def test_fix_and_feat_are_kept_when_six_types_outrank_them(self):
        commits = [['2026-03-01T13:00:00Z', f'{t}: x', 'octocat/app']
                   for t, n in [('chore', 9), ('docs', 8), ('test', 7), ('ci', 6), ('refactor', 5), ('perf', 4),
                                ('fix', 2), ('feat', 1)] for _ in range(n)]
        s = gather.compute(raw(repos=self.REPOS, commits=commits), to_plus3, '2026-12-31')
        self.assertEqual(s['types']['fix'], 2)
        self.assertEqual(s['types']['feat'], 1)
        self.assertEqual(len(s['types']), 8)


class ExcludeTests(unittest.TestCase):
    REPOS = [{'full': 'octocat/app', 'name': 'app'}, {'full': 'acme/app', 'name': 'app'},
             {'full': 'octocat/site', 'name': 'site'}]

    def test_a_bare_name_leaves_out_every_repo_with_that_name(self):
        self.assertEqual(gather.exclude_qualifiers(['App'], self.REPOS), ('-repo:octocat/app -repo:acme/app', [], False))

    def test_an_owner_and_name_is_used_as_given_once(self):
        self.assertEqual(gather.exclude_qualifiers(['acme/app', 'acme/app'], self.REPOS), ('-repo:acme/app', [], False))

    def test_qualifiers_that_would_pass_the_search_limit_are_dropped(self):
        many = [{'full': f'octocat/repo-{i}', 'name': f'repo-{i}'} for i in range(20)]
        query = 'type:pr reviewed-by:octocat -author:octocat created:2026-01-01..2026-12-31'
        self.assertEqual(gather.exclude_qualifiers([r['name'] for r in many], many, query), ('', [], True))
        self.assertEqual(gather.exclude_qualifiers(['repo-1'], many, query), ('-repo:octocat/repo-1', [], False))

    def test_the_limit_is_measured_on_the_longest_search(self):
        # qualifiers that fit after the shorter merged search but not after the reviewed-by one
        repos = [{'full': f'octocat/{c * 22}', 'name': c * 22} for c in 'abcde']
        merged = 'author:octocat is:pr is:merged created:2026-01-01..2026-12-31'
        review = 'type:pr reviewed-by:octocat -author:octocat created:2026-01-01..2026-12-31'
        names = [r['name'] for r in repos]
        self.assertFalse(gather.exclude_qualifiers(names, repos, merged)[2])
        self.assertTrue(gather.exclude_qualifiers(names, repos, review)[2])

    def test_a_name_that_matches_no_repo_is_reported_not_called_too_long(self):
        self.assertEqual(gather.exclude_qualifiers(['typo'], self.REPOS), ('', ['typo'], False))

    def test_nothing_left_out_adds_nothing(self):
        self.assertEqual(gather.exclude_qualifiers([], self.REPOS), ('', [], False))


class CheckTests(unittest.TestCase):
    def test_a_python_without_time_zones_is_told_to_install_tzdata(self):
        def no_zones(name):
            raise LookupError(name)
        self.assertTrue(check.tzdata_missing(no_zones))
        self.assertFalse(check.tzdata_missing(lambda name: name))


PAGE = ROOT / 'skills' / 'github-recap' / 'scripts' / 'page.html'


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class RepoNameTests(unittest.TestCase):
    """Runs page.html's repoNames, the rule that keeps private repo names out of the video."""
    TOP = [{'name': 'secret-app', 'private': True}, {'name': 'site', 'private': False},
           {'name': 'tools', 'private': True}]

    def names(self, top, choice):
        page = PAGE.read_text(encoding='utf-8')
        fn = page[page.index('// names:start'):page.index('// names:end')]
        code = fn + f'console.log(JSON.stringify(repoNames({json.dumps(top)}, {json.dumps(choice)}, s => s)))'
        out = subprocess.run(['node', '-e', code], capture_output=True, text=True, check=True).stdout
        got = json.loads(out)
        return [r['name'] for r in got['named']], got['hiddenCount'], got['topName']

    def test_hidden_names_never_show_and_are_counted(self):
        self.assertEqual(self.names(self.TOP, 'hide'), (['site'], 2, 'a private repo.'))

    def test_show_names_every_repo(self):
        self.assertEqual(self.names(self.TOP, 'show'), (['secret-app', 'site', 'tools'], 0, 'secret-app.'))

    def test_a_list_shows_only_the_private_repos_it_names(self):
        self.assertEqual(self.names(self.TOP, ['tools']), (['site', 'tools'], 1, 'a private repo.'))
        self.assertEqual(self.names(self.TOP, ['secret-app']), (['secret-app', 'site'], 1, 'secret-app.'))

    def test_all_private_and_hidden_names_nothing(self):
        top = [r for r in self.TOP if r['private']]
        self.assertEqual(self.names(top, 'hide'), ([], 2, 'private repos.'))

    def test_no_repos_has_no_top_line(self):
        self.assertEqual(self.names([], 'hide'), ([], 0, ''))


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class PaceTests(unittest.TestCase):
    """Runs page.html's timing and cardBars: a faster tempo shortens every card by the same share,
    and no card gains a bar because a time was left in plain seconds."""
    TEMPOS = (100, 120, 128, 140)

    def run_page(self, expr):
        page = PAGE.read_text(encoding='utf-8')
        fn = page[page.index('// pace:start'):page.index('// pace:end')]
        out = subprocess.run(['node', '-e', fn + f'console.log(JSON.stringify({expr}))'],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_every_time_spans_the_same_beats_at_any_tempo(self):
        got = self.run_page(f'{list(self.TEMPOS)}.map(timing)')
        in_beats = [{k: round(v / t['BEAT'], 9) for k, v in t.items() if k not in ('BEAT', 'PACE')}
                    for t in got]
        for tempo, beats in zip(self.TEMPOS[1:], in_beats[1:]):
            self.assertEqual(beats, in_beats[0], f'{tempo} BPM')

    def test_cards_keep_their_bars_at_any_tempo(self):
        # a card of 2 to 5 bars whose last number lands on any of its first 24 beats, or has none
        cases = [[bars, beat] for bars in range(2, 6) for beat in [None, *range(25)]]
        expr = (f'{list(self.TEMPOS)}.map(bpm => {{ const T = timing(bpm); return {json.dumps(cases)}'
                '.map(([b, k]) => cardBars(b, k === null ? null : k * T.BEAT, T)); })')
        got = self.run_page(expr)
        for tempo, bars in zip(self.TEMPOS[1:], got[1:]):
            self.assertEqual(bars, got[0], f'{tempo} BPM')

    def test_a_late_number_grows_the_card_by_whole_bars(self):
        # at 120 BPM a bar is 2 s: a number landing at 5 s needs 5 + 1.5 to read + 1 to slide = 7.5 s
        self.assertEqual(self.run_page('[cardBars(3, null, timing(120)), cardBars(3, 5, timing(120))]'), [3, 4])


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class RollTests(unittest.TestCase):
    """Runs page.html's travels: from 1,000 up every digit spins at its own speed, the ones before the
    comma included, and numbers under 1,000 keep their old spin."""
    BIG = (1000, 1234, 2740, 9999, 10000, 11654, 99999, 123456)

    def run_roll(self, expr):
        page = PAGE.read_text(encoding='utf-8')
        fn = page[page.index('// roll:start'):page.index('// roll:end')]
        out = subprocess.run(['node', '-e', fn + f'console.log(JSON.stringify({expr}))'],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def readings(self, values, steps=10):
        # the columns the page builds for a plain number: one per digit, place values 10 ** k
        return self.run_roll(
            f'{list(values)}.map(V => {{ const s = String(V);'
            ' const cols = [...s].map((ch, j) => ({ P: 10 ** (s.length - 1 - j), R: 10, d: +ch, V }));'
            ' const big = bigRoll(V, false);'
            ' travels(cols, big).forEach((T, i) => cols[i].T = T);'
            f' return {{ big, T: cols.map(c => c.T), shown: [...Array({steps} + 1).keys()]'
            f'.map(k => cols.map(c => Math.round(c.T * k / {steps}) % 10).join("")) }}; }})')

    def test_every_number_lands_on_its_own_digits(self):
        values = (7, 42, 347, 999) + self.BIG
        for V, r in zip(values, self.readings(values)):
            self.assertEqual(r['shown'][-1], str(V))

    def test_no_two_digits_of_a_big_number_spin_in_step(self):
        # each column at least 5 digits further than the one to its left, the ones before the comma too
        for V, r in zip(self.BIG, self.readings(self.BIG, steps=1)):
            self.assertTrue(r['big'], V)
            self.assertTrue(all(b - a >= 5 for a, b in zip(r['T'], r['T'][1:])), f'{V}: {r["T"]}')

    def test_the_digits_before_the_comma_spin_instead_of_crawling(self):
        # a 1 before the comma used to turn only 0 to 1, or 1 to 11 next to it
        for V, r in zip(self.BIG, self.readings(self.BIG, steps=1)):
            self.assertTrue(all(t >= 9 for t in r['T'][:len(str(V)) - 3]), f'{V}: {r["T"]}')
        self.assertEqual(self.readings((11654,), steps=1)[0]['T'], [11, 21, 26, 35, 44])

    def test_numbers_under_a_thousand_keep_their_spin(self):
        self.assertEqual([r['T'] for r in self.readings((7, 347, 999), steps=1)], [[7], [3, 24, 27], [9, 19, 29]])
        self.assertFalse(self.readings((999,), steps=1)[0]['big'])

    def test_a_late_peak_hour_is_never_a_big_roll(self):
        # 23:00 is 1,380 minutes; the page rolls a clock as hours 0-2, 0-9 and minutes 0-5, 0-9
        clock = ('[["2", 600, 10], ["3", 60, 10], ["0", 10, 6], ["0", 1, 10]]'
                 '.map(([d, P, R]) => ({ P, R, d: +d, V: 1380 }))')
        self.assertEqual(self.run_roll(f'[bigRoll(1380, true), bigRoll(1380, false),'
                                       f' travels({clock}, bigRoll(1380, true)), travels({clock})]'),
                         [False, True, [2, 13, 24, 40], [2, 13, 24, 40]])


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
