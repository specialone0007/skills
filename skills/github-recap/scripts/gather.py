"""Collect one year of recap stats for the signed-in GitHub account, from GitHub only, through `gh`.

Usage:
  python gather.py <recap folder>          reads recap.json there, writes stats.json there
  python gather.py --list-repos <year>     prints the repos pushed to since 1 January of that year

recap.json holds {"year": 2026, "tz": "Europe/Istanbul", "exclude": ["notes"], ...}; the other keys
belong to record.mjs. Every number in stats.json comes from the GitHub API. Prints one JSON summary.
Exit 0 on success, 1 on an error (the message says what to do).
"""
import collections
import datetime
import json
import math
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor


class GhError(RuntimeError):
    pass


def gh(args):
    r = subprocess.run(['gh'] + args, capture_output=True, text=True, encoding='utf-8')
    if r.returncode:
        raise GhError((r.stderr or r.stdout).strip()[:500])
    return r.stdout


def gql(query, **variables):
    args = ['api', 'graphql', '-f', f'query={query}']
    for k, v in variables.items():
        args += ['-F' if isinstance(v, int) else '-f', f'{k}={v}']
    return json.loads(gh(args))['data']


def rate_limited(err):
    return 'rate limit' in str(err).lower()


def signed_in_login():
    return gh(['api', 'user', '--jq', '.login']).strip()


def reachable_repos(since):
    """Repos the account owns, collaborates on or reaches through an org, pushed to since `since`."""
    out = gh(['api', '--paginate', 'user/repos?affiliation=owner,collaborator,organization_member&per_page=100',
              '--jq', '.[] | {full: .full_name, name: .name, private: .private, pushed: .pushed_at, fork: .fork} | @json'])
    repos = [json.loads(line) for line in out.splitlines() if line]
    return [r for r in repos if (r['pushed'] or '') >= since and not r['fork']]


def local_clock(tz_name, computer_zone=None):
    """A function from a GitHub UTC timestamp to the wall-clock time in tz_name."""
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(tz_name)
    except Exception:
        # Windows has no time zone database of its own; the computer's own zone still works through the OS
        if computer_zone and tz_name == computer_zone:
            zone = None
        else:
            raise SystemExit(f'error: no time zone data for "{tz_name}". Run: pip install tzdata')

    def to_local(ts):
        t = datetime.datetime.fromisoformat(ts.replace('Z', '+00:00'))
        return t.astimezone(zone) if zone else t.astimezone()
    return to_local


# ---------- fetching: everything that talks to GitHub

