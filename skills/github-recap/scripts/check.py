"""Check every tool the recap needs before anything starts. Installs nothing.

Usage: python check.py
Prints one JSON object: ok, the signed-in account, the computer's time zone, the browser found,
and for each missing piece what it is for and the command that fixes it.
Exit 0 when everything is there, 3 when something is missing.
"""
import json
import re
import shutil
import subprocess
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
WIN, MAC = sys.platform == 'win32', sys.platform == 'darwin'
PY = os.environ.get('RECAP_PYTHON') or ('python' if WIN else 'python3')   # the name record.mjs calls


def run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
        return r.returncode, (r.stdout or '') + (r.stderr or '')
    except (OSError, subprocess.SubprocessError) as e:
        return None, str(e)


def by_os(win, mac, linux):
    return win if WIN else mac if MAC else linux


def tzdata_missing(load=None):
    """True when this Python cannot read time zones by name. Windows has no database of its own, and
    gather.py runs under this Python."""
    try:
        if load is None:
            from zoneinfo import ZoneInfo as load
        load('America/New_York')
        return False
    except Exception:
        return True


def main():
    missing, warnings, found = [], [], {}

    def miss(tool, why, fix):
        missing.append({'tool': tool, 'why': why, 'fix': fix})

    # GitHub CLI, signed in, allowed to read private repos
    if not shutil.which('gh'):
        miss('GitHub CLI (gh)', 'reads your GitHub data',
             by_os('winget install GitHub.cli', 'brew install gh', 'see https://cli.github.com') + ', then: gh auth login')
    else:
        code, out = run(['gh', 'api', 'user', '--jq', '.login'])
        if code != 0:
            miss('GitHub sign-in', 'the recap is for the signed-in account', 'gh auth login')
        else:
            found['account'] = out.strip()
            _, status = run(['gh', 'auth', 'status'])
            scopes = re.search(r"Token scopes:\s*(.*)", status)
            if scopes and "'repo'" not in scopes.group(1):
                miss('Private repo access', 'without it, private work is missing from the numbers',
                     'gh auth refresh -s repo,read:org')
            elif scopes and "'read:org'" not in scopes.group(1):
                warnings.append('gh cannot read your organisations, so repos you reach through one may be missing. '
                                'Fix: gh auth refresh -s read:org')

    # Node 22 or later (the recorder uses its built-in WebSocket)
    code, out = run(['node', '--version'])
    major = int(re.match(r'v(\d+)', out).group(1)) if code == 0 and re.match(r'v(\d+)', out) else 0
    if major < 22:
        miss('Node.js 22 or later', 'drives the browser that draws the video',
             by_os('winget install OpenJS.NodeJS.LTS', 'brew install node', 'see https://nodejs.org'))
    else:
        code, tz = run(['node', '-e', 'console.log(Intl.DateTimeFormat().resolvedOptions().timeZone)'])
        found['time_zone'] = tz.strip() if code == 0 else 'UTC'
        code, chrome = run(['node', os.path.join(HERE, 'record.mjs'), 'find-chrome'])
        if code == 0:
            found['browser'] = chrome.strip()
        else:
            miss('Google Chrome', 'draws each frame of the video',
                 'install Google Chrome, or set CHROME_PATH to any Chromium-based browser')

    # Python with numpy, scipy and Pillow, under the name the recorder calls
    code, out = run([PY, '-c', 'import numpy, scipy, PIL'])
    if code is None:
        miss(f'Python 3.9 or later ("{PY}")', 'makes the soundtrack and the motion blur',
             by_os('winget install Python.Python.3.13', 'brew install python', 'sudo apt install python3') +
             ' (or set RECAP_PYTHON to your Python)')
    elif code != 0:
        miss('numpy, scipy and Pillow', 'make the soundtrack and the motion blur', f'{PY} -m pip install numpy scipy pillow')

    # time zones by name, for the commit hours
    if tzdata_missing():
        miss('tzdata', 'lets the recap read your commit hours in any time zone', f'"{sys.executable}" -m pip install tzdata')

    # ffmpeg with the H.264 encoder
    code, out = run(['ffmpeg', '-hide_banner', '-encoders'])
    if code != 0:
        miss('ffmpeg', 'encodes the video', by_os('winget install Gyan.FFmpeg', 'brew install ffmpeg', 'sudo apt install ffmpeg'))
    elif 'libx264' not in out:
        miss('ffmpeg with libx264', 'encodes the video as H.264, which LinkedIn and phones play',
             by_os('winget install Gyan.FFmpeg', 'brew reinstall ffmpeg', 'sudo apt install ffmpeg'))

    print(json.dumps({'ok': not missing, **found, 'missing': missing, 'warnings': warnings}, indent=1))
    return 0 if not missing else 3


if __name__ == '__main__':
    sys.exit(main())
