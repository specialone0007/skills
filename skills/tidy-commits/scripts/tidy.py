#!/usr/bin/env python3
"""tidy.py: the mechanical half of the tidy-commits skill.

The agent decides how to group commits; this script does every Git step that could
lose work, so none of it is typed by hand. Standard library only.

    inspect [--no-fetch]    what the next push would publish, the base to rebuild on,
                            and anything that makes a rewrite unsafe
    mark [<sha>] [--put-back]
                            record commits that already pass as tidy
    apply <plan.json> (--check <cmd> [--setup <cmd>] | --no-check) [--no-fetch]
                            rebuild the commits in a temporary index, check each one in
                            a throwaway checkout, then move the branch in one
                            compare-and-swap
    cleanup                 finish or clean up a run that was killed

Every subcommand takes --repo <path> (default: the current folder) and
--format json|text (default json), before or after the subcommand, and prints one
object. Exit 0 = done, 3 = stopped with a reason, 1 = error. --help prints the usage.

What it writes, and nothing else:
- refs/heads/<current branch>, only in `apply`, only with a compare-and-swap on the old
  tip, and only when the new tip has exactly the old tree;
- refs/tidied/<branch> (a marker that the commits passed), and
  refs/tidy-backup/<branch>/<time> (the old tip, for the undo command). Every subcommand
  deletes backups older than 30 days and markers of branches that are gone;
- files under <git dir>/tidy/ and <git dir>/tidy-state.json, a throwaway checkout in the
  system temp folder, and one line per run in the log (`git config tidy.log`, default
  <git common dir>/tidy/log.jsonl);
- `git fetch` of the push remote, in inspect and again in apply (skipped with --no-fetch).
  For a remote this clone cannot speak for (it follows only some of its branches, as a
  single-branch or shallow clone does, or it has never fetched it) every branch is fetched
  into refs/remotes/<remote>/, so a commit pushed under any name is seen as pushed; the
  clone's settings are not changed. Where that cannot be done, the run stops.

The working folder, the index and every other branch are never touched. Commits already
on a remote are never rewritten, and neither is a commit a tag points at: everything under
refs/remotes/ counts as pushed. A call to the remote is told not to ask for a password and
ends after two minutes by default. Only the script's own files and throwaway checkout are
ever deleted, and never through a link (a symlink or a Windows junction). The repository is
the one the folder (or --repo) belongs to: GIT_DIR and GIT_WORK_TREE in the environment are
not followed, so the script can be started from a git alias or a hook.

Settings it reads (all optional, set by the user, never by this script):
- tidy.owner (multi-valued): repository owners whose repos are "own": their commit
  subjects must be `type(scope): subject` with one of the types below. Every other repo
  is a "guest" repo: its subjects must be `type(scope): subject` only when nearly all of
  its recent history already is, with whatever types that history uses.
- tidy.guest: true makes this repo a guest repo whatever its owner, and never checks the
  shape of its subjects.
- tidy.email (multi-valued): more author addresses that count as the user's, besides
  user.email.
- tidy.fetchTimeout: seconds one call to the remote may take (default 120).
- tidy.log: where the run log goes.
- tidy.pointer (multi-valued): remote branches, by name or glob, that only point a deploy
  at a commit and are moved with force pushes. A commit whose only past remote home was
  one of them is not "force-pushed away". This branch and long-lived branches never match.

Layout of this file, top to bottom: limits and patterns; running git; settings; processes
and the network; what is pushed; whose commits, and which subject style; trailers and
credit lines; deleting the throwaway checkout; an earlier run; what would be rewritten;
per-file diffs; the plan and the rebuild; per-commit checks; subcommands; log and output;
command line.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MAX_COMMITS = 50   # only for a brand-new repo's whole first history
MARK_MAX = 5       # mark records at most this many commits as they are
BODY_CAP = 2000    # characters of each commit body inspect prints
FILES_CAP = 300    # changed files inspect lists; the full diff is always in a file
UNTRACKED_CAP = 50  # untracked files inspect lists
UNCOMMITTED_CAP = 50  # tracked files with uncommitted changes inspect lists
MAX_LOG = 1 << 20  # above 1 MB the log moves to <log>.1
BACKUP_DAYS = 30   # backup refs older than this are deleted
FETCH_TIMEOUT = 120  # seconds one call to the remote may take; tidy.fetchTimeout changes it
STYLE_SAMPLE = 30  # recent subjects on the default branch read to learn the house style
STYLE_MIN = 10     # fewer subjects than this say nothing about the style
STYLE_SHARE = 0.9  # this share of them in `type(scope): subject` makes it the house style
HOUSE_SHOWN = 15   # recent subjects inspect prints for the agent to copy
NAMES_SHOWN = 5    # names a message lists before it says "and N more"
SCRIPT = "tidy.py"

# Review-round commits of the pr-critic skill: a PR comment cites them by SHA, so `mark` takes
# more than MARK_MAX of them as they are. Without that skill the pattern never matches.
CRITIC_RE = re.compile(r"^PR Critic round \d+:", re.M)
TYPES = "feat|fix|chore|docs|refactor|test|perf|ci|build|style|revert"
FORMAT_RE = re.compile(rf"^(?:{TYPES})(?:\([^()]+\))?!?: \S")
PREFIX_RE = re.compile(rf"^(?:{TYPES})(?:\([^()]+\))?!?: ")
# The same shape with any lowercase type: what a guest repo's own history may use.
ANY_TYPE = r"[a-z][a-z0-9-]*"
ANY_PREFIX_RE = re.compile(rf"^{ANY_TYPE}(?:\([^()]+\))?!?: ")
SHAPE_RE = re.compile(rf"^{ANY_TYPE}(?:\([^()]+\))?!?: \S")
REVERT_RE = re.compile(r'^(?:Revert|Reapply) "')
AUTOSQUASH_RE = re.compile(r"^(?:fixup|squash|amend)! ")
# Trailer lines as git reads them: any case, and spaces or tabs around the colon.
SIGNOFF = ("Signed-off-by", re.compile(r"^Signed-off-by[ \t]*:[ \t]*(\S.*)$", re.M | re.I))
COAUTHOR = ("Co-authored-by", re.compile(r"^Co-authored-by[ \t]*:[ \t]*(\S.*)$", re.M | re.I))
JUNK = {
    "", "wip", "tmp", "temp", "test", "testing", "typo", "fix typo", "fix typos", "fix", "fixes",
    "more fixes", "minor fixes", "small fixes", "cleanup", "clean up", "address review",
    "address review comments", "address comments", "address feedback", "review fixes", "fix lint",
    "fix tests", "fix build", "fix ci", "oops", "update", "updates", "changes", "misc", "stuff",
    "save", "checkpoint",
}
# A subject that only starts with one of these is junk too: `wip two`, `fixup docstring`.
# `tmp` and `oops` are also ordinary words (`tmp folder is removed after a stop`), so they
# count only with at most one word after them: `tmp commit`.
JUNK_START = re.compile(r"(?:wip|fixup)\b|(?:tmp|oops)(?:\s+\S+)?\s*$")
LONG_LIVED = {"main", "master", "develop", "dev", "staging", "production", "prod"}
TRUE = {"true", "yes", "on", "1"}

GIT = shutil.which("git") or "git"
# Which repository a command works on comes from its folder alone. Inside an alias or a hook
# git sets these for its own repository, and they would follow every command into the
# throwaway checkout, where a forced checkout would then land on the user's real files.
LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")
CHECK_ENV = {k: v for k, v in os.environ.items() if k not in LOCATION_VARS}
# Messages are read and written as UTF-8 whatever i18n.commitEncoding says, so a name with an
# accent in a trailer comes through unchanged.
GITC = [GIT, "-c", "i18n.commitEncoding=UTF-8", "-c", "i18n.logOutputEncoding=UTF-8", "-c", "core.askPass=",
        # The index the new commits are built in is a file of the script's, inside .git. As a
        # split index (core.splitIndex) it would put shared index files next to the user's
        # own, and git would then expire theirs.
        "-c", "core.splitIndex=false",
        # What the script reads from `git log` is the commit alone, never a line about its
        # signature in front of it.
        "-c", "log.showSignature=false"]
# Left out of the script's own git calls: the first three cannot be combined with literal
# pathspecs, and the last two would change the diffs that hunks are cut from.
UNUSED_VARS = ("GIT_ICASE_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS",
               "GIT_DIFF_OPTS", "GIT_EXTERNAL_DIFF")
ENV = {k: v for k, v in CHECK_ENV.items() if k not in UNUSED_VARS}
ENV["GIT_LITERAL_PATHSPECS"] = "1"
ENV["GIT_OPTIONAL_LOCKS"] = "0"  # reading never rewrites the user's index
# Nobody is there to type a password, and any git command can reach a remote by itself (in a
# partial clone, git fetches a missing file while it reads). So no git call here may ask: not
# on the terminal, not through an askpass program, not in a credential manager's window. Goes
# with `-c core.askPass=` above. Signing a commit keeps the user's own askpass (SIGN_ENV).
ASKERS = {k: ENV.pop(k) for k in ("GIT_ASKPASS", "SSH_ASKPASS") if k in ENV}
ENV.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
UNREACHABLE: set[str] = set()  # remotes whose fetch failed in this run; not tried twice
OWN_CHECKOUTS: set[str] = set()  # throwaway checkouts this very run made
# The name tempfile gives a folder made with the prefix `tidy-`: eight more characters.
CHECKOUT_NAME = re.compile(r"tidy-[a-z0-9_]{8}")

REPO = Path.cwd()
GITDIR: Path | None = None
NOTES: list[str] = []  # what a run has to say besides its result; a stop prints them too


class Stop(Exception):
    """A rewrite is not safe, or the input is wrong: exit 3 with a reason."""

    def __init__(self, reason: str, **extra) -> None:
        super().__init__(reason)
        self.extra = extra


# --- running git --------------------------------------------------------------

def _stdin(data) -> dict:
    return {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}


def _text(data: bytes) -> str:
    return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def git(args: list[str], *, input: str | None = None, env: dict | None = None,
        cwd: Path | str | None = None) -> tuple[int, str, str]:
    """Run git; text in and out, trailing whitespace trimmed from stdout. The input goes in
    byte for byte: Python's text mode would turn each line ending into CRLF on Windows, and
    git reads a message that way differently (a trailer broken over two lines stays broken)."""
    proc = subprocess.run([*GITC, *args], cwd=str(cwd or REPO), env=env or ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          **_stdin(None if input is None else input.encode("utf-8", "replace")))
    return proc.returncode, _text(proc.stdout).rstrip(), _text(proc.stderr)


def git_bytes(args: list[str], *, input: bytes | None = None, env: dict | None = None,
              cwd: Path | str | None = None) -> tuple[int, bytes, str]:
    """Run git with raw bytes, so CRLF and non-UTF-8 content survive."""
    proc = subprocess.run([*GITC, *args], cwd=str(cwd or REPO), env=env or ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_stdin(input))
    return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", "replace")


def must(args: list[str], **kw) -> str:
    rc, text, err = git(args, **kw)
    if rc != 0:
        raise RuntimeError(f"git {' '.join(args[:3])} failed: {err.strip()}")
    return text


def out(args: list[str], **kw) -> str:
    return git(args, **kw)[1]


def ok(args: list[str], **kw) -> bool:
    return git(args, **kw)[0] == 0


def lines(text: str) -> list[str]:
    return [s.strip() for s in (text or "").split("\n") if s.strip()]


def nul_list(args: list[str], *, needed: bool = False, **kw) -> list[str]:
    """What a git command lists with -z. Read byte for byte: a file name may hold a carriage
    return (macOS keeps a folder's icon in `Icon\\r`), and `git()` would turn it into a newline."""
    rc, data, err = git_bytes(args, **kw)
    if rc != 0:
        if needed:
            raise RuntimeError(f"git {' '.join(args[:3])} failed: {err.strip()}")
        return []
    return [s for s in data.decode("utf-8", "replace").split("\0") if s]


def is_ancestor(a: str, b: str) -> bool:
    return ok(["merge-base", "--is-ancestor", a, b])


def tree_of(c: str) -> str:
    return must(["rev-parse", f"{c}^{{tree}}"])


def empty_tree() -> str:
    return must(["hash-object", "-t", "tree", "--stdin"], input="")


def short(c: str) -> str:
    return c[:7]


def first_few(names: list[str]) -> str:
    """The first names of a list, for a message: `a, b and 3 more`."""
    more = len(names) - NAMES_SHOWN
    return ", ".join(names[:NAMES_SHOWN]) + (f" and {more} more" if more > 0 else "")


@functools.lru_cache(maxsize=None)
def git_version() -> tuple[int, int]:
    """(major, minor) of this git; (99, 0) when it cannot be read."""
    m = re.search(r"(\d+)\.(\d+)", out(["--version"]))
    return (int(m.group(1)), int(m.group(2))) if m else (99, 0)


def message_text(args: list[str]) -> str:
    """A commit message from git. git hands over a message that names no encoding byte for
    byte; where that is not UTF-8, Latin-1 is the usual case and reads every byte, so a name
    in a credit line keeps its letters instead of turning into question marks."""
    rc, data, err = git_bytes(args)
    if rc != 0:
        raise RuntimeError(f"git {' '.join(args[:3])} failed: {err.strip()}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
        said = "a commit message here is not UTF-8 and names no encoding; it was read as Latin-1"
        if said not in NOTES:
            NOTES.append(said)
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip()


def body_of(sha: str) -> str:
    return message_text(["log", "-1", "--format=%b", sha])


def message_of(sha: str) -> str:
    return message_text(["log", "-1", "--format=%B", sha])


# --- settings -----------------------------------------------------------------

def cfg(key: str) -> str:
    rc, value, _ = git(["config", "--get", key])
    return value if rc == 0 else ""


def cfg_all(key: str) -> list[str]:
    rc, value, _ = git(["config", "--get-all", key])
    return lines(value) if rc == 0 else []


def is_on(key: str) -> bool:
    return cfg(key).lower() in TRUE


def remotes() -> list[str]:
    rc, value, _ = git(["remote"])
    return lines(value) if rc == 0 else []


def pointer_patterns() -> list[str]:
    """tidy.pointer values: remote branch names or globs (`*` also matches `/`)."""
    return [p.strip() for p in cfg_all("tidy.pointer") if p.strip()]


# --- processes and the network ------------------------------------------------

CREATE_SUSPENDED = 0x00000004  # Windows: the process is made, but runs only once resumed


def win_job(pid: int, suspended: bool = False) -> tuple[object, bool]:
    """Windows: put a process in a job object of its own, so that everything it starts can be
    ended in one call, whatever started it. A process started suspended joins the job before
    it runs a single instruction, so not even its first helper can start outside the job;
    it is resumed here, joined or not.

    Returns (job, running): the job is (kernel32, handle), or None where none could be made
    (taskkill is still there); `running` is False only when a suspended process could not be
    resumed, and the caller then ends it and starts it again the plain way."""
    job = None
    running = not suspended
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = ctypes.c_void_p
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        for fn in (k.AssignProcessToJobObject, k.TerminateJobObject):
            fn.restype = ctypes.c_int
        k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        # PROCESS_TERMINATE | PROCESS_SET_QUOTA | PROCESS_SUSPEND_RESUME
        handle = k.OpenProcess(0x0901, 0, pid)
        if not handle:
            return None, running
        try:
            made = k.CreateJobObjectW(None, None)
            if made and k.AssignProcessToJobObject(made, handle):
                job = (k, made)
            elif made:
                k.CloseHandle(made)
            if suspended:
                nt = ctypes.WinDLL("ntdll")
                nt.NtResumeProcess.restype = ctypes.c_long
                nt.NtResumeProcess.argtypes = [ctypes.c_void_p]
                running = nt.NtResumeProcess(handle) == 0
        finally:
            k.CloseHandle(handle)
    except Exception:  # noqa: BLE001 -- the job is an extra; taskkill is still there
        pass
    return job, running


def end_tree(proc: subprocess.Popen, job) -> None:
    """End a process and everything it started. git talks to a remote through helper programs
    (git-remote-https, ssh, a shell), and ending git alone leaves those running."""
    try:
        if os.name == "nt":
            if job:
                job[0].TerminateJobObject(job[1], 1)
            killer = shutil.which("taskkill")
            if killer:
                subprocess.run([killer, "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def fetch_timeout() -> int:
    value = cfg("tidy.fetchTimeout")
    return int(value) if value.isdigit() and int(value) > 0 else FETCH_TIMEOUT


def quiet_ssh() -> None:
    """ssh asks on the terminal itself, past git; BatchMode makes it fail instead. The user's
    own ssh command is left as it is, and the time limit still ends a fetch through it."""
    if not (ENV.get("GIT_SSH_COMMAND") or ENV.get("GIT_SSH") or cfg("core.sshCommand")):
        ENV["GIT_SSH_COMMAND"] = "ssh -oBatchMode=yes"


def net_git(args: list[str]) -> tuple[int, str]:
    """Run a git command that talks to a remote; returns (exit code, why it failed).

    Like every git call here it cannot ask for a password (see ENV). It also ends after
    fetch_timeout() seconds, helpers included (exit code 124). Output goes to a file, not a
    pipe: a helper that outlives git would hold a pipe open and keep the wait going."""
    limit = fetch_timeout()

    def start(flags: int) -> subprocess.Popen:
        own_group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | flags} if os.name == "nt"
                     else {"start_new_session": True})
        return subprocess.Popen([*GITC, *args], cwd=str(REPO), env=ENV,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                **own_group)

    with tempfile.TemporaryFile() as err:
        job = None
        if os.name == "nt":
            # Started suspended, so that git is in its job before it can start a helper.
            proc = start(CREATE_SUSPENDED)
            job, running = win_job(proc.pid, suspended=True)
            if not running:  # it would never run: end it, and start it the plain way
                end_tree(proc, job)
                if job:
                    job[0].CloseHandle(job[1])
                proc = start(0)
                job, _ = win_job(proc.pid)
        else:
            proc = start(0)
        try:
            rc = proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            end_tree(proc, job)
            return 124, f"no answer after {limit} seconds"
        finally:
            if job:
                job[0].CloseHandle(job[1])
        err.seek(0)
        said = lines(err.read().decode("utf-8", "replace"))
    # git's own reason is its first `fatal:` line; what follows it is advice.
    return rc, next((s for s in said if s.startswith("fatal:")), said[-1] if said else "")


# --- what is pushed -----------------------------------------------------------

def tracking(remote: str) -> list[str]:
    """The ref folders where this clone records the branches of remote `r`: refs/remotes/<r>/,
    and wherever its fetch settings put them (a name of its own, such as refs/remotes/mirror/)."""
    found = [f"refs/remotes/{remote}/"]
    for spec in cfg_all(f"remote.{remote}.fetch"):
        dst = spec.split(":", 1)[1] if ":" in spec and not spec.startswith("^") else ""
        folder = dst.split("*", 1)[0].rsplit("/", 1)[0] + "/"
        if folder.startswith("refs/remotes/") and folder not in found:
            found.append(folder)
    return found


def shallow_cuts() -> set[str]:
    """Where a shallow clone's history is cut off. Each of those commits came from a remote,
    so it is pushed, even when no remote-tracking ref leads to it any more."""
    rc, where, _ = git(["rev-parse", "--git-path", "shallow"])
    try:
        text = (REPO / where).read_text(encoding="ascii", errors="replace") if rc == 0 and where else ""
    except OSError:
        return set()
    return {s for s in lines(text) if re.fullmatch(r"[0-9a-f]{40,64}", s)}


def excluding_pushed() -> list[str]:
    """What is already pushed, as `--not ...` for rev-list: every remote-tracking ref and a
    shallow clone's cut-off points. [] when there is nothing of either. Tracking refs with no
    remote behind them count too: git-p4 and git-svn keep what they sent under refs/remotes/
    without a [remote] section, and so does a remote whose section was taken out by hand."""
    known = (["--remotes"]
             if out(["for-each-ref", "--count=1", "--format=%(refname)", "refs/remotes/"]) else [])
    cuts = shallow_cuts()
    if cuts:
        # Only the ones this branch stands on with no tracking ref above them: a deep shallow
        # clone has thousands of cut-off points, and a command line has a length limit.
        reach = lines(out(["rev-list", "HEAD", *(["--not", *known] if known else [])]))
        known += [c for c in reach if c in cuts]
    return ["--not", *known] if known else []


def range_commits(src: str) -> list[dict] | None:
    """Non-merge commits `src` would publish, newest first; None if src is bad."""
    rc, text, _ = git(["log", "--no-merges", "--topo-order", "--format=%H%x09%ae%x09%s", src, *excluding_pushed()])
    if rc != 0:
        return None
    result = []
    for line in lines(text):
        parts = line.split("\t", 2) + ["", ""]
        result.append({"sha": parts[0], "email": parts[1].lower(), "subject": parts[2]})
    return result


def current_branch() -> str:
    # The full name: `--short` writes heads/<name> when a tag has the same name.
    rc, ref, _ = git(["symbolic-ref", "-q", "HEAD"])
    if rc != 0 or not ref.startswith("refs/heads/"):
        raise Stop("HEAD is detached; check out the branch to tidy first.")
    return ref[len("refs/heads/"):]


NO_COMMITS = "this branch has no commits yet"


def head_commit() -> str | None:
    """The commit the branch points at; None on a branch with no commit yet (a new repository)."""
    rc, sha, _ = git(["rev-parse", "--verify", "-q", "HEAD^{commit}"])
    return sha if rc == 0 else None


def pick_remote(branch: str) -> str | None:
    """The remote `git push` would use for this branch."""
    rs = remotes()
    for want in (cfg(f"branch.{branch}.pushRemote"), cfg("remote.pushDefault"), cfg(f"branch.{branch}.remote")):
        if want and want in rs:
            return want
    return "origin" if "origin" in rs else (rs[0] if rs else None)


def long_lived(branch: str, remote: str | None) -> bool:
    if branch in LONG_LIVED:
        return True
    if not remote:
        return False
    return out(["symbolic-ref", "-q", f"refs/remotes/{remote}/HEAD"]) == f"refs/remotes/{remote}/{branch}"


def follows_every_branch(remote: str) -> bool:
    """Does this clone keep up with every branch of remote `r`, under refs/remotes/? A
    single-branch or shallow clone, or a remote without a fetch refspec, does not: there, a
    commit can be on a remote branch this clone has never looked at."""
    specs = cfg_all(f"remote.{remote}.fetch")
    return (any(s.lstrip("+").split(":", 1)[0] == "refs/heads/*"
                and s.split(":", 1)[-1].startswith("refs/remotes/") for s in specs)
            and not any(s.startswith("^") for s in specs))


def why_blind(remote: str) -> str:
    """Why the remote-tracking refs here cannot say what is on remote `r`; '' when they can."""
    if not follows_every_branch(remote):
        return f"this clone follows only some branches of {remote}"
    if not any(out(["for-each-ref", "--count=1", "--format=%(refname)", folder]) for folder in tracking(remote)):
        return f"this clone has no record of the branches of {remote}"
    return ""


def see_remotes(push_remote: str | None, fetch: bool, notes: list[str]) -> None:
    """Bring the view of the remotes up to date before anything is called unpushed.
    `fetch` is False under --no-fetch. inspect does this, and apply does it again right
    before it rewrites, so a push made in between is seen.

    The push remote is fetched; where that fails, the last known state still says what was
    pushed from here, so it is a note. A remote this clone cannot speak for (see `why_blind`) is
    another matter: a commit may sit on one of its branches unseen. Every branch of such a
    remote is fetched, without changing the clone's settings, and where that cannot be done
    the run stops."""
    for remote in remotes():
        why = why_blind(remote)
        if not why:
            if remote != push_remote:
                continue
            if not fetch:
                notes.append(f"--no-fetch: {remote} was not fetched, so commits pushed from elsewhere "
                             "since the last fetch are not seen")
                continue
            if remote in UNREACHABLE:
                continue
            # Never pruned, whatever fetch.prune says: a branch deleted on the remote takes
            # with it the only record here that its commits were pushed.
            rc, err = net_git(["fetch", "--quiet", "--no-prune", remote])
            if rc != 0:
                UNREACHABLE.add(remote)
                notes.append(f"fetching {remote} failed, so the view of the remote may be stale: {err}")
            continue
        if not fetch:
            raise Stop(f"{why}, so without a fetch which commits are already pushed cannot be told.",
                       next="Run it again without --no-fetch.")
        rc, err = net_git(["fetch", "--quiet", "--no-tags", "--no-prune", remote,
                           f"+refs/heads/*:refs/remotes/{remote}/*"])
        if rc != 0:
            raise Stop(f"{why}, and fetching its branches failed ({err or 'no answer'}), so which "
                       "commits are already pushed cannot be told.",
                       next=f"Run it again once {remote} can be reached. If the fetch is only slow, the user "
                            "can raise the limit with `git config tidy.fetchTimeout <seconds>`."
                            + ("" if remote == push_remote else
                               f" If {remote} is no longer used, the user can remove it with "
                               f"`git remote remove {shlex.quote(remote)}`."))
        if not follows_every_branch(remote):
            notes.append(f"this clone follows only some branches of {remote}, so every branch was fetched "
                         f"for this run (into refs/remotes/{remote}/) to see what is already pushed")


def is_pointer(name: str, patterns: list[str], branch: str, remote: str) -> bool:
    """Is branch `name` on `remote` a declared pointer? Never this branch, nor a branch that
    is long-lived or the default on that remote."""
    return (any(fnmatchcase(name, p) for p in patterns)
            and name != branch and name != "HEAD" and not long_lived(name, remote))


def removed_from_remote(branch: str, tip: str, excluded: list[str]) -> str:
    """Why some of tip's unpushed commits must not simply be pushed again: they were on the
    remote and are gone now (someone force-pushed them away). '' when there are none.
    A branch named in tidy.pointer only points a deploy at a commit, so its past tips do not count."""
    total = int(must(["rev-list", "--count", tip, *excluded]))
    patterns = pointer_patterns()
    history: dict[tuple[str, str], list[str]] = {}  # (remote, branch) -> every tip it has had here
    homes_of: dict[str, tuple[str, str] | None] = {}  # tracking ref -> (remote, branch); None: a pointer
    folders: list[str] = []
    for r in remotes():
        for folder in tracking(r):
            if folder not in folders:
                folders.append(folder)
            for ref in lines(out(["for-each-ref", "--format=%(refname)", folder])):
                if ref not in homes_of:
                    name = ref[len(folder):]
                    homes_of[ref] = None if is_pointer(name, patterns, branch, r) else (r, name)
    # One call for all of them: a call per branch takes minutes where a remote has thousands.
    rc, text, _ = (git(["log", "-g", "--format=%gD%x09%H", *[f"--glob={folder}*" for folder in folders]])
                   if folders else (0, "", ""))
    if rc == 0:
        for line in lines(text):
            selector, _, sha = line.partition("\t")
            home = homes_of.get(selector.rsplit("@{", 1)[0])
            if home and sha:
                history.setdefault(home, []).append(sha)
    else:  # a history git cannot walk in one go is read branch by branch
        for ref, home in homes_of.items():
            if home:
                history[home] = lines(out(["reflog", "show", "--format=%H", ref]))

    def left_after(tips: list[str]) -> int:
        # What is pushed is `excluded`, the same list the count above used. The tips go in
        # on stdin as `^<rev>` lines, before `excluded`: git before 2.42 refuses options there.
        negated = "".join(f"^{rev}\n" for rev in sorted(set(tips)))
        return int(must(["rev-list", "--count", "--ignore-missing", tip, "--stdin", *excluded], input=negated))

    seen = [t for tips in history.values() for t in tips]
    if not seen or (gone := total - left_after(seen)) <= 0:
        return ""
    homes = [(r, n) for (r, n), tips in history.items() if n != "HEAD" and tips and left_after(tips) < total]
    names = [f"{r}/{n}" for r, n in homes]
    shown = first_few(names)
    hint = ("A tidy.pointer pattern never covers this branch or a long-lived one"
            if any(fnmatchcase(n, p) for _, n in homes for p in patterns) else
            "If that branch only points a deploy at a commit, the user can name it with "
            "`git config --add tidy.pointer <branch or glob>` and run inspect again")
    return (f"{gone} commit(s) here were on the remote before and are gone now (someone "
            "force-pushed them away, or the remote is pushed to at one address and fetched from "
            f"another); they were seen on {shown or 'a remote branch'}. {hint}.")


# --- whose commits, and which subject style -----------------------------------

def my_emails() -> set[str]:
    """Every address that counts as yours: the one git would put on a commit made now
    (user.email, or GIT_AUTHOR_EMAIL where a CI job or container sets it), user.email itself,
    and every tidy.email. Without any address your commits cannot be told from other
    people's, so that stops the run."""
    rc, ident, _ = git(["var", "GIT_AUTHOR_IDENT"])
    m = re.search(r"<([^<>]*)>", ident) if rc == 0 else None
    found = [m.group(1) if m else "", os.environ.get("GIT_AUTHOR_EMAIL", ""), cfg("user.email"),
             *cfg_all("tidy.email")]
    mine = {e.strip().lower() for e in found if e.strip()}
    if not mine:
        raise Stop("git has no email address for you here (user.email is not set), so your commits "
                   "cannot be told from other people's.",
                   next="Ask the user to set it with `git config user.email <address>`, "
                        "then run inspect again.")
    return mine


def own_commits(src: str) -> list[dict] | None:
    """The range's commits by one of your addresses; other people's commits are never checked."""
    commits = range_commits(src)
    if commits is None:
        return None
    me = my_emails()
    return [c for c in commits if c["email"] in me]


def url_owners(url: str) -> list[str]:
    """Every path segment before the repository name, lowercased: the owner and any groups."""
    m = re.match(r"^(?:[a-z][a-z0-9+.-]*://[^/]+/|[^@/\s]+@[^:/\s]+:)?(.*)$", url or "", re.I)
    parts = [p for p in (m.group(1) if m else "").split("/") if p]
    return [p.lower() for p in parts[:-1]]


def home_remote(push_remote: str | None) -> str | None:
    """The remote that says whose repository this is and what its history looks like:
    `upstream` in a fork, else the push remote, else origin."""
    rs = remotes()
    if "upstream" in rs:
        return "upstream"
    if push_remote and push_remote in rs:
        return push_remote
    return "origin" if "origin" in rs else None


def repo_kind(push_remote: str | None) -> str:
    """'own' or 'guest'. `upstream` wins (forks); tidy.guest forces guest."""
    if is_on("tidy.guest"):
        return "guest"
    home = home_remote(push_remote)
    url = cfg(f"remote.{home}.url") if home else ""
    owners = {o.strip().lower() for o in cfg_all("tidy.owner") if o.strip()}
    return "own" if owners & set(url_owners(url)) else "guest"


def default_ref(remote: str | None) -> str | None:
    """The remote's default branch as a ref, or None when it cannot be told."""
    if not remote:
        return None
    return out(["symbolic-ref", "-q", f"refs/remotes/{remote}/HEAD"]) or next(
        (r for r in (f"refs/remotes/{remote}/main", f"refs/remotes/{remote}/master")
         if ok(["rev-parse", "-q", "--verify", r])), None)


def house_subjects(remote: str | None, count: int) -> list[str]:
    """The newest subjects on the default branch of the repository's home remote: its house
    style. In a fork that is `upstream`, the same remote that decides own or guest."""
    ref = default_ref(home_remote(remote))
    return lines(out(["log", f"-{count}", "--no-merges", "--format=%s", ref])) if ref else []


def subject_style(remote: str | None) -> str:
    """Which shape a subject must have here.

    'strict': an own repo; `type(scope): subject` with one of TYPES.
    'conventional': a guest repo whose recent history nearly all has that shape; the same
        shape with any lowercase type, since the repo may use types of its own.
    'house': anything else; only junk and autosquash subjects are refused.
    """
    if repo_kind(remote) == "own":
        return "strict"
    if is_on("tidy.guest"):
        return "house"
    subjects = house_subjects(remote, STYLE_SAMPLE)
    shaped = sum(1 for s in subjects if SHAPE_RE.match(s) or REVERT_RE.match(s))
    if len(subjects) >= STYLE_MIN and shaped >= STYLE_SHARE * len(subjects):
        return "conventional"
    return "house"


def description(subject: str, style: str) -> str:
    """The subject without its `type(scope): ` prefix and trailing punctuation, lowercased.
    Only where the history uses types of its own does any lowercase word count as a type."""
    prefix = ANY_PREFIX_RE if style == "conventional" else PREFIX_RE
    return re.sub(r"[.!\s]+$", "", prefix.sub("", subject, count=1)).strip().lower()


def subject_problem(subject: str, style: str) -> str | None:
    """Why a subject cannot be pushed as it is, or None."""
    if AUTOSQUASH_RE.match(subject):
        return "autosquash marker"
    said = description(subject, style)
    if said in JUNK or JUNK_START.match(said):
        return "junk subject"
    if REVERT_RE.match(subject):
        return None
    if style == "strict" and not FORMAT_RE.match(subject):
        return f"not `type(scope): subject` with a type from {TYPES.replace('|', ', ')}"
    if style == "conventional" and not SHAPE_RE.match(subject):
        return ("not `type(scope): subject`, the shape this repository's history uses (if the "
                "repository does not ask for it, the user can turn this check off with "
                "`git config tidy.guest true`)")
    return None


EMAIL_HINT = ("If some of them are yours under another address, the user can add it with "
              "`git config --add tidy.email <address>`; then run inspect again.")


def mark_blockers(sha: str, style: str) -> list[str]:
    """Why `mark` may not record sha's unpushed commits as they are; [] when it may. The rules
    go for every one of them, whoever the author: a pile made under another address (a work
    one, a container's) is still a pile."""
    every = range_commits(sha) or []
    problems = [f"{short(c['sha'])} `{c['subject']}`: {why}"
                for c in every if (why := subject_problem(c["subject"], style))]
    if len(every) > MARK_MAX and not all(CRITIC_RE.search(body_of(c["sha"])) for c in every):
        problems.append(f"{len(every)} commits: mark records at most {MARK_MAX} as they are, so regroup "
                        "them with inspect and apply")
    return problems


# --- trailers and credit lines ------------------------------------------------

@functools.lru_cache(maxsize=None)
def trailer_block(message: str) -> str:
    """The trailers of a whole message as git itself reads them, one `Token: value` per line.
    Only the block that ends the message counts: a line quoted in the body is not a trailer.
    The separator is fixed, so the user's trailer.separators cannot change what counts."""
    rc, parsed, _ = git(["-c", "trailer.separators=:", "interpret-trailers", "--parse", "--unfold",
                         "--no-divider"], input=message)
    return parsed if rc == 0 else ""


def spelled(text: str, kind: tuple) -> dict[str, str]:
    """Lines of one kind in `text`, each written the standard way (`Token: value`):
    {the line without regard to case: the line}. The first spelling of a value is kept."""
    token, pattern = kind
    found: dict[str, str] = {}
    for value in pattern.findall(text or ""):
        line = f"{token}: {' '.join(value.split())}"
        found.setdefault(line.casefold(), line)
    return found


TRAILER_LINE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*[ \t]*:[ \t]*\S")


def closing_lines(message: str) -> str:
    """The trailer-shaped lines that close a message, each on one line. git reads only the
    last paragraph as trailers, and only if it is mostly trailers. People also write a
    co-author paragraph and then a sign-off paragraph, or a credit line right under a
    sentence, and mean every one of them. So this reads upward from the end: whole paragraphs
    of `Token: value` lines, then the lines of that shape that end the paragraph above them.
    A line that starts with a space continues the line before it. A line quoted in the middle
    of the text is never reached."""
    kept: list[str] = []
    for paragraph in reversed([p for p in re.split(r"\n[ \t]*\n", message.strip("\n")) if p.strip()][1:]):
        rows: list[str] = []
        for row in paragraph.split("\n"):
            if rows and row[:1] in (" ", "\t") and row.strip():
                rows[-1] = f"{rows[-1]} {row.strip()}"
            elif row.strip():
                rows.append(row.rstrip())
        shaped = [bool(TRAILER_LINE.match(row)) or row.startswith("(cherry picked from commit ") for row in rows]
        if all(shaped):
            kept[:0] = rows
            continue
        ending = len(rows)
        while ending and shaped[ending - 1]:
            ending -= 1
        kept[:0] = rows[ending:]
        break
    return "\n".join(kept)


# Nothing but marks before the words (a bullet, a number, a quote sign, a bracket, spaces),
# and `=` as well as `:` after them, which git reads too where trailer.separators names it.
CREDIT_WORDS = r"(Signed[- ]off[- ]by|Co[- ]authored[- ]by)"  # also with a space for a hyphen
CREDIT_LINE = re.compile(r"^[^A-Za-z]*" + CREDIT_WORDS + r"[ \t]*[:=][ \t]*(.*)$", re.I)
AFTER_ADDRESS = re.compile(r">[\s)\]}.,;*_>-]*$")  # what closes a bracket, bold or a comment after the <address>
# The same words further into a line, as in `thanks (Co-authored-by: Ann <ann@example.com>)`:
# only with an <address>, so a sentence about such lines is not taken for one. With an address
# the `:` may be missing, as in `Co-authored-by Ann <ann@example.com>`.
CREDIT_INSIDE = re.compile(r"\b" + CREDIT_WORDS + r"[ \t]*[:=]?[ \t]*(\S[^<>]*<[^<>\s]+>)", re.I)


def credit_lines(message: str) -> str:
    """Every line that holds a credit line, wherever it stands and however it is set:
    indented, in a bulleted or numbered list, quoted, in brackets, inside a sentence, above
    a `Fixes #12` or a `[skip ci]`, right under the subject, and in the subject itself when
    it comes with an address. Each comes back as `Token: value`, the token in its standard
    spelling. A line that starts with a space continues a credit line whose address has not
    come yet."""
    kept: list[str] = []
    waiting = False  # the last credit line has no <address> yet
    for i, row in enumerate(message.split("\n")):
        found = CREDIT_INSIDE.search(row) if i == 0 else CREDIT_LINE.match(row) or CREDIT_INSIDE.search(row)
        if found:
            value = AFTER_ADDRESS.sub(">", found.group(2).strip().lstrip("*_ \t"))  # `**Token:** value`
            token = "Signed-off-by" if found.group(1)[:1] in "sS" else "Co-authored-by"
            kept.append(f"{token}: {value}".rstrip())
            waiting = ">" not in value
        elif waiting and row[:1] in (" ", "\t") and row.strip():
            kept[-1] = f"{kept[-1]} {AFTER_ADDRESS.sub('>', row.strip())}"
            waiting = False
        else:
            waiting = False
    return "\n".join(kept)


def trailers_in(message: str, kind: tuple, anywhere: bool = False) -> dict[str, str]:
    """The trailers of one kind in a whole message, as `spelled` returns them: what git reads
    as trailers, and what closes the message in the shapes people use (see closing_lines).
    With `anywhere`, also every line of that kind elsewhere in the message (see credit_lines):
    it may be a credit or only a quote, and that is for a person to say."""
    elsewhere = credit_lines(message) if anywhere else ""
    return spelled(f"{trailer_block(message)}\n{closing_lines(message)}\n{elsewhere}", kind)


def trailer_key(line: str) -> str:
    """How one trailer line is compared: standard spelling, without regard to case."""
    for kind in (SIGNOFF, COAUTHOR):
        found = spelled(line, kind)
        if found:
            return next(iter(found))
    return " ".join(line.split()).casefold()


def trailer_lines(commits: list[dict], kind: tuple, anywhere: bool = False) -> dict[str, int]:
    """Each trailer line of one kind in the commits' messages -> how many commits carry it."""
    seen: dict[str, list] = {}  # line without case -> [the line, commits carrying it]
    for c in commits:
        for key, line in trailers_in(message_of(c["sha"]), kind, anywhere).items():
            seen.setdefault(key, [line, 0])[1] += 1
    return {line: n for line, n in seen.values()}


def has_trailer(msg_file: Path, line: str) -> bool:
    text = msg_file.read_bytes().decode("utf-8", "replace")
    return any(trailer_key(line) in trailers_in(text, kind) for kind in (SIGNOFF, COAUTHOR))


def coauthor_lines(analysis: dict) -> dict[str, tuple[int, bool]]:
    """Each Co-authored-by line on the commits being replaced, your own merge commits
    included -> (how many of them carry it, is it on every one that is not a merge). A
    co-author line counts wherever it stands in a message."""
    plain = {trailer_key(line): n for line, n in trailer_lines(analysis["rewrite"], COAUTHOR, True).items()}
    return {line: (n, plain.get(trailer_key(line), 0) == len(analysis["rewrite"]))
            for line, n in trailer_lines(analysis["rewrite"] + analysis["merges"], COAUTHOR, True).items()}


def loose_signoffs(analysis: dict) -> dict[str, int]:
    """Signed-off-by lines that stand somewhere else in a message than at its end -> how many
    commits carry each. Such a line may be a real sign-off (above a `Fixes #12`, indented) or
    only a quote, so it is not added to every new commit by itself and not dropped either:
    the plan places it or names it in "dropTrailers"."""
    commits = analysis["rewrite"] + analysis["merges"]
    closing = {trailer_key(line) for line in trailer_lines(commits, SIGNOFF)}
    return {line: n for line, n in trailer_lines(commits, SIGNOFF, True).items()
            if trailer_key(line) not in closing}


def placed_credit_lines(plan: dict, analysis: dict, notes: list[str]) -> list[str]:
    """The Co-authored-by lines every new commit gets, so a regroup never drops a credit
    line without anyone deciding it. A co-author line on every original commit goes on every
    new one. A line on only some of them must be placed by the plan, in the message of the
    commit that holds that person's work, or be named in the plan's "dropTrailers". The same
    holds for a Signed-off-by line that is not at the end of its message (see loose_signoffs)."""
    dropped = plan.get("dropTrailers") or []
    if not isinstance(dropped, list) or not all(isinstance(d, str) for d in dropped):
        raise Stop('"dropTrailers" must be a list of trailer lines.')
    found = coauthor_lines(analysis)
    loose = loose_signoffs(analysis)
    found.update({line: (n, False) for line, n in loose.items()})
    known = {trailer_key(line) for line in found}
    unknown = [d for d in dropped if trailer_key(d) not in known]
    if unknown:
        raise Stop('"dropTrailers" names a line that no original commit carries: ' + "; ".join(unknown))
    drop = {trailer_key(d) for d in dropped}
    placed = {key for c in plan["commits"] for kind in (COAUTHOR, SIGNOFF)
              for key in trailers_in(c["message"], kind, True)}
    missing = [line for line, (_, on_every) in found.items()
               if not on_every and trailer_key(line) not in drop and trailer_key(line) not in placed]
    if missing:
        what = "credit lines" if any(line in loose for line in missing) else "co-author lines"
        raise Stop(f"the plan leaves out {what} that some of the original commits carry.",
                   missing=missing,
                   next="Add each line to the message of the commit that holds that person's work. "
                        "Leave one out only if the user says so, by listing it in the plan's "
                        '"dropTrailers".'
                        + (" A Signed-off-by line listed here stands in the middle of a message, "
                           "not at its end: if it is only a quote, keep it where the text quotes it."
                           if what == "credit lines" else ""))
    every = [line for line, (_, on_every) in found.items() if on_every and trailer_key(line) not in drop]
    if every:
        notes.append("on every original commit, so added to every new one: " + "; ".join(every))
    if drop:
        notes.append("left out because the plan's dropTrailers names them: "
                     + "; ".join(line for line in found if trailer_key(line) in drop))
    return every


# --- deleting the throwaway checkout ------------------------------------------

def is_link(path: str) -> bool:
    """A symlink or, on Windows, a junction or any other reparse point. What it points at is
    not ours: it is never walked into, changed or deleted through."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def long_form(path: str) -> str:
    """Windows: the form of a path that may be longer than 260 characters. Without it, where
    the system's long-path setting is off, a deep file (one inside `node_modules`, say) can
    be neither listed nor deleted, and the throwaway checkout would stay behind for good."""
    if os.name != "nt":
        return path
    full = os.path.abspath(path)
    if full.startswith("\\\\?\\"):
        return full
    if full.startswith("\\\\"):
        return "\\\\?\\UNC\\" + full[2:]
    return "\\\\?\\" + full


def in_checkout(folder: str, name: str) -> str:
    """The full path of `name`, its parts joined by `/`, inside the throwaway checkout, in
    the long form. Windows takes a long-form path as it is, so its parts are joined with the
    system's own separator, never `/`."""
    return os.path.join(long_form(folder), *name.split("/"))


def same_place(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def made_here(path: str) -> bool:
    """Is this a folder run_checks made: named as tempfile names one (tidy- and eight more
    characters), straight in the system temp folder, not a link, and either empty or a
    checkout of this repository with no branch checked out? Nothing else is ever deleted,
    whatever a state file says."""
    try:
        if not (CHECKOUT_NAME.fullmatch(Path(path).name) and not is_link(path)
                and os.path.samefile(os.path.dirname(os.path.abspath(path)), tempfile.gettempdir())):
            return False
        if not os.path.lexists(path):
            return True  # nothing to delete; only git's record of it is dropped
        if not os.path.isdir(path):
            return False
        if not os.listdir(path):
            return True  # the run ended before git put anything in it
        pointer = os.path.join(path, ".git")
        if path in OWN_CHECKOUTS and not os.path.lexists(pointer):
            return True  # this very run made it, and a check deleted its `.git` file
        if is_link(pointer) or not os.path.isfile(pointer):
            return False
        with open(pointer, encoding="utf-8", errors="replace") as fh:
            where = fh.read(4096).strip()
        if not where.startswith("gitdir:"):
            return False
        # Relative to the folder where worktree.useRelativePaths is on (git 2.48 and newer).
        named = os.path.join(path, where[len("gitdir:"):].strip())
        common = os.path.join(str(REPO), out(["rev-parse", "--git-common-dir"]))
        if not same_place(os.path.dirname(named), os.path.join(common, "worktrees")):
            return False
        # The script's checkouts have no branch checked out. One that has is a worktree of the
        # user's own, whatever its name says, unless this very run made it (a check can
        # switch to a branch).
        return path in OWN_CHECKOUTS or git(["symbolic-ref", "-q", "HEAD"], cwd=path)[0] != 0
    except OSError:
        return False


def unlink_shared(path: str) -> None:
    """Windows: delete a read-only file that has a second name somewhere else (a hard link
    into a package cache, say) without clearing the mark, which both names share. Where this
    Windows cannot do that (before Windows 10 1809), the file stays, and the caller says so."""
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = ctypes.c_void_p
        k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                  ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        k.SetFileInformationByHandle.restype = ctypes.c_int
        k.SetFileInformationByHandle.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        # DELETE access, shared with everyone, an existing file, the link itself and not its target.
        handle = k.CreateFileW(long_form(path), 0x00010000, 7, None, 3, 0x02200000, None)
        if not handle or handle == ctypes.c_void_p(-1).value:
            return
        how = ctypes.c_uint32(0x1 | 0x2 | 0x10)  # delete, at once, whatever the read-only mark says
        k.SetFileInformationByHandle(handle, 21, ctypes.byref(how), 4)  # FileDispositionInfoEx
        k.CloseHandle(handle)
    except Exception:  # noqa: BLE001 -- the file is then left where it is
        pass


def remove_file(path: str) -> None:
    """Delete one file of the throwaway checkout. Its permissions are changed only when it
    cannot be deleted as it is, and never when it has a second name: a check can hard-link a
    file in from a package cache, and that file's permissions are not ours to change."""
    try:
        os.unlink(path)
        return
    except OSError:
        pass
    if os.lstat(path).st_nlink > 1:
        if os.name == "nt":
            unlink_shared(path)
        return
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)  # a read-only file on Windows, git's own among them
    os.unlink(path)


def unmark_link(path: str) -> None:
    """Windows: clear the read-only mark on a link itself, which keeps it from being removed.
    Asked of Windows directly: from Python 3.13 on, `os.chmod` follows a link and would
    change the folder it points at, which is not ours."""
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.GetFileAttributesW.restype = ctypes.c_uint32
        k.GetFileAttributesW.argtypes = [ctypes.c_wchar_p]
        k.SetFileAttributesW.restype = ctypes.c_int
        k.SetFileAttributesW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        full = long_form(path)
        marks = k.GetFileAttributesW(full)
        if marks != 0xFFFFFFFF and marks & stat.FILE_ATTRIBUTE_READONLY:
            k.SetFileAttributesW(full, marks & ~stat.FILE_ATTRIBUTE_READONLY)
    except Exception:  # noqa: BLE001 -- the link is then left where it is, and the caller sees it
        pass


def remove_link(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        os.rmdir(path)  # a junction, where unlink refuses a folder


def remove_entry(path: str) -> None:
    """Delete one file, link or folder inside the throwaway checkout. A link goes as a link:
    what it points at is never walked into."""
    if is_link(path):
        try:
            remove_link(path)
        except OSError:
            if os.name != "nt":
                raise
            unmark_link(path)  # a read-only junction refuses both
            remove_link(path)
    elif os.path.isdir(path):
        empty_folder(path)
        os.rmdir(path)
    else:
        remove_file(path)


def checkout_paths(folder: str) -> tuple[set[str], set[str], set[str]]:
    """Everything in the throwaway checkout: (files, links, folders), each as a path from its
    top with `/` between the parts. A link is listed and never walked into, so nothing
    outside the checkout is ever named. The `.git` file at the top is left out. git is not
    asked: `git ls-files` walks through a Windows junction."""
    files: set[str] = set()
    links: set[str] = set()
    folders: set[str] = set()
    todo = [""]
    while todo:
        rel = todo.pop()
        full = in_checkout(folder, rel) if rel else long_form(folder)
        if os.name != "nt":  # a check can leave a folder that cannot be listed or emptied
            mode = os.lstat(full).st_mode
            if mode & stat.S_IRWXU != stat.S_IRWXU:
                os.chmod(full, stat.S_IMODE(mode) | stat.S_IRWXU)
        with os.scandir(full) as found:
            entries = list(found)
        for entry in entries:
            name = f"{rel}/{entry.name}" if rel else entry.name
            if name == ".git":
                continue
            if is_link(entry.path):
                links.add(name)
            elif entry.is_dir(follow_symlinks=False):
                folders.add(name)
                todo.append(name)
            else:
                files.add(name)
    return files, links, folders


def clear_left(folder: str, files: list[str], folders: list[str]) -> bool:
    """Delete what a check left in the throwaway checkout: `files` (files and links) and
    `folders` (the deepest first), each a path from its top with `/` between the parts, as
    checkout_paths names them. A folder that still holds something stays. Returns whether
    any of `files` is still there; `?` stands for a checkout that could not be listed."""
    for name in files:
        try:
            remove_entry(in_checkout(folder, name))
        except OSError:
            pass
    for name in folders:
        try:
            os.rmdir(in_checkout(folder, name))
        except OSError:
            pass  # it holds a file of the commit, or a program still stands in it
    return any(name == "?" or os.path.lexists(in_checkout(folder, name)) for name in files)


def empty_folder(path: str, keep: tuple = ()) -> None:
    """Delete everything in `path`, except its own entries named in `keep`. A folder a check
    left without write permission is opened first. A link is removed as a link and never
    followed: git's own removal of a checkout goes through a Windows junction and deletes
    what it points at, so the folder is emptied here before git is asked."""
    if is_link(path):
        return
    path = long_form(path)  # every path below is made from this one
    try:
        os.chmod(path, stat.S_IRWXU)
        with os.scandir(path) as found:
            entries = list(found)
    except OSError:
        return
    for entry in entries:
        try:
            if entry.name in keep and not is_link(entry.path):
                continue
            remove_entry(entry.path)
        except OSError:
            pass


def link_left(path: str) -> bool:
    """Is there still a link anywhere in this folder? A folder that cannot be listed counts
    as one: what cannot be seen cannot be ruled out."""
    todo = [long_form(path)]
    while todo:
        try:
            with os.scandir(todo.pop()) as found:
                entries = list(found)
        except OSError:
            return True
        for entry in entries:
            if is_link(entry.path):
                return True
            if entry.is_dir(follow_symlinks=False):
                todo.append(entry.path)
    return False


def remove_worktree(path: str | None, notes: list[str]) -> None:
    if not path:
        return
    if not made_here(path):  # whatever a state file says, only a folder this script made
        if os.path.exists(path):
            notes.append(f"{Path(path).as_posix()} is recorded as a throwaway checkout, but it is not "
                         "one this script made in the temp folder; it was left alone")
        return
    # Emptied here, link by link, down to the `.git` file that tells git whose checkout it is.
    empty_folder(path, keep=(".git",))
    if os.path.isdir(path) and link_left(path):
        # git is not asked to remove a folder that still holds a link: it would delete
        # whatever the link points at.
        notes.append(f"the throwaway checkout {Path(path).as_posix()} still holds a link that could not "
                     "be removed, so it was left as it is: git would have deleted what the link points "
                     "at. Remove the link, then delete the folder and run `git worktree prune`")
        return
    # Only this one: `git worktree prune` would also drop the user's own worktrees whose
    # folder is away for now (an unplugged drive).
    git(["worktree", "remove", "--force", path])
    if os.path.lexists(path):
        # Not registered (the run ended while git was still making it).
        empty_folder(path)
        try:
            os.rmdir(path)
        except OSError:
            pass
        git(["worktree", "remove", "--force", path])
    if os.path.lexists(path):
        notes.append(f"the throwaway checkout {Path(path).as_posix()} could not be removed "
                     "(a program may still run inside it); delete it later")


# --- an earlier run -----------------------------------------------------------

def tidy_dir() -> Path:
    folder = GITDIR / "tidy"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def state_path() -> Path:
    return GITDIR / "tidy-state.json"


def write_state(state: dict, first: bool = False) -> None:
    if first:
        # Made only if it is not there yet: of two runs started at the same moment, one stops.
        # It is written under a name of this run's own and linked into place, so the other
        # run never reads a file that is still empty.
        draft = tidy_dir() / f"state-{os.getpid()}.new"
        draft.write_text(json.dumps(state, indent=2), encoding="utf-8")
        try:
            try:
                os.link(draft, state_path())
            except FileExistsError:
                raise
            except OSError:  # a filesystem without hard links
                with open(state_path(), "x", encoding="utf-8") as fh:
                    fh.write(json.dumps(state, indent=2))
        except FileExistsError:
            raise Stop("another tidy run started here at the same moment; nothing changed.",
                       next="Run it again.") from None
        finally:
            draft.unlink(missing_ok=True)
        return
    # Written beside it and moved into place, so a run that ends here leaves a whole file.
    draft = state_path().with_name("tidy-state.json.new")
    draft.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(draft, state_path())


def image_name(pid: int) -> str | None:
    """The program name of a process, '' when there is none, None when it cannot be told."""
    if os.name == "nt":
        exe = shutil.which("tasklist")
        if not exe:
            return None
        proc = subprocess.run([exe, "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            return None
        m = re.search(r'^"([^"]+)"', proc.stdout or "", re.M)
        return m.group(1) if m else ""
    exe = shutil.which("ps")
    if not exe:
        return None
    proc = subprocess.run([exe, "-p", str(pid), "-o", "comm="],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          text=True, encoding="utf-8", errors="replace")
    # A `ps` that fails says nothing (BusyBox has no -p); the caller already knows the pid exists.
    return (proc.stdout or "").strip() or None if proc.returncode == 0 else None


def started(pid: int) -> str | None:
    """When a process started, as text that is the same every time it is asked for; None
    when it cannot be told. A process number is used again once its process is gone, and
    this tells the two apart."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            k32.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
            k32.CloseHandle.argtypes = (wintypes.HANDLE,)
            handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                times = [wintypes.FILETIME() for _ in range(4)]
                if not k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                    return None
                return f"win:{(times[0].dwHighDateTime << 32) | times[0].dwLowDateTime}"
            finally:
                k32.CloseHandle(handle)
        stat = Path(f"/proc/{pid}/stat")
        if stat.is_file():  # after the name in brackets: state, then 19 numbers, then the start
            return "proc:" + stat.read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()[19]
        exe = shutil.which("ps")
        if not exe:
            return None
        proc = subprocess.run([exe, "-p", str(pid), "-o", "lstart="],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
        said = " ".join((proc.stdout or "").split()) if proc.returncode == 0 else ""
        return f"ps:{said}" if said else None
    except Exception:  # noqa: BLE001 -- not knowing is an answer here
        return None


def alive(pid: int) -> bool:
    """Is the process that wrote the state file still running? Unknown counts as alive."""
    if os.name != "nt":  # on Windows os.kill would end the process, so only ask tasklist there
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        except (OSError, OverflowError):  # a number no process can have
            return False
    img = image_name(pid)
    if img is None:
        return True
    # The same program as this run, under whatever name the interpreter has here.
    return "python" in img.lower() or img.lower() == (image_name(os.getpid()) or "").lower()


def cleanup_run(state: dict, notes: list[str]) -> None:
    """Finish or clean up a run whose process is gone."""
    worktree, backup = state.get("worktree"), state.get("backup")
    remove_worktree(worktree if isinstance(worktree, str) else None, notes)
    if state.get("index"):
        (tidy_dir() / "index").unlink(missing_ok=True)  # the script's own, whatever the file names
    branch = state.get("branch") if isinstance(state.get("branch"), str) else None
    orig, new = (state.get(k) if isinstance(state.get(k), str) else None for k in ("orig", "new"))
    tip = out(["rev-parse", "-q", "--verify", f"refs/heads/{branch}"]) if branch else ""
    # That run's backup ref, and no other: under this branch's name, on the commit it began from.
    undo = (backup if isinstance(backup, str) and branch and orig
            and backup.startswith(f"refs/tidy-backup/{branch}/")
            and out(["rev-parse", "-q", "--verify", backup]) == orig else None)
    if new and tip == new:
        # The marker says these commits were rebuilt and checked. The file alone does not
        # prove it: the run's backup ref must be there too, on commits that hold the same files,
        # and the new commits must stand beside the old ones, not on top of them, as a
        # rebuild leaves them.
        if (undo and not is_ancestor(orig, new)
                and out(["rev-parse", "-q", "--verify", f"{new}^{{tree}}"]) == out(
                    ["rev-parse", "-q", "--verify", f"{orig}^{{tree}}"])):
            git(["update-ref", f"refs/tidied/{branch}", new])
            notes.append(f"an earlier run had already moved {branch}; it is now finished. To undo it: "
                         f"`git update-ref {shlex.quote(f'refs/heads/{branch}')} {shlex.quote(undo)} {new}`")
        else:
            notes.append(f"an earlier run's file says it moved {branch}, but the repository does not "
                         f"show that run rebuilt these commits, so no marker was written; `{SCRIPT} "
                         "mark` records the commits if they pass")
    elif branch and tip == orig:
        if undo:  # the branch is still on that commit, so nothing is lost with it
            git(["update-ref", "-d", undo])
        notes.append(f"an earlier run stopped before moving {branch}; nothing changed")
    elif branch:
        notes.append(f"{branch} moved since an earlier run started; it was left as it is")
    state_path().unlink(missing_ok=True)


def guard_state(notes: list[str]) -> None:
    if state_path().is_dir():
        raise Stop(f"{state_path().as_posix()} is a folder, and this script keeps a file of that name "
                   "there while it runs. The user can move the folder away.")
    if not state_path().exists():
        drop_check_output()
        return
    try:
        state = json.loads(state_path().read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            state = {}
    except (OSError, ValueError):
        state = {}  # unreadable: treat it as a dead run
    try:
        pid = int(state.get("pid") or 0)
    except (TypeError, ValueError, OverflowError):
        pid = 0
    if not 0 < pid < 2 ** 32:  # no process has such a number: the file was not written by a run
        pid = 0
    if pid and pid != os.getpid() and alive(pid):
        # The run wrote down when its process started. A process with that number that
        # started at another time is some other program, and the run is gone.
        then = state.get("started")
        now = started(pid) if isinstance(then, str) and then else None
        # Read another way than it was written (`win:`, `proc:`, `ps:`), the two cannot be compared.
        if not now or now == then or now.split(":")[0] != then.split(":")[0]:
            raise Stop(f"another tidy run is in progress (process {pid}). If none is, this file is "
                       f"left over and the user can delete it: {state_path().as_posix()}")
    cleanup_run(state, notes)
    drop_check_output()


def drop_check_output() -> None:
    """Delete what a check printed, where a run could not: its process was killed, or a
    program the check left running still held the file."""
    folder = GITDIR / "tidy"
    if folder.is_dir():
        for left in folder.glob("check-*.out"):
            try:
                left.unlink()
            except OSError:
                pass


def prune_refs(notes: list[str]) -> None:
    """Delete backup refs older than BACKUP_DAYS and markers of branches that are gone, so
    old tips do not pile up in a repo that has no hook to clean them."""
    cutoff = time.time() - BACKUP_DAYS * 86400
    old = [ref for ref in lines(out(["for-each-ref", "--format=%(refname)", "refs/tidy-backup/"]))
           if ref.rsplit("/", 1)[-1].isdigit() and int(ref.rsplit("/", 1)[-1]) < cutoff]
    removed = sum(1 for ref in old if ok(["update-ref", "-d", ref]))
    if removed:
        notes.append(f"removed {removed} backup ref(s) older than {BACKUP_DAYS} days")
    for ref in lines(out(["for-each-ref", "--format=%(refname)", "refs/tidied/"])):
        if not ok(["show-ref", "--verify", "-q", "refs/heads/" + ref[len("refs/tidied/"):]]):
            git(["update-ref", "-d", ref])


# --- what would be rewritten --------------------------------------------------

def preconditions() -> None:
    busy = {"rebase-merge": "rebase", "rebase-apply": "rebase or am", "MERGE_HEAD": "merge",
            "CHERRY_PICK_HEAD": "cherry-pick", "REVERT_HEAD": "revert", "BISECT_LOG": "bisect",
            # Between two commits of a cherry-pick or revert of several, only this is there.
            "sequencer": "cherry-pick or revert of several commits"}
    for name, what in busy.items():
        # Where refs are kept in reftable, the *_HEAD ones are not files.
        if (GITDIR / name).exists() or (name.endswith("_HEAD") and ok(["rev-parse", "-q", "--verify", name])):
            raise Stop(f"a {what} is in progress; finish or abort it first.")


def uncommitted(notes: list[str]) -> list[str]:
    """Tracked files with staged or unstaged changes. They never block a run: the folder
    and the index are never touched, and apply only moves the branch to a tip with
    exactly the old tree, so these edits sit on the same files before and after. Often
    they are another agent's work in progress, which a stash would put at risk."""
    # `status`, not `diff HEAD`: with GIT_OPTIONAL_LOCKS=0 it reads the index without rewriting it.
    paths = [entry[3:] for entry in nul_list(
        ["status", "--porcelain=v1", "-z", "--untracked-files=no", "--no-renames"]) if len(entry) > 3]
    if paths:
        shown = first_few(paths)
        count = "1 tracked file has" if len(paths) == 1 else f"{len(paths)} tracked files have"
        notes.append(f"{count} uncommitted changes ({shown}); they are left "
                     "exactly as they are and are not part of the tidy")
    if len(paths) > UNCOMMITTED_CAP:
        notes.append(f"uncommitted lists the first {UNCOMMITTED_CAP} of {len(paths)} files; "
                     "`git status --short --untracked-files=no` prints them all")
    return paths[:UNCOMMITTED_CAP]


def superproject_records() -> tuple[str, set[str]]:
    """Where this repository is a submodule: the folder of the project above it, and the
    commits of this one that it records, in its last commit and in its index."""
    above = out(["rev-parse", "--show-superproject-working-tree"])
    if not above:
        return "", set()
    try:
        inside = Path(os.path.relpath(str(REPO), above)).as_posix()
    except ValueError:
        return above, set()
    found: set[str] = set()
    for args in (["ls-files", "--stage", "--", inside], ["ls-tree", "HEAD", "--", inside]):
        for line in lines(out(args, cwd=above)):
            entry = re.match(r"160000 (?:commit )?([0-9a-f]{40,64})\b", line)
            if entry:
                found.add(entry.group(1))
    return above, found


def analyse(branch: str, remote: str | None, orig: str, notes: list[str]) -> dict:
    """What would be rewritten: base, kind, own commits. Raises Stop when a rewrite is unsafe."""
    excluded = excluding_pushed()
    kind = repo_kind(remote)
    style = subject_style(remote)
    # `must`, not `out`: a git that fails here must never read as "nothing is unpushed".
    rng = lines(must(["rev-list", "--topo-order", orig, *excluded]))
    if not rng:
        return {"kind": kind, "style": style, "base": orig, "rewrite": [],
                "nothing": "no unpushed commits; nothing to tidy"}
    me = my_emails()
    own_all = list(reversed(own_commits(orig) or []))
    markable = not mark_blockers(orig, style)
    # Looked at before any other stop: whatever else is in the way, the way out is never
    # straight to `mark`, since a push would put back what someone took off the remote.
    gone = removed_from_remote(branch, orig, excluded)
    may_go_back = (f" Only if they say these commits may go back on the remote: `{SCRIPT} mark "
                   "--put-back` records them as they are." if markable else "")

    def stop(reason: str, **extra) -> Stop:
        if gone:
            reason = f"{reason} Also: {gone}"
            return Stop(reason, **extra, next=f"Ask the user about this: {reason}{may_go_back}")
        # `markable` only says the subject rules and the count allow it. Whether each commit
        # is one logical change is the agent's to read, so `mark` is offered, not prescribed.
        nxt = (f"Read the commits. Only if each one is already a logical change with a subject that "
               f"says what it does: `{SCRIPT} mark` records them as they are (their subjects pass the "
               f"rules; no build check has run). Otherwise ask the user about this: {reason}"
               if markable else f"Ask the user about this: {reason}")
        return Stop(reason, **extra, next=nxt)

    # Base: the boundary of the unpushed range (no --no-merges: unpushed merges are not boundaries).
    boundary = [line[1:] for line in lines(must(["rev-list", "--boundary", orig, *excluded]))
                if line.startswith("-")]
    if not boundary:
        base = None  # a brand-new repo: build from the empty tree
    elif len(boundary) == 1:
        base = boundary[0]
    else:
        base = next((c for c in boundary if all(o == c or is_ancestor(o, c) for o in boundary)), None)
        if not base:
            merges = lines(out(["rev-list", "--merges", "--topo-order", orig, *excluded]))
            merge = merges[0] if merges else None
            above_merge = set(lines(out(["rev-list", orig, f"^{merge}"]))) if merge else set()
            if not merge or not all(c["sha"] in above_merge for c in own_all):
                raise stop("this branch was pushed, then merged another branch, and some of your commits "
                           "sit below that merge, so they cannot be regrouped without rewriting it.")
            base = merge  # keep the merge exactly as it is; tidy only what sits above it

    # Other authors' commits stay as they are: below all of yours, the base moves past them.
    seq = []
    for line in lines(must(["rev-list", "--reverse", "--topo-order", "--no-merges", "--format=%H%x09%ae",
                            orig, *([f"^{base}"] if base else [])])):
        if line.startswith("commit "):
            continue
        sha, _, email = line.partition("\t")
        seq.append({"sha": sha, "email": email.lower()})

    def mine(c: dict) -> bool:
        return c["email"] in me

    def above(start: str | None) -> set[str] | None:
        return set(lines(out(["rev-list", "--no-merges", orig, f"^{start}"]))) if start else None

    first = next((i for i, c in enumerate(seq) if mine(c)), -1)
    if first == -1 and seq:
        raise stop(f"none of the {len(seq)} unpushed commits here is authored by you "
                   f"(user.email or tidy.email). {EMAIL_HINT}")
    if first > 0:
        base = seq[first - 1]["sha"]
        # Their commits stay as they are, so they must be fit to push as they are.
        unfit = mark_blockers(base, style)
        if unfit:
            raise stop(f"the {first} unpushed commit{'s' if first > 1 else ''} below yours "
                       f"{'are' if first > 1 else 'is'} under another address, and cannot be pushed "
                       f"as {'they are' if first > 1 else 'it is'}. {EMAIL_HINT}", problems=unfit)
    # Everything above the base is rebuilt as your commits, so every commit there must be
    # yours. Someone else's commit can sit there without being above one of yours in a
    # straight line: on the other side of a merge, for one. (Your own commits are all there:
    # `seq` lists a commit after everything it is built on, so none sits below the base.)
    kept = above(base)
    if any(not mine(c) for c in seq if kept is None or c["sha"] in kept):
        raise stop(f"commits by other authors are mixed in with yours. {EMAIL_HINT}")

    # Everything above the base is replaced, so all of it must be unpushed. A merge of pushed
    # work above another author's commit would otherwise be dropped, and the pushed commits
    # folded into yours.
    above_base = [orig, *([f"^{base}"] if base else [])]
    replaced = set(lines(must(["rev-list", *above_base])))
    if not replaced <= set(rng):
        raise stop("this branch merged commits that are already pushed, above a commit by another "
                   "author, so your commits cannot be regrouped without dropping that merge. "
                   f"{EMAIL_HINT}")
    # A merge is not rebuilt: its changes go into the new commits. That is fine for your own
    # merge, and it would drop someone else's.
    merges: list[dict] = []  # your own, whose trailers are carried like any commit's
    for line in lines(must(["rev-list", "--merges", "--format=%ae", *above_base])):
        if line.startswith("commit "):
            merges.append({"sha": line[len("commit "):]})
        elif line.lower() not in me:
            raise stop("a merge commit by another author sits among your commits, and regrouping "
                       f"would drop it. {EMAIL_HINT}")

    # A submodule: the project above it records one commit of this repository, in its last
    # commit or in its index. Regrouped, that commit would be on no branch here.
    project, held = superproject_records()
    if held & replaced:
        raise stop(f"this repository is a submodule, and the project above it ({project}) records a "
                   "commit that would be regrouped; it would then point at a commit that is on no "
                   "branch here. The user can regroup first and record the submodule after, or "
                   "push these commits as they are.")

    # A tag on a commit that would be replaced: it may already be on the remote, and it would
    # stay on the old commit while the branch moves on without it.
    tagged = []
    rc, listed, err = git(["rev-list", "--no-walk", "--tags"])  # tags of tags are followed too
    if rc != 0:  # one tag that cannot be read must not hide the others
        why = (f"the tags here cannot be read (git says: {err.strip()[-300:]}), so a tag on the "
               "commits that would be regrouped cannot be ruled out. The user can repair or delete "
               "the broken tag, then run inspect again.")
        raise Stop(why, next=f"Ask the user about this: {why}")
    for sha in lines(listed):
        if sha in replaced:
            tagged += [n for n in lines(out(["tag", "--points-at", sha])) or [f"one on {short(sha)}"]
                       if n not in tagged]
    if tagged:
        shown = first_few(tagged)
        raise stop(f"{'tags point' if len(tagged) > 1 else 'a tag points'} at commits that would be "
                   f"regrouped: {shown}. A tag may already be on the remote, and it would stay on the "
                   "old commit. The user can move or delete it, then run inspect again.", tags=tagged)

    total = int(must(["rev-list", "--count", orig, *excluded]))
    if gone:
        raise Stop(gone, next=f"Ask the user about this: {gone}{may_go_back}")

    # Unpushed commits shared with another local branch.
    # With no remote there is no `--not` yet, and `--branches` must still be on the negative side.
    exclusive = set(lines(out(["rev-list", orig, *(excluded or ["--not"]), f"--exclude={branch}", "--branches"])))
    if len(exclusive) < total:
        names: list[str] = []
        for c in [x for x in rng if x not in exclusive][:MAX_COMMITS]:
            for n in lines(out(["for-each-ref", "--format=%(refname:strip=2)", "--contains", c, "refs/heads"])):
                if n != branch and n not in names:
                    names.append(n)
        busy = {line[len("branch refs/heads/"):] for line in lines(out(["worktree", "list", "--porcelain"]))
                if line.startswith("branch refs/heads/")}
        info = [{"name": n, "inside": is_ancestor(f"refs/heads/{n}", orig), "checkedOut": n in busy} for n in names]

        def hint(i: dict) -> str:
            # A delete hint only for a branch that is fully inside this one, free, and not long-lived.
            if i["inside"] and not i["checkedOut"] and not long_lived(i["name"], remote):
                return (f" (for the user: `git branch -D {shlex.quote(i['name'])}` would remove it "
                        "without losing commits)")
            return ""

        # On a long-lived branch, branches already merged into it are leftovers and only get
        # a note. Not where the whole history would be rebuilt: there they are the history.
        if base and long_lived(branch, remote) and all(i["inside"] and not i["checkedOut"] for i in info):
            for i in info:
                notes.append(f"{i['name']} is already merged into {branch} here; after a regroup it "
                             f"still points at the old commits{hint(i)}")
        else:
            raise stop("some unpushed commits here also belong to other local branches: "
                       + "; ".join(i["name"] + hint(i) for i in info) + ".", branches=info)

    kept = above(base)
    rewrite = [c for c in own_all if c["sha"] in kept] if kept is not None else own_all
    if not rewrite:  # only a merge is unpushed
        return {"kind": kind, "style": style, "base": orig, "rewrite": [],
                "nothing": "only a merge commit is unpushed; nothing to tidy"}
    # Only a whole history published to a brand-new remote is capped; a long pile on a pushed
    # branch is exactly what this script is for.
    if not base and len(rewrite) > MAX_COMMITS:
        raise stop(f"{len(rewrite)} commits would be rewritten into a brand-new repo's first "
                   "history; that looks like an existing project being published, not one change.")
    return {"kind": kind, "style": style, "base": base, "rewrite": rewrite, "merges": merges,
            "markable": markable, "theirs": [c["sha"] for c in seq[:max(first, 0)]]}


# --- per-file diffs -----------------------------------------------------------

DIFF_OPTS = ["-r", "-p", "--binary", "--full-index", "--no-color", "--no-ext-diff", "--no-textconv",
             "--no-renames", "--src-prefix=a/", "--dst-prefix=b/"]


def file_diff(base_tree: str, orig: str, file: str) -> dict:
    """{header, hunks, binary} for one file, as raw bytes so CRLF content survives."""
    _, buf, _ = git_bytes(["diff-tree", *DIFF_OPTS, base_tree, orig, "--", file])
    # Where a file became a folder (or the other way round) the path also matches what is
    # inside the folder: keep only this path's own part.
    names = nul_list(["diff-tree", "-r", "--no-renames", "--name-only", "-z", base_tree, orig, "--", file])
    if len(names) > 1 and file in names:
        cuts = [0] + [m.start() + 1 for m in re.finditer(rb"\ndiff --git ", buf)]
        if len(cuts) == len(names):
            k = names.index(file)
            buf = buf[cuts[k]:(cuts[k + 1] if k + 1 < len(cuts) else len(buf))]
    if len(re.findall(rb"(?:^|\n)diff --git ", buf)) > 1:
        # The path changed its type (a file became a link): git shows that as two parts,
        # which only make sense together.
        return {"header": buf, "hunks": [], "binary": False, "whole": True}
    starts = [0] if buf[:3] == b"@@ " else []
    i = buf.find(b"\n@@ ")
    while i >= 0:
        starts.append(i + 1)
        i = buf.find(b"\n@@ ", i + 1)
    header = buf[:starts[0]] if starts else buf
    hunks = [buf[s:(starts[k + 1] if k + 1 < len(starts) else len(buf))] for k, s in enumerate(starts)]
    binary = bool(re.search(r"GIT binary patch|Binary files ", header.decode("latin-1")))
    return {"header": header, "hunks": hunks, "binary": binary}


HUNK_AT = re.compile(rb"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def chosen_patch(diff: dict, nums) -> bytes:
    """A patch of only the chosen hunks of one file, to be applied to the file as the base
    has it. git puts a hunk where its header says the new lines start, and that number
    counts the lines of every hunk above it, chosen or not. So each header is written again
    for the chosen hunks alone; left as it was, a hunk can land some lines off in a file
    that repeats itself, and nothing would notice."""
    parts, shift = [], 0
    for n in sorted(set(nums)):
        hunk = diff["hunks"][n - 1]
        at = HUNK_AT.match(hunk)
        if not at:
            raise RuntimeError("a hunk header could not be read; nothing changed.")
        old_start, old_len = int(at.group(1)), int(at.group(2) or 1)
        new_len = int(at.group(4) or 1)
        # A side with no lines names the line before the change, one less than where it is.
        where = old_start + (0 if old_len else 1) + shift
        parts.append(b"@@ -%d,%d +%d,%d @@" % (old_start, old_len, where - (0 if new_len else 1), new_len)
                     + hunk[at.end():])
        shift += new_len - old_len
    return diff["header"] + b"".join(parts)


def changed_files(base_tree: str, orig: str) -> list[dict]:
    parts = nul_list(["diff-tree", "-r", "--no-renames", "--name-status", "-z", base_tree, orig], needed=True)
    files = [{"status": parts[k], "path": parts[k + 1]} for k in range(0, len(parts) - 1, 2)]
    odd = next((f["path"] for f in files if "\ufffd" in f["path"]), None)
    if odd:
        raise Stop(f"a changed file's name is not valid UTF-8 ({odd}); this script cannot name such "
                   "a file in a plan, so these commits cannot be regrouped with it.")
    return files


def exact_renames(base_tree: str, orig: str) -> list[tuple[str, str]]:
    """(old path, new path) for every file moved without a change to its content. Empty files
    are left out: two of them are the same by accident, not because one was moved."""
    empty = must(["hash-object", "-t", "blob", "--stdin"], input="")
    parts = nul_list(["diff-tree", "-r", "-M100%", "--raw", "--no-abbrev", "-z", base_tree, orig])
    pairs, k = [], 0
    while k < len(parts):
        meta = parts[k].split()  # :oldmode newmode oldsha newsha status
        status = meta[4] if len(meta) > 4 else ""
        if status[:1] in ("R", "C"):  # then: old path, new path
            if status.startswith("R") and k + 2 < len(parts) and meta[3] != empty:
                pairs.append((parts[k + 1], parts[k + 2]))
            k += 3
        else:  # then: path
            k += 2
    return pairs


def not_renames(plan: dict) -> set[tuple[str, str]]:
    """The plan's "notRenames": [old path, new path] pairs that only happen to hold the same
    content, so they may sit in different commits."""
    pairs = plan.get("notRenames") or []
    if not isinstance(pairs, list) or not all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(s, str) for s in p) for p in pairs):
        raise Stop('"notRenames" must be a list of [old path, new path] pairs.')
    return {(p[0], p[1]) for p in pairs}


# --- the plan and the rebuild -------------------------------------------------

def validate_plan(plan, base_tree: str, orig: str) -> None:
    if not isinstance(plan, dict) or not isinstance(plan.get("commits"), list) or not plan["commits"]:
        raise Stop("plan.json has no commits.")
    changed = {f["path"]: f["status"] for f in changed_files(base_tree, orig)}
    whole: dict[str, int] = {}
    for i, c in enumerate(plan["commits"]):
        if not isinstance(c, dict) or not isinstance(c.get("message"), str) or not c["message"].strip():
            raise Stop(f"commit {i + 1} has no message.")
        paths = c.get("paths") or []
        hunks = c.get("hunks") or {}
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise Stop(f'commit {i + 1}: "paths" must be a list of file paths.')
        if not isinstance(hunks, dict):
            raise Stop(f'commit {i + 1}: "hunks" must map a file path to a list of hunk numbers.')
        if changed and not paths and not any(hunks.values()):
            raise Stop(f'commit {i + 1} takes no files: give it "paths" or "hunks", or leave it out.')
        for p in paths:
            if p not in changed:
                raise Stop(f"commit {i + 1} names {p}, which this branch does not change.")
            if whole.get(p) == i:
                raise Stop(f'commit {i + 1} lists {p} twice in "paths".')
            if p in whole:
                raise Stop(f"{p} is taken whole by two commits ({whole[p] + 1} and {i + 1}).")
            whole[p] = i
    for p in changed:
        if p not in whole:
            raise Stop(f'{p} is changed on this branch, but no commit takes it in "paths".')
    for p in changed:
        parts = p.split("/")
        for k in range(1, len(parts)):
            above = "/".join(parts[:k])
            if above in changed and whole[above] != whole[p]:
                # git takes a folder's files with the folder's name, so they cannot be apart.
                raise Stop(f"{above} is a file on one side of this change and a folder on the other, so "
                           f"{above} and everything under it belong in one commit; the plan puts {above} "
                           f"in commit {whole[above] + 1} and {p} in commit {whole[p] + 1}.")
    apart = not_renames(plan)
    for old, new in exact_renames(base_tree, orig):
        if (old, new) not in apart and old in whole and new in whole and whole[old] != whole[new]:
            raise Stop(f"{old} was renamed to {new}; both paths belong in one commit, and the plan "
                       f"puts them in commits {whole[old] + 1} and {whole[new] + 1}.",
                       next="Put both paths in one commit. If they are two unrelated files that only "
                            'hold the same content, add the pair to "notRenames" in the plan.')
    taken: dict[tuple[str, int], int] = {}
    for i, c in enumerate(plan["commits"]):
        for p, nums in (c.get("hunks") or {}).items():
            if p not in changed:
                raise Stop(f"commit {i + 1} takes hunks of {p}, which this branch does not change.")
            if not whole.get(p, -1) > i:
                raise Stop(f'commit {i + 1} takes hunks of {p}; a later commit must take the rest of it in "paths".')
            diff = file_diff(base_tree, orig, p)
            if diff["binary"]:
                raise Stop(f"{p} is binary and cannot be split.")
            if diff.get("whole"):
                raise Stop(f"{p} changed its type (file, link or submodule) and cannot be split.")
            if not isinstance(nums, list):
                raise Stop(f"commit {i + 1}: the hunks of {p} must be a list of numbers.")
            for n in nums:
                if not isinstance(n, int) or isinstance(n, bool) or n < 1 or n > len(diff["hunks"]):
                    raise Stop(f"{p} has no hunk {n} (it has {len(diff['hunks'])}).")
                if taken.setdefault((p, n), i) != i:
                    raise Stop(f"hunk {n} of {p} is taken by two commits ({taken[(p, n)] + 1} and {i + 1}).")


HELD_LOCK = re.compile(r"unable to create '[^']*\.lock'", re.I)  # another git holds the ref's lock
RAW_DATE = re.compile(r"\d+ [+-]\d{4}")  # a date before 1970 counts as not known


def written_by(base: str | None, orig: str) -> tuple[set[tuple[str, str]], dict[str, str], str]:
    """Who wrote the commits being regrouped, when each file was last changed by one of
    them, and the newest of those dates. Dates are as git stores them: seconds and zone."""
    rc, data, _ = git_bytes(["log", "--no-merges", "--no-renames", "--format=%x01%an%x09%ae%x09%ad",
                             "--date=raw", "--name-only", "-z", orig, *([f"^{base}"] if base else [])])
    who: set[tuple[str, str]] = set()
    when: dict[str, str] = {}
    newest = ""

    def later(a: str, b: str) -> str:
        return a if not b or int(a.split()[0]) > int(b.split()[0]) else b

    for record in (data.decode("utf-8", "replace").split("\x01")[1:] if rc == 0 else []):
        head, _, rest = record.partition("\0")
        fields = head.rsplit("\t", 2)  # from the right: a name may hold a tab
        if len(fields) != 3 or not RAW_DATE.fullmatch(fields[2]):
            continue  # not a commit's line (a file name can hold the mark), or no usable date
        name, email, date = fields
        who.add((name, email))
        newest = later(date, newest)
        for path in (rest[1:] if rest.startswith("\n") else rest).split("\0"):
            if path:
                when[path] = later(date, when.get(path, ""))
    return who, when, newest


def rebuild(plan: dict, base: str | None, base_tree: str, orig: str, index: str, style: str,
            trailers: list[str], notes: list[str]) -> list[dict]:
    env = {**ENV, "GIT_INDEX_FILE": index}
    # A new commit keeps the author of the commits it is made from, and the date of the
    # newest one that touched its files: regrouping is not writing the change again.
    who, when, newest = written_by(base, orig)
    author = {}
    if len(who) == 1 and all(next(iter(who))):
        author = dict(zip(("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL"), next(iter(who))))
    elif who:
        notes.append("the regrouped commits carry more than one author name or address, or one that "
                     "is empty, so the new ones are under your current one")
    must(["read-tree", base] if base else ["read-tree", "--empty"], env=env)
    before = must(["write-tree"], env=env)
    whole_change_is_empty = before == tree_of(orig)  # a commit and its revert, for example
    sign = is_on("commit.gpgsign")
    parent = base
    made = []
    runs_hooks = git_version() >= (2, 36)  # `git hook run` came with 2.36
    # `reset` would otherwise compare the new index with the user's working folder, which
    # runs their clean filters on every tracked file. The option came with 2.36 too.
    no_refresh = ["--no-refresh"] if runs_hooks else []
    # Signing may ask for a passphrase through the user's own program, as `git commit` would.
    sign_env = {**ENV, **ASKERS}
    chosen: dict[str, set[int]] = {}  # file -> every hunk of it taken so far
    for i, c in enumerate(plan["commits"]):
        for p, nums in (c.get("hunks") or {}).items():
            if not nums:
                continue
            # The file as the base has it, then every hunk taken so far, in the order they
            # stand in the file: each one lands on exactly the lines it was cut from.
            chosen.setdefault(p, set()).update(nums)
            diff = file_diff(base_tree, orig, p)
            must(["reset", "-q", *no_refresh, base_tree, "--pathspec-from-file=-", "--pathspec-file-nul"],
                 env=env, input=p)
            rc, _, err = git_bytes(["apply", "--cached", "--recount", "--whitespace=nowarn", "-"], env=env,
                                   input=chosen_patch(diff, chosen[p]))
            if rc != 0:
                raise Stop(f"the chosen hunks of {p} do not apply on their own for commit {i + 1}: {err.strip()}")
        if c.get("paths"):
            must(["reset", "-q", *no_refresh, orig, "--pathspec-from-file=-", "--pathspec-file-nul"], env=env,
                 input="\0".join(c["paths"]))
        tree = must(["write-tree"], env=env)
        if tree == before and not whole_change_is_empty:
            raise Stop(f"commit {i + 1} changes nothing: earlier commits already hold every change "
                       "to its files. Put those files in one commit.")
        before = tree
        msg_file = tidy_dir() / f"msg-{i + 1}.txt"
        msg_file.write_bytes((must(["stripspace"], input=c["message"]) + "\n").encode("utf-8"))
        for t in trailers:
            if has_trailer(msg_file, t):
                continue
            # Every choice is spelled out, so the user's trailer.* settings cannot drop the
            # line, and --no-divider keeps a `---` line in the message from ending it early.
            must(["-c", "trailer.separators=:", "interpret-trailers", "--in-place", "--no-divider",
                  "--where", "end", "--if-exists", "addIfDifferent", "--if-missing", "add",
                  "--trailer", t, str(msg_file)])
            if not has_trailer(msg_file, t):
                raise RuntimeError(f"git did not add `{t}` to the message of commit {i + 1}; "
                                   "nothing changed.")
        if runs_hooks:
            rc, hook_out, hook_err = git(["hook", "run", "--ignore-missing", "commit-msg", "--", str(msg_file)])
            if rc != 0:
                raise Stop(f"the repo's commit-msg hook rejected commit {i + 1}: "
                           f"{(hook_err or hook_out).strip()[-800:]}")
        subject = msg_file.read_bytes().decode("utf-8", "replace").split("\n")[0]
        bad = subject_problem(subject, style)
        if bad:
            raise Stop(f"commit {i + 1} `{subject}`: {bad}.")
        date = ""
        for p in [*(c.get("paths") or []), *(c.get("hunks") or {})]:
            if p in when:
                date = when[p] if not date or int(when[p].split()[0]) > int(date.split()[0]) else date
        date = date or newest
        parent = must(["commit-tree", tree, *(["-p", parent] if parent else []), "-F", str(msg_file),
                       *(["-S"] if sign else [])],
                      env={**(sign_env if sign else ENV), **author, **({"GIT_AUTHOR_DATE": "@" + date} if date else {})})  # `@`: a short number is a date too
        made.append({"sha": parent, "subject": subject})
    if not runs_hooks:
        notes.append("this git has no `git hook run` (it needs git 2.36 or newer), so the repo's "
                     "commit-msg hook was not run on the new messages")
    return made


# --- per-commit checks --------------------------------------------------------

def find_bash() -> str:
    if os.name == "nt":
        # Git for Windows' own bash: a bare `bash` on PATH may be WSL's, which cannot see this checkout.
        exec_path = Path(must(["--exec-path"]))
        for up in (3, 2):
            root = exec_path.joinpath(*[".."] * up).resolve()
            for rel in ("usr/bin/bash.exe", "bin/bash.exe"):
                if (root / rel).is_file():
                    return str(root / rel)
        raise Stop("Git Bash was not found next to git, so checks cannot run; use --no-check and say why.")
    found = shutil.which("bash") or ("/bin/bash" if os.path.exists("/bin/bash") else None)
    if not found:
        raise Stop("bash was not found, so checks cannot run; use --no-check and say why.")
    return found


def check_env(bash: str) -> dict:
    """The environment a check runs in. On Windows, Git Bash's own tools (ls, grep, sed) go
    on PATH where Git Bash itself puts them: started from PowerShell or cmd, a run has only
    git's `cmd` folder there, and a check as plain as `ls` would not be found."""
    env = dict(CHECK_ENV)
    if os.name == "nt":
        home = Path(bash).parent  # <git>/usr/bin or <git>/bin
        root = home.parent.parent if home.parent.name.lower() == "usr" else home.parent
        there = {os.path.normcase(os.path.normpath(p)) for p in env.get("PATH", "").split(os.pathsep) if p}
        more = [str(d) for d in (root / "mingw64" / "bin", root / "clangarm64" / "bin",
                                 root / "mingw32" / "bin", root / "usr" / "bin")
                if d.is_dir() and os.path.normcase(os.path.normpath(str(d))) not in there]
        env["PATH"] = os.pathsep.join([*more, env.get("PATH", "")])
    return env


def run_checks(state: dict, orig: str, made: list[dict], opts: dict) -> list[str]:
    """Check every new commit in a throwaway checkout; the user's folder never changes."""
    bash = find_bash()
    env = check_env(bash)
    folder = tempfile.mkdtemp(prefix="tidy-")
    os.rmdir(folder)
    OWN_CHECKOUTS.add(folder)
    state["worktree"] = folder  # written first, so a run that ends while git makes it is cleaned up
    write_state(state)
    # The user's hooks stay out of the throwaway checkout: a post-checkout hook there has
    # nothing to do, and one that fails would fail the run.
    hooks = tidy_dir() / "no-hooks"
    hooks.mkdir(exist_ok=True)
    quiet = ["-c", f"core.hooksPath={hooks.as_posix()}"]
    must([*quiet, "worktree", "add", "--detach", folder, orig])
    # Where the shared config names a work tree (core.worktree, with extensions.worktreeConfig
    # on), git takes every linked worktree for that folder: a checkout or a clean here would
    # land on the user's real files, or inside the git directory of a submodule.
    # git looks for a repository in the folders above too. A check can delete the `.git`
    # file that makes this folder a checkout of its own, and where the temp folder is inside
    # the user's repository git would then find that one. So git may not look above this
    # folder, and the folder is looked at again before every checkout.
    above = os.path.dirname(os.path.realpath(folder))
    own = {**ENV, "GIT_CEILING_DIRECTORIES": above}
    env["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(
        p for p in (above, env.get("GIT_CEILING_DIRECTORIES")) if p)

    def apart() -> bool:
        rc, top, _ = git(["rev-parse", "--show-toplevel"], cwd=folder, env=own)
        try:
            return rc == 0 and bool(top) and os.path.samefile(top, folder)
        except OSError:
            return False

    if not apart():
        raise Stop("in this repository git does not keep a second checkout apart from the real "
                   "folder (core.worktree is set in the shared config), so the checks cannot run "
                   "without touching your files; nothing changed.",
                   next="Run apply again with --no-check, and say in your report that the checks "
                        "were skipped and why.")

    def run(cmd: str) -> tuple[int, str]:
        """(exit code, the last lines it printed). Output goes to a file, not a pipe: a
        program the command leaves running would hold a pipe open and keep this waiting.
        The file is in the script's own folder inside .git, where the next run finds and
        deletes one that a killed run left."""
        fd, name = tempfile.mkstemp(dir=str(tidy_dir()), prefix="check-", suffix=".out")
        try:
            with os.fdopen(fd, "w+b") as said:
                rc = subprocess.run([bash, "-c", cmd], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                                    stdout=said, stderr=subprocess.STDOUT).returncode
                said.seek(0)
                text = said.read().decode("utf-8", "replace").replace("\r\n", "\n")
        finally:
            try:
                os.unlink(name)
            except OSError:
                pass  # a program the check left running still holds it; see drop_check_output
        return rc, "\n".join(text.strip().split("\n")[-20:])

    def of_commit(sha: str) -> tuple[set[str], set[str], set[str]]:
        """(files, submodule folders, folders that hold files) of a commit."""
        rc, listed, err = git_bytes(["ls-tree", "-r", "-z", sha])
        if rc != 0:
            raise RuntimeError(f"git ls-tree failed: {err.strip()}")
        files: set[str] = set()
        subs: set[str] = set()
        folders: set[str] = set()
        for row in listed.split(b"\0"):
            meta, tab, name = row.partition(b"\t")
            if not tab:
                continue
            path = os.fsdecode(name)
            (subs if meta.startswith(b"160000") else files).add(path)
            parts = path.split("/")
            folders.update("/".join(parts[:k]) for k in range(1, len(parts)))
        return files, subs, folders

    kept: tuple[set[str], set[str], set[str]] = (set(), set(), set())  # what --setup made

    def left_by_check(sha: str) -> tuple[list[str], list[str]]:
        """What the check on `sha` left in the folder: (files and links, folders, the
        deepest first). Everything that is neither a file of that commit nor made by
        --setup, ignored files too, also inside a folder --setup made. Every link counts,
        on a tracked path as well: git writes through a Windows junction that stands where
        a tracked folder was, into whatever it points at."""
        files, links, folders = checkout_paths(folder)
        own, subs, own_folders = of_commit(sha)
        return (sorted((files - own - kept[0]) | (links - kept[1])),
                sorted(folders - own_folders - subs - kept[2], key=lambda d: d.count("/"), reverse=True))

    def go_to(sha: str, was: str) -> None:
        """Check out a commit into a folder that holds nothing from the check before, which
        ran on `was`. Build output would otherwise carry over, ignored files included, and a
        commit would pass on a file it does not have itself. Deleted here, one entry at a
        time and never through a link; `git clean` goes through a Windows junction."""
        for again in (False, True):
            try:
                files, folders = left_by_check(was)
            except OSError:
                files, folders = ["?"], []
            if not clear_left(folder, files, folders):
                break
            if again:
                raise Stop("a check left files in the throwaway checkout that cannot be deleted, so "
                           "the next check would not start clean; nothing changed.")
        if not apart():
            raise Stop("a check changed the throwaway checkout so that it is no longer a checkout of "
                       "its own (its `.git` file is gone or names another place), and the next commit "
                       "cannot be checked out there without touching your files; nothing changed.",
                       next="Use a check that leaves the `.git` file of its folder alone.")
        must([*quiet, "checkout", "--force", "--detach", "-q", sha], cwd=folder, env=own)

    if opts.get("setup"):
        try:
            before = checkout_paths(folder)
            rc, said = run(opts["setup"])
            if rc != 0:
                raise Stop(f"--setup failed in the throwaway checkout; nothing changed.\n{said}")
            after = checkout_paths(folder)
        except OSError as exc:
            raise Stop(f"the throwaway checkout cannot be listed ({exc}); nothing changed.") from None
        kept = (after[0] - before[0], after[1] - before[1], after[2] - before[2])
    rc, said = run(opts["check"])
    if rc != 0:
        raise Stop(f"the branch as committed already fails `{opts['check']}` in a clean checkout "
                   f"(often a file that was never added, or a wrong --check); nothing changed.\n{said}")
    results = [f"original tip {short(orig)}: passed"]
    at = orig
    for i, c in enumerate(made):
        if i == len(made) - 1:
            results.append(f"{short(c['sha'])} {c['subject']}: same content as the original tip")
            continue
        go_to(c["sha"], at)
        at = c["sha"]
        rc, said = run(opts["check"])
        if rc != 0:
            raise Stop(f"new commit {i + 1} `{c['subject']}` fails `{opts['check']}`; the branch was not "
                       f"moved. Regroup so every commit builds: merge the groups that depend on each "
                       f"other, or put the one the other needs first.\n{said}")
        results.append(f"{short(c['sha'])} {c['subject']}: passed")
    return results


# --- subcommands --------------------------------------------------------------

def inspect(no_fetch: bool = False) -> dict:
    notes = NOTES
    guard_state(notes)
    prune_refs(notes)
    branch = current_branch()
    orig = head_commit()
    if not orig:
        return {"ok": True, "branch": branch, "nothing": f"{NO_COMMITS}; nothing to tidy", "notes": notes}
    preconditions()
    dirty = uncommitted(notes)
    remote = pick_remote(branch)
    see_remotes(remote, not no_fetch, notes)
    analysis = analyse(branch, remote, orig, notes)
    if analysis.get("nothing"):
        return {"ok": True, "branch": branch, "nothing": analysis["nothing"], "notes": notes}
    base_tree = analysis["base"] or empty_tree()
    folder = tidy_dir()
    diff_path = folder / "full.diff"
    diff_path.write_bytes(git_bytes(["diff-tree", *DIFF_OPTS, base_tree, orig])[1])
    changed = changed_files(base_tree, orig)
    files = []
    for f in changed[:FILES_CAP]:
        diff = file_diff(base_tree, orig, f["path"])
        entry = {"path": f["path"], "status": f["status"], "hunks": len(diff["hunks"]),
                 "binary": diff["binary"]}
        if len(diff["hunks"]) > 1:
            # Hunk n of the plan is the n-th one here: the line each starts at in the new file.
            entry["hunkAt"] = [int(at.group(3)) if (at := HUNK_AT.match(h)) else 0 for h in diff["hunks"]]
        files.append(entry)
    if len(changed) > FILES_CAP:
        notes.append(f"files lists the first {FILES_CAP} of {len(changed)} changed files; the full diff "
                     f"is in {diff_path.as_posix()}")
    theirs = analysis["theirs"]
    if theirs:
        # They are not in `commits`, and the next push publishes them all the same.
        shown = "; ".join(f"{short(s)} {out(['log', '-1', '--format=%s', s])}" for s in theirs[:NAMES_SHOWN])
        more = f" and {len(theirs) - NAMES_SHOWN} more" if len(theirs) > NAMES_SHOWN else ""
        notes.append(f"{len(theirs)} unpushed commit{'s' if len(theirs) > 1 else ''} by another author "
                     f"below yours {'stay as they are' if len(theirs) > 1 else 'stays as it is'} and "
                     f"{'are' if len(theirs) > 1 else 'is'} pushed with yours: {shown}{more}")
    commits, cut = [], 0
    for c in analysis["rewrite"]:
        body = body_of(c["sha"])
        if len(body) > BODY_CAP:
            body, cut = body[:BODY_CAP] + "\n[cut]", cut + 1
        commits.append({"sha": c["sha"], "subject": c["subject"], "body": body})
    if cut:
        notes.append(f"{cut} commit bodies were cut at {BODY_CAP} characters; "
                     "`git log -1 --format=%B <sha>` prints one in full")
    signoffs = list(trailer_lines(analysis["rewrite"] + analysis["merges"], SIGNOFF))
    coauthors = [{"line": line, "commits": n, "onEvery": on_every}
                 for line, (n, on_every) in coauthor_lines(analysis).items()]
    to_place = [{"line": line, "commits": n} for line, n in loose_signoffs(analysis).items()]
    house_style = house_subjects(remote, HOUSE_SHOWN)
    all_untracked = nul_list(["ls-files", "--others", "--exclude-standard", "-z"])
    untracked = all_untracked[:UNTRACKED_CAP]
    if len(all_untracked) > UNTRACKED_CAP:
        notes.append(f"untracked lists the first {UNTRACKED_CAP} of {len(all_untracked)} untracked files; "
                     "`git ls-files --others --exclude-standard` prints them all")
    return {
        "ok": True, "branch": branch, "remote": remote, "kind": analysis["kind"], "style": analysis["style"],
        "base": analysis["base"] or "EMPTY",
        "orig": orig, "markable": analysis["markable"], "commits": commits, "files": files,
        "signoffs": signoffs, "coauthors": coauthors, "signoffsToPlace": to_place,
        "houseStyle": house_style, "untracked": untracked,
        "uncommitted": dirty,
        "diff": diff_path.as_posix(), "plan": (folder / "plan.json").as_posix(), "notes": notes,
    }


def mark(arg: str | None, put_back: bool = False) -> dict:
    notes = NOTES
    guard_state(notes)
    prune_refs(notes)
    branch = current_branch()
    rc, sha, _ = git(["rev-parse", "--verify", "-q", f"{arg or 'HEAD'}^{{commit}}"])
    if rc != 0:
        raise Stop(f"{arg} is not a commit." if arg else f"{NO_COMMITS}, so there is nothing to record.")
    if not is_ancestor(sha, "HEAD"):
        raise Stop(f"{arg} is not HEAD or an ancestor of it.")
    every = range_commits(sha) or []
    own = own_commits(sha) or []
    problems = mark_blockers(sha, subject_style(pick_remote(branch)))
    theirs = len(every) - len(own)
    if problems and theirs:
        whose = (f"none of the {len(every)} unpushed commits here is authored by you (user.email or "
                 "tidy.email)" if not own else
                 f"{theirs} of the {len(every)} unpushed commits here {'are' if theirs > 1 else 'is'} "
                 "under another address (not user.email or tidy.email)")
        why = f"{whose}, and they cannot be recorded as they are. {EMAIL_HINT}"
        raise Stop(why, problems=problems, next=f"Ask the user about this: {why}")
    gone = removed_from_remote(branch, sha, excluding_pushed())
    if problems and gone:
        why = f"mark refuses: these commits cannot be recorded as they are. Also: {gone}"
        raise Stop(why, problems=problems, next=f"Ask the user about this: {why}")
    if problems:
        raise Stop("mark refuses: these commits cannot be recorded as they are.", problems=problems,
                   next="Regroup them with inspect, a plan and apply. If they are review-round commits "
                        "that a review comment cites by SHA, stop and ask the user.")
    if theirs:
        notes.append(f"{theirs} of the {len(every)} commits marked are not authored by "
                     "you (user.email or tidy.email); they were recorded as they are")
    if gone and not put_back:
        raise Stop(gone, next=f"Ask the user about this: {gone} Only if they say these commits may go "
                              f"back on the remote: `{SCRIPT} mark --put-back`.")
    if gone:
        notes.append(f"{gone} Marked because --put-back says the user wants them on the remote again.")
    must(["update-ref", "-m", "tidy-commits mark", f"refs/tidied/{branch}", sha])
    return {"ok": True, "branch": branch, "marked": sha, "commits": len(own), "notes": notes}


def apply(plan_path: Path, opts: dict) -> dict:
    notes = NOTES
    guard_state(notes)
    prune_refs(notes)
    branch = current_branch()
    orig = head_commit()
    if not orig:
        raise Stop(f"{NO_COMMITS}, so there is nothing to tidy.")
    preconditions()
    uncommitted(notes)
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))  # with or without a byte order mark
    except (OSError, ValueError) as exc:
        raise Stop(f"cannot read {plan_path.as_posix()}: {exc}")
    if not isinstance(plan, dict):
        raise Stop("plan.json must be one JSON object.")
    if plan.get("orig") != orig:
        raise Stop("the branch moved since inspect; run inspect again and redo the plan.")
    remote = pick_remote(branch)
    # Again, right before the rewrite: a push since inspect, from here or from another clone,
    # must be seen.
    see_remotes(remote, not opts.get("no_fetch"), notes)
    analysis = analyse(branch, remote, orig, notes)
    if analysis.get("nothing"):
        return {"ok": True, "branch": branch, "nothing": analysis["nothing"], "notes": notes}
    if (None if plan.get("base") == "EMPTY" else plan.get("base")) != analysis["base"]:
        raise Stop("the base changed since inspect; run inspect again.")
    base_tree = analysis["base"] or empty_tree()
    validate_plan(plan, base_tree, orig)
    signed = trailer_lines(analysis["rewrite"] + analysis["merges"], SIGNOFF)
    some = [line for line, n in signed.items() if n < len(analysis["rewrite"])]
    if some:
        notes.append("signed off on only some of the original commits, and on every new one now: "
                     + "; ".join(some))
    trailers = list(signed) + placed_credit_lines(plan, analysis, notes)

    stamp, tries = int(time.time()), 0
    while True:
        backup = f"refs/tidy-backup/{branch}/{stamp}"
        if not ok(["rev-parse", "-q", "--verify", backup]):
            # Made only if it is not there (the zeros say so), also when two runs get here
            # at the same moment: neither may take the other's undo for its own.
            rc, _, err = git(["update-ref", backup, orig, "0" * len(orig)])
            if rc == 0:
                break
            if not ok(["rev-parse", "-q", "--verify", backup]):
                # Not taken by another run, and still not made. While several runs start at
                # the same moment git can fail to lock the ref; that is a stop, not an error.
                # Only that: any other failure (a ref in the way, a folder that cannot be
                # written) is git's to explain.
                if not HELD_LOCK.search(err):
                    raise RuntimeError(f"git update-ref {backup} failed: {err.strip()}")
                tries += 1
                if tries > 5:
                    raise Stop("git could not take the lock for this run's backup ref: another tidy run "
                               "started here at the same moment, or a git that crashed left its `.lock` "
                               f"file behind; nothing changed. git said: {err.strip()[-400:]}",
                               next="Run it again. If it stops the same way and no other git is running "
                                    "here, the user can delete the `.lock` file git names.")
                time.sleep(0.2 * tries)
                continue
        stamp += 1  # a second run in the same second keeps the first one's undo
    state = {"pid": os.getpid(), "started": started(os.getpid()), "branch": branch, "orig": orig,
             "base": analysis["base"], "backup": backup,
             "index": str(tidy_dir() / "index"), "worktree": None, "new": None}
    try:
        write_state(state, first=True)
    except Stop:
        git(["update-ref", "-d", backup])
        raise
    moved = False
    try:
        made = rebuild(plan, analysis["base"], base_tree, orig, state["index"], analysis["style"], trailers, notes)
        tip = made[-1]["sha"]
        if tree_of(tip) != tree_of(orig):
            stat_lines = out(["diff", "--stat", orig, tip])
            raise RuntimeError(f"content check failed, the rebuilt branch differs from the original.\n{stat_lines}")
        state["new"] = tip
        write_state(state)
        checks = ["skipped (--no-check)"] if opts.get("no_check") else run_checks(state, orig, made, opts)
        if not opts.get("no_check"):
            # The checks took their time. Look once more: a push made meanwhile, from here or
            # from another clone, or a tag set on one of these commits, must be seen.
            late: list[str] = []
            see_remotes(remote, not opts.get("no_fetch"), late)
            now = analyse(branch, remote, orig, late)
            if (now.get("nothing") or now["base"] != analysis["base"]
                    or [c["sha"] for c in now["rewrite"]] != [c["sha"] for c in analysis["rewrite"]]):
                raise Stop("some of these commits were pushed while the checks ran; nothing changed.",
                           next="Run inspect again.")
            notes.extend(note for note in late if note not in notes)
        if not ok(["update-ref", "-m", "tidy-commits", f"refs/heads/{branch}", tip, orig]):
            raise Stop(f"{branch} moved during the run; nothing changed.")
        moved = True
        rc, _, err = git(["update-ref", f"refs/tidied/{branch}", tip])
        if rc != 0:  # the branch has moved, so this is a note and the undo command is still given
            notes.append(f"{branch} was regrouped, but its marker refs/tidied/{branch} could not be written "
                         f"({err.strip()[-200:]}); `{SCRIPT} mark` writes it once that is put right")
    finally:
        remove_worktree(state.get("worktree"), notes)
        drop_check_output()
        Path(state["index"]).unlink(missing_ok=True)
        if not moved:
            git(["update-ref", "-d", backup])
        state_path().unlink(missing_ok=True)
    return {
        "ok": True, "branch": branch,
        "before": [f"{short(c['sha'])} {c['subject']}" for c in analysis["rewrite"]],
        "after": [f"{short(c['sha'])} {c['subject']}" for c in made],
        "content": "same tree as before (every file and mode identical)",
        "checks": checks, "backup": backup,
        # The new tip goes last: git then moves the branch back only while it is still there,
        # so commits added after the tidy are never dropped by the undo.
        "restore": f"git update-ref {shlex.quote(f'refs/heads/{branch}')} {shlex.quote(backup)} {tip}",
        "restoreUntil": f"the backup is kept for {BACKUP_DAYS} days",
        "notes": notes,
    }


def cleanup() -> dict:
    notes = NOTES
    guard_state(notes)
    prune_refs(notes)
    return {"ok": True, "notes": notes or ["nothing to clean up"]}


# --- log and output -----------------------------------------------------------

def log_path() -> Path | None:
    if GITDIR is None:
        return None
    rc, configured, _ = git(["config", "--type=path", "--get", "tidy.log"])
    if rc == 0 and configured:
        return REPO / configured  # a path that does not start at the root is taken from the repo's top
    common = out(["rev-parse", "--git-common-dir"])
    root = Path(common) if os.path.isabs(common) else REPO / common
    return root / "tidy" / "log.jsonl"


def log_event(fields: dict) -> None:
    """Append one JSON line per run; best effort, never stops work."""
    try:
        path = log_path()
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if path.stat().st_size > MAX_LOG:
                path.replace(path.with_name(path.name + ".1"))
        except OSError:
            pass
        stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        record = {"t": stamp, **{k: v for k, v in fields.items() if v is not None}}
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 -- logging must never stop work
        pass


def render_text(result: dict) -> str:
    rows = []
    for key, value in result.items():
        if isinstance(value, list):
            rows.append(f"{key}:" if value else f"{key}: none")
            for item in value:
                text = json.dumps(item, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item)
                rows.append("  - " + text.replace("\n", "\n    "))
        elif isinstance(value, dict):
            rows.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        else:
            rows.append(f"{key}: " + str(value).replace("\n", "\n  "))
    return "\n".join(rows)


# --- command line -------------------------------------------------------------

USAGE = ("usage: tidy.py [--repo <path>] [--format json|text] inspect [--no-fetch] | mark [<sha>] [--put-back] | "
         "apply <plan.json> (--check <cmd> [--setup <cmd>] | --no-check) [--no-fetch] | cleanup")
HELP = [
    "inspect [--no-fetch]: what the next push would publish, and anything that makes a rewrite unsafe",
    "mark [<sha>] [--put-back]: record commits that already pass as tidy; --put-back only when the "
    "user wants commits that were taken off the remote on it again",
    "apply <plan.json> (--check <cmd> [--setup <cmd>] | --no-check) [--no-fetch]: rebuild the "
    "commits, check each one, move the branch",
    "cleanup: finish or clean up a run that was killed",
    "--repo <path> (default: the current folder) and --format json|text go before or after the subcommand",
]
VALUE_OPTS = ("--repo", "--check", "--setup", "--format")
# Per subcommand: the options it takes besides --repo and --format, and how many arguments.
TAKES = {"inspect": ({"no_fetch"}, 0), "mark": ({"put_back"}, 1), "cleanup": (set(), 0),
         "apply": ({"check", "setup", "no_check", "no_fetch"}, 1)}


def parse_args(argv: list[str]) -> dict:
    """Options may come before or after the subcommand; `--name=value` works too."""
    opts: dict = {"_": [], "format": "json"}
    i = 0
    while i < len(argv):
        arg = argv[i]
        name, eq, value = arg.partition("=")
        if arg in VALUE_OPTS:
            if i + 1 >= len(argv):
                raise Stop(f"{arg} needs a value. {USAGE}")
            opts[arg[2:]] = argv[i + 1]
            i += 1
        elif eq and name in VALUE_OPTS:
            opts[name[2:]] = value
        elif arg == "--no-check":
            opts["no_check"] = True
        elif arg == "--no-fetch":
            opts["no_fetch"] = True
        elif arg == "--put-back":
            opts["put_back"] = True
        elif arg in ("-h", "--help"):
            opts["help"] = True
        elif arg.startswith("-") and arg != "-":
            raise Stop(f"unknown option {arg}. {USAGE}")
        else:
            opts["_"].append(arg)
        i += 1
    if opts["format"] not in ("json", "text"):
        raise Stop("--format is json or text.")
    return opts


def main() -> int:
    global REPO, GITDIR
    cmd = ""
    fmt = "json"
    code = 0
    try:
        opts = parse_args(sys.argv[1:])
        fmt = opts["format"]
        cmd, rest = (opts["_"][0], opts["_"][1:]) if opts["_"] else ("", [])
        if opts.get("help") or cmd == "help":
            sys.stdout.write((render_text if fmt == "text" else lambda r: json.dumps(r, indent=2))(
                {"ok": True, "usage": USAGE, "subcommands": HELP}) + "\n")
            return 0
        if cmd in TAKES:
            options, most = TAKES[cmd]
            for name in ("no_fetch", "check", "setup", "no_check", "put_back"):
                if name in opts and name not in options:
                    raise Stop(f"{cmd} does not take --{name.replace('_', '-')}. {USAGE}")
            if len(rest) > most:
                raise Stop(f"{cmd} takes {'one argument' if most else 'no argument'}, and got "
                           f"{' '.join(rest)}. {USAGE}")
        REPO = Path(opts.get("repo") or os.getcwd()).resolve()
        if not REPO.is_dir():
            raise Stop(f"{REPO.as_posix()} is not a folder.")
        if os.environ.get("GIT_OBJECT_DIRECTORY"):
            raise Stop("GIT_OBJECT_DIRECTORY is set, so new commits would be stored outside this "
                       "repository. Run tidy.py without it.")
        rc, gitdir, err = git(["rev-parse", "--absolute-git-dir"])
        if rc != 0 or not gitdir:
            said = err.strip()
            if said and "not a git repository" not in said.lower():
                # git found a repository and refused it: a folder owned by another user, for
                # one, as in a container. Its own words say what to do.
                raise Stop(f"git would not open the repository at {REPO.as_posix()}: {said[-800:]}")
            raise Stop(f"{REPO.as_posix()} is not a git repository."
                       + (" GIT_DIR is not followed: pass --repo <the checkout's folder>."
                          if os.environ.get("GIT_DIR") else ""))
        GITDIR = Path(gitdir)
        # GIT_DIR is not followed (see LOCATION_VARS). If it names another repository than the
        # folder's own, say so instead of quietly working on the folder's.
        named = os.environ.get("GIT_DIR")
        if named and not opts.get("repo"):
            try:
                same = os.path.samefile(os.path.join(os.getcwd(), named), gitdir)
            except OSError:
                same = False
            if not same:
                raise Stop(f"GIT_DIR names {named}, but this folder belongs to {GITDIR.as_posix()}. "
                           "Run tidy.py without GIT_DIR, with --repo <the checkout's folder>.")
        # Paths from diff-tree run from the top of the working tree, so every git call must too.
        rc, top, _ = git(["rev-parse", "--show-toplevel"])
        if rc == 0 and top:
            REPO = Path(top)
        quiet_ssh()
        if cmd == "inspect":
            result = inspect(bool(opts.get("no_fetch")))
        elif cmd == "mark":
            result = mark(rest[0] if rest else None, bool(opts.get("put_back")))
        elif cmd == "apply":
            if not rest:
                raise Stop(USAGE)
            if not opts.get("no_check") and not opts.get("check"):
                raise Stop('apply needs --check "<cmd>" or --no-check.')
            if opts.get("no_check") and opts.get("check"):
                raise Stop("apply takes --check or --no-check, not both.")
            result = apply(Path(rest[0]).resolve(), opts)
        elif cmd == "cleanup":
            result = cleanup()
        else:
            raise Stop(USAGE)
    except Stop as exc:
        result, code = {"ok": False, "stop": str(exc), **exc.extra, **({"notes": NOTES} if NOTES else {})}, 3
    except Exception as exc:  # noqa: BLE001 -- every failure is reported as one JSON object
        result, code = {"ok": False, "error": str(exc)}, 1
    why = result.get("stop") or result.get("error")
    commits = result.get("commits")
    log_event({
        "tool": "tidy", "cmd": cmd, "repo": REPO.as_posix(), "branch": result.get("branch"),
        "result": ("nothing" if result.get("nothing") else "ok") if result.get("ok")
        else ("stop" if result.get("stop") else "error"),
        "reason": str(why).split("\n")[0][:200] if why else None,
        "before": len(result["before"]) if result.get("before") else None,
        "after": len(result["after"]) if result.get("before") else None,
        "commits": len(commits) if isinstance(commits, list) else commits,
    })
    text = render_text(result) if fmt == "text" else json.dumps(result, indent=2, ensure_ascii=False)
    sys.stdout.write(text + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