def fetch(login, year, exclude, log=print):
    frm, to = f'{year}-01-01T00:00:00Z', f'{year}-12-31T23:59:59Z'
    # commits are read with a day of margin on both sides, then kept by their local date
    wide_from, wide_to = f'{year - 1}-12-31T00:00:00Z', f'{year + 1}-01-01T23:59:59Z'
    notes = []

    log('Reading the contribution calendar')
    user = gql('''query($login:String!,$from:DateTime!,$to:DateTime!){user(login:$login){name
      contributionsCollection(from:$from,to:$to){restrictedContributionsCount
      contributionCalendar{totalContributions weeks{contributionDays{date weekday contributionCount}}}}}}''',
               login=login, **{'from': frm, 'to': to})['user']
    cc = user['contributionsCollection']
    days = [d for w in cc['contributionCalendar']['weeks'] for d in w['contributionDays'] if d['date'].startswith(str(year))]

    log('Listing repos')
    skip = {e.lower() for e in exclude}
    every = reachable_repos(frm)
    reach = [r for r in every if r['name'].lower() not in skip and r['full'].lower() not in skip]
    # the searches leave the same repos out, when they fit in the longest search, the reviewed-by one
    leave_out, unknown, too_long = exclude_qualifiers(
        exclude, every, f'type:pr reviewed-by:{login} -author:{login} created:{year}-01-01..{year}-12-31')
    if unknown:
        notes.append(f"No repo you can reach is named {', '.join(unknown)}, so nothing was left out for "
                     f"{'it' if len(unknown) == 1 else 'them'}.")
    if too_long:
        notes.append('Too many repos are left out for GitHub search, so the pull request and code review '
                     'cards still count them.')

    log(f'Reading commits in {len(reach)} repos')
    stop = []

    def repo_commits(repo):
        if stop:
            return repo, []
        try:
            out = gh(['api', '--paginate', f"repos/{repo['full']}/commits?author={login}&since={wide_from}&until={wide_to}&per_page=100",
                      '--jq', '.[] | [.commit.author.date, (.commit.message | split("\n")[0])] | @tsv'])
        except GhError as e:
            if rate_limited(e):
                stop.append(repo['full'])
            elif '409' not in str(e):          # 409 is an empty repo
                notes.append(f"Commits in {repo['name']} could not be read.")
            return repo, []
        return repo, [line.split('\t', 1) + [repo['full']] for line in out.splitlines() if '\t' in line]

    commits = []
    with ThreadPoolExecutor(6) as pool:
        for _, rows in pool.map(repo_commits, reach):
            commits += rows
    if stop:
        notes.append('GitHub stopped answering for a while (rate limit), so some commits are missing: '
                     'the hours, top repos, fix and feat cards are partial.')

    log('Reading pull requests')
    prs, cursor, pr_total = [], None, 0
    while True:
        q = gql('''query($q:String!,$after:String){search(query:$q,type:ISSUE,first:100,after:$after){
          issueCount pageInfo{hasNextPage endCursor} nodes{... on PullRequest{number mergedAt title headRefName
          repository{nameWithOwner name}}}}}''', q=f'author:{login} is:pr created:{year}-01-01..{year}-12-31 {leave_out}'.strip(),
                **({'after': cursor} if cursor else {}))['search']
        prs += q['nodes']
        pr_total = q['issueCount']
        if not q['pageInfo']['hasNextPage'] or len(prs) >= 1000:
            break
        cursor = q['pageInfo']['endCursor']
    if pr_total > len(prs):
        notes.append(f'GitHub search returns at most 1,000 pull requests, so the language card reads '
                     f'{len(prs):,} of your {pr_total:,}.')
    merged_total = count(f'author:{login} is:pr is:merged created:{year}-01-01..{year}-12-31 {leave_out}'.strip())
    prs = [p for p in prs if p and p['repository']['name'].lower() not in skip
           and p['repository']['nameWithOwner'].lower() not in skip]

    log('Reading the files of merged pull requests, for the language card')
    work = [p for p in prs if p.get('mergedAt') and not is_promote(p)]

    def pr_files(p):
        try:
            out = gh(['api', '--paginate', f"repos/{p['repository']['nameWithOwner']}/pulls/{p['number']}/files?per_page=100",
                      '--jq', '.[] | [.filename, .additions] | @tsv'])
        except GhError:
            return []
        return [line.split('\t') for line in out.splitlines() if '\t' in line]
    with ThreadPoolExecutor(8) as pool:
        files = list(pool.map(pr_files, work))

    log('Reading code review')
    span = f'created:{year}-01-01..{year}-12-31 {leave_out}'.strip()
    # comments count on any pull request, the user's own included: reviewing your own work in its
    # thread is review too. Formal reviews can only be on other people's pull requests.
    review = {'commented_prs': count(f'type:pr commenter:{login} {span}'),
              'reviewed_others': count(f'type:pr reviewed-by:{login} -author:{login} {span}')}

    log('Reading new repos and releases')
    own = json.loads(gh(['repo', 'list', login, '--limit', '1000', '--source', '--json', 'nameWithOwner,createdAt,pushedAt']))
    own = [r for r in own if r['nameWithOwner'].lower() not in skip and r['nameWithOwner'].split('/')[-1].lower() not in skip]
    new_repos = sum(1 for r in own if r['createdAt'].startswith(str(year)))
    releases = 0
    for r in own:
        if (r['pushedAt'] or '') < frm:
            continue
        try:
            out = gh(['api', '--paginate', f"repos/{r['nameWithOwner']}/releases?per_page=100",
                      '--jq', f'.[] | select(.author.login=="{login}" and (.published_at // "" | startswith("{year}"))) | .tag_name'])
            releases += len(out.split())
        except GhError:
            pass

    return {'login': login, 'name': user['name'] or login, 'year': year, 'days': days,
            'total': cc['contributionCalendar']['totalContributions'], 'private': cc['restrictedContributionsCount'],
            'repos': reach, 'commits': commits, 'pr_total': pr_total, 'merged_total': merged_total,
            'pr_files': files, 'language_prs': len(work), 'review': review,
            'new_repos': new_repos, 'releases': releases, 'notes': notes}


def exclude_qualifiers(exclude, repos, longest=''):
    """GitHub search qualifiers that leave the user's excluded repos out, as (qualifiers, names that
    matched no repo, too long). A bare name stands for every reachable repo with that name; an
    owner/name is used as given. GitHub refuses a search over 256 characters, so when the longest
    search plus the qualifiers would pass that, the qualifiers are empty and too long is True."""
    full, unknown = [], []
    for e in exclude:
        if '/' in e:
            full.append(e)
            continue
        found = [r['full'] for r in repos if r['name'].lower() == e.lower()]
        full += found
        if not found:
            unknown.append(e)
    q = ' '.join(f'-repo:{f}' for f in dict.fromkeys(full))
    if q and len(f'{longest} {q}') > 256:
        return '', unknown, True
    return q, unknown, False


def count(q):
    return gql('query($q:String!){search(query:$q,type:ISSUE,first:1){issueCount}}', q=q)['search']['issueCount']


def is_promote(p):
    """Branch promotions and merge PRs move other people's lines too; they don't count as the author's code."""
    return p['headRefName'] in ('staging', 'main', 'master', 'develop', 'dev') or \
        bool(re.match(r'^(release|merge|promote)\b', p['title'], re.I))


# ---------- computing: pure, no network, tested in tests/test_github_recap.py

LANG = {'py': 'Python', 'ts': 'TypeScript', 'tsx': 'TypeScript', 'mts': 'TypeScript', 'cts': 'TypeScript',
        'js': 'JavaScript', 'jsx': 'JavaScript', 'mjs': 'JavaScript', 'cjs': 'JavaScript', 'go': 'Go', 'rs': 'Rust',
        'java': 'Java', 'kt': 'Kotlin', 'cs': 'C#', 'cpp': 'C++', 'cc': 'C++', 'hpp': 'C++', 'c': 'C', 'h': 'C',
        'rb': 'Ruby', 'php': 'PHP', 'swift': 'Swift', 'sol': 'Solidity', 'sql': 'SQL', 'sh': 'Shell', 'bash': 'Shell',
        'ps1': 'PowerShell', 'html': 'HTML', 'css': 'CSS', 'scss': 'SCSS', 'vue': 'Vue', 'svelte': 'Svelte',
        'dart': 'Dart', 'lua': 'Lua', 'scala': 'Scala', 'ex': 'Elixir', 'exs': 'Elixir', 'zig': 'Zig',
        'm': 'Objective-C', 'r': 'R', 'jl': 'Julia', 'hs': 'Haskell', 'clj': 'Clojure', 'fs': 'F#'}
SKIP = re.compile(r'(^|/)(node_modules|dist|build|vendor|\.next|coverage)/|\.min\.|generated', re.I)


def share(part, whole):
    return round(100 * part / whole) if whole else 0


MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
               'October', 'November', 'December']


def persona(s, types):
    """Name the year's coding personality from the stats, for any shape of account.

    The name has two parts. "When" is the time of coding that stands out most against its notable
    level (Night, Early-Bird, Weekend, Nine-to-Five), or nothing. "What" is the habit that stands out
    most: each one is scored 0 at its notable level and 1 at its standout level, so counts and shares
    compare fairly. Nothing standing out gives The Steady Hand or The Fresh Start.
    """
    hours, seen = s['hours'], s['commits_read']
    night = share(sum(hours[h] for h in (22, 23, 0, 1, 2, 3, 4)), seen)
    early = share(sum(hours[5:9]), seen)
    office = share(sum(hours[9:18]), seen)
    weekend = s['weekend_share']
    when = []
    if seen >= 50:
        when += [(night / 25, 'Night', f'{night}% of my commits came between 10\u00a0pm and 5\u00a0am.'),
                 (early / 15, 'Early-Bird', f'{early}% of my commits came before 9\u00a0am.')]
        if weekend < 15:
            when.append((office / 70, 'Nine-to-Five', f'{office}% of my commits came between 9\u00a0am and 6\u00a0pm.'))
    if s['contributions'] >= 50:
        when.append((weekend / 35, 'Weekend', f'{weekend}% of my year happened on weekends.'))
    when = max((w for w in when if w[0] >= 1), default=None, key=lambda w: w[0])

    def count(v, lo, hi):
        return math.log(v / lo) / math.log(hi / lo) if v >= lo else None

    def ratio(v, lo, hi):
        return (v - lo) / (hi - lo) if v >= lo else None

    what = []
    merged, reviewed = s['merged'], s['review'].get('reviewed_others', 0)
    what += [(count(merged, 50, 500), 'Shipper', f'{merged:,} pull requests merged.'),
             (count(reviewed, 25, 250), 'Reviewer', f'{reviewed:,} pull requests by others reviewed.'),
             (count(s['streak'], 30, 120), 'Marathoner', f"{s['streak']} days in a row at my longest."),
             (count(s['repos_with_commits'], 10, 40), 'Explorer', f"{s['repos_with_commits']} repos got my commits.")]
    if seen >= 50 and s['top_repos']:
        one = share(s['top_repos'][0]['commits'], seen)
        what.append((ratio(one, 70, 95), 'Specialist', f'{one}% of my commits went to one repo.'))
    if s['days_so_far'] >= 120 and s['contributions'] >= 50:
        top_month = max(range(12), key=lambda i: s['months'][i])
        busy = share(s['months'][top_month], s['contributions'])
        what.append((ratio(busy, 30, 60), 'Sprinter', f'{busy}% of my year happened in {MONTH_NAMES[top_month]}.'))
    tagged = sum(types.values())
    if tagged >= 30:
        for kind, noun, lo, hi, words in (('fix', 'Fixer', 35, 60, 'fixes'), ('feat', 'Builder', 35, 60, 'new features'),
                                          ('refactor', 'Polisher', 12, 30, 'refactors'), ('test', 'Tester', 12, 30, 'tests'),
                                          ('docs', 'Writer', 12, 30, 'docs')):
            x = share(types.get(kind, 0), tagged)
            what.append((ratio(x, lo, hi), noun, f'{x}% of my tagged commits were {words}.'))
    what = max((w for w in what if w[0] is not None), default=None, key=lambda w: w[0])

    if what:
        name = f"The {when[1] + ' ' if when else ''}{what[1]}"
        line = what[2] + (' ' + when[2] if when else '')
    elif when:
        name, line = f'The {when[1]} Coder', when[2]
    elif s['active_days'] >= 50:
        name, line = 'The Steady Hand', f"I showed up on {s['active_days']} days this year."
    else:
        name, line = 'The Fresh Start', f"{s['contributions']:,} contributions this year, and more to come."
    return {'name': name, 'line': line}


def compute(raw, to_local, today):
    year = raw['year']
    days = [d for d in raw['days'] if d['date'] <= today]
    counts = [d['contributionCount'] for d in days]
    total = raw['total']

    best = run = 0
    for n in counts:
        run = run + 1 if n else 0
        best = max(best, run)
    gap, longest_break = [], []
    for d in days + [{'contributionCount': 1}]:
        if d['contributionCount'] == 0:
            gap.append(d['date'])
        else:
            if len(gap) > len(longest_break):
                longest_break = gap
            gap = []
    months = [0] * 12
    weekdays = [0] * 7                                 # Sunday first, as GitHub counts them
    for d in days:
        months[int(d['date'][5:7]) - 1] += d['contributionCount']
        weekdays[d['weekday']] += d['contributionCount']

    hours, types, per_repo = collections.Counter(), collections.Counter(), collections.Counter()
    for ts, msg, full in raw['commits']:
        t = to_local(ts)
        if t.year != year:
            continue
        per_repo[full] += 1
        hours[t.hour] += 1
        m = re.match(r'^(\w+)(\([^)]*\))?!?:', msg)
        if m:
            types[m.group(1).lower()] += 1
    seen = sum(hours.values())
    peak = max(range(24), key=lambda h: hours[h]) if seen else None
    far = [h for h in range(24) if peak is not None and min(abs(h - peak), 24 - abs(h - peak)) > 3 and hours[h]]
    second = max(far, key=lambda h: hours[h]) if far else None

    by_full = {r['full']: r for r in raw['repos']}
    top = [{'name': by_full[f]['name'], 'private': by_full[f]['private'], 'commits': n}
           for f, n in per_repo.most_common(5)]

    lines = collections.Counter()
    for files in raw['pr_files']:
        for name, added in files:
            base = name.rsplit('/', 1)[-1]
            ext = base.rsplit('.', 1)[-1].lower() if '.' in base else ''
            if ext in LANG and not SKIP.search(name):
                lines[LANG[ext]] += int(added)
    lang_total = sum(lines.values())

    stats = {
        'login': raw['login'], 'name': raw['name'], 'year': year, 'as_of': min(today, f'{year}-12-31'),
        'contributions': total, 'private': raw['private'],
        'active_days': sum(1 for n in counts if n), 'days_so_far': len(days), 'streak': best,
        'months': months, 'weekdays': weekdays,
        'busiest_weekday': max(range(7), key=lambda i: weekdays[i]),
        'weekend_share': share(weekdays[0] + weekdays[6], total),
        'longest_break': {'days': len(longest_break), 'from': longest_break[0], 'to': longest_break[-1]} if longest_break else None,
        'calendar': {'first_weekday': days[0]['weekday'] if days else 0, 'counts': counts},
        'hours': [hours[h] for h in range(24)], 'commits_read': seen,
        'peak_hour': peak, 'second_peak': second,
        # the six most common, and fix and feat always, since the fix-or-build card reads them
        'types': {**dict(types.most_common(6)), **{k: types[k] for k in ('fix', 'feat') if types[k]}},
        'prs': raw['pr_total'], 'merged': raw['merged_total'],
        'top_repos': top, 'repos_with_commits': len(per_repo),
        'new_repos': raw['new_repos'], 'releases': raw['releases'],
        'languages': [{'name': k, 'share': share(v, lang_total), 'lines': v} for k, v in lines.most_common(4)] if lang_total else [],
        'language_lines': lang_total, 'language_prs': raw['language_prs'],
        'review': raw['review'],
        'notes': raw['notes'],
    }
    stats['persona'] = persona(stats, types)
    return stats


def computer_zone():
    """The computer's own IANA time zone, as Node reports it (Python can't on Windows)."""
    try:
        r = subprocess.run(['node', '-e', 'console.log(Intl.DateTimeFormat().resolvedOptions().timeZone)'],
                           capture_output=True, text=True, timeout=20)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def main(argv):
    if len(argv) == 3 and argv[1] == '--list-repos':
        since = f'{int(argv[2])}-01-01T00:00:00Z'
        repos = sorted(reachable_repos(since), key=lambda r: r['pushed'], reverse=True)
        print(json.dumps([{'name': r['name'], 'full': r['full'], 'private': r['private']} for r in repos], indent=1))
        return 0
    if len(argv) != 2:
        print(__doc__)
        return 1
    folder = os.path.abspath(argv[1])
    with open(os.path.join(folder, 'recap.json'), encoding='utf-8') as f:
        cfg = json.load(f)
    year = int(cfg.get('year') or datetime.date.today().year)
    here = computer_zone()
    tz_name = cfg.get('tz') or here or 'UTC'
    to_local = local_clock(tz_name, here)
    login = signed_in_login()
    raw = fetch(login, year, cfg.get('exclude') or [], log=lambda m: print(m, file=sys.stderr, flush=True))
    stats = compute(raw, to_local, datetime.date.today().isoformat())
    stats['time_zone'] = tz_name
    stats['excluded'] = cfg.get('exclude') or []
    with open(os.path.join(folder, 'stats.json'), 'w', encoding='utf-8') as f:
        json.dump(stats, f, indent=1, ensure_ascii=False)
    print(json.dumps({k: v for k, v in stats.items() if k not in ('months', 'hours', 'calendar', 'weekdays')},
                     indent=1, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except GhError as e:
        print(f'error: GitHub answered: {e}', file=sys.stderr)
        sys.exit(1)
