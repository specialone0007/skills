"""Tests for skills/tidy-commits/scripts/tidy.py.

Every test builds its own git repository in a temporary folder, with a bare repository
next to it as the remote, and runs the script as a separate process, the way an agent
does. Standard library only:

    python -m unittest discover -s tests -v

The tests use their own global git config, so the settings of the person running them
(tidy.owner, tidy.log, commit signing, hooks) never reach a test.
"""

from __future__ import annotations

import contextlib
import http.server
import json
import os
import random
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

# Found by searching upward, so the file also works in a repo that keeps its tests deeper.
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "skills" / "tidy-commits").is_dir())
TIDY = ROOT / "skills" / "tidy-commits" / "scripts" / "tidy.py"
GIT = shutil.which("git") or "git"


def git_version() -> tuple[int, ...]:
    text = subprocess.run([GIT, "--version"], capture_output=True, text=True).stdout
    digits = [part for part in text.split()[2].split(".") if part.isdigit()]
    return tuple(int(d) for d in digits[:2])


def has_bash() -> bool:
    if os.name != "nt":
        return bool(shutil.which("bash"))
    exec_path = Path(subprocess.run([GIT, "--exec-path"], capture_output=True, text=True).stdout.strip())
    return any((exec_path.joinpath(*[".."] * up).resolve() / rel).is_file()
               for up in (3, 2) for rel in ("usr/bin/bash.exe", "bin/bash.exe"))


class Sandbox(unittest.TestCase):
    """A work repository and a bare remote in a temporary folder."""

    # Two plans for the files a.txt and b.txt: both in one commit, and one commit each.
    ONE = [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}]
    SPLIT = [{"message": "Add a", "paths": ["a.txt"]}, {"message": "Add b", "paths": ["b.txt"]}]

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="tidy-test-")).resolve()
        self.addCleanup(self._remove, self.tmp)
        config = self.tmp / "gitconfig"
        config.write_text(
            "[user]\n\tname = Test User\n\temail = me@example.com\n"
            "[core]\n\tautocrlf = false\n"
            "[init]\n\tdefaultBranch = main\n"
            "[commit]\n\tgpgsign = false\n"
            "[advice]\n\tdetachedHead = false\n",
            encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        self.repo = self.tmp / "work"
        self.remote = self.tmp / "remote.git"

    @staticmethod
    def _remove(path: Path) -> None:
        for folder, dirs, files in os.walk(path):  # git marks its object files read-only
            for name in dirs + files:
                target = os.path.join(folder, name)
                try:
                    if not os.path.islink(target):  # what a link points at is not the test's
                        os.chmod(target, stat.S_IRWXU)
                except OSError:
                    pass
        shutil.rmtree(path, ignore_errors=True)

    # --- building repositories ---

    def git(self, *args: str, cwd: Path | None = None, check: bool = True) -> str:
        proc = subprocess.run([GIT, *args], cwd=str(cwd or self.repo), env=self.env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if check and proc.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
        return proc.stdout.strip()

    def make_repo(self, remote: bool = True) -> None:
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.tmp)
        if remote:
            self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.tmp)
            self.git("remote", "add", "origin", self.remote.as_posix())

    def write(self, path: str, content: str | bytes | None) -> None:
        target = self.repo / path
        if content is None:
            target.unlink()
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def commit(self, subject: str, files: dict, body: str = "", author: str | None = None) -> str:
        for path, content in files.items():
            self.write(path, content)
        self.git("add", "-A")
        args = ["commit", "-q", "-m", subject + (f"\n\n{body}" if body else "")]
        if author:
            args += ["--author", author]
        self.git(*args)
        return self.head()

    def pushed_base(self) -> str:
        """A repository with one pushed commit; returns its SHA."""
        self.make_repo()
        sha = self.commit("chore: start the project", {"README.md": "start\n"})
        self.git("push", "-q", "origin", "main")
        return sha

    def head(self, rev: str = "HEAD") -> str:
        return self.git("rev-parse", rev)

    def tree(self, rev: str = "HEAD") -> str:
        return self.git("rev-parse", f"{rev}^{{tree}}")

    def subjects(self, rng: str = "origin/main..HEAD") -> list[str]:
        """Oldest first."""
        return [s for s in self.git("log", "--reverse", "--format=%s", rng).split("\n") if s]

    def message(self, rev: str) -> str:
        return self.git("log", "-1", "--format=%B", rev)

    def refs(self, prefix: str) -> list[str]:
        return [r for r in self.git("for-each-ref", "--format=%(refname)", prefix).split("\n") if r]

    def temp_inside(self) -> Path:
        """Make the script put its throwaway checkout inside the test's own folder, so a
        test that cannot have it removed in time leaves nothing in the system's temp folder."""
        folder = self.tmp / "temp"
        folder.mkdir(exist_ok=True)
        for name in ("TMPDIR", "TEMP", "TMP"):
            self.env[name] = str(folder)
        return folder

    def killed_run(self, **fields) -> None:
        """Leave the state file of a run whose process is gone."""
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        state = self.repo / ".git" / "tidy-state.json"
        state.write_text(json.dumps({"pid": dead.pid, "branch": "main", "orig": self.head(), "backup": None,
                                     "index": None, "worktree": None, "new": None, **fields}),
                         encoding="utf-8")

    # --- running the script ---

    def run_tidy(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TIDY), *args], cwd=str(cwd or self.repo), env=self.env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def tidy(self, *args: str, cwd: Path | None = None) -> tuple[int, dict]:
        proc = self.run_tidy(*args, cwd=cwd)
        try:
            return proc.returncode, json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"not JSON (exit {proc.returncode}): {proc.stdout!r} {proc.stderr!r}")

    def inspect(self, *args: str) -> dict:
        code, result = self.tidy("inspect", *args)
        self.assertEqual(code, 0, result)
        return result

    def plan(self, inspected: dict, commits: list[dict], **extra) -> str:
        path = Path(inspected["plan"])
        path.write_text(json.dumps({"base": inspected["base"], "orig": inspected["orig"],
                                    "commits": commits, **extra}), encoding="utf-8")
        return str(path)

    def apply(self, inspected: dict, commits: list[dict], *args: str, **extra) -> tuple[int, dict]:
        return self.tidy("apply", self.plan(inspected, commits, **extra), *(args or ("--no-check",)))

    def assert_stopped(self, outcome: tuple[int, dict], text: str) -> dict:
        code, result = outcome
        self.assertEqual(code, 3, result)
        self.assertIn(text, result["stop"])
        return result


class InspectTests(Sandbox):
    """`inspect` reports the commits the next push would publish, and changes nothing."""

    def test_nothing_to_tidy_when_everything_is_pushed(self) -> None:
        self.pushed_base()
        result = self.inspect()
        self.assertIn("nothing", result)

    def test_a_repository_with_no_commits_has_nothing_to_tidy(self) -> None:
        self.make_repo()
        self.write("a.txt", "a\n")
        self.assertIn("no commits yet", self.inspect()["nothing"])
        self.assert_stopped(self.tidy("mark"), "no commits yet")
        plan = self.tmp / "plan.json"
        plan.write_text(json.dumps({"commits": [{"message": "Add a", "paths": ["a.txt"]}]}), encoding="utf-8")
        self.assert_stopped(self.tidy("apply", str(plan), "--no-check"), "no commits yet")

    def test_lists_only_the_unpushed_commits_oldest_first(self) -> None:
        base = self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        tip = self.commit("fix: change a", {"a.txt": "a\nmore\n"})
        result = self.inspect()
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: add a", "wip", "fix: change a"])
        self.assertEqual(result["base"], base)
        self.assertEqual(result["orig"], tip)
        self.assertEqual({f["path"] for f in result["files"]}, {"a.txt", "b.txt"})
        self.assertTrue(Path(result["diff"]).is_file())
        self.assertTrue(result["plan"].endswith("plan.json"))
        self.assertFalse(result["markable"])  # "wip" is a junk subject

    def test_a_branch_that_was_never_pushed_starts_at_the_pushed_commit(self) -> None:
        base = self.pushed_base()
        self.git("switch", "-q", "-c", "feat/thing")
        self.commit("feat: add a", {"a.txt": "a\n"})
        result = self.inspect()
        self.assertEqual(result["branch"], "feat/thing")
        self.assertEqual(result["base"], base)
        self.assertEqual(len(result["commits"]), 1)

    def test_a_new_repository_without_a_remote_builds_from_nothing(self) -> None:
        self.make_repo(remote=False)
        self.commit("first", {"a.txt": "a\n"})
        self.commit("second", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertEqual(result["base"], "EMPTY")
        code, applied = self.apply(result, [{"message": "Add both files", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), "1")

    def test_reports_untracked_and_uncommitted_files_and_leaves_them_alone(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("feat: add b", {"b.txt": "b\n"})
        self.write("a.txt", "edited but not committed\n")
        self.write("staged.txt", "staged\n")
        self.git("add", "staged.txt")
        self.write("untracked.txt", "untracked\n")
        status_before = self.git("status", "--porcelain")
        result = self.inspect()
        self.assertIn("a.txt", result["uncommitted"])
        self.assertIn("untracked.txt", result["untracked"])
        code, applied = self.apply(result, [{"message": "feat: add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.git("status", "--porcelain"), status_before)
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "edited but not committed\n")
        self.assertEqual((self.repo / "untracked.txt").read_text(encoding="utf-8"), "untracked\n")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "staged.txt")

    def test_stops_on_a_detached_head(self) -> None:
        self.pushed_base()
        self.git("checkout", "-q", "--detach")
        self.assert_stopped(self.tidy("inspect"), "HEAD is detached")

    def test_stops_while_a_merge_is_in_progress(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        (self.repo / ".git" / "MERGE_HEAD").write_text(self.head() + "\n", encoding="utf-8")
        self.assert_stopped(self.tidy("inspect"), "a merge is in progress")

    def test_works_from_a_subfolder(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"sub/a.txt": "a\n"})
        code, result = self.tidy("inspect", cwd=self.repo / "sub")
        self.assertEqual(code, 0, result)
        self.assertEqual([f["path"] for f in result["files"]], ["sub/a.txt"])

    def test_a_long_first_history_is_not_rewritten_as_one_change(self) -> None:
        self.make_repo()
        stream = ""
        for i in range(51):
            subject = f"feat: change {i}"
            stream += (f"commit refs/heads/main\ncommitter Test User <me@example.com> {1700000000 + i} +0000\n"
                       f"data {len(subject)}\n{subject}\nM 100644 inline f{i}.txt\ndata 2\nx\n\n")
        subprocess.run([GIT, "fast-import", "--quiet"], cwd=str(self.repo), env=self.env,
                       input=stream.encode("utf-8"), check=True, capture_output=True)
        self.git("reset", "-q", "--hard")
        self.assert_stopped(self.tidy("inspect"), "brand-new repo's first history")

    def test_a_commit_that_cannot_be_read_is_an_error_not_nothing_to_tidy(self) -> None:
        self.pushed_base()
        lost = self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("feat: add b", {"b.txt": "b\n"})
        stored = self.repo / ".git" / "objects" / lost[:2] / lost[2:]
        os.chmod(stored, stat.S_IRWXU)
        stored.unlink()
        proc = self.run_tidy("inspect", "--no-fetch")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertNotIn("nothing to tidy", proc.stdout)

    def test_inspect_does_not_rewrite_the_index(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        index = self.repo / ".git" / "index"
        later = time.time() + 5
        os.utime(self.repo / "a.txt", (later, later))  # same content, new time: git would refresh
        before = index.read_bytes()
        self.inspect()
        self.assertEqual(index.read_bytes(), before)

    def test_long_lists_of_loose_files_are_cut_at_fifty_and_say_so(self) -> None:
        self.make_repo()
        names = [f"f{i:02}.txt" for i in range(52)]
        self.commit("chore: start the project", {name: "x\n" for name in names})
        self.git("push", "-q", "origin", "main")
        self.commit("feat: add a", {"a.txt": "a\n"})
        for name in names:
            self.write(name, "edited\n")
        for i in range(51):
            self.write(f"loose/{i:02}.txt", "x\n")
        result = self.inspect()
        self.assertEqual((len(result["uncommitted"]), len(result["untracked"])), (50, 50))
        notes = "\n".join(result["notes"])
        self.assertIn("52 tracked files have uncommitted changes", notes)
        self.assertIn("uncommitted lists the first 50 of 52 files", notes)
        self.assertIn("untracked lists the first 50 of 51 untracked files", notes)


class RepositoryShapeTests(Sandbox):
    """Repository shapes beyond one branch in one folder."""

    def test_works_inside_a_linked_worktree(self) -> None:
        self.pushed_base()
        main_tip = self.head()
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "feat/linked", str(linked))
        main_folder, self.repo = self.repo, linked
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        tree = self.tree()
        result = self.inspect()
        self.assertEqual(result["branch"], "feat/linked")
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add a and b"])
        self.assertEqual(self.tree(), tree)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=main_folder), main_tip)
        self.assertEqual(self.git("status", "--porcelain", cwd=main_folder), "")

    def test_an_unpushed_merge_of_the_main_branch_is_kept(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/long")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", "feat/long")
        self.git("switch", "-q", "main")
        self.commit("chore: main moves on", {"m.txt": "m\n"})
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "feat/long")
        self.git("merge", "-q", "--no-ff", "-m", "Merge main into feat/long", "origin/main")
        merge = self.head()
        self.commit("feat: add b", {"b.txt": "b\n"})
        self.commit("wip", {"c.txt": "c\n"})
        result = self.inspect()
        self.assertEqual(result["base"], merge)
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: add b", "wip"])
        code, applied = self.apply(result, [{"message": "feat: add b and c", "paths": ["b.txt", "c.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.head("HEAD~1"), merge)

    def test_links_and_file_modes_come_through_unchanged(self) -> None:
        self.pushed_base()
        self.commit("Add a script", {"run.sh": "#!/bin/sh\necho hi\n"})
        self.git("update-index", "--chmod=+x", "run.sh")
        self.git("commit", "-q", "-m", "Make it runnable")
        blob = self.git("hash-object", "-w", "run.sh")
        self.git("update-index", "--add", "--cacheinfo", f"120000,{blob},link")
        self.git("commit", "-q", "-m", "Add a link")
        before = self.git("ls-tree", "-r", "HEAD")
        self.assertIn("100755", before)
        self.assertIn("120000", before)
        result = self.inspect()
        code, applied = self.apply(result, [{"message": "Add a script and a link", "paths": ["run.sh", "link"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.git("ls-tree", "-r", "HEAD"), before)
        self.assertEqual(self.subjects(), ["Add a script and a link"])

    @unittest.skipUnless(has_bash(), "per-commit checks run in bash")
    def test_a_worktree_whose_folder_is_away_stays_registered(self) -> None:
        self.pushed_base()
        away = self.tmp / "away"
        self.git("worktree", "add", "-q", "-b", "feat/away", str(away))
        shutil.move(str(away), str(self.tmp / "unplugged"))  # a drive that is not plugged in
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        code, applied = self.apply(self.inspect(), [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}],
                                   "--check", "true")
        self.assertEqual(code, 0, applied)
        self.assertTrue((self.repo / ".git" / "worktrees" / "away").is_dir())
        shutil.move(str(self.tmp / "unplugged"), str(away))
        self.assertEqual(self.git("status", "--porcelain", cwd=away), "")

    def test_a_commit_the_project_above_records_is_not_regrouped(self) -> None:
        self.pushed_base()
        top = self.repo
        lib = self.tmp / "lib.git"
        self.git("clone", "-q", "--bare", self.remote.as_uri(), str(lib), cwd=self.tmp)
        self.git("-c", "protocol.file.allow=always", "submodule", "--quiet", "add", lib.as_uri(), "lib")
        self.git("commit", "-q", "-m", "Add the library")
        self.repo = top / "lib"
        self.git("switch", "-q", "-c", "feat/in-lib")
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        self.git("add", "lib", cwd=top)  # the project above now records the newest commit here
        stopped = self.assert_stopped(self.tidy("inspect"), "this repository is a submodule")
        self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)
        self.assertEqual(self.head(), tip)

    def test_a_cherry_pick_of_several_commits_stopped_between_two_is_seen(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "src")
        picks = [self.commit("feat: s1", {"s1.txt": "1\n"}), self.commit("feat: s2", {"README.md": "by s2\n"}),
                 self.commit("feat: s3", {"s3.txt": "3\n"})]
        self.git("switch", "-q", "main")
        self.commit("feat: mine", {"README.md": "by main\n"})
        self.git("branch", "-q", "-D", "src")
        self.git("cherry-pick", *picks, check=False)  # stops on the second one
        self.write("README.md", "resolved\n")
        self.git("add", "README.md")
        self.git("-c", "core.editor=true", "commit", "-q", "--no-edit")
        # The pick that stopped is committed, and one more is still waiting.
        self.assertFalse((self.repo / ".git" / "CHERRY_PICK_HEAD").exists())
        self.assert_stopped(self.tidy("inspect"), "cherry-pick or revert of several commits is in progress")

    @unittest.skipIf(git_version() < (2, 45), "reftable needs git 2.45")
    def test_a_cherry_pick_in_progress_is_seen_where_refs_are_kept_in_reftable(self) -> None:
        self.git("init", "-q", "-b", "main", "--ref-format=reftable", str(self.repo), cwd=self.tmp)
        self.commit("chore: start", {"f.txt": "1\n"})
        self.git("switch", "-q", "-c", "other")
        self.commit("feat: two", {"f.txt": "2\n"})
        self.git("switch", "-q", "main")
        self.commit("feat: three", {"f.txt": "3\n"})
        self.git("cherry-pick", "other", check=False)
        self.assert_stopped(self.tidy("inspect"), "cherry-pick is in progress")


class ApplyTests(Sandbox):
    """`apply` turns a plan into new commits that end on the same files, and leaves a way back."""

    def three_commits(self) -> tuple[str, str]:
        base = self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        self.commit("fix typo", {"a.txt": "a\nfixed\n"})
        tip = self.commit("docs: explain", {"docs/guide.md": "guide\n"})
        return base, tip

    def test_regroups_keeps_the_content_and_leaves_an_undo(self) -> None:
        base, tip = self.three_commits()
        tree = self.tree()
        result = self.inspect()
        code, applied = self.apply(result, [
            {"message": "feat: add a and b\n\nBoth are needed together.", "paths": ["a.txt", "b.txt"]},
            {"message": "docs: explain the files", "paths": ["docs/guide.md"]},
        ])
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["before"]), 4)
        self.assertEqual(self.subjects(), ["feat: add a and b", "docs: explain the files"])
        self.assertEqual(self.tree(), tree)
        self.assertNotEqual(self.head(), tip)
        self.assertIn("Both are needed together.", self.message("HEAD~1"))
        # The pushed commit is still the parent of the first new one.
        self.assertEqual(self.head("HEAD~2"), base)
        self.assertEqual(self.head("origin/main"), base)
        # The marker and the backup.
        self.assertEqual(self.head("refs/tidied/main"), self.head())
        self.assertEqual(self.head(applied["backup"]), tip)
        # The undo command puts the old commits back.
        self.git(*applied["restore"].split()[1:])
        self.assertEqual(self.head(), tip)

    def test_splits_one_file_by_hunks(self) -> None:
        self.make_repo()
        lines = [f"line {n}\n" for n in range(1, 31)]
        self.commit("chore: start", {"big.txt": "".join(lines)})
        self.git("push", "-q", "origin", "main")
        lines[1] = "line 2 changed\n"
        self.commit("change the top", {"big.txt": "".join(lines)})
        lines[27] = "line 28 changed\n"
        self.commit("change the bottom", {"big.txt": "".join(lines), "new.txt": "new\n"})
        result = self.inspect()
        big = next(f for f in result["files"] if f["path"] == "big.txt")
        self.assertEqual(big["hunks"], 2)
        self.assertEqual(big["hunkAt"], [1, 25])  # hunk 1 and hunk 2, by the line each starts at
        self.assertNotIn("hunkAt", next(f for f in result["files"] if f["path"] == "new.txt"))
        code, applied = self.apply(result, [
            {"message": "fix: change the top", "hunks": {"big.txt": [1]}},
            {"message": "feat: change the bottom and add new", "paths": ["big.txt", "new.txt"]},
        ])
        self.assertEqual(code, 0, applied)
        first = self.git("show", "HEAD~1:big.txt")
        self.assertIn("line 2 changed", first)
        self.assertNotIn("line 28 changed", first)
        self.assertIn("line 28 changed", self.git("show", "HEAD:big.txt"))

    def test_refuses_a_plan_that_does_not_cover_the_change_exactly(self) -> None:
        _, tip = self.three_commits()
        result = self.inspect()
        everything = ["a.txt", "b.txt", "docs/guide.md"]
        cases = [
            ("no commit takes it", [{"message": "feat: a", "paths": ["a.txt", "b.txt"]}]),
            ("does not change", [{"message": "feat: a", "paths": everything + ["README.md"]}]),
            ("taken whole by two commits", [{"message": "feat: a", "paths": everything},
                                            {"message": "feat: b", "paths": ["a.txt"]}]),
            ('commit 1 lists a.txt twice in "paths"', [{"message": "feat: a", "paths": everything + ["a.txt"]}]),
            ("a later commit must take the rest", [{"message": "feat: a", "paths": everything,
                                                    "hunks": {"a.txt": [1]}}]),
            ("has no hunk 9", [{"message": "feat: a", "hunks": {"a.txt": [9]}},
                               {"message": "feat: b", "paths": everything}]),
            ("has no message", [{"message": "  ", "paths": everything}]),
            ("has no commits", []),
        ]
        for text, commits in cases:
            with self.subTest(text):
                self.assert_stopped(self.apply(result, commits), text)
                self.assertEqual(self.head(), tip)
        self.assertEqual(self.refs("refs/tidy-backup/"), [])

    def test_refuses_a_plan_made_before_the_branch_moved(self) -> None:
        self.three_commits()
        result = self.inspect()
        path = self.plan(result, [{"message": "feat: all", "paths": ["a.txt", "b.txt", "docs/guide.md"]}])
        self.commit("feat: one more", {"c.txt": "c\n"})
        self.assert_stopped(self.tidy("apply", path, "--no-check"), "the branch moved since inspect")

    def test_refuses_junk_and_autosquash_subjects_in_the_plan(self) -> None:
        _, tip = self.three_commits()
        result = self.inspect()
        everything = ["a.txt", "b.txt", "docs/guide.md"]
        for message, text in (("wip", "junk subject"), ("fix: typo", "junk subject"),
                              ("fixup! feat: add a", "autosquash marker")):
            with self.subTest(message):
                self.assert_stopped(self.apply(result, [{"message": message, "paths": everything}]), text)
                self.assertEqual(self.head(), tip)

    def test_keeps_binary_files_line_endings_and_odd_file_names(self) -> None:
        self.pushed_base()
        blob = bytes(range(256)) * 4
        self.commit("add data", {"data.bin": blob, "dos.txt": b"one\r\ntwo\r\n"})
        self.commit("add more", {"dir with space/ünï code.txt": "text\n", "data.bin": blob + b"\x00\x01"})
        self.commit("remove readme", {"README.md": None})
        tree = self.tree()
        result = self.inspect()
        paths = [f["path"] for f in result["files"]]
        self.assertIn("dir with space/ünï code.txt", paths)
        self.assert_stopped(self.apply(result, [{"message": "part", "hunks": {"data.bin": [1]}},
                                                {"message": "rest", "paths": paths}]),
                            "binary and cannot be split")
        code, applied = self.apply(result, [{"message": "Add the data files", "paths": paths}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.tree(), tree)
        self.assertEqual(self.git("rev-list", "--count", "origin/main..HEAD"), "1")

    def test_a_moved_file_must_stay_in_one_commit(self) -> None:
        self.make_repo()
        self.commit("chore: start", {"old.txt": "".join(f"line {n}\n" for n in range(20))})
        self.git("push", "-q", "origin", "main")
        self.git("mv", "old.txt", "new.txt")
        self.git("commit", "-q", "-m", "move the file")
        self.commit("add other", {"other.txt": "other\n"})
        result = self.inspect()
        self.assert_stopped(self.apply(result, [{"message": "Remove old", "paths": ["old.txt"]},
                                                {"message": "Add new", "paths": ["new.txt", "other.txt"]}]),
                            "old.txt was renamed to new.txt")
        code, applied = self.apply(result, [{"message": "Move the file", "paths": ["old.txt", "new.txt"]},
                                            {"message": "Add other", "paths": ["other.txt"]}])
        self.assertEqual(code, 0, applied)

    @unittest.skipUnless(git_version() >= (2, 36), "git hook run needs git 2.36")
    def test_runs_the_repositorys_commit_msg_hook(self) -> None:
        _, tip = self.three_commits()
        hook = self.repo / ".git" / "hooks" / "commit-msg"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_bytes(b'#!/bin/sh\nif grep -q FORBIDDEN "$1"; then echo "no FORBIDDEN word" >&2; exit 1; fi\n')
        hook.chmod(0o755)
        result = self.inspect()
        everything = ["a.txt", "b.txt", "docs/guide.md"]
        self.assert_stopped(self.apply(result, [{"message": "feat: a FORBIDDEN thing", "paths": everything}]),
                            "commit-msg hook rejected")
        self.assertEqual(self.head(), tip)
        code, applied = self.apply(result, [{"message": "feat: an allowed thing", "paths": everything}])
        self.assertEqual(code, 0, applied)

    def test_the_undo_command_is_safe_to_paste_for_any_branch_name(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/it's;new")
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        code, applied = self.apply(self.inspect(), [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        words = shlex.split(applied["restore"])  # as a shell would read it
        self.assertEqual(words, ["git", "update-ref", "refs/heads/feat/it's;new", applied["backup"], self.head()])
        self.git(*words[1:])
        self.assertEqual(self.head(), tip)

    def test_the_undo_command_refuses_once_commits_were_added_after_the_tidy(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        code, applied = self.apply(self.inspect(), self.ONE)
        self.assertEqual(code, 0, applied)
        later = self.commit("Add c", {"c.txt": "c\n"})  # work done after the tidy
        undo = subprocess.run([GIT, *shlex.split(applied["restore"])[1:]], cwd=str(self.repo), env=self.env,
                              capture_output=True, text=True)
        self.assertNotEqual(undo.returncode, 0, undo)
        self.assertEqual(self.head(), later)

    def dated(self, when: str, subject: str, files: dict, author: str | None = None) -> None:
        self.env["GIT_AUTHOR_DATE"] = when
        try:
            self.commit(subject, files, author=author)
        finally:
            del self.env["GIT_AUTHOR_DATE"]

    def test_new_commits_keep_the_author_and_the_newest_date_of_what_they_hold(self) -> None:
        self.pushed_base()
        old = "Old Name <me@example.com>"
        self.dated("1700000000 +0200", "feat: add a", {"a.txt": "a\n"}, old)
        self.dated("1700000500 +0200", "wip", {"b.txt": "b\n"}, old)
        self.dated("1700000900 +0200", "fix typo", {"a.txt": "a\nfixed\n"}, old)
        self.dated("1700000300 +0200", "docs: explain", {"docs/guide.md": "guide\n"}, old)
        code, applied = self.apply(self.inspect(), [
            {"message": "feat: add a", "paths": ["a.txt"]},
            {"message": "feat: add b, with its guide", "paths": ["b.txt", "docs/guide.md"]},
        ])
        self.assertEqual(code, 0, applied)
        shown = self.git("log", "--reverse", "--date=raw", "--format=%an|%ae|%ad|%cn", "origin/main..HEAD")
        self.assertEqual(shown.split("\n"), ["Old Name|me@example.com|1700000900 +0200|Test User",
                                             "Old Name|me@example.com|1700000500 +0200|Test User"])
        self.assertFalse(any("more than one author" in note for note in applied["notes"]), applied)

    def test_a_date_from_the_first_seconds_of_1970_is_kept_too(self) -> None:
        # git reads a short number as a date only behind an `@`.
        self.pushed_base()
        self.dated("@5 +0000", "Add a", {"a.txt": "a\n"})
        self.dated("@6 +0000", "wip", {"b.txt": "b\n"})
        code, applied = self.apply(self.inspect(), self.ONE)
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.git("log", "-1", "--date=raw", "--format=%ad"), "6 +0000")

    def test_any_other_failure_to_make_the_backup_ref_is_reported_as_git_says_it(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.git("update-ref", "refs/tidy-backup/main", tip)  # a ref where the folder would be
        code, applied = self.apply(result, self.ONE)
        self.assertEqual(code, 1, applied)
        self.assertIn("refs/tidy-backup/main", applied["error"])
        self.assertNotIn("same moment", applied["error"])
        self.assertEqual(self.head(), tip)

    def test_commits_under_two_names_become_commits_under_the_current_one_with_a_note(self) -> None:
        self.pushed_base()
        self.dated("1700000000 +0200", "Add a", {"a.txt": "a\n"}, "Old Name <me@example.com>")
        self.dated("1700000500 +0200", "wip", {"b.txt": "b\n"})
        code, applied = self.apply(self.inspect(), self.ONE)
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.git("log", "-1", "--date=raw", "--format=%an|%ad"), "Test User|1700000500 +0200")
        self.assertTrue(any("more than one author name" in note for note in applied["notes"]), applied)

    def test_git_failing_to_lock_the_backup_ref_is_a_stop_not_an_error(self) -> None:
        # What a run sees when others start at the same moment and hold the lock.
        self.pushed_base()
        if self.git("config", "--get", "extensions.refStorage", check=False) not in ("", "files"):
            self.skipTest("the lock files are those of git's files ref storage")
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        folder = self.repo / ".git" / "refs" / "tidy-backup" / "main"
        folder.mkdir(parents=True)
        now = int(time.time())
        for n in range(30):
            (folder / f"{now + n}.lock").write_text("", encoding="utf-8")
        outcome = self.apply(result, self.ONE)
        stopped = self.assert_stopped(outcome, "started here at the same moment")
        self.assertIn(".lock", stopped["stop"])  # git's own words are passed on
        self.assertIn("Run it again.", stopped.get("next", ""))
        self.assertEqual(self.head(), tip)
        self.assertFalse((self.repo / ".git" / "tidy-state.json").exists())

    def test_two_runs_in_one_second_keep_both_undos(self) -> None:
        base = self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        now = int(time.time())
        taken = [f"refs/tidy-backup/main/{now + n}" for n in range(120)]  # as if runs had just made them
        subprocess.run([GIT, "update-ref", "--stdin"], cwd=str(self.repo), env=self.env, check=True,
                       input="".join(f"create {ref} {base}\n" for ref in taken).encode("ascii"))
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertNotIn(applied["backup"], taken)
        self.assertEqual(self.head(applied["backup"]), tip)
        kept = dict(line.split() for line in self.git(
            "for-each-ref", "--format=%(refname) %(objectname)", "refs/tidy-backup/main/").split("\n"))
        self.assertEqual(kept, {**{ref: base for ref in taken}, applied["backup"]: tip})

    def test_a_marker_that_cannot_be_written_is_a_note_and_the_undo_is_still_given(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        lock = self.repo / ".git" / "refs" / "tidied" / "main.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("", encoding="utf-8")
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add a and b"])
        self.assertTrue(any("could not be written" in note and "tidy.py mark" in note for note in applied["notes"]),
                        applied)
        self.assertEqual(self.head(applied["backup"]), tip)
        self.assertIn(applied["backup"], applied["restore"])


class PlanTests(Sandbox):
    """What a plan may say: every changed file in one commit, and no commit left empty."""

    def test_a_commit_that_takes_no_files_is_refused(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        for empty in ({"message": "Nothing"}, {"message": "Nothing", "paths": [], "hunks": {"a.txt": []}}):
            with self.subTest(empty):
                self.assert_stopped(self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]},
                                                        empty]), "commit 2 takes no files")
        self.assertEqual(self.head(), tip)

    def test_a_commit_left_with_nothing_to_change_is_refused(self) -> None:
        self.make_repo()
        lines = [f"line {n}\n" for n in range(1, 31)]
        self.commit("Start", {"big.txt": "".join(lines)})
        self.git("push", "-q", "origin", "main")
        lines[1] = "line 2 changed\n"
        self.commit("Change the top", {"big.txt": "".join(lines)})
        lines[27] = "line 28 changed\n"
        tip = self.commit("wip", {"big.txt": "".join(lines)})
        result = self.inspect()
        self.assert_stopped(self.apply(result, [{"message": "Change both ends", "hunks": {"big.txt": [1, 2]}},
                                                {"message": "The rest", "paths": ["big.txt"]}]),
                            "commit 2 changes nothing")
        self.assertEqual(self.head(), tip)

    def test_a_commit_and_its_revert_still_become_one_commit(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.git("revert", "--no-edit", "HEAD")
        result = self.inspect()
        self.assertEqual(result["files"], [])
        code, applied = self.apply(result, [{"message": "Try a, then take it out again"}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Try a, then take it out again"])

    def test_a_file_that_became_a_folder_keeps_its_own_hunks(self) -> None:
        self.make_repo()
        self.commit("Start", {"thing": "one\ntwo\n", "README.md": "start\n"})
        self.git("push", "-q", "origin", "main")
        self.commit("Make thing a folder", {"thing": None})
        self.commit("wip", {"thing/inner.txt": "inside\n", "thing/more.txt": "more\n"})
        tree = self.tree()
        result = self.inspect()
        self.assertEqual({f["path"]: f["hunks"] for f in result["files"]},
                         {"thing": 1, "thing/inner.txt": 1, "thing/more.txt": 1})
        code, applied = self.apply(result, [{"message": "Make thing a folder",
                                             "paths": ["thing", "thing/inner.txt", "thing/more.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.tree(), tree)

    def test_a_plan_saved_with_a_byte_order_mark_is_read(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        plan = Path(self.plan(self.inspect(), [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}]))
        plan.write_bytes(b"\xef\xbb\xbf" + plan.read_bytes())  # as some Windows editors save it
        code, applied = self.tidy("apply", str(plan), "--no-check")
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add a and b"])

    def test_a_file_that_became_a_folder_goes_in_one_commit(self) -> None:
        self.make_repo()
        self.commit("chore: start the project", {"config": "old\n"})
        self.git("push", "-q", "origin", "main")
        self.write("config", None)
        tip = self.commit("wip", {"config/a.txt": "a\n", "config/b.txt": "b\n", "z.txt": "z\n"})
        result = self.inspect()
        outcome = self.apply(result, [{"message": "Drop the old file", "paths": ["config"]},
                                      {"message": "Add z", "paths": ["z.txt"]},
                                      {"message": "Add the folder", "paths": ["config/a.txt", "config/b.txt"]}])
        stopped = self.assert_stopped(outcome, "config and everything under it belong in one commit")
        self.assertIn("config in commit 1 and config/a.txt in commit 3", stopped["stop"])
        self.assertEqual(self.head(), tip)
        code, applied = self.apply(result, [{"message": "Add z", "paths": ["z.txt"]},
                                            {"message": "Turn config into a folder",
                                             "paths": ["config", "config/a.txt", "config/b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add z", "Turn config into a folder"])
        self.assertEqual(self.tree(), self.tree(tip))

    def test_empty_files_are_never_taken_for_a_move(self) -> None:
        self.make_repo()
        self.commit("chore: start", {"old/__init__.py": "", "keep.txt": "keep\n"})
        self.git("push", "-q", "origin", "main")
        self.commit("Remove the old package", {"old/__init__.py": None})
        self.commit("Add the new package", {"new/__init__.py": ""})
        result = self.inspect()
        code, applied = self.apply(result, [{"message": "Remove the old package", "paths": ["old/__init__.py"]},
                                            {"message": "Add the new package", "paths": ["new/__init__.py"]}])
        self.assertEqual(code, 0, applied)

    def test_the_plan_can_say_two_files_are_not_a_move(self) -> None:
        self.make_repo()
        text = "".join(f"line {n}\n" for n in range(20))
        self.commit("chore: start", {"notice.txt": text})
        self.git("push", "-q", "origin", "main")
        self.commit("Remove the notice", {"notice.txt": None})
        self.commit("Add a fixture", {"tests/fixture.txt": text})
        result = self.inspect()
        split = [{"message": "Remove the notice", "paths": ["notice.txt"]},
                 {"message": "Add a fixture", "paths": ["tests/fixture.txt"]}]
        stopped = self.assert_stopped(self.apply(result, split), "notice.txt was renamed to tests/fixture.txt")
        self.assertIn("notRenames", stopped["next"])
        self.assert_stopped(self.apply(result, split, notRenames=["notice.txt"]),
                            '"notRenames" must be a list of [old path, new path] pairs')
        code, applied = self.apply(result, split, notRenames=[["notice.txt", "tests/fixture.txt"]])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Remove the notice", "Add a fixture"])

    def test_a_file_that_became_a_link_is_never_split(self) -> None:
        self.make_repo()
        self.commit("Start", {"thing": "one\ntwo\n", "target.txt": "target\n"})
        self.git("push", "-q", "origin", "main")
        proc = subprocess.run([GIT, "hash-object", "-w", "--stdin"], cwd=str(self.repo), env=self.env,
                              input=b"target.txt", capture_output=True, check=True)
        blob = proc.stdout.decode("ascii").strip()
        self.git("update-index", "--cacheinfo", f"120000,{blob},thing")
        self.git("commit", "-q", "-m", "Make thing a link")
        self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},other.txt")
        self.git("commit", "-q", "-m", "wip")
        tree = self.tree()
        result = self.inspect()
        self.assertEqual(next(f["hunks"] for f in result["files"] if f["path"] == "thing"), 0)
        self.assert_stopped(self.apply(result, [{"message": "Half of thing", "hunks": {"thing": [1]}},
                                                {"message": "The rest", "paths": ["thing", "other.txt"]}]),
                            "thing changed its type")
        code, applied = self.apply(result, [{"message": "Make thing a link", "paths": ["thing", "other.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.tree(), tree)

    def test_a_file_name_that_reads_as_a_pattern_takes_only_itself(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"[a].txt": "brackets\n"})
        code, applied = self.apply(self.inspect(), [{"message": "Add the bracket file", "paths": ["[a].txt"]},
                                                    {"message": "Add a", "paths": ["a.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD~1"), "[a].txt")
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD"), "a.txt")


class HunkTests(Sandbox):
    """A hunk taken alone lands on the lines it was cut from, also in a file that repeats
    itself, where a few lines further down look just the same."""

    BASE = ["header"] + list("abcdefghij") * 10 + ["footer"]  # the same ten lines, ten times
    ADDED = [f"new {i}" for i in range(12)]
    WORDS = ["alpha", "beta", "", "}", "  return x;", "gamma", "{", "\tdelta", "x = 1", "x = 1 "]

    def three_hunks(self) -> dict:
        self.make_repo()
        self.commit("chore: start the project", {"list.txt": "\n".join(self.BASE) + "\n"})
        self.git("push", "-q", "origin", "main")
        new = list(self.BASE)
        new[75], new[35] = "E, late", "E, early"
        new[1:1] = self.ADDED
        self.commit("wip", {"list.txt": "\n".join(new) + "\n"})
        result = self.inspect()
        self.assertEqual([(f["path"], f["hunks"]) for f in result["files"]], [("list.txt", 3)])
        return result

    def lines_at(self, rev: str) -> list[str]:
        return self.git("show", f"{rev}:list.txt").split("\n")

    @staticmethod
    def hunks_of(diff: str) -> list[tuple[int, int, list[str], list[str]]]:
        """(first old line, old line count, old lines, new lines) of each hunk of a one-file diff."""
        found: list[tuple[int, int, list[str], list[str]]] = []
        for row in diff.split("\n")[:-1]:
            head = re.match(r"@@ -(\d+)(?:,(\d+))? \+", row)
            if head:
                found.append((int(head.group(1)), int(head.group(2) or 1), [], []))
            elif found:
                if row[:1] in (" ", "-"):
                    found[-1][2].append(row[1:])
                if row[:1] in (" ", "+"):
                    found[-1][3].append(row[1:])
        return found

    def with_hunks(self, base: list[str], hunks: list, chosen: list[int]) -> str:
        rows = list(base)
        for number in sorted(chosen, reverse=True):
            start, length, old, new = hunks[number - 1]
            at = start - 1 if length else start
            self.assertEqual(rows[at:at + len(old)], old, "the test read the diff wrongly")
            rows[at:at + len(old)] = new
        return "".join(row + "\n" for row in rows)

    def content(self, rev: str) -> str:
        shown = subprocess.run([GIT, "show", f"{rev}:f.txt"], cwd=str(self.repo), env=self.env, capture_output=True)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        return shown.stdout.decode("utf-8")

    def test_hunks_taken_out_of_order_land_where_they_were_cut(self) -> None:
        result = self.three_hunks()
        code, applied = self.apply(result, [{"message": "Change the late item", "hunks": {"list.txt": [3]}},
                                            {"message": "Add the new items", "hunks": {"list.txt": [1]}},
                                            {"message": "Change the early item", "paths": ["list.txt"]}])
        self.assertEqual(code, 0, applied)
        first = list(self.BASE)
        first[75] = "E, late"
        self.assertEqual(self.lines_at("HEAD~2"), first)
        second = list(first)
        second[1:1] = self.ADDED
        self.assertEqual(self.lines_at("HEAD~1"), second)

    def test_hunks_taken_in_order_land_where_they_were_cut(self) -> None:
        result = self.three_hunks()
        code, applied = self.apply(result, [{"message": "Add the new items", "hunks": {"list.txt": [1]}},
                                            {"message": "Change the late item", "hunks": {"list.txt": [3]}},
                                            {"message": "Change the early item", "paths": ["list.txt"]}])
        self.assertEqual(code, 0, applied)
        first = list(self.BASE)
        first[1:1] = self.ADDED
        self.assertEqual(self.lines_at("HEAD~2"), first)
        second = list(first)
        second[87] = "E, late"
        self.assertEqual(self.lines_at("HEAD~1"), second)

    def test_a_hunk_taken_by_two_commits_is_refused(self) -> None:
        result = self.three_hunks()
        outcome = self.apply(result, [{"message": "Add the new items", "hunks": {"list.txt": [1]}},
                                      {"message": "Add them again", "hunks": {"list.txt": [1, 2]}},
                                      {"message": "The rest", "paths": ["list.txt"]}])
        self.assert_stopped(outcome, "hunk 1 of list.txt is taken by two commits (1 and 2)")

    def test_diff_options_in_the_environment_do_not_move_a_hunk(self) -> None:
        self.env["GIT_DIFF_OPTS"] = "-u0"  # no lines around a hunk to place it by
        result = self.three_hunks()
        code, applied = self.apply(result, [{"message": "Add the new items", "hunks": {"list.txt": [1]}},
                                            {"message": "Change both items", "paths": ["list.txt"]}])
        self.assertEqual(code, 0, applied)
        first = list(self.BASE)
        first[1:1] = self.ADDED
        self.assertEqual(self.lines_at("HEAD~1"), first)

    def test_every_new_commit_holds_exactly_the_hunks_it_was_given(self) -> None:
        rng = random.Random(20261213)
        proved = 0
        for i in range(8):
            self.repo, self.remote = self.tmp / f"work{i}", self.tmp / f"remote{i}.git"
            self.make_repo()
            base = [rng.choice(self.WORDS) for _ in range(rng.randint(20, 60))]
            self.commit("chore: start the project", {"f.txt": "".join(row + "\n" for row in base)})
            self.git("push", "-q", "origin", "main")
            rows = list(base)
            for k in range(rng.randint(1, 3)):
                for _ in range(rng.randint(2, 6)):
                    at = rng.randint(0, len(rows))
                    fresh = [rng.choice(self.WORDS) for _ in range(rng.randint(1, 4))]
                    rows[at:at + rng.choice((0, 0, 1, 2, 3))] = rng.choice((fresh, fresh, []))
                self.commit(f"wip {k}", {"f.txt": "".join(row + "\n" for row in rows)})
            code, result = self.tidy("inspect")
            count = next((f["hunks"] for f in result.get("files", []) if f["path"] == "f.txt"), 0)
            if code != 0 or count < 2:
                continue  # the edits undid each other, or all landed in one hunk
            hunks = self.hunks_of(Path(result["diff"]).read_bytes().decode("utf-8"))
            self.assertEqual(len(hunks), count)
            numbers = list(range(1, count + 1))
            rng.shuffle(numbers)
            first = rng.randint(1, count - 1)
            second = rng.randint(first, count - 1)
            groups = [numbers[:first]] + ([numbers[first:second]] if second > first else [])
            plan = [{"message": f"Take part {n + 1}", "hunks": {"f.txt": group}} for n, group in enumerate(groups)]
            code, applied = self.apply(result, plan + [{"message": "Take the rest", "paths": ["f.txt"]}])
            self.assertEqual(code, 0, (i, groups, applied))
            made = self.git("rev-list", "--reverse", "origin/main..HEAD").split("\n")
            self.assertEqual(len(made), len(groups) + 1)
            taken: list[int] = []
            for sha, group in zip(made, groups):
                taken += group
                self.assertEqual(self.content(sha), self.with_hunks(base, hunks, taken), (i, groups))
            self.assertEqual(self.content(made[-1]), "".join(row + "\n" for row in rows))
            proved += 1
        self.assertGreaterEqual(proved, 4, "too few splits to prove anything")


class RebuildGuardTests(Sandbox):
    """The last lines of defence: the branch moves only if it still is where the run found
    it, and only to commits that end on exactly the same files."""

    def two(self) -> str:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        return self.commit("wip", {"b.txt": "b\n"})

    def hook(self, script: str) -> None:
        path = self.repo / ".git" / "hooks" / "commit-msg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"#!/bin/sh\n{script}\n".encode("utf-8"))
        path.chmod(0o755)

    def assert_nothing_left(self) -> None:
        self.assertEqual(self.refs("refs/tidy-backup/"), [])
        self.assertEqual(self.refs("refs/tidied/"), [])
        self.assertFalse((self.repo / ".git" / "tidy-state.json").exists())

    @unittest.skipUnless(has_bash(), "per-commit checks run in bash")
    def test_a_branch_that_moves_during_the_run_is_left_where_it_went(self) -> None:
        self.two()
        moved = self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "Something else moved the branch")
        outcome = self.apply(self.inspect(), self.ONE, "--check", f"git update-ref refs/heads/main {moved}")
        self.assert_stopped(outcome, "main moved during the run")
        self.assertEqual(self.head(), moved)
        self.assert_nothing_left()

    @unittest.skipIf(git_version() < (2, 36), "git hook run needs git 2.36")
    def test_new_commits_that_do_not_end_on_the_same_files_are_thrown_away(self) -> None:
        tip = self.two()
        blob = self.git("hash-object", "-w", "README.md")
        # Stands in for anything that changes the files while the commits are built: this
        # hook slips one more file into the index they are built in.
        self.hook('GIT_INDEX_FILE="$(git rev-parse --absolute-git-dir)/tidy/index" '
                  f"git update-index --add --cacheinfo 100644,{blob},slipped-in.txt")
        proc = self.run_tidy("apply", self.plan(self.inspect(), self.SPLIT), "--no-check")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("content check failed", proc.stdout + proc.stderr)
        self.assertEqual(self.head(), tip)
        self.assert_nothing_left()

    @unittest.skipIf(git_version() < (2, 36), "git hook run needs git 2.36")
    def test_the_commit_msg_hook_sees_every_new_message(self) -> None:
        tip = self.two()
        self.hook('cat "$1" >> "$(git rev-parse --absolute-git-dir)/seen-messages"\n'
                  'if grep -q FORBIDDEN "$1"; then echo "no FORBIDDEN word" >&2; exit 1; fi')
        outcome = self.apply(self.inspect(), [{"message": "Add a", "paths": ["a.txt"]},
                                              {"message": "Add a FORBIDDEN b", "paths": ["b.txt"]}])
        self.assert_stopped(outcome, "commit-msg hook rejected commit 2")
        self.assertEqual(self.head(), tip)
        seen = (self.repo / ".git" / "seen-messages").read_text(encoding="utf-8")
        self.assertEqual(seen.split("\n")[:2], ["Add a", "Add a FORBIDDEN b"])


class ApplyLooksAgainTests(Sandbox):
    """`apply` asks the remote again, so a push made after `inspect` is seen."""

    def two(self) -> tuple[dict, str]:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        return self.inspect(), tip

    def test_apply_sees_a_push_made_from_another_clone(self) -> None:
        result, tip = self.two()
        # By address, as another clone that holds these commits would: no tracking ref moves here.
        self.git("push", "-q", self.remote.as_uri(), "HEAD:refs/heads/feat/elsewhere")
        self.assertNotIn("refs/remotes/origin/feat/elsewhere", self.refs("refs/remotes/"))
        code, applied = self.apply(result, self.ONE)
        self.assertEqual(code, 0, applied)
        self.assertIn("nothing to tidy", applied["nothing"])
        self.assertEqual(self.head(), tip)

    def test_a_remote_that_cannot_be_reached_is_a_note_for_apply_too(self) -> None:
        result, _ = self.two()
        self.git("remote", "set-url", "origin", (self.tmp / "missing.git").as_posix())
        code, applied = self.apply(result, self.ONE)
        self.assertEqual(code, 0, applied)
        self.assertTrue(any("fetching origin failed" in note for note in applied["notes"]), applied)
        self.assertEqual(self.subjects(), ["Add a and b"])

    def test_a_remote_that_did_not_answer_is_not_asked_a_second_time(self) -> None:
        result, _ = self.two()
        tools = self.tmp / "tools"
        tools.mkdir()
        said = self.tmp / "ssh-calls.txt"
        ssh = tools / "ssh"
        ssh.write_bytes(f'#!/bin/sh\necho called >> "{said.as_posix()}"\nexit 1\n'.encode("utf-8"))
        ssh.chmod(0o755)
        self.env["PATH"] = f"{tools}{os.pathsep}{self.env['PATH']}"
        self.git("remote", "set-url", "origin", "ssh://git@127.0.0.1:1/me/repo.git")
        self.git("ls-remote", "origin", check=False)
        if not said.exists():
            self.skipTest("this git runs an ssh of its own, not the first one on PATH")
        said.unlink()
        # With checks, apply looks at the remote before them and again after them.
        code, applied = self.tidy("apply", self.plan(result, self.ONE), "--check", "true")
        self.assertEqual(code, 0, applied)
        self.assertEqual(said.read_text(encoding="utf-8").count("called"), 1)
        self.assertEqual(len([note for note in applied["notes"] if "fetching origin failed" in note]), 1, applied)
        self.assertEqual(self.subjects(), ["Add a and b"])

    def test_no_fetch_keeps_apply_off_the_network(self) -> None:
        result, _ = self.two()
        self.git("remote", "set-url", "origin", (self.tmp / "missing.git").as_posix())
        code, applied = self.tidy("apply", self.plan(result, self.ONE), "--no-check", "--no-fetch")
        self.assertEqual(code, 0, applied)
        self.assertTrue(any(note.startswith("--no-fetch") for note in applied["notes"]), applied)
        self.assertFalse(any("failed" in note for note in applied["notes"]), applied)

    def test_a_plan_made_for_another_base_is_refused(self) -> None:
        result, tip = self.two()
        result["base"] = self.head("HEAD~1")
        self.assert_stopped(self.apply(result, self.ONE), "the base changed since inspect")
        self.assertEqual(self.head(), tip)

    def test_a_stop_still_carries_the_notes(self) -> None:
        result, _ = self.two()
        self.write("README.md", "edited, not committed\n")
        stopped = self.assert_stopped(self.apply(result, [{"message": "Add a", "paths": ["a.txt"]}]),
                                      "no commit takes it")
        self.assertTrue(any("uncommitted changes" in note for note in stopped["notes"]), stopped)


@unittest.skipUnless(has_bash(), "per-commit checks run in bash")
class CheckTests(Sandbox):
    """The check command runs on every new commit, and a commit that fails stops the run."""

    def two_files(self) -> str:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        return self.commit("feat: add b, which needs a", {"b.txt": "b\n"})

    def test_a_failing_commit_stops_the_run_and_changes_nothing(self) -> None:
        tip = self.two_files()
        result = self.inspect()
        # In this order the first new commit holds b.txt without a.txt, so the check fails on it.
        outcome = self.apply(result, [{"message": "feat: add b", "paths": ["b.txt"]},
                                      {"message": "feat: add a", "paths": ["a.txt"]}],
                             "--check", "test -f a.txt")
        self.assert_stopped(outcome, "fails `test -f a.txt`")
        self.assertEqual(self.head(), tip)
        self.assertEqual(self.refs("refs/tidy-backup/"), [])
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        self.assertFalse((self.repo / ".git" / "tidy-state.json").exists())

    def test_passing_checks_are_reported_per_commit(self) -> None:
        self.two_files()
        result = self.inspect()
        code, applied = self.apply(result, [{"message": "feat: add a", "paths": ["a.txt"]},
                                            {"message": "feat: add b", "paths": ["b.txt"]}],
                                   "--check", "test -f a.txt", "--setup", "true")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 3)
        self.assertTrue(applied["checks"][0].endswith("passed"))
        self.assertTrue(applied["checks"][1].endswith("passed"))
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)

    def test_a_branch_that_already_fails_is_not_touched(self) -> None:
        tip = self.two_files()
        result = self.inspect()
        outcome = self.apply(result, [{"message": "feat: add both", "paths": ["a.txt", "b.txt"]}],
                             "--check", "test -f missing.txt")
        self.assert_stopped(outcome, "already fails")
        self.assertEqual(self.head(), tip)

    def test_apply_needs_a_check_or_an_explicit_no_check(self) -> None:
        self.two_files()
        result = self.inspect()
        path = self.plan(result, [{"message": "feat: add both", "paths": ["a.txt", "b.txt"]}])
        self.assert_stopped(self.tidy("apply", path), "apply needs --check")

    @unittest.skipUnless(os.name == "nt" and has_bash(), "Git for Windows keeps its tools in a folder of their own")
    def test_a_check_finds_ls_and_grep_when_only_git_is_on_the_path(self) -> None:
        # Started from PowerShell or cmd, a run has git on PATH and none of Git Bash's tools.
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        root = os.environ.get("SystemRoot", r"C:\Windows")
        for name in [k for k in self.env if k.upper() == "PATH"]:
            del self.env[name]
        self.env["PATH"] = os.pathsep.join([str(Path(GIT).parent), os.path.join(root, "System32"), root])
        code, applied = self.apply(result, self.SPLIT,
                                   "--check", "ls a.txt && grep -q a a.txt && cat a.txt | head -1")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 3)


@unittest.skipUnless(has_bash(), "per-commit checks run in bash")
class BetweenChecksTests(Sandbox):
    """Each check starts in a folder that holds its commit and what --setup made, and
    nothing else. Whatever a check leaves behind, the folder is removed when the run ends."""

    THREE = [{"message": "Add a", "paths": ["a.txt"]}, {"message": "Add b", "paths": ["b.txt"]},
             {"message": "Add c", "paths": ["c.txt"]}]

    def three(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("Add b", {"b.txt": "b\n"})
        self.commit("wip", {"c.txt": "c\n"})

    def test_what_one_check_leaves_behind_is_gone_before_the_next(self) -> None:
        self.three()
        code, applied = self.apply(self.inspect(), self.THREE,
                                   "--check", "test ! -e left.txt && echo x > left.txt")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 4)

    def test_output_that_git_ignores_is_gone_before_the_next_check_too(self) -> None:
        # Left in place, a commit would pass on a built file that it cannot build itself.
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n", ".gitignore": "left.txt\nout/\n"})
        self.commit("Add b", {"b.txt": "b\n"})
        self.commit("wip", {"c.txt": "c\n"})
        plan = [{"message": "Add a", "paths": ["a.txt", ".gitignore"]}, *self.THREE[1:]]
        code, applied = self.apply(self.inspect(), plan, "--check",
                                   "test ! -e left.txt && test ! -e out && echo x > left.txt && mkdir out && echo x > out/f")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 4)

    def test_a_commit_that_needs_a_later_commits_build_output_fails(self) -> None:
        self.pushed_base()
        self.commit("Ignore the built file", {".gitignore": "built.o\n"})
        tip = self.commit("wip", {"src.c": "int main(void) { return 0; }\n"})
        outcome = self.apply(self.inspect(), [{"message": "Ignore the built file", "paths": [".gitignore"]},
                                              {"message": "Add the source", "paths": ["src.c"]}],
                             "--check", "test -f built.o || cp src.c built.o")
        stopped = self.assert_stopped(outcome, "new commit 1 `Ignore the built file` fails")
        self.assertNotIn("--no-check", stopped["stop"])  # a failing check is no reason to skip the checks
        self.assertEqual(self.head(), tip)

    def test_what_setup_left_stays_for_every_check(self) -> None:
        self.three()
        code, applied = self.apply(self.inspect(), self.THREE, "--setup", "mkdir deps && echo s > deps/tool",
                                   "--check", "test -e deps/tool && test ! -e left.txt && echo x > left.txt")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 4)

    def test_a_program_a_check_leaves_running_does_not_hold_the_run(self) -> None:
        self.three()
        result = self.inspect()
        started = time.time()
        # The program waits for a file, so the test can end it; left alone it runs for a minute.
        done = self.tmp / "done"
        self.addCleanup(time.sleep, 1.5)  # after the file is there: time for the programs to end
        self.addCleanup(done.write_text, "", encoding="utf-8")
        self.env["TIDY_TEST_DONE"] = done.as_posix()
        self.temp_inside()
        code, applied = self.apply(
            result, self.THREE, "--check",
            '(n=0; while [ ! -e "$TIDY_TEST_DONE" ] && [ $n -lt 300 ]; do sleep 0.2; n=$((n+1)); done) & true')
        self.assertEqual(code, 0, applied)
        self.assertLess(time.time() - started, 45)

    def test_a_file_a_check_linked_in_from_outside_keeps_its_permissions(self) -> None:
        # A package manager hard-links files from its cache: the same file under two names.
        self.three()
        cache = self.tmp / "cache"
        cache.mkdir()
        shared = cache / "pkg.bin"
        shared.write_text("package\n", encoding="utf-8")
        os.chmod(shared, stat.S_IREAD)
        mode = stat.S_IMODE(shared.stat().st_mode)
        self.env["TIDY_TEST_SHARED"] = shared.as_posix()
        code, applied = self.apply(self.inspect(), self.THREE, "--check",
                                   'test ! -e pkg.bin && ln "$TIDY_TEST_SHARED" pkg.bin')
        self.assertEqual(code, 0, applied)
        self.assertEqual(stat.S_IMODE(shared.stat().st_mode), mode)
        self.assertFalse(os.access(shared, os.W_OK) and os.name == "nt", "the file outside lost its read-only mark")
        self.assertEqual(shared.read_text(encoding="utf-8"), "package\n")
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        self.assertFalse(any("could not be removed" in note for note in applied["notes"]), applied)

    @unittest.skipIf(git_version() < (2, 48), "worktree.useRelativePaths needs git 2.48")
    def test_the_checkout_is_removed_where_git_writes_relative_paths(self) -> None:
        self.three()
        self.git("config", "worktree.useRelativePaths", "true")
        temp = self.tmp / "systemp"
        temp.mkdir()
        self.env.update(TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
        code, applied = self.apply(self.inspect(), self.THREE, "--check", "true")
        self.assertEqual(code, 0, applied)
        self.assertEqual([p.name for p in temp.glob("tidy-*")], [])
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        self.assertFalse(any("left alone" in note or "could not be removed" in note for note in applied["notes"]),
                         applied)

    @unittest.skipIf(os.name == "nt", "folder permissions and links as Linux and macOS have them")
    def test_a_locked_folder_and_a_link_one_check_left_do_not_stop_the_next(self) -> None:
        self.three()
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "data.txt").write_text("keep\n", encoding="utf-8")
        mode = stat.S_IMODE(outside.stat().st_mode)
        self.env["TIDY_TEST_OUTSIDE"] = str(outside)
        check = ('mkdir cache && mkdir cache/mod && touch cache/mod/f && chmod -R a-w cache '
                 '&& ln -s "$TIDY_TEST_OUTSIDE" linked')
        code, applied = self.apply(self.inspect(), self.THREE, "--check", check)
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 4)
        self.assertTrue((outside / "data.txt").exists())
        self.assertEqual(stat.S_IMODE(outside.stat().st_mode), mode)
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows folder link")
    def test_a_junction_a_check_left_is_removed_and_never_followed(self) -> None:
        self.pushed_base()
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "data.txt").write_text("keep\n", encoding="utf-8")
        locked = outside / "locked.txt"
        locked.write_text("keep\n", encoding="utf-8")
        os.chmod(locked, stat.S_IREAD)
        self.commit("Add a", {"a.txt": "a\n", ".gitignore": "linked/\n"})
        self.commit("wip", {"b.txt": "b\n"})
        self.env.update(TIDY_TEST_PY=sys.executable, TIDY_TEST_OUTSIDE=str(outside))
        link = ('test -e linked || "$TIDY_TEST_PY" -c "import os, _winapi; '
                "_winapi.CreateJunction(os.environ['TIDY_TEST_OUTSIDE'], 'linked')\"")
        code, applied = self.apply(self.inspect(), [{"message": "Add a", "paths": ["a.txt", ".gitignore"]},
                                                    {"message": "Add b", "paths": ["b.txt"]}],
                                   "--check", f"{link} && test -e linked/data.txt")
        self.assertEqual(code, 0, applied)
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["data.txt", "locked.txt"])
        self.assertFalse(os.access(locked, os.W_OK), "the file outside lost its read-only mark")
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        self.assertFalse(any("could not be removed" in note for note in applied["notes"]), applied)

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows folder link")
    def test_a_read_only_junction_a_check_left_is_removed_and_never_followed(self) -> None:
        # Neither unlink nor rmdir removes a junction marked read-only, and git's own removal
        # of a checkout deletes what a junction points at.
        self.pushed_base()
        outside = self.tmp / "outside"
        (outside / "deep").mkdir(parents=True)
        (outside / "data.txt").write_text("keep\n", encoding="utf-8")
        (outside / "deep" / "more.txt").write_text("keep\n", encoding="utf-8")
        self.commit("Add a", {"a.txt": "a\n", ".gitignore": "linked/\n"})
        self.commit("wip", {"b.txt": "b\n"})
        linker = self.tmp / "link.py"
        linker.write_text(
            "import ctypes, os, _winapi\n"
            "_winapi.CreateJunction(os.environ['TIDY_TEST_OUTSIDE'], 'linked')\n"
            "k = ctypes.windll.kernel32\n"
            "k.GetFileAttributesW.restype = ctypes.c_uint32\n"
            "assert k.SetFileAttributesW('linked', k.GetFileAttributesW('linked') | 1)\n",
            encoding="utf-8")
        self.env.update(TIDY_TEST_PY=sys.executable, TIDY_TEST_OUTSIDE=str(outside), TIDY_TEST_LINKER=str(linker))
        code, applied = self.apply(self.inspect(), [{"message": "Add a", "paths": ["a.txt", ".gitignore"]},
                                                    {"message": "Add b", "paths": ["b.txt"]}],
                                   "--check", 'test ! -e linked && "$TIDY_TEST_PY" "$TIDY_TEST_LINKER" '
                                              "&& test -e linked/data.txt")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 3)
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["data.txt", "deep"])
        self.assertTrue((outside / "deep" / "more.txt").exists())
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        self.assertFalse(any("could not be removed" in note or "holds a link" in note for note in applied["notes"]),
                         applied)

    def test_a_check_that_deletes_the_checkouts_git_file_never_reaches_the_real_folder(self) -> None:
        # With the temp folder inside the repository, git would find the real repository from
        # a checkout that lost its `.git` file, and a forced checkout would land there.
        self.three()
        temp = self.repo / ".tmp"
        temp.mkdir()
        self.env.update(TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
        self.write("a.txt", "a\nmine, not committed\n")
        tip = self.head()
        outcome = self.apply(self.inspect(), self.THREE, "--check", "rm -f .git; true")
        self.assert_stopped(outcome, "no longer a checkout of its own")
        self.assertEqual(self.head(), tip)
        self.assertEqual(self.git("symbolic-ref", "HEAD"), "refs/heads/main")
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "a\nmine, not committed\n")
        self.assertEqual([p.name for p in temp.glob("tidy-*")], [])
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)

    def test_what_a_check_writes_into_a_folder_setup_made_is_gone_before_the_next(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("Add b", {"b.txt": "b\n"})
        self.commit("wip", {"c.txt": "c\n"})
        check = ("test -e out/tool && test ! -e out/left.txt && test ! -e out/deep "
                 "&& echo x > out/left.txt && mkdir out/deep && echo y > out/deep/f")
        code, applied = self.apply(self.inspect(), self.THREE,
                                   "--setup", "mkdir out && echo s > out/tool", "--check", check)
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 4)

    def test_a_link_a_check_puts_where_a_tracked_folder_was_is_never_written_through(self) -> None:
        # git itself goes through a Windows junction that stands where a tracked folder was:
        # it lists what is behind it as files of the checkout, and writes and deletes there.
        self.pushed_base()
        outside = self.tmp / "outside"
        outside.mkdir()
        for name in ("x.txt", "notes.txt"):
            (outside / name).write_text("precious\n", encoding="utf-8")
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"data/x.txt": "x\n", "b.txt": "b\n"})
        self.env.update(TIDY_TEST_PY=sys.executable, TIDY_TEST_OUTSIDE=str(outside))
        link = ('"$TIDY_TEST_PY" -c "import os, _winapi; '
                "_winapi.CreateJunction(os.environ['TIDY_TEST_OUTSIDE'], 'data')\""
                if os.name == "nt" else 'ln -s "$TIDY_TEST_OUTSIDE" data')
        code, applied = self.apply(self.inspect(), [{"message": "Add a", "paths": ["a.txt"]},
                                                    {"message": "Add the data and b", "paths": ["data/x.txt", "b.txt"]}],
                                   "--check", f"rm -rf data && {link} && test -e data/notes.txt")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 3)
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["notes.txt", "x.txt"])
        self.assertEqual((outside / "x.txt").read_text(encoding="utf-8"), "precious\n")
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        self.assertFalse(any("could not be removed" in note for note in applied["notes"]), applied)

    @unittest.skipIf(os.name == "nt", "a tracked link is checked out as a link on Linux and macOS")
    def test_a_link_the_commits_track_is_there_for_every_check(self) -> None:
        self.pushed_base()
        os.symlink("README.md", str(self.repo / "latest"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Add a link")
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        plan = [{"message": "Add a link", "paths": ["latest"]}, {"message": "Add a", "paths": ["a.txt"]},
                {"message": "Add b", "paths": ["b.txt"]}]
        code, applied = self.apply(self.inspect(), plan, "--check", "test -L latest && test -e latest")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 4)

    def test_a_file_a_check_deleted_or_changed_is_back_for_the_next(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n", "src/lib.txt": "lib\n"})
        self.commit("Add b", {"b.txt": "b\n"})
        self.commit("wip", {"c.txt": "c\n"})
        plan = [{"message": "Add a", "paths": ["a.txt", "src/lib.txt"]}, *self.THREE[1:]]
        check = 'test "$(cat a.txt)" = a && test -f src/lib.txt && echo changed > a.txt && rm -r src'
        code, applied = self.apply(self.inspect(), plan, "--check", check)
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(applied["checks"]), 4)

    def test_nothing_of_a_run_stays_in_the_temp_folder_or_beside_the_plan(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        temp = self.tmp / "systemp"
        temp.mkdir()
        self.env.update(TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
        code, applied = self.apply(result, self.SPLIT, "--check", "echo checked")
        self.assertEqual(code, 0, applied)
        self.assertEqual([p.name for p in temp.iterdir()], [])
        self.assertEqual([p.name for p in (self.repo / ".git" / "tidy").glob("check-*")], [])

    def test_a_checkout_that_a_check_put_on_a_branch_is_still_removed(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        temp = self.tmp / "systemp"
        temp.mkdir()
        self.env.update(TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
        outcome = self.apply(result, self.SPLIT, "--check",
                             'git checkout -q -b "check-$(git rev-parse --short HEAD)"')
        self.assertNotIn("left alone", json.dumps(outcome[1]))
        self.assertEqual([p.name for p in temp.iterdir()], [])
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)

    def test_output_that_a_killed_run_left_is_deleted_by_the_next_run(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.inspect()
        left = self.repo / ".git" / "tidy" / "check-left.out"
        left.write_text("what a check printed\n", encoding="utf-8")
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertFalse(left.exists())

    @unittest.skipIf(os.name == "nt", "links and folder permissions as Linux and macOS have them")
    def test_a_folder_a_check_left_read_only_is_removed_and_no_link_is_followed(self) -> None:
        temp = self.tmp / "systemp"  # a temp folder of this test's own, so another run's folders never show in it
        temp.mkdir()
        self.env.update(TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
        self.pushed_base()
        outside = self.tmp / "outside"
        outside.mkdir()
        tool = outside / "tool.sh"
        tool.write_text("#!/bin/sh\n", encoding="utf-8")
        tool.chmod(0o755)
        os.symlink(str(tool), str(self.repo / "tool"))  # a tracked link to a file outside the repository
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Add a link to the tool")
        self.commit("wip", {"b.txt": "b\n"})
        code, applied = self.apply(self.inspect(), [{"message": "Add the tool and b", "paths": ["tool", "b.txt"]}],
                                   "--check", "mkdir -p cache/mod && touch cache/mod/f && chmod -R a-w cache")
        self.assertEqual(code, 0, applied)
        self.assertEqual(stat.S_IMODE(tool.stat().st_mode), 0o755)
        self.assertEqual([p.name for p in temp.glob("tidy-*")], [])


@unittest.skipUnless(has_bash(), "per-commit checks run in bash")
class PushedDuringChecksTests(Sandbox):
    """The checks take their time. A push made while they run is seen before the branch moves."""

    def two(self) -> str:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        self.env.update(TIDY_TEST_TIP=tip, TIDY_TEST_REMOTE=self.remote.as_uri())
        return tip

    def assert_left_alone(self, outcome: tuple[int, dict], tip: str) -> None:
        stopped = self.assert_stopped(outcome, "pushed while the checks ran")
        self.assertEqual(stopped["next"], "Run inspect again.")
        self.assertEqual(self.head(), tip)
        self.assertEqual(self.refs("refs/tidy-backup/"), [])
        self.assertEqual(self.refs("refs/tidied/"), [])
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)

    def test_a_push_from_this_clone_while_the_checks_run_is_seen(self) -> None:
        tip = self.two()
        # The check stands in for the user pushing from another terminal.
        outcome = self.apply(self.inspect(), self.SPLIT, "--check",
                             'git push -q origin "$TIDY_TEST_TIP:refs/heads/main"')
        self.assert_left_alone(outcome, tip)
        self.assertEqual(self.head("origin/main"), tip)

    def test_a_push_from_another_clone_while_the_checks_run_is_seen(self) -> None:
        tip = self.two()
        # By address, as another clone would: no tracking ref moves here until the next fetch.
        outcome = self.apply(self.inspect(), self.SPLIT, "--check",
                             'git push -q "$TIDY_TEST_REMOTE" "$TIDY_TEST_TIP:refs/heads/feat/elsewhere"')
        self.assert_left_alone(outcome, tip)

    def test_a_tag_set_while_the_checks_run_is_seen(self) -> None:
        tip = self.two()
        outcome = self.apply(self.inspect(), self.SPLIT, "--check", 'git tag -f v1 "$TIDY_TEST_TIP"')
        self.assert_stopped(outcome, "a tag points at commits")
        self.assertEqual(self.head(), tip)
        self.assertEqual(self.refs("refs/tidy-backup/"), [])


class MarkTests(Sandbox):
    """`mark` records commits that already pass as they are, and refuses a pile."""

    def test_marks_commits_that_already_pass(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("Add b", {"b.txt": "b\n"})
        self.assertTrue(self.inspect()["markable"])
        code, result = self.tidy("mark")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["commits"], 2)
        self.assertEqual(self.head("refs/tidied/main"), tip)
        self.assertEqual(self.head(), tip)

    def test_refuses_junk_subjects(self) -> None:
        self.pushed_base()
        self.commit("wip", {"a.txt": "a\n"})
        result = self.assert_stopped(self.tidy("mark"), "mark refuses")
        self.assertIn("junk subject", result["problems"][0])
        self.assertEqual(self.refs("refs/tidied/"), [])

    def test_a_subject_that_only_starts_with_a_junk_word_is_junk_too(self) -> None:
        self.pushed_base()
        self.commit("wip two", {"a.txt": "a\n"})
        self.commit("fixup docstring", {"b.txt": "b\n"})
        self.assertFalse(self.inspect()["markable"])
        result = self.assert_stopped(self.tidy("mark"), "mark refuses")
        self.assertEqual(len(result["problems"]), 2, result)
        self.git("reset", "-q", "--hard", "origin/main")
        self.commit("Wipe the cache on logout", {"a.txt": "a\n"})  # a word that only begins the same
        self.commit("Add tmpfs support", {"b.txt": "b\n"})
        self.assertTrue(self.inspect()["markable"])

    def test_tmp_and_oops_are_junk_only_with_at_most_one_more_word(self) -> None:
        self.pushed_base()
        self.commit("tmp commit", {"a.txt": "a\n"})
        self.commit("oops again", {"b.txt": "b\n"})
        result = self.assert_stopped(self.tidy("mark"), "mark refuses")
        self.assertEqual(len(result["problems"]), 2, result)
        self.git("reset", "-q", "--hard", "origin/main")
        # Ordinary words at the start of a real subject.
        self.commit("tmp folder is removed after a stop", {"a.txt": "a\n"})
        self.commit("Oops handler prints the stack", {"b.txt": "b\n"})
        self.assertTrue(self.inspect()["markable"])
        code, marked = self.tidy("mark")
        self.assertEqual(code, 0, marked)

    def test_refuses_more_than_five_commits_unless_all_are_review_rounds(self) -> None:
        self.pushed_base()
        for n in range(6):
            self.commit(f"Add file {n}", {f"f{n}.txt": "x\n"})
        result = self.assert_stopped(self.tidy("mark"), "mark refuses")
        self.assertIn("at most 5", result["problems"][0])
        self.git("reset", "-q", "--hard", "origin/main")
        for n in range(6):
            self.commit(f"Fix finding {n}", {f"f{n}.txt": "x\n"}, body=f"PR Critic round 1: finding {n}")
        code, result = self.tidy("mark")
        self.assertEqual(code, 0, result)

    def test_commit_critic_rounds_count_toward_the_five(self) -> None:
        self.pushed_base()
        for n in range(6):
            self.commit(f"Fix finding {n}", {f"f{n}.txt": "x\n"}, body=f"Commit Critic round 1: finding {n}")
        self.assertFalse(self.inspect()["markable"])
        result = self.assert_stopped(self.tidy("mark"), "mark refuses")
        self.assertIn("at most 5", result["problems"][0])

    def test_refuses_a_commit_that_is_not_on_this_branch(self) -> None:
        base = self.pushed_base()
        self.git("switch", "-q", "-c", "feat/other")
        other = self.commit("Add other", {"o.txt": "o\n"})
        self.git("switch", "-q", "main")
        self.assert_stopped(self.tidy("mark", other), "is not HEAD or an ancestor of it")
        self.assert_stopped(self.tidy("mark", "no-such-rev"), "is not a commit")
        self.assertEqual(self.head(), base)


class StyleTests(Sandbox):
    """Subjects follow the repository: typed subjects in an own repository, and the shape
    of the pushed history in a guest one."""

    def pushed_history(self, subjects: list[str]) -> None:
        self.make_repo()
        for n, subject in enumerate(subjects):
            self.commit(subject, {f"h{n}.txt": "x\n"})
        self.git("push", "-q", "origin", "main")

    def history(self, subjects: list[str]) -> None:
        """A pushed history with one new commit on top."""
        self.pushed_history(subjects)
        self.commit("something new", {"new.txt": "new\n"})

    def try_subject(self, inspected: dict, subject: str) -> tuple[int, dict]:
        return self.apply(inspected, [{"message": subject, "paths": ["new.txt"]}])

    def test_an_own_repository_needs_one_of_the_known_types(self) -> None:
        self.history(["Add thing"])
        self.git("config", "--add", "tidy.owner", self.tmp.name.upper())  # owners compare without case
        result = self.inspect()
        self.assertEqual((result["kind"], result["style"]), ("own", "strict"))
        self.assert_stopped(self.try_subject(result, "Add the new file"), "not `type(scope): subject`")
        self.assert_stopped(self.try_subject(result, "deps: add the new file"), "not `type(scope): subject`")
        code, applied = self.try_subject(result, "feat(files): add the new file")
        self.assertEqual(code, 0, applied)

    def test_a_guest_repository_with_a_conventional_history_keeps_that_shape(self) -> None:
        self.history([f"feat(part{n}): add thing {n}" for n in range(10)] + ["deps: bump a library",
                                                                              'Revert "deps: bump a library"'])
        result = self.inspect()
        self.assertEqual((result["kind"], result["style"]), ("guest", "conventional"))
        self.assertFalse(result["markable"])
        self.assert_stopped(self.try_subject(result, "Add the new file"), "the shape this repository's history uses")
        code, applied = self.try_subject(result, "deps(files): add the new file")  # its own type is fine
        self.assertEqual(code, 0, applied)

    def test_a_guest_repository_with_a_plain_history_takes_plain_subjects(self) -> None:
        self.history([f"Add thing {n}" for n in range(12)])
        result = self.inspect()
        self.assertEqual((result["kind"], result["style"]), ("guest", "house"))
        self.assertEqual(result["houseStyle"][0], "Add thing 11")
        code, applied = self.try_subject(result, "Add the new file")
        self.assertEqual(code, 0, applied)

    def test_a_short_or_mixed_history_decides_nothing(self) -> None:
        self.history(["feat: one", "feat: two", "fix: three"])
        self.assertEqual(self.inspect()["style"], "house")

    def test_the_guest_setting_turns_the_shape_check_off(self) -> None:
        self.history([f"feat: add thing {n}" for n in range(12)])
        self.assertEqual(self.inspect()["style"], "conventional")
        self.git("config", "tidy.guest", "true")
        result = self.inspect()
        self.assertEqual(result["style"], "house")
        code, applied = self.try_subject(result, "Add the new file")
        self.assertEqual(code, 0, applied)

    def test_nine_in_ten_shaped_subjects_make_it_the_house_style(self) -> None:
        self.pushed_history([f"feat: add thing {n}" for n in range(9)] + ["Release 1.0"])
        self.commit("something new", {"new.txt": "new\n"})
        result = self.inspect()
        self.assertEqual(result["style"], "conventional")
        stopped = self.assert_stopped(
            self.apply(result, [{"message": "Release 1.1", "paths": ["new.txt"]}]),
            "the shape this repository's history uses")
        self.assertIn("git config tidy.guest true", stopped["stop"])  # the way out is named

    def test_eight_in_ten_shaped_subjects_do_not(self) -> None:
        self.pushed_history([f"feat: add thing {n}" for n in range(8)] + ["Release 1.0", "Release 1.1"])
        self.commit("something new", {"new.txt": "new\n"})
        self.assertEqual(self.inspect()["style"], "house")

    def test_mark_follows_the_house_style_too(self) -> None:
        self.pushed_history([f"feat: add thing {n}" for n in range(12)])
        self.commit("Add the new file", {"new.txt": "new\n"})
        code, refused = self.tidy("mark")
        self.assertEqual(code, 3, refused)
        self.assertIn("the shape this repository's history uses", " ".join(refused["problems"]))
        self.git("commit", "-q", "--amend", "-m", "deps: add the new file")
        code, marked = self.tidy("mark")
        self.assertEqual(code, 0, marked)

    def test_a_word_before_a_colon_is_a_type_only_where_the_history_uses_types(self) -> None:
        self.pushed_history([f"Add thing {n}" for n in range(12)])
        self.commit("doc: fix typo", {"new.txt": "new\n"})
        self.assertTrue(self.inspect()["markable"])  # a plain history: the subject is taken as it is

    def test_a_typed_junk_subject_is_junk_where_the_history_uses_types(self) -> None:
        self.pushed_history([f"feat: add thing {n}" for n in range(12)])
        self.commit("doc: fix typo", {"new.txt": "new\n"})
        self.assertFalse(self.inspect()["markable"])

    def test_in_a_fork_the_upstream_history_sets_the_style(self) -> None:
        self.make_repo()
        fork = self.tmp / "mine" / "fork.git"
        self.git("init", "-q", "--bare", "-b", "main", str(fork), cwd=self.tmp)
        self.git("remote", "set-url", "origin", fork.as_posix())
        self.git("remote", "add", "upstream", self.remote.as_posix())
        self.commit("Start", {"start.txt": "x\n"})
        self.git("push", "-q", "origin", "main")  # the fork has this one commit only
        for n in range(12):
            self.commit(f"feat: add thing {n}", {f"h{n}.txt": "x\n"})
        self.git("push", "-q", "upstream", "main")
        self.git("switch", "-q", "-c", "feat/new")
        self.commit("something new", {"new.txt": "new\n"})
        self.git("config", "--add", "tidy.owner", "mine")  # the fork is yours, upstream is not
        result = self.inspect()
        self.assertEqual(result["remote"], "origin")
        self.assertEqual((result["kind"], result["style"]), ("guest", "conventional"))
        self.assertEqual(result["houseStyle"][0], "feat: add thing 11")


class AuthorTests(Sandbox):
    """Only your own commits are rewritten. Another author's commit is left alone, or stops the run."""

    OTHER = "Other Person <other@example.com>"

    def mine_theirs_mine(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("Their change", {"theirs.txt": "x\n"}, author=self.OTHER)
        self.commit("Add b", {"b.txt": "b\n"})

    def forget_the_address(self) -> None:
        config = self.tmp / "no-email.gitconfig"
        config.write_text("[user]\n\tname = Test User\n\tuseConfigOnly = true\n"
                          "[core]\n\tautocrlf = false\n", encoding="utf-8")
        self.env["GIT_CONFIG_GLOBAL"] = str(config)

    def test_commits_by_other_authors_below_yours_are_left_alone(self) -> None:
        self.pushed_base()
        theirs = self.commit("their change", {"theirs.txt": "x\n"}, author=self.OTHER)
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("feat: add b", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertEqual(result["base"], theirs)
        self.assertEqual(len(result["commits"]), 2)
        # It is not in `commits`, and the next push publishes it all the same: the run says so.
        self.assertTrue(any("1 unpushed commit by another author" in note and "their change" in note
                            for note in result["notes"]), result["notes"])
        code, applied = self.apply(result, [{"message": "feat: add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.head("HEAD~1"), theirs)

    def test_stops_when_other_authors_commits_are_mixed_in(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("their change", {"theirs.txt": "x\n"}, author=self.OTHER)
        self.commit("feat: add b", {"b.txt": "b\n"})
        self.assert_stopped(self.tidy("inspect"), "commits by other authors are mixed in")

    def test_stops_when_no_commit_is_yours(self) -> None:
        self.pushed_base()
        self.commit("their change", {"theirs.txt": "x\n"}, author=self.OTHER)
        self.assert_stopped(self.tidy("inspect"), "is authored by you")

    def test_another_address_counts_as_yours_once_the_user_adds_it(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("feat: add b", {"b.txt": "b\n"}, author="Me Elsewhere <me@work.example>")
        self.commit("feat: add c", {"c.txt": "c\n"})
        self.assert_stopped(self.tidy("inspect"), "commits by other authors are mixed in")
        self.git("config", "--add", "tidy.email", "ME@work.example")  # addresses compare without case
        self.assertEqual(len(self.inspect()["commits"]), 3)

    def test_stops_when_git_has_no_address_for_you(self) -> None:
        self.mine_theirs_mine()
        tip = self.head()
        self.forget_the_address()
        stopped = self.assert_stopped(self.tidy("inspect"), "git has no email address for you")
        self.assertIn("user.email", stopped["next"])
        self.assert_stopped(self.tidy("mark"), "git has no email address for you")
        self.assertEqual(self.head(), tip)

    def test_nothing_to_tidy_needs_no_address(self) -> None:
        self.pushed_base()
        self.forget_the_address()
        self.assertIn("nothing", self.inspect())

    def test_an_address_from_the_environment_counts_as_yours(self) -> None:
        self.mine_theirs_mine()
        self.forget_the_address()
        self.env.update(GIT_AUTHOR_EMAIL="me@example.com", GIT_COMMITTER_EMAIL="me@example.com")
        self.assert_stopped(self.tidy("inspect"), "commits by other authors are mixed in")

    def test_your_own_commits_are_found_by_the_address_from_the_environment(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("Add b", {"b.txt": "b\n"})
        self.forget_the_address()
        self.env.update(GIT_AUTHOR_EMAIL="ME@example.com", GIT_COMMITTER_EMAIL="me@example.com")
        self.assertEqual(len(self.inspect()["commits"]), 2)

    def test_a_merge_commit_by_another_author_stops_the_run(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.git("switch", "-q", "-c", "side", "origin/main")
        self.commit("Add b", {"b.txt": "b\n"})
        self.git("switch", "-q", "main")
        mine = dict(self.env)
        self.env.update(GIT_AUTHOR_NAME="Other Person", GIT_AUTHOR_EMAIL="other@example.com",
                        GIT_COMMITTER_NAME="Other Person", GIT_COMMITTER_EMAIL="other@example.com")
        self.git("merge", "-q", "--no-ff", "-m", "Merge side", "side")
        self.env = mine
        self.git("branch", "-D", "side")
        tip = self.commit("Add c", {"c.txt": "c\n"})
        self.assert_stopped(self.tidy("inspect"), "a merge commit by another author")
        self.assertEqual(self.head(), tip)

    def test_a_merge_of_pushed_work_above_another_authors_commit_stops(self) -> None:
        self.pushed_base()
        other = self.tmp / "other"
        self.git("clone", "-q", self.remote.as_posix(), str(other), cwd=self.tmp)
        (other / "pushed.txt").write_text("pushed by a colleague\n", encoding="utf-8")
        self.git("add", "-A", cwd=other)
        self.git("commit", "-q", "-m", "feat: a colleague's pushed work", cwd=other)
        self.git("push", "-q", "origin", "main", cwd=other)
        self.commit("fix: a contributor's patch", {"patch.txt": "x\n"}, author=self.OTHER)
        self.git("fetch", "-q", "origin")
        self.git("merge", "-q", "--no-ff", "-m", "Merge origin/main", "origin/main")
        self.commit("feat: add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        # Regrouping from the contributor's commit would drop the merge and fold the
        # colleague's pushed file into a new commit.
        self.assert_stopped(self.tidy("inspect"), "merged commits that are already pushed")
        self.assertEqual(self.head(), tip)

    def test_another_authors_commit_on_the_other_side_of_your_merge_stops_the_run(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "line-a")
        self.commit("their first change", {"o1.txt": "1\n"}, author=self.OTHER)
        self.commit("feat: mine one", {"m1.txt": "1\n"})
        self.git("switch", "-q", "-c", "line-b", "origin/main")
        theirs = self.commit("their second change", {"o2.txt": "2\n"}, author=self.OTHER)
        self.git("merge", "-q", "--no-ff", "-m", "Merge line-a", "line-a")
        self.git("branch", "-D", "line-a")
        tip = self.commit("feat: mine two", {"m2.txt": "2\n"})
        self.assert_stopped(self.tidy("inspect"), "commits by other authors are mixed in")
        self.assertEqual(self.head(), tip)
        self.assertIn(theirs, self.git("rev-list", "HEAD").split("\n"))


class OtherAddressTests(Sandbox):
    """Commits made under an address that is not one of yours: a pile of them is still a
    pile, and `mark` never records it as it is."""

    OTHER = "Work Laptop <me@work.example>"

    def test_a_pile_under_another_address_is_never_recorded_as_it_is(self) -> None:
        piles = {"junk subjects": ["wip", "wip"], "too many": [f"feat: add part {i}" for i in range(7)]}
        for i, (shape, subjects) in enumerate(piles.items()):
            with self.subTest(shape):
                self.repo, self.remote = self.tmp / f"work{i}", self.tmp / f"remote{i}.git"
                self.pushed_base()
                for k, subject in enumerate(subjects):
                    self.commit(subject, {f"f{k}.txt": "x\n"}, author=self.OTHER)
                stopped = self.assert_stopped(self.tidy("inspect"), "is authored by you")
                self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)
                marked = self.assert_stopped(self.tidy("mark"), "cannot be recorded as they are")
                self.assertIn("tidy.email", marked["stop"])
                self.assertTrue(marked["next"].startswith("Ask the user"), marked)
                self.assertEqual(self.refs("refs/tidied/"), [])

    def test_a_pile_under_another_address_below_your_own_commit_is_the_users_call(self) -> None:
        piles = {"junk subjects": ["wip", "wip"], "too many": [f"feat: add part {i}" for i in range(7)]}
        for i, (shape, subjects) in enumerate(piles.items()):
            with self.subTest(shape):
                self.repo, self.remote = self.tmp / f"work{i}", self.tmp / f"remote{i}.git"
                self.pushed_base()
                for k, subject in enumerate(subjects):
                    self.commit(subject, {f"f{k}.txt": "x\n"}, author=self.OTHER)
                self.commit("feat: add mine", {"mine.txt": "x\n"})
                for call in ("inspect", "mark"):
                    stopped = self.assert_stopped(self.tidy(call), "under another address")
                    self.assertIn("tidy.email", stopped["stop"])
                    self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)
                self.assertEqual(self.refs("refs/tidied/"), [])

    def test_well_named_commits_under_another_address_are_recorded_and_the_run_says_so(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"}, author=self.OTHER)
        tip = self.commit("feat: add b", {"b.txt": "b\n"}, author=self.OTHER)
        stopped = self.assert_stopped(self.tidy("inspect"), "is authored by you")
        self.assertIn("mark` records them as they are", stopped["next"])
        code, marked = self.tidy("mark")
        self.assertEqual(code, 0, marked)
        self.assertEqual(self.head("refs/tidied/main"), tip)
        self.assertTrue(any("2 of the 2 commits marked are not authored by you" in note for note in marked["notes"]),
                        marked)

    def test_your_own_commits_are_recorded_without_a_note_about_the_author(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        code, marked = self.tidy("mark")
        self.assertEqual(code, 0, marked)
        self.assertFalse(any("not authored by you" in note for note in marked["notes"]), marked)


class OtherBranchTests(Sandbox):
    """Commits that another local branch holds too are not rewritten under it. A branch
    already merged into a long-lived one is only a note."""

    def test_stops_when_unpushed_commits_belong_to_another_branch_too(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/thing")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("branch", "feat/other")
        self.commit("feat: add b", {"b.txt": "b\n"})
        result = self.assert_stopped(self.tidy("inspect"), "also belong to other local branches")
        self.assertEqual(result["branches"][0]["name"], "feat/other")

    def test_without_a_remote_commits_on_another_local_branch_stop_the_run(self) -> None:
        self.make_repo(remote=False)
        self.commit("feat: one", {"1.txt": "1\n"})
        self.commit("feat: two", {"2.txt": "2\n"})
        self.git("switch", "-q", "-c", "feat/x")
        tip = self.commit("feat: three", {"3.txt": "3\n"})
        stopped = self.assert_stopped(self.tidy("inspect"), "also belong to other local branches")
        self.assertEqual([b["name"] for b in stopped["branches"]], ["main"])
        self.assertEqual(self.head(), tip)

    def test_only_a_merge_unpushed_is_nothing_to_tidy(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/z")
        self.commit("feat: z", {"z.txt": "z\n"})
        self.git("push", "-q", "origin", "feat/z")
        self.git("switch", "-q", "main")
        self.commit("feat: on main", {"m.txt": "m\n"})
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "feat/z")
        self.git("merge", "-q", "--no-ff", "-m", "Merge main", "origin/main")
        result = self.inspect()
        self.assertIn("only a merge commit is unpushed", result["nothing"])

    def test_without_a_remote_a_branch_on_an_earlier_commit_stops_the_run(self) -> None:
        self.make_repo(remote=False)
        self.commit("feat: one", {"1.txt": "1\n"})
        self.git("branch", "release-1")
        tip = self.commit("feat: two", {"2.txt": "2\n"})
        stopped = self.assert_stopped(self.tidy("inspect"), "also belong to other local branches")
        self.assertEqual([b["name"] for b in stopped["branches"]], ["release-1"])
        self.assertEqual(self.head(), tip)

    def test_on_main_a_branch_already_merged_is_a_note(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/done")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--ff-only", "feat/done")
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertTrue(any("feat/done is already merged into main here" in note for note in result["notes"]),
                        result)

    def test_a_branch_with_work_of_its_own_still_stops_the_run(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("switch", "-q", "-c", "feat/part")
        self.commit("feat: more of it", {"m.txt": "m\n"})
        self.git("switch", "-q", "main")
        self.commit("wip", {"b.txt": "b\n"})
        stopped = self.assert_stopped(self.tidy("inspect"), "also belong to other local branches")
        self.assertEqual([(b["name"], b["inside"]) for b in stopped["branches"]], [("feat/part", False)])

    def test_a_merged_branch_that_is_checked_out_elsewhere_still_stops_the_run(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/done")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--ff-only", "feat/done")
        self.commit("wip", {"b.txt": "b\n"})
        self.git("worktree", "add", "-q", str(self.tmp / "elsewhere"), "feat/done")
        stopped = self.assert_stopped(self.tidy("inspect"), "also belong to other local branches")
        self.assertEqual([(b["name"], b["checkedOut"]) for b in stopped["branches"]], [("feat/done", True)])


class TagTests(Sandbox):
    """A tag on a commit that would be regrouped stops the run, whatever kind of tag it is."""

    def test_stops_when_a_tag_points_at_a_commit_that_would_be_regrouped(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        self.git("tag", "v1", "HEAD~1")
        stopped = self.assert_stopped(self.tidy("inspect"), "a tag points at commits that would be regrouped: v1")
        self.assertEqual(stopped["tags"], ["v1"])
        self.git("tag", "-d", "v1")
        self.git("tag", "-a", "-m", "release", "v2", "HEAD")  # an annotated tag counts too
        self.assert_stopped(self.tidy("inspect"), "a tag points at commits that would be regrouped: v2")
        self.git("tag", "-d", "v2")
        self.assertEqual(len(self.inspect()["commits"]), 2)

    def test_a_tag_on_a_pushed_commit_is_no_problem(self) -> None:
        self.pushed_base()
        self.git("tag", "v0")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.assertEqual(len(self.inspect()["commits"]), 1)

    def test_tagged_commits_that_already_pass_can_be_marked(self) -> None:
        self.pushed_base()
        tip = self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("tag", "v1")
        stopped = self.assert_stopped(self.tidy("inspect"), "a tag points at")
        self.assertIn("mark", stopped["next"])
        # Only the subjects were looked at: the stop may not say a check passed.
        self.assertIn("no build check has run", stopped["next"])
        self.assertNotIn("already pass", stopped["next"])
        code, marked = self.tidy("mark")
        self.assertEqual((code, marked.get("marked")), (0, tip), marked)

    def test_a_tag_of_a_tag_counts_too(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        self.git("tag", "-a", "-m", "inner", "inner", "HEAD~1")
        self.git("tag", "-a", "-m", "outer", "outer", "inner")
        self.git("tag", "-d", "inner")  # only the tag of the tag is left
        stopped = self.assert_stopped(self.tidy("inspect"), "a tag points at commits that would be regrouped")
        self.assertEqual(len(stopped["tags"]), 1)

    def test_a_tag_that_cannot_be_read_does_not_hide_the_others(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("tag", "v1")
        (self.repo / ".git" / "refs" / "tags" / "broken").write_text("1" * 40 + "\n", encoding="utf-8")
        stopped = self.assert_stopped(self.tidy("inspect"), "the tags here cannot be read")
        self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)

    def test_a_tag_named_like_the_branch_changes_nothing(self) -> None:
        self.pushed_base()
        self.git("switch", "-q", "-c", "rc1")
        self.git("tag", "rc1", "origin/main")
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertEqual(result["branch"], "rc1")
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.git("log", "--format=%s", "origin/main..refs/heads/rc1"), "Add a and b")
        self.assertEqual(self.refs("refs/tidied/"), ["refs/tidied/rc1"])


class TrailerTests(Sandbox):
    """Sign-off lines go on every new commit. A co-author line stays where every old commit
    had it, and otherwise the plan says where it goes."""

    PAT = "Co-authored-by: Pat Doe <pat@example.com>"
    SIGN = "Signed-off-by: Test User <me@example.com>"
    QUOTED = "The guide says to end with:\n\nSigned-off-by: Someone Quoted <quoted@example.com>\n\nSo we do."

    def two(self, first_body: str, second_body: str) -> dict:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"}, body=first_body)
        self.commit("Add b", {"b.txt": "b\n"}, body=second_body)
        return self.inspect()

    def two_alike(self, body: str) -> dict:
        return self.two(body, body)

    def assert_carried(self, result: dict) -> None:
        self.assertEqual(result["coauthors"], [{"line": self.PAT, "commits": 2, "onEvery": True}])
        code, applied = self.apply(result, self.SPLIT)
        self.assertEqual(code, 0, applied)
        for rev in ("HEAD", "HEAD~1"):
            self.assertEqual(self.message(rev).split("\n")[-1], self.PAT)

    def test_sign_off_lines_go_on_every_new_commit(self) -> None:
        result = self.two(self.SIGN, "")
        self.assertEqual(result["signoffs"], [self.SIGN])
        code, applied = self.apply(result, self.SPLIT)
        self.assertEqual(code, 0, applied)
        self.assertIn(self.SIGN, self.message("HEAD"))
        self.assertIn(self.SIGN, self.message("HEAD~1"))

    def test_a_co_author_on_every_commit_stays_on_every_commit(self) -> None:
        result = self.two(self.PAT, "Some text.\n\nCo-Authored-By: Pat Doe <pat@example.com>")
        self.assertEqual(result["coauthors"], [{"line": self.PAT, "commits": 2, "onEvery": True}])
        code, applied = self.apply(result, self.SPLIT)
        self.assertEqual(code, 0, applied)
        for rev in ("HEAD", "HEAD~1"):
            self.assertEqual(self.message(rev).casefold().count(self.PAT.casefold()), 1)

    def test_a_co_author_on_some_commits_must_be_placed_by_the_plan(self) -> None:
        result = self.two(self.PAT, "")
        self.assertEqual(result["coauthors"], [{"line": self.PAT, "commits": 1, "onEvery": False}])
        tip = self.head()
        stopped = self.assert_stopped(self.apply(result, self.SPLIT), "leaves out co-author lines")
        self.assertEqual(stopped["missing"], [self.PAT])
        self.assertEqual(self.head(), tip)
        placed = [{"message": f"Add a\n\n{self.PAT}", "paths": ["a.txt"]}, self.SPLIT[1]]
        code, applied = self.apply(result, placed)
        self.assertEqual(code, 0, applied)
        self.assertIn(self.PAT, self.message("HEAD~1"))
        self.assertNotIn("Co-authored-by", self.message("HEAD"))

    def test_a_co_author_is_left_out_only_when_the_plan_says_so(self) -> None:
        result = self.two(self.PAT, "")
        self.assert_stopped(self.apply(result, self.SPLIT, dropTrailers=["Co-authored-by: Nobody <n@example.com>"]),
                            "no original commit carries")
        code, applied = self.apply(result, self.SPLIT, dropTrailers=[self.PAT])
        self.assertEqual(code, 0, applied)
        self.assertNotIn("Co-authored-by", self.message("HEAD") + self.message("HEAD~1"))
        self.assertTrue(any("left out" in note for note in applied["notes"]), applied)

    def test_a_divider_line_in_the_message_does_not_move_the_trailer(self) -> None:
        result = self.two(self.SIGN, self.SIGN)
        message = "Add a\n\nBefore the line.\n---\nAfter the line."
        code, applied = self.apply(result, [{"message": message, "paths": ["a.txt"]}, self.SPLIT[1]])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.message("HEAD~1"), f"{message}\n\n{self.SIGN}")

    def test_the_users_trailer_settings_cannot_drop_a_line(self) -> None:
        result = self.two(f"{self.SIGN}\n{self.PAT}", f"{self.SIGN}\n{self.PAT}")
        self.git("config", "trailer.ifmissing", "doNothing")
        self.git("config", "trailer.ifexists", "doNothing")
        self.git("config", "trailer.where", "start")
        code, applied = self.apply(result, self.SPLIT)
        self.assertEqual(code, 0, applied)
        for rev in ("HEAD", "HEAD~1"):
            self.assertEqual(self.message(rev).split("\n")[-2:], [self.SIGN, self.PAT])

    def test_odd_spellings_are_the_same_line(self) -> None:
        result = self.two("Co-authored-by:Pat Doe <pat@example.com>",
                          "Body.\n\nCO-AUTHORED-BY :\tPat Doe  <pat@example.com>")
        self.assertEqual(result["coauthors"], [{"line": self.PAT, "commits": 2, "onEvery": True}])
        code, applied = self.apply(result, self.SPLIT)
        self.assertEqual(code, 0, applied)
        for rev in ("HEAD", "HEAD~1"):
            self.assertEqual(self.message(rev).split("\n")[-1], self.PAT)

    def test_an_oddly_spelled_line_on_one_commit_still_needs_a_place(self) -> None:
        result = self.two("Co-authored-by:Pat Doe <pat@example.com>", "")
        stopped = self.assert_stopped(self.apply(result, self.SPLIT), "leaves out co-author lines")
        self.assertEqual(stopped["missing"], [self.PAT])
        placed = [{"message": "Add a\n\nco-authored-by:  Pat Doe <pat@example.com>", "paths": ["a.txt"]},
                  self.SPLIT[1]]
        code, applied = self.apply(result, placed)
        self.assertEqual(code, 0, applied)
        code, again = self.tidy("inspect")
        self.assertEqual(code, 0, again)

    def test_a_line_already_in_the_plan_message_is_not_added_twice(self) -> None:
        result = self.two(self.SIGN, self.SIGN)
        code, applied = self.apply(result, [{"message": f"Add a\n\nsigned-off-by:Test User <me@example.com>",
                                             "paths": ["a.txt"]}, self.SPLIT[1]])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.message("HEAD~1").casefold().count("signed-off-by"), 1)

    def test_a_line_quoted_in_the_body_is_not_added_as_a_sign_off_and_not_dropped_unasked(self) -> None:
        quoted = "Signed-off-by: Someone Quoted <quoted@example.com>"
        result = self.two(self.QUOTED, self.QUOTED)
        self.assertEqual(result["signoffs"], [])
        self.assertEqual(result["signoffsToPlace"], [{"line": quoted, "commits": 2}])
        stopped = self.assert_stopped(self.apply(result, self.SPLIT), "leaves out credit lines")
        self.assertEqual(stopped["missing"], [quoted])
        code, applied = self.apply(result, self.SPLIT, dropTrailers=[quoted])
        self.assertEqual(code, 0, applied)
        self.assertNotIn("Signed-off-by", self.message("HEAD"))

    def test_a_quoted_line_in_the_new_message_does_not_stand_in_for_the_real_one(self) -> None:
        result = self.two(self.SIGN, self.SIGN)
        quoting = f"Add a\n\nThe guide says to end with:\n\n{self.SIGN}\n\nSo we do."
        code, applied = self.apply(result, [{"message": quoting, "paths": ["a.txt"]}, self.SPLIT[1]])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.message("HEAD~1"), f"{quoting}\n\n{self.SIGN}")

    def test_the_users_separator_setting_does_not_stop_a_sign_off(self) -> None:
        result = self.two(self.SIGN, self.SIGN)
        self.git("config", "trailer.separators", "=")
        code, applied = self.apply(result, self.SPLIT)
        self.assertEqual(code, 0, applied)
        for rev in ("HEAD", "HEAD~1"):
            self.assertEqual(self.message(rev).split("\n")[-1], self.SIGN)

    def test_a_co_author_line_right_under_a_sentence_is_kept(self) -> None:
        self.assert_carried(self.two_alike(f"We wrote this together.\n{self.PAT}"))

    def test_a_co_author_line_broken_over_two_lines_is_one_line(self) -> None:
        self.assert_carried(self.two_alike("Co-authored-by: Pat Doe\n <pat@example.com>"))


class CreditLineTests(Sandbox):
    """A credit line is never dropped unasked, wherever it stands in a message: in a
    paragraph of its own above another trailer paragraph, right under a sentence, or in
    the middle of the text."""

    ANN = "Co-authored-by: Ann Other <ann@example.com>"
    SIGN = "Signed-off-by: Test User <me@example.com>"
    LONG = "One line of text.\nA second line.\nA third line.\nA fourth line."

    def first_with(self, body: str) -> dict:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"}, body=body)
        self.commit("wip", {"b.txt": "b\n"})
        return self.inspect()

    def assert_must_be_placed(self, result: dict) -> None:
        self.assertEqual(result["coauthors"], [{"line": self.ANN, "commits": 1, "onEvery": False}])
        stopped = self.assert_stopped(self.apply(result, self.ONE), "leaves out co-author lines")
        self.assertEqual(stopped["missing"], [self.ANN])

    def first_saying(self, message: str) -> dict:
        self.pushed_base()
        self.write("a.txt", "a\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        self.commit("wip", {"b.txt": "b\n"})
        return self.inspect()

    def test_a_co_author_paragraph_above_a_sign_off_paragraph(self) -> None:
        result = self.first_with(f"Body text.\n\n{self.ANN}\n\n{self.SIGN}")
        self.assertEqual(result["signoffs"], [self.SIGN])
        self.assert_must_be_placed(result)

    def test_a_co_author_above_another_trailer_paragraph(self) -> None:
        self.assert_must_be_placed(self.first_with(f"Body text.\n{self.ANN}\n\nRefs: #12"))

    def test_a_sign_off_above_a_change_id_paragraph(self) -> None:
        result = self.first_with(f"{self.SIGN}\n\nChange-Id: I0123456789abcdef")
        self.assertEqual(result["signoffs"], [self.SIGN])
        code, applied = self.apply(result, self.ONE)
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.message("HEAD").split("\n")[-1], self.SIGN)

    def test_a_folded_co_author_under_a_sentence_keeps_its_address(self) -> None:
        self.assert_must_be_placed(
            self.first_with("We wrote this together.\nCo-authored-by: Ann Other\n <ann@example.com>"))

    def test_a_sign_off_with_a_note_under_it_is_read_as_git_reads_it(self) -> None:
        # Only git's own reading finds this one, and the user's separator setting must not hide it.
        self.pushed_base()
        self.git("config", "trailer.separators", "=")
        self.commit("Add a", {"a.txt": "a\n"}, body=f"{self.SIGN}\n[edited on the way in]")
        self.commit("wip", {"b.txt": "b\n"})
        self.assertEqual(self.inspect()["signoffs"], [self.SIGN])

    def test_a_divider_line_does_not_hide_a_sign_off_with_a_note_under_it(self) -> None:
        result = self.first_with(f"Text.\n---\nnot a patch\n\n{self.SIGN}\n[edited on the way in]")
        self.assertEqual(result["signoffs"], [self.SIGN])

    def test_credit_lines_on_your_own_merge_commit_are_carried(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.git("switch", "-q", "-c", "side", "origin/main")
        self.commit("Add b", {"b.txt": "b\n"})
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", f"Merge side\n\n{self.ANN}\n{self.SIGN}", "side")
        self.git("branch", "-D", "side")
        self.commit("wip", {"c.txt": "c\n"})
        result = self.inspect()
        self.assertEqual(result["signoffs"], [self.SIGN])
        self.assertEqual(result["coauthors"], [{"line": self.ANN, "commits": 1, "onEvery": False}])
        everything = ["a.txt", "b.txt", "c.txt"]
        self.assert_stopped(self.apply(result, [{"message": "Add a, b and c", "paths": everything}]),
                            "leaves out co-author lines")
        code, applied = self.apply(result, [{"message": f"Add a, b and c\n\n{self.ANN}", "paths": everything}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.message("HEAD").split("\n")[-2:], [self.ANN, self.SIGN])

    def test_a_co_author_line_counts_wherever_it_stands(self) -> None:
        shapes = {
            "above an issue line": f"Add a\n\n{self.ANN}\nFixes #12",
            "above a paragraph that is not trailers": f"Add a\n\nBody.\n\n{self.ANN}\n\n[skip ci]",
            "indented": f"Add a\n\nBody.\n\n    {self.ANN}",
            "as a list item": f"Add a\n\nThanks to:\n- {self.ANN}",
            "right under the subject": f"Add a\n{self.ANN}",
            "between two sentences": f"Add a\n\nThis fixes it.\n{self.ANN}\nSee also the docs.",
            "in a numbered list": f"Add a\n\nThanks to:\n1. {self.ANN}\n2. someone else\n\nMore text.",
            "after a bullet sign": f"Add a\n\nThanks to:\n• {self.ANN}\n\nMore text.",
            "quoted": f"Add a\n\n> {self.ANN}\n\nMore text.",
            "in brackets inside a sentence": f"Add a\n\nWith help ({self.ANN}).\n\nMore text.",
            "the value on the next line": f"Add a\n\nCo-authored-by:\n Ann Other <ann@example.com>\n\nMore text.",
            "with an equals sign": f"Add a\n\nCo-authored-by=Ann Other <ann@example.com>\n\nMore text.",
            "with a space for a hyphen": "Add a\n\nCo-authored by: Ann Other <ann@example.com>\n\nMore text.",
            "without the colon": "Add a\n\nCo-authored-by Ann Other <ann@example.com>\n\nMore text.",
            "in the subject": f"Add a ({self.ANN})",
            "in bold": "Add a\n\n**Co-authored-by:** Ann Other <ann@example.com>\n\nMore text.",
            "in a comment": f"Add a\n\n<!-- {self.ANN} -->\n\nMore text.",
        }
        for i, (shape, message) in enumerate(shapes.items()):
            with self.subTest(shape):
                self.repo, self.remote = self.tmp / f"work{i}", self.tmp / f"remote{i}.git"
                result = self.first_saying(message)
                self.assertEqual(result["coauthors"], [{"line": self.ANN, "commits": 1, "onEvery": False}])
                stopped = self.assert_stopped(self.apply(result, self.ONE), "leaves out co-author lines")
                self.assertEqual(stopped["missing"], [self.ANN])

    def test_a_sentence_about_credit_lines_is_not_one(self) -> None:
        result = self.first_saying("Add a\n\nThe Co-authored-by: line is what the site reads.\n\nMore text.")
        self.assertEqual(result["coauthors"], [])
        code, applied = self.apply(result, self.ONE)
        self.assertEqual(code, 0, applied)

    def test_a_sign_off_in_a_numbered_list_is_placed_by_the_plan(self) -> None:
        result = self.first_saying(f"Add a\n\nSigned by:\n1. {self.SIGN}\n\nMore text.")
        self.assertEqual(result["signoffsToPlace"], [{"line": self.SIGN, "commits": 1}])
        self.assert_stopped(self.apply(result, self.ONE), "leaves out credit lines")

    def test_a_sign_off_that_is_not_at_the_end_is_placed_by_the_plan(self) -> None:
        result = self.first_saying(f"Add a\n\n{self.SIGN}\n\nCloses #3")
        self.assertEqual(result["signoffs"], [])
        self.assertEqual(result["signoffsToPlace"], [{"line": self.SIGN, "commits": 1}])
        stopped = self.assert_stopped(self.apply(result, self.ONE), "leaves out credit lines")
        self.assertEqual(stopped["missing"], [self.SIGN])
        placed = f"Add a and b\n\n{self.SIGN}\n\nCloses #3"
        code, applied = self.apply(result, [{"message": placed, "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.message("HEAD"), placed)

    def test_a_sign_off_from_one_commit_goes_on_every_new_one_and_the_run_says_so(self) -> None:
        result = self.first_saying(f"Add a\n\n{self.SIGN}")
        code, applied = self.apply(result, [{"message": "Add a", "paths": ["a.txt"]},
                                            {"message": "Add b", "paths": ["b.txt"]}])
        self.assertEqual(code, 0, applied)
        for rev in ("HEAD", "HEAD~1"):
            self.assertEqual(self.message(rev).split("\n")[-1], self.SIGN)
        self.assertTrue(any("on only some of the original commits" in note and self.SIGN in note
                            for note in applied["notes"]), applied)

    def test_a_sign_off_closes_a_message_in_the_shapes_people_write(self) -> None:
        # In each of these git itself reads no trailer, and the sign-off still closes the message.
        shapes = {
            "a paragraph above the co-author paragraph": f"Add a\n\nBody.\n\n{self.SIGN}\n\n{self.ANN}",
            "right under a long paragraph": f"Add a\n\n{self.LONG}\n{self.SIGN}",
            "folded under a long paragraph": f"Add a\n\n{self.LONG}\nSigned-off-by: Test User\n <me@example.com>",
        }
        for i, (shape, message) in enumerate(shapes.items()):
            with self.subTest(shape):
                self.repo, self.remote = self.tmp / f"work{i}", self.tmp / f"remote{i}.git"
                result = self.first_saying(message)
                self.assertEqual(result["signoffs"], [self.SIGN])
                self.assertEqual(result["signoffsToPlace"], [])

    def test_a_sign_off_line_between_other_lines_does_not_close_the_message(self) -> None:
        result = self.first_saying(f"Add a\n\n{self.LONG}\n{self.SIGN}\n{self.LONG}")
        self.assertEqual(result["signoffs"], [])
        self.assertEqual(result["signoffsToPlace"], [{"line": self.SIGN, "commits": 1}])


class EncodingTests(Sandbox):
    """Messages and file names that are not UTF-8."""

    JOERG = "Signed-off-by: J\u00f6rg M\u00fcller <joerg@example.com>"
    JUERGEN = "Signed-off-by: J\u00fcrgen M\u00fcller <j@example.com>"

    def latin1_commit(self, subject: str, files: dict) -> None:
        for path, content in files.items():
            self.write(path, content)
        self.git("add", "-A")
        message = self.tmp / "message.txt"
        message.write_bytes(f"{subject}\n\n{self.JOERG}\n".encode("iso-8859-1"))
        self.git("commit", "-q", "-F", str(message))

    def test_a_file_name_with_a_carriage_return_is_regrouped_like_any_other(self) -> None:
        # macOS keeps a folder's own icon in a file named `Icon` and a carriage return.
        self.pushed_base()
        blob = subprocess.run([GIT, "hash-object", "-w", "--stdin"], cwd=str(self.repo), env=self.env,
                              input=b"", capture_output=True, check=True).stdout.decode().strip()
        # Straight into the index: Windows cannot have a file of that name in a folder, and
        # git there takes the name only with this setting off.
        self.git("config", "core.protectNTFS", "false")
        self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},Icon\r")
        self.git("commit", "-q", "-m", "Add the folder's icon")
        self.write("a.txt", "a\n")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "wip")
        tree = self.tree()
        result = self.inspect()
        self.assertEqual(sorted(f["path"] for f in result["files"]), ["Icon\r", "a.txt"])
        code, applied = self.apply(result, [{"message": "Add a, and the folder's icon",
                                             "paths": ["Icon\r", "a.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.tree(), tree)
        self.assertEqual(self.subjects(), ["Add a, and the folder's icon"])

    def test_a_name_with_an_accent_comes_through_another_commit_encoding(self) -> None:
        self.pushed_base()
        self.git("config", "i18n.commitEncoding", "ISO-8859-1")
        self.latin1_commit("Add a", {"a.txt": "a\n"})
        self.latin1_commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertEqual(result["signoffs"], [self.JOERG])
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        read = self.git("-c", "i18n.logOutputEncoding=UTF-8", "log", "-1", "--format=%B")
        self.assertEqual(read, f"Add a and b\n\n{self.JOERG}")
        raw = subprocess.run([GIT, "cat-file", "commit", "HEAD"], cwd=str(self.repo), env=self.env,
                             capture_output=True).stdout
        self.assertIn(self.JOERG.encode("utf-8"), raw)
        self.assertNotIn(b"\nencoding ", raw)

    def test_a_file_name_that_is_not_utf_8_stops_the_run(self) -> None:
        self.pushed_base()
        blob = self.git("hash-object", "-w", "README.md")
        entry = b"100644 " + blob.encode("ascii") + b"\tcaf\xe9.txt\0"
        subprocess.run([GIT, "update-index", "-z", "--index-info"], cwd=str(self.repo), env=self.env,
                       input=entry, check=True)
        self.git("commit", "-q", "-m", "feat: add a file with an old-style name")
        tip = self.head()
        self.assert_stopped(self.tidy("inspect"), "is not valid UTF-8")
        self.assertEqual(self.head(), tip)

    def test_a_message_that_is_not_utf_8_and_names_no_encoding_keeps_its_letters(self) -> None:
        self.pushed_base()
        for subject, name in (("Add a", "a.txt"), ("wip", "b.txt")):
            self.commit(subject, {name: "x\n"})
            # `git commit` would turn the message into UTF-8 itself; an older tool did not.
            made = subprocess.run([GIT, "cat-file", "commit", "HEAD"], cwd=str(self.repo), env=self.env,
                                  capture_output=True, check=True).stdout
            old = made.split(b"\n\n", 1)[0] + f"\n\n{subject}\n\n{self.JUERGEN}\n".encode("iso-8859-1")
            sha = subprocess.run([GIT, "hash-object", "-t", "commit", "-w", "--stdin"], cwd=str(self.repo),
                                 env=self.env, input=old, capture_output=True, check=True).stdout
            self.git("update-ref", "refs/heads/main", sha.decode("ascii").strip())
        result = self.inspect()
        self.assertEqual(result["signoffs"], [self.JUERGEN])
        self.assertTrue(any("read as Latin-1" in note for note in result["notes"]), result)
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        raw = subprocess.run([GIT, "cat-file", "commit", "HEAD"], cwd=str(self.repo), env=self.env,
                             capture_output=True).stdout
        self.assertIn(self.JUERGEN.encode("utf-8"), raw)


class NarrowCloneTests(Sandbox):
    """A clone that follows only some branches of the remote. Nothing local says what was
    pushed on the others, so inspect fetches them all for the run, and stops where it cannot."""

    FETCHED = "every branch was fetched for this run"

    def pushed_side_branch(self) -> str:
        """feat/side with two pushed commits; returns its tip."""
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/side")
        self.commit("feat: side work", {"s.txt": "s\n"})
        pushed = self.commit("feat: more side work", {"s2.txt": "s2\n"})
        self.git("push", "-q", "origin", "feat/side")
        # A tag on a third branch: fetching every branch must not bring tags along.
        self.git("switch", "-q", "-c", "feat/other", "main")
        self.commit("feat: other work", {"o.txt": "o\n"})
        self.git("tag", "v9")
        self.git("push", "-q", "origin", "feat/other", "v9")
        self.git("switch", "-q", "feat/side")
        return pushed

    def clone_on_side(self, name: str = "feat/side", *how: str) -> str:
        """A clone that follows main only, with one new commit on top of the pushed feat/side
        under the local name `name`. Returns the pushed tip."""
        pushed = self.pushed_side_branch()
        clone = self.tmp / "clone"
        self.git("clone", "-q", *(how or ("--single-branch", "--branch", "main")), self.remote.as_uri(),
                 str(clone), cwd=self.tmp)
        self.repo = clone
        self.git("fetch", "-q", *(("--depth", "5") if "--depth" in how else ()), "origin", "feat/side")
        self.git("switch", "-q", "-c", name, "FETCH_HEAD")
        self.commit("feat: new local work", {"n.txt": "n\n"})
        return pushed

    def fetch_setting(self) -> str:
        return self.git("config", "--get-all", "remote.origin.fetch", check=False)

    def assert_only_the_new_commit(self, pushed: str) -> None:
        setting, tags = self.fetch_setting(), self.git("tag")
        result = self.inspect()
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: new local work"])
        self.assertEqual(result["base"], pushed)
        self.assertTrue(any(self.FETCHED in note for note in result["notes"]), result)
        self.assertEqual(self.fetch_setting(), setting)  # the clone's settings are not changed
        self.assertEqual(self.git("tag"), tags)  # and no tag arrives with the branches

    def narrow_clone_with_two_commits(self) -> tuple[dict, str]:
        self.pushed_base()
        clone = self.tmp / "clone"
        self.git("clone", "-q", "--single-branch", "--branch", "main", self.remote.as_uri(), str(clone),
                 cwd=self.tmp)
        self.repo = clone
        self.git("switch", "-q", "-c", "feat/x")
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        return self.inspect(), tip

    def test_fetching_finds_the_pushed_commits(self) -> None:
        self.assert_only_the_new_commit(self.clone_on_side())

    def test_pushed_commits_under_another_local_name_are_found(self) -> None:
        self.assert_only_the_new_commit(self.clone_on_side("feat/side-part-2"))

    def test_a_shallow_clone_finds_the_pushed_commits_too(self) -> None:
        self.assert_only_the_new_commit(self.clone_on_side("hotfix", "--depth", "1"))

    def test_a_remote_without_a_fetch_setting_is_fetched_too(self) -> None:
        self.pushed_base()
        self.commit("feat: pushed work", {"p.txt": "p\n"})
        self.git("push", "-q", "origin", "main")
        pushed = self.head()
        clone = self.tmp / "clone"
        self.git("init", "-q", "-b", "main", str(clone), cwd=self.tmp)
        self.repo = clone
        self.git("config", "remote.origin.url", self.remote.as_uri())  # an address and nothing else
        self.git("pull", "-q", "origin", "main")
        self.git("switch", "-q", "-c", "feat/side")
        self.commit("feat: new local work", {"n.txt": "n\n"})
        self.assert_only_the_new_commit(pushed)

    def test_stops_without_a_fetch(self) -> None:
        self.clone_on_side()
        tip = self.head()
        stopped = self.assert_stopped(self.tidy("inspect", "--no-fetch"), "follows only some branches of origin")
        self.assertIn("without --no-fetch", stopped["next"])
        self.assertEqual(self.head(), tip)

    def test_a_failed_fetch_stops_and_leaves_no_trace(self) -> None:
        self.clone_on_side()
        setting = self.fetch_setting()
        self.git("remote", "set-url", "origin", (self.tmp / "missing.git").as_posix())
        self.assert_stopped(self.tidy("inspect"), "fetching its branches failed")
        self.assertEqual(self.fetch_setting(), setting)
        # Nothing the failed run left behind lets a later run trust what it never saw.
        self.assert_stopped(self.tidy("inspect", "--no-fetch"), "follows only some branches of origin")

    def test_a_branch_the_remote_does_not_have_is_tidied(self) -> None:
        self.clone_on_side()
        self.git("switch", "-q", "-c", "feat/new", "origin/main")
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertEqual(len(result["commits"]), 2)
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add a and b"])

    def test_a_setting_that_leaves_a_branch_out_counts_as_narrow(self) -> None:
        pushed = self.pushed_side_branch()
        clone = self.tmp / "clone"
        self.git("clone", "-q", self.remote.as_uri(), str(clone), cwd=self.tmp)
        self.repo = clone
        self.git("config", "--add", "remote.origin.fetch", "^refs/heads/feat/side")
        self.git("update-ref", "-d", "refs/remotes/origin/feat/side")
        self.git("switch", "-q", "-c", "feat/mine", pushed)
        self.commit("feat: new local work", {"n.txt": "n\n"})
        self.assert_only_the_new_commit(pushed)

    def test_apply_sees_a_push_made_after_inspect(self) -> None:
        result, tip = self.narrow_clone_with_two_commits()
        self.git("push", "-q", "origin", "feat/x")  # moves no tracking ref in this clone
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertIn("nothing", applied)
        self.assertEqual(self.head(), tip)

    def test_apply_stops_when_the_remote_cannot_be_asked_again(self) -> None:
        result, tip = self.narrow_clone_with_two_commits()
        self.git("remote", "set-url", "origin", (self.tmp / "missing.git").as_posix())
        self.assert_stopped(self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}]),
                            "fetching its branches failed")
        self.assertEqual(self.head(), tip)

    def test_a_remote_that_was_never_fetched_must_answer(self) -> None:
        self.pushed_base()
        self.commit("feat: pushed work", {"p.txt": "p\n"})
        self.git("push", "-q", "origin", "main")
        pushed = self.head()
        self.git("remote", "remove", "origin")  # takes the record of its branches with it
        self.git("remote", "add", "origin", (self.tmp / "missing.git").as_posix())
        tip = self.commit("feat: new local work", {"n.txt": "n\n"})
        self.assert_stopped(self.tidy("inspect", "--no-fetch"), "has no record of the branches of origin")
        self.assert_stopped(self.tidy("inspect"), "fetching its branches failed")
        self.assertEqual(self.head(), tip)
        self.git("remote", "set-url", "origin", self.remote.as_posix())
        result = self.inspect()
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: new local work"])
        self.assertEqual(result["base"], pushed)

    def test_a_second_remote_that_is_narrow_is_fetched_too(self) -> None:
        pushed = self.pushed_side_branch()
        clone = self.tmp / "clone"
        self.git("clone", "-q", "--single-branch", "--branch", "main", self.remote.as_uri(), str(clone),
                 cwd=self.tmp)
        fork = self.tmp / "fork.git"
        self.git("init", "-q", "--bare", "-b", "main", str(fork), cwd=self.tmp)
        self.repo = clone
        self.git("remote", "add", "fork", fork.as_uri())
        self.git("config", "remote.pushDefault", "fork")  # pushes go to the fork, which is followed in full
        self.git("fetch", "-q", "origin", "feat/side")
        self.git("switch", "-q", "-c", "feat/mine", "FETCH_HEAD")
        self.commit("feat: new local work", {"n.txt": "n\n"})
        result = self.inspect()
        self.assertEqual(result["remote"], "fork")
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: new local work"])
        self.assertEqual(result["base"], pushed)


class TrackingRefTests(Sandbox):
    """What is already pushed is read from the remote-tracking refs, wherever this clone
    keeps them, and from the commits a shallow clone is cut off at."""

    def git_calls(self) -> int:
        trace = self.tmp / "trace.txt"
        trace.unlink(missing_ok=True)
        self.env["GIT_TRACE"] = str(trace)
        try:
            self.inspect("--no-fetch")
        finally:
            del self.env["GIT_TRACE"]
        return sum("trace: built-in: git" in line
                   for line in trace.read_text(encoding="utf-8", errors="replace").split("\n"))

    def test_remote_branches_kept_under_another_name_count_as_pushed(self) -> None:
        self.pushed_base()
        self.git("config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/mirror/*")
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.git("fetch", "-q", "origin")
        self.git("switch", "-q", "-c", "feat/y")
        pushed = self.commit("feat: pushed work", {"p.txt": "p\n"})
        self.git("push", "-q", "origin", "feat/y")
        self.assertIn("refs/remotes/mirror/feat/y", self.refs("refs/remotes/"))
        self.assertNotIn("refs/remotes/origin/feat/y", self.refs("refs/remotes/"))
        self.commit("feat: new local work", {"n.txt": "n\n"})
        for how in (("--no-fetch",), ()):  # read from where the clone keeps them, fetch or no fetch
            result = self.inspect(*how)
            self.assertEqual(result["base"], pushed)
            self.assertEqual([c["subject"] for c in result["commits"]], ["feat: new local work"])
            self.assertNotIn("refs/remotes/origin/feat/y", self.refs("refs/remotes/"))  # no second copy

    def test_remote_branches_kept_outside_refs_remotes_are_fetched_for_the_run(self) -> None:
        self.pushed_base()  # leaves refs/remotes/origin/main behind, which goes stale from here on
        self.git("config", "remote.origin.fetch", "+refs/heads/*:refs/mirror/*")
        self.git("fetch", "-q", "origin")
        self.git("switch", "-q", "-c", "feat/y")
        pushed = self.commit("feat: pushed work", {"p.txt": "p\n"})
        self.git("push", "-q", "origin", "feat/y")
        self.assertNotIn("refs/remotes/origin/feat/y", self.refs("refs/remotes/"))
        self.commit("feat: new local work", {"n.txt": "n\n"})
        result = self.inspect()
        self.assertEqual(result["base"], pushed)
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: new local work"])
        self.assertTrue(any("every branch was fetched for this run" in note for note in result["notes"]), result)

    def test_the_commit_a_shallow_clone_is_cut_off_at_counts_as_pushed(self) -> None:
        self.make_repo()
        self.commit("chore: start the project", {"README.md": "start\n"})
        self.commit("feat: second", {"a.txt": "a\n"})
        cut = self.commit("feat: third", {"b.txt": "b\n"})
        self.git("push", "-q", "origin", "main")
        work, clone = self.repo, self.tmp / "shallow"
        self.git("clone", "-q", "--depth", "1", self.remote.as_uri(), str(clone), cwd=self.tmp)
        self.repo = clone
        self.git("switch", "-q", "-c", "feat/x")
        self.commit("Add c", {"c.txt": "c\n"})
        self.commit("wip", {"d.txt": "d\n"})
        # The remote moves on and the clone follows it, still shallow ...
        self.repo = work
        self.commit("feat: fourth", {"e.txt": "e\n"})
        self.git("push", "-q", "origin", "main")
        self.repo = clone
        self.git("fetch", "-q", "--depth", "1", "origin", "main")
        self.git("branch", "-f", "main", "origin/main")
        # ... and in time git forgets that origin/main was ever at the older commit.
        self.git("reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all")
        result = self.inspect()
        self.assertEqual(result["base"], cut)
        self.assertEqual([c["subject"] for c in result["commits"]], ["Add c", "wip"])
        code, applied = self.apply(result, [{"message": "Add c and d", "paths": ["c.txt", "d.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.head("HEAD~1"), cut)

    def test_tracking_refs_with_no_remote_behind_them_count_as_pushed(self) -> None:
        # git-p4 and git-svn keep what they sent under refs/remotes/ with no [remote] section.
        self.make_repo(remote=False)
        self.commit("feat: imported change 1", {"one.txt": "1\n"})
        sent = self.commit("feat: imported change 2", {"two.txt": "2\n"})
        self.git("update-ref", "refs/remotes/p4/master", sent)
        self.commit("feat: local work", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertEqual(result["base"], sent)
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: local work", "wip"])
        code, applied = self.apply(result, [{"message": "feat: local work", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.head("HEAD~1"), sent)

    def test_a_branch_deleted_on_the_remote_still_counts_as_pushed_where_fetches_prune(self) -> None:
        # The tracking ref is the only record here that those commits were pushed.
        self.pushed_base()
        self.git("switch", "-q", "-c", "feat/thing")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", "feat/thing")
        self.git("update-ref", "-d", "refs/heads/feat/thing", cwd=self.remote)
        self.git("config", "fetch.prune", "true")
        self.commit("feat: add b", {"b.txt": "b\n"})
        result = self.inspect()
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: add b"])
        self.assertIn("refs/remotes/origin/feat/thing", self.refs("refs/remotes/origin/"))

    def test_more_remote_branches_do_not_mean_more_git_calls(self) -> None:
        base = self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        few = self.git_calls()
        self.assertGreater(few, 5, "git did not write down its calls, so this proves nothing")
        self.git("push", "-q", "origin", *[f"{base}:refs/heads/team/b{i}" for i in range(30)])
        self.assertEqual(len(self.refs("refs/remotes/origin/team/")), 30)
        self.assertLess(self.git_calls() - few, 5)


class TakenOffTheRemoteTests(Sandbox):
    """Commits that were on the remote and are gone from it stop the run. Whatever else
    stops it too, the way out is to ask the user, never `mark` alone."""

    def taken_off(self) -> None:
        base = self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", "main")
        self.git("push", "-q", "--force", "origin", f"{base}:main")  # someone removes it again

    def on_a_branch_then_taken_off(self, remote_branch: str) -> None:
        base = self.pushed_base()
        self.git("switch", "-q", "-c", "feat/thing")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", f"HEAD:{remote_branch}")
        self.git("push", "-q", "--force", "origin", f"{base}:{remote_branch}")
        self.git("config", "--add", "tidy.pointer", "*")

    def test_stops_when_commits_were_force_pushed_away(self) -> None:
        base = self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", "main")
        self.git("push", "-q", "--force", "origin", f"{base}:main")  # someone removes it again
        self.assert_stopped(self.tidy("inspect"), "were on the remote before and are gone now")

    def test_a_deploy_pointer_branch_does_not_count_as_pushed(self) -> None:
        base = self.pushed_base()
        self.git("switch", "-q", "-c", "feat/thing")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", "HEAD:build/preview")
        self.git("push", "-q", "--force", "origin", f"{base}:build/preview")
        self.assert_stopped(self.tidy("inspect"), "were on the remote before and are gone now")
        self.git("config", "--add", "tidy.pointer", "build/*")
        self.assertEqual(len(self.inspect()["commits"]), 1)

    def test_commits_someone_took_off_the_remote_are_never_sent_straight_to_mark(self) -> None:
        base = self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", "main")
        self.git("push", "-q", "--force", "origin", f"{base}:main")  # someone removes it again
        stopped = self.assert_stopped(self.tidy("inspect"), "were on the remote before and are gone now")
        self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)
        self.assertIn("Only if they say these commits may go back on the remote", stopped["next"])
        self.assertIn("mark --put-back", stopped["next"])
        # `mark` alone refuses too, whether or not inspect ran first.
        refused = self.assert_stopped(self.tidy("mark"), "were on the remote before and are gone now")
        self.assertTrue(refused["next"].startswith("Ask the user"), refused)
        self.assertEqual(self.refs("refs/tidied/"), [])
        code, marked = self.tidy("mark", "--put-back")
        self.assertEqual(code, 0, marked)
        self.assertTrue(any("gone now" in note and "--put-back" in note for note in marked["notes"]), marked)
        self.assertEqual(self.refs("refs/tidied/"), ["refs/tidied/main"])

    def test_a_tag_on_them_does_not_hide_that_they_were_taken_off(self) -> None:
        self.taken_off()
        self.git("tag", "v1")
        stopped = self.assert_stopped(self.tidy("inspect"), "a tag points at commits")
        self.assertIn("gone now", stopped["stop"])
        self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)
        self.assertNotIn("already pass the checks", stopped["next"])

    def test_another_authors_commit_does_not_hide_that_they_were_taken_off(self) -> None:
        base = self.pushed_base()
        self.commit("their change", {"theirs.txt": "x\n"}, author="Other Person <other@example.com>")
        self.git("push", "-q", "origin", "main")
        self.git("push", "-q", "--force", "origin", f"{base}:main")
        stopped = self.assert_stopped(self.tidy("inspect"), "is authored by you")
        self.assertIn("gone now", stopped["stop"])
        self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)
        self.assertNotIn("already pass the checks", stopped["next"])

    def test_a_pointer_setting_never_covers_the_branch_being_tidied(self) -> None:
        self.on_a_branch_then_taken_off("feat/thing")
        stopped = self.assert_stopped(self.tidy("inspect"), "gone now")
        self.assertIn("never covers this branch", stopped["stop"])

    def test_a_pointer_setting_never_covers_a_long_lived_branch(self) -> None:
        self.on_a_branch_then_taken_off("main")
        self.assert_stopped(self.tidy("inspect"), "gone now")

    def test_mark_sends_commits_that_also_fail_its_rules_to_the_user(self) -> None:
        base = self.pushed_base()
        self.commit("wip", {"a.txt": "a\n"})
        self.git("push", "-q", "origin", "main")
        self.git("push", "-q", "--force", "origin", f"{base}:main")
        for call in (("mark",), ("mark", "--put-back")):
            with self.subTest(" ".join(call)):
                stopped = self.assert_stopped(self.tidy(*call), "cannot be recorded as they are")
                self.assertIn("gone now", stopped["stop"])
                self.assertTrue(stopped["next"].startswith("Ask the user"), stopped)
        self.assertEqual(self.refs("refs/tidied/"), [])


class _Deny(http.server.BaseHTTPRequestHandler):
    """A remote that wants a password for everything."""

    asked: list[str] = []  # every request it got

    def do_GET(self) -> None:
        _Deny.asked.append(self.path)
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="test"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *args) -> None:
        pass


class RemoteCallTests(Sandbox):
    """Calls to the remote never hang and never ask for a password. That holds for every
    git call, not only the fetch: in a partial clone git goes to the remote by itself, in
    the middle of any command, for a file it does not have yet."""

    def pushed_to_a_fork_only(self, *setting: str) -> None:
        """One commit that is on `fork` and not on origin, with no local record of it."""
        self.pushed_base()
        fork = self.tmp / "fork.git"
        self.git("init", "-q", "--bare", "-b", "main", str(fork), cwd=self.tmp)
        self.git("remote", "add", "fork", fork.as_posix())
        self.git("push", "-q", "fork", "main")
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("push", "-q", "fork", "main")
        self.git("update-ref", "refs/remotes/fork/main", "HEAD~1")  # as if it was pushed from elsewhere
        self.git("config", *setting)

    def password_program(self) -> Path:
        asked = self.tmp / "asked.txt"
        ask = self.tmp / "ask.sh"
        ask.write_bytes(f'#!/bin/sh\necho asked >> "{asked.as_posix()}"\necho secret\n'.encode("utf-8"))
        ask.chmod(0o755)
        self.git("config", "core.askPass", ask.as_posix())
        self.env.update(GIT_ASKPASS=ask.as_posix(), SSH_ASKPASS=ask.as_posix(), NO_PROXY="127.0.0.1",
                        no_proxy="127.0.0.1")
        self.env.pop("GIT_TERMINAL_PROMPT", None)
        return asked

    @unittest.skipUnless(has_bash(), "the stand-in remote is a shell command")
    def test_a_remote_that_never_answers_is_given_up_on(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        # git runs this in a shell in place of the remote's side of the fetch.
        late = self.tmp / "late.txt"
        # The inner brackets are a process whose parent has already ended: nothing leads
        # from git to it any more.
        self.git("config", "remote.origin.uploadpack",
                 f"( (sleep 12; echo late > '{late.as_posix()}') & ); sleep 60; git-upload-pack")
        self.git("config", "tidy.fetchTimeout", "3")
        started = time.time()
        result = self.inspect()
        ended = time.time()
        self.assertLess(ended - started, 90)
        self.assertTrue(any("fetching origin failed" in note and "no answer after 3 seconds" in note
                            for note in result["notes"]), result)
        self.assertEqual(len(result["commits"]), 1)
        # The programs git started for the call are ended with it, not left running.
        time.sleep(max(0.0, ended + 12 - time.time()))  # the stand-in would write 9 seconds from here
        self.assertFalse(late.exists(), "the stand-in remote went on running after the time limit")

    @unittest.skipUnless(os.name == "nt", "the job object is Windows' own")
    def test_a_helper_started_at_once_is_in_the_job_too(self) -> None:
        # git starts its helper at once and may end before it: the helper then has no parent
        # left, so only the job can still end it. The job must hold git before git runs.
        tidy = load_script()
        started, late = self.tmp / "started.txt", self.tmp / "late.txt"
        helper = (f"import time; open(r'{started}', 'w').close(); time.sleep(8); "
                  f"open(r'{late}', 'w').close()")
        parent = (f"import os, subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {helper!r}]); "
                  f"n = 0\nwhile not os.path.exists(r'{started}') and n < 300: time.sleep(0.1); n += 1")
        proc = subprocess.Popen([sys.executable, "-c", parent], creationflags=tidy.CREATE_SUSPENDED)
        self.addCleanup(proc.kill)
        time.sleep(1)  # where the helper used to start outside the job; suspended, nothing runs
        job, running = tidy.win_job(proc.pid, suspended=True)
        self.assertTrue(running)
        self.assertIsNotNone(job)
        try:
            proc.wait(timeout=30)  # the helper has started, and its parent is gone
            self.assertTrue(started.exists())
            job[0].TerminateJobObject(job[1], 1)
        finally:
            job[0].CloseHandle(job[1])
        time.sleep(9)
        self.assertFalse(late.exists(), "the helper was outside the job")

    @unittest.skipUnless(os.name == "nt", "only Windows starts git suspended")
    def test_a_git_that_cannot_be_resumed_is_started_again_the_plain_way(self) -> None:
        self.make_repo()
        tidy = load_script()
        tidy.REPO = self.repo
        asked: list[bool] = []
        real = tidy.win_job

        def cannot_resume(pid: int, suspended: bool = False):
            asked.append(suspended)
            return (None, False) if suspended else real(pid)

        with mock.patch.object(tidy, "win_job", cannot_resume):
            rc, why = tidy.net_git(["ls-remote", self.remote.as_posix()])
        self.assertEqual(rc, 0, why)
        self.assertEqual(asked, [True, False])

    def test_the_fetch_goes_to_the_remote_a_push_would_use(self) -> None:
        self.pushed_to_a_fork_only("remote.pushDefault", "fork")
        self.assertIn("nothing", self.inspect())  # so the fork was fetched, not origin

    def test_the_branchs_push_remote_is_the_one_fetched(self) -> None:
        self.pushed_to_a_fork_only("branch.main.pushRemote", "fork")
        self.assertIn("nothing", self.inspect())

    def test_the_branchs_remote_is_the_one_fetched(self) -> None:
        self.pushed_to_a_fork_only("branch.main.remote", "fork")
        self.assertIn("nothing", self.inspect())

    def test_the_branchs_own_push_remote_wins(self) -> None:
        self.pushed_to_a_fork_only("remote.pushDefault", "origin")
        self.git("config", "branch.main.pushRemote", "fork")
        self.assertIn("nothing", self.inspect())

    @unittest.skipUnless(has_bash(), "the stand-in ssh is a shell script")
    def test_ssh_is_told_not_to_ask(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        tools = self.tmp / "tools"
        tools.mkdir()
        said = self.tmp / "ssh-args.txt"
        ssh = tools / "ssh"
        ssh.write_bytes(f'#!/bin/sh\necho "$@" >> "{said.as_posix()}"\nexit 1\n'.encode("utf-8"))
        ssh.chmod(0o755)
        self.env["PATH"] = f"{tools}{os.pathsep}{self.env['PATH']}"
        self.git("remote", "set-url", "origin", "ssh://git@127.0.0.1:1/me/repo.git")
        self.git("ls-remote", "origin", check=False)
        if not said.exists():
            self.skipTest("this git runs an ssh of its own, not the first one on PATH")
        said.unlink()
        result = self.inspect()
        self.assertTrue(any("fetching origin failed" in note for note in result["notes"]), result)
        self.assertIn("BatchMode=yes", said.read_text(encoding="utf-8"))

    def test_the_reason_given_is_gits_own(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("remote", "set-url", "origin", (self.tmp / "missing.git").as_posix())
        note = next(n for n in self.inspect()["notes"] if "fetching origin failed" in n)
        self.assertIn("fatal:", note)
        self.assertNotIn("Please make sure", note)

    @unittest.skipUnless(has_bash(), "the stand-in password program is a shell script")
    def test_a_fetch_never_asks_for_a_password(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Deny)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        asked = self.tmp / "asked.txt"
        ask = self.tmp / "ask.sh"
        ask.write_bytes(f'#!/bin/sh\necho asked >> "{asked.as_posix()}"\necho secret\n'.encode("utf-8"))
        ask.chmod(0o755)
        self.git("remote", "set-url", "origin", f"http://127.0.0.1:{server.server_address[1]}/repo.git")
        self.git("config", "core.askPass", ask.as_posix())
        self.env.update(GIT_ASKPASS=ask.as_posix(), SSH_ASKPASS=ask.as_posix(), NO_PROXY="127.0.0.1",
                        no_proxy="127.0.0.1")
        self.env.pop("GIT_TERMINAL_PROMPT", None)
        result = self.inspect()
        self.assertTrue(any("fetching origin failed" in note for note in result["notes"]), result)
        self.assertFalse(asked.exists(), "the password program was run")
        self.assertEqual(len(result["commits"]), 1)

    @unittest.skipUnless(has_bash(), "the stand-in remote program is a shell script")
    def test_a_call_to_the_remote_is_told_not_to_ask(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        seen = self.tmp / "seen.txt"
        helper = self.tmp / "helper.sh"
        helper.write_bytes(f'#!/bin/sh\nenv > "{seen.as_posix()}"\nexit 1\n'.encode("utf-8"))
        helper.chmod(0o755)
        self.git("config", "protocol.ext.allow", "always")
        # The remote is a program git starts; what it is handed is what any helper would get.
        self.git("remote", "set-url", "origin",
                 "ext::sh " + helper.as_posix().replace("%", "%%").replace(" ", "% "))
        self.env.pop("GIT_TERMINAL_PROMPT", None)
        self.env.update(GIT_ASKPASS="ask", SSH_ASKPASS="ask")
        result = self.inspect()
        self.assertTrue(any("fetching origin failed" in note for note in result["notes"]), result)
        told = seen.read_text(encoding="utf-8", errors="replace").split("\n")
        self.assertIn("GIT_TERMINAL_PROMPT=0", told)
        self.assertIn("GCM_INTERACTIVE=never", told)
        self.assertIn("GIT_SSH_COMMAND=ssh -oBatchMode=yes", told)
        self.assertEqual([line for line in told if line.startswith(("GIT_ASKPASS=", "SSH_ASKPASS="))], [])

    @unittest.skipUnless(has_bash(), "the stand-in password program is a shell script")
    def test_a_file_git_fetches_on_demand_never_asks_for_a_password(self) -> None:
        seed = self.tmp / "seed"
        self.git("init", "-q", "-b", "main", str(seed), cwd=self.tmp)
        self.repo = seed
        self.commit("chore: start the project", {"README.md": "start\n", "docs/old.md": "old text\n" * 50})
        self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.tmp)
        self.git("config", "uploadpack.allowFilter", "true", cwd=self.remote)
        self.git("push", "-q", self.remote.as_posix(), "main")
        self.repo = self.tmp / "work"
        self.git("clone", "-q", "--filter=blob:none", "--sparse", self.remote.as_uri(), str(self.repo), cwd=self.tmp)
        missing = [line for line in self.git("rev-list", "--objects", "--missing=print", "HEAD").split("\n")
                   if line.startswith("?")]
        if not missing:
            self.skipTest("this git fetched every file at once")
        self.git("rm", "-q", "--sparse", "--cached", "docs/old.md")
        self.git("commit", "-q", "-m", "docs: drop the old page")
        self.commit("wip", {"note.txt": "n\n"})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Deny)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.git("remote", "set-url", "origin", f"http://127.0.0.1:{server.server_address[1]}/repo.git")
        asked = self.password_program()
        del _Deny.asked[:]
        self.run_tidy("inspect", "--no-fetch")  # the diff needs the file the clone left out
        self.assertTrue(_Deny.asked, "git never went to the remote, so this proves nothing")
        self.assertFalse(asked.exists(), "the password program was run")

    @unittest.skipUnless(has_bash(), "the stand-in password program is a shell script")
    def test_git_in_the_throwaway_checkout_is_told_not_to_ask(self) -> None:
        self.pushed_base()
        seen = self.tmp / "seen.txt"
        spy = self.tmp / "spy.sh"
        # A filter git runs for every file it checks out: it sees what any helper would be handed.
        spy.write_bytes(f'#!/bin/sh\nenv >> "{seen.as_posix()}"\ncat\n'.encode("utf-8"))
        spy.chmod(0o755)
        self.git("config", "filter.spy.smudge", f"sh {shlex.quote(spy.as_posix())}")
        self.commit("Add a", {"a.txt": "a\n", ".gitattributes": "*.txt filter=spy\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.password_program()
        seen.unlink(missing_ok=True)
        code, applied = self.apply(result, [{"message": "Add a", "paths": ["a.txt", ".gitattributes"]},
                                            {"message": "Add b", "paths": ["b.txt"]}], "--check", "true")
        self.assertEqual(code, 0, applied)
        told = seen.read_text(encoding="utf-8", errors="replace").split("\n")
        self.assertIn("GIT_TERMINAL_PROMPT=0", told)
        self.assertIn("GCM_INTERACTIVE=never", told)
        self.assertIn("GIT_SSH_COMMAND=ssh -oBatchMode=yes", told)
        self.assertEqual([line for line in told if line.startswith(("GIT_ASKPASS=", "SSH_ASKPASS="))], [])
        settings = [line.lower() for line in told if line.startswith("GIT_CONFIG_PARAMETERS=")]
        self.assertTrue(settings and all("core.askpass" in line for line in settings), settings)

    def test_a_remote_that_cannot_be_reached_is_a_note_not_a_stop(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("remote", "set-url", "origin", (self.tmp / "missing.git").as_posix())
        result = self.inspect()
        self.assertTrue(any("fetching origin failed" in note for note in result["notes"]), result)
        self.assertEqual(len(result["commits"]), 1)

    def test_no_fetch_skips_the_remote(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.git("remote", "set-url", "origin", (self.tmp / "missing.git").as_posix())
        result = self.inspect("--no-fetch")
        self.assertTrue(any("--no-fetch" in note for note in result["notes"]), result)
        self.assertFalse(any("failed" in note for note in result["notes"]), result)
        self.assertEqual(len(result["commits"]), 1)


def load_script():
    """The script as a module, for the few branches no run from outside can reach."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("tidy_under_test", TIDY)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses and typing look the module up by name
    spec.loader.exec_module(module)
    return module


class LongPathTests(Sandbox):
    """Windows, with the system's long-path setting off: a file whose full path is longer
    than 260 characters can be deleted only through the `\\\\?\\` form of its path. A check
    that installs packages leaves hundreds of such files."""

    @unittest.skipUnless(os.name == "nt", "the 260-character limit is Windows' own")
    def test_a_checkout_with_paths_past_the_old_limit_is_emptied(self) -> None:
        tidy = load_script()
        checkout = self.tmp / "tidy-abcd1234"
        deep = "\\\\?\\" + str(checkout.joinpath(*["d" * 40] * 7))
        os.makedirs(deep)
        with open(deep + "\\file.txt", "w", encoding="utf-8") as fh:
            fh.write("x\n")
        (checkout / ".git").write_text("gitdir: nowhere\n", encoding="utf-8")
        self.assertGreater(len(deep), 300)

        def limited(real):
            # What Windows does where the setting is off.
            def call(path, *args, **kw):
                text = os.fspath(path)
                if len(text) >= 260 and not text.startswith("\\\\?\\"):
                    raise FileNotFoundError(3, "The system cannot find the path specified", text)
                return real(path, *args, **kw)
            return call

        names = ("unlink", "rmdir", "scandir", "chmod", "lstat", "stat")
        with contextlib.ExitStack() as stack:
            for name in names:
                stack.enter_context(mock.patch.object(os, name, limited(getattr(os, name))))
            self.assertFalse(tidy.link_left(str(checkout)))
            tidy.empty_folder(str(checkout), keep=(".git",))
        self.assertEqual([entry.name for entry in checkout.iterdir()], [".git"])

    @unittest.skipUnless(os.name == "nt", "the 260-character limit is Windows' own")
    def test_what_a_check_left_past_the_old_limit_is_listed_and_deleted_before_the_next(self) -> None:
        # The clean between two checks lists the checkout, then deletes entry by entry.
        tidy = load_script()
        checkout = self.tmp / "tidy-abcd1234"
        parts = ["d" * 40] * 7
        deep = "\\\\?\\" + str(checkout.joinpath(*parts))
        os.makedirs(deep)
        with open(deep + "\\file.txt", "w", encoding="utf-8") as fh:
            fh.write("x\n")
        (checkout / "kept.txt").write_text("k\n", encoding="utf-8")
        (checkout / ".git").write_text("gitdir: nowhere\n", encoding="utf-8")
        name = "/".join([*parts, "file.txt"])
        self.assertGreater(len(str(checkout / name)), 300)

        def limited(real):
            def call(path, *args, **kw):
                text = os.fspath(path)
                if len(text) >= 260 and not text.startswith("\\\\?\\"):
                    raise FileNotFoundError(3, "The system cannot find the path specified", text)
                return real(path, *args, **kw)
            return call

        names = ("unlink", "rmdir", "scandir", "chmod", "lstat", "stat")
        with contextlib.ExitStack() as stack:
            for fn in names:
                stack.enter_context(mock.patch.object(os, fn, limited(getattr(os, fn))))
            files, links, folders = tidy.checkout_paths(str(checkout))
            self.assertEqual(files, {"kept.txt", name})
            self.assertEqual(links, set())
            self.assertIn("/".join(parts), folders)
            left = tidy.clear_left(str(checkout), [name], sorted(folders, key=lambda d: d.count("/"), reverse=True))
            self.assertFalse(left)
        self.assertEqual(sorted(entry.name for entry in checkout.iterdir()), [".git", "kept.txt"])

    def test_a_checkout_that_could_not_be_listed_counts_as_not_clean(self) -> None:
        self.assertTrue(load_script().clear_left(str(self.tmp / "tidy-abcd1234"), ["?"], []))

    def test_a_name_inside_the_checkout_is_joined_with_the_systems_own_separator(self) -> None:
        tidy = load_script()
        joined = tidy.in_checkout(str(self.tmp / "tidy-abcd1234"), "node_modules/pkg/index.js")
        self.assertTrue(joined.endswith(os.sep.join(["tidy-abcd1234", "node_modules", "pkg", "index.js"])), joined)
        if os.name == "nt":
            self.assertTrue(joined.startswith("\\\\?\\"), joined)
            self.assertNotIn("/", joined)

    @unittest.skipUnless(os.name == "nt", "the long form is Windows' own")
    def test_the_long_form_of_a_drive_a_share_and_a_long_form_path(self) -> None:
        tidy = load_script()
        self.assertEqual(tidy.long_form("C:\\Temp\\tidy-abcd1234"), "\\\\?\\C:\\Temp\\tidy-abcd1234")
        # A temp folder on a network share needs the UNC form, not the drive form.
        self.assertEqual(tidy.long_form("\\\\server\\share\\Temp\\tidy-abcd1234"),
                         "\\\\?\\UNC\\server\\share\\Temp\\tidy-abcd1234")
        for done in ("\\\\?\\C:\\Temp\\tidy-abcd1234", "\\\\?\\UNC\\server\\share\\tidy-abcd1234"):
            self.assertEqual(tidy.long_form(done), done)

    @unittest.skipIf(os.name == "nt", "elsewhere a path has no 260-character limit")
    def test_a_path_stays_as_it_is_outside_windows(self) -> None:
        self.assertEqual(load_script().long_form("tmp/tidy-abcd1234"), "tmp/tidy-abcd1234")


class LinkLeftBehindTests(Sandbox):
    """A link that cannot be removed from the throwaway checkout: git is never asked to
    remove that checkout, because git would delete what the link points at."""

    def link(self, target: Path, at: Path) -> None:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(at))
        else:
            os.symlink(target, at, target_is_directory=True)

    def checkout_with_a_link(self) -> tuple[Path, Path]:
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("the user's file\n", encoding="utf-8")
        checkout = self.tmp / "tidy-abcd1234"
        (checkout / "deps" / "inner").mkdir(parents=True)
        (checkout / ".git").write_text("gitdir: nowhere\n", encoding="utf-8")
        (checkout / "file.txt").write_text("x\n", encoding="utf-8")
        self.link(outside, checkout / "deps" / "inner" / "pkg")
        return checkout, outside

    def test_a_link_in_a_nested_folder_is_seen_and_a_folder_without_one_is_not(self) -> None:
        tidy = load_script()
        checkout, _ = self.checkout_with_a_link()
        self.assertTrue(tidy.link_left(str(checkout)))
        plain = self.tmp / "plain"
        (plain / "a" / "b").mkdir(parents=True)
        (plain / "a" / "b" / "f.txt").write_text("x\n", encoding="utf-8")
        self.assertFalse(tidy.link_left(str(plain)))

    def test_git_is_never_asked_to_remove_a_checkout_that_still_holds_a_link(self) -> None:
        tidy = load_script()
        checkout, outside = self.checkout_with_a_link()
        asked: list[list[str]] = []

        def refuse(path: str) -> None:
            raise OSError("the link cannot be removed")

        tidy.remove_link = refuse
        tidy.unmark_link = lambda path: None
        tidy.made_here = lambda path: True
        tidy.git = lambda args, **kw: (asked.append(list(args)), (0, "", ""))[1]
        notes: list[str] = []
        tidy.remove_worktree(str(checkout), notes)
        self.assertEqual([args for args in asked if args[:2] == ["worktree", "remove"]], [])
        self.assertTrue(checkout.is_dir())
        self.assertTrue(os.path.lexists(checkout / "deps" / "inner" / "pkg"))
        self.assertEqual((outside / "keep.txt").read_text(encoding="utf-8"), "the user's file\n")
        self.assertFalse((checkout / "file.txt").exists())  # everything else was still emptied
        self.assertEqual(len(notes), 1, notes)
        self.assertIn(checkout.as_posix(), notes[0])
        self.assertIn("still holds a link", notes[0])

    def test_with_the_link_gone_git_is_asked_as_before(self) -> None:
        tidy = load_script()
        checkout, outside = self.checkout_with_a_link()
        asked: list[list[str]] = []
        tidy.made_here = lambda path: True
        tidy.git = lambda args, **kw: (asked.append(list(args)), (0, "", ""))[1]
        notes: list[str] = []
        tidy.remove_worktree(str(checkout), notes)
        self.assertIn(["worktree", "remove", "--force", str(checkout)], asked)
        self.assertEqual((outside / "keep.txt").read_text(encoding="utf-8"), "the user's file\n")
        self.assertFalse(any("still holds a link" in note for note in notes), notes)


class EarlierRunTests(Sandbox):
    """A run leaves a state file while it works. A live run makes the next one wait, and a
    run whose process is gone is finished or cleaned up by the next. The state file is
    trusted for nothing: a folder, a backup ref or a marker is touched only when the
    repository itself shows it is that run's own."""

    def two_unpushed(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})

    def cleaned(self) -> dict:
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        return result

    def test_a_second_run_waits_for_a_live_one(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        state = self.repo / ".git" / "tidy-state.json"
        state.write_text(json.dumps({"pid": os.getpid(), "branch": "main"}), encoding="utf-8")
        self.assert_stopped(self.tidy("inspect"), "another tidy run is in progress")
        self.assertTrue(state.exists())

    @unittest.skipUnless(has_bash(), "the stand-in remote program is a shell script")
    def test_a_run_that_started_at_the_same_moment_keeps_its_state_and_this_one_stops(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        state = self.repo / ".git" / "tidy-state.json"
        other = json.dumps({"pid": os.getpid(), "branch": "main"})
        # The remote is a program git starts. It stands in for a second run that writes its
        # state file after this run has looked for one and before this run writes its own.
        helper = self.tmp / "helper.sh"
        helper.write_bytes(f"#!/bin/sh\necho '{other}' > \"{state.as_posix()}\"\nexit 1\n".encode("utf-8"))
        helper.chmod(0o755)
        self.git("config", "protocol.ext.allow", "always")
        self.git("remote", "set-url", "origin",
                 "ext::sh " + helper.as_posix().replace("%", "%%").replace(" ", "% "))
        outcome = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assert_stopped(outcome, "started here at the same moment")
        self.assertEqual(self.head(), tip)
        self.assertEqual(self.refs("refs/tidy-backup/"), [])
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), json.loads(other))

    def test_a_state_file_whose_process_number_now_belongs_to_another_program_does_not_block(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        state = self.repo / ".git" / "tidy-state.json"
        # This test's own process: alive, a Python program, and not started when the file says.
        how = "win" if os.name == "nt" else "proc" if Path(f"/proc/{os.getpid()}/stat").is_file() else "ps"
        state.write_text(json.dumps({"pid": os.getpid(), "started": f"{how}:1", "branch": "main",
                                     "orig": self.head()}), encoding="utf-8")
        result = self.inspect()
        self.assertTrue(any("an earlier run stopped before moving main" in note for note in result["notes"]),
                        result)
        self.assertFalse(state.exists())

    @unittest.skipUnless(has_bash(), "the check is a shell command")
    def test_a_run_that_is_really_killed_is_cleaned_up_by_the_next(self) -> None:
        self.two_unpushed()
        tip = self.head()
        temp = self.temp_inside()
        result = self.inspect()
        go = self.tmp / "go"
        self.env["TIDY_TEST_GO"] = go.as_posix()
        self.addCleanup(go.write_text, "", encoding="utf-8")
        state = self.repo / ".git" / "tidy-state.json"
        run = subprocess.Popen(
            [sys.executable, str(TIDY), "apply", self.plan(result, self.ONE), "--check",
             'n=0; while [ ! -e "$TIDY_TEST_GO" ] && [ $n -lt 600 ]; do sleep 0.2; n=$((n+1)); done'],
            cwd=str(self.repo), env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            # The state file names the checkout before git has made it, so wait for the
            # folder's `.git` file, which git writes when it creates the checkout.
            deadline = time.time() + 120
            checkout = None
            while time.time() < deadline and not (checkout and (Path(checkout) / ".git").exists()):
                time.sleep(0.2)
                try:
                    checkout = json.loads(state.read_text(encoding="utf-8")).get("worktree")
                except (OSError, ValueError):
                    pass
            self.assertTrue(checkout and (Path(checkout) / ".git").exists(),
                            "the run never reached its check")
            time.sleep(2)  # the check is running now
            written = json.loads(state.read_text(encoding="utf-8"))
            # Not `run.pid`: from a virtual environment on Windows, Python is started by a
            # small launcher, and the state file holds the number of the real one.
            self.assertIsInstance(written["pid"], int)
            self.assertGreater(written["pid"], 0)
            self.assertTrue(written.get("started"), written)
            # While it lives, the next run waits for it.
            self.assert_stopped(self.tidy("inspect"), "another tidy run is in progress")
        finally:
            run.kill()
            run.wait()
        go.write_text("", encoding="utf-8")  # the check it left running ends by itself
        time.sleep(2)
        cleaned = self.cleaned()
        self.assertTrue(any("an earlier run stopped before moving main" in note for note in cleaned["notes"]),
                        cleaned)
        self.assertFalse(state.exists())
        self.assertEqual(self.head(), tip)
        self.assertEqual(self.refs("refs/tidy-backup/"), [])
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        self.assertEqual([entry.name for entry in temp.iterdir() if entry.name.startswith("tidy-")], [])
        # And the commits can be regrouped as if nothing had happened.
        code, applied = self.apply(self.inspect(), self.ONE)
        self.assertEqual(code, 0, applied)

    def test_a_killed_run_is_cleaned_up(self) -> None:
        self.pushed_base()
        tip = self.commit("feat: add a", {"a.txt": "a\n"})
        backup = f"refs/tidy-backup/main/{int(time.time())}"
        self.git("update-ref", backup, tip)
        self.killed_run(backup=backup)
        state = self.repo / ".git" / "tidy-state.json"
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue(any("stopped before moving main" in note for note in result["notes"]), result)
        self.assertFalse(state.exists())
        self.assertEqual(self.refs("refs/tidy-backup/"), [])
        self.assertEqual(self.head(), tip)

    def test_a_killed_run_that_had_moved_the_branch_is_finished(self) -> None:
        self.pushed_base()
        old = self.commit("wip", {"a.txt": "a\n"})
        self.git("commit", "-q", "--amend", "-m", "feat: add a")
        new = self.head()
        backup = f"refs/tidy-backup/main/{int(time.time())}"
        self.git("update-ref", backup, old)
        self.killed_run(orig=old, new=new, backup=backup)
        state = self.repo / ".git" / "tidy-state.json"
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue(any("it is now finished" in note for note in result["notes"]), result)
        self.assertFalse(state.exists())
        self.assertEqual(self.head("refs/tidied/main"), new)
        self.assertEqual(self.refs("refs/tidy-backup/"), [backup])  # the undo still works
        said = next(note for note in result["notes"] if "it is now finished" in note)
        self.assertIn(f"`git update-ref refs/heads/main {backup} {new}`", said)  # and the note gives it
        self.assertEqual(self.head(), new)

    def test_a_process_number_no_process_can_have_is_a_run_that_ended(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        state = self.repo / ".git" / "tidy-state.json"
        for pid in (10 ** 30, -5, -1, 0):
            with self.subTest(pid):
                state.write_text(json.dumps({"pid": pid, "branch": "main", "orig": self.head(), "backup": None,
                                             "index": None, "worktree": None, "new": None}), encoding="utf-8")
                code, result = self.tidy("cleanup")
                self.assertEqual(code, 0, result)
                self.assertFalse(state.exists())

    def test_a_checkout_that_was_only_half_made_is_removed(self) -> None:
        self.two_unpushed()
        half = Path(tempfile.mkdtemp(prefix="tidy-"))  # the run ended while git was still making it
        self.addCleanup(self._remove, half)
        (half / "src").mkdir(parents=True)
        (half / "src" / "a.txt").write_text("a\n", encoding="utf-8")
        record = self.repo / ".git" / "worktrees" / half.name  # git writes this pointer first
        (half / ".git").write_text(f"gitdir: {record.as_posix()}\n", encoding="utf-8")
        os.chmod(half / "src" / "a.txt", stat.S_IREAD)
        self.killed_run(worktree=str(half))
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertFalse(half.exists())

    def test_a_folder_that_is_not_a_throwaway_checkout_is_never_deleted(self) -> None:
        self.two_unpushed()
        for name in ("my-notes", "tidy-notes"):  # the second has the name, not the place
            keep = self.tmp / name
            keep.mkdir()
            (keep / "note.txt").write_text("keep\n", encoding="utf-8")
            self.killed_run(worktree=str(keep))
            code, result = self.tidy("cleanup")
            self.assertEqual(code, 0, result)
            self.assertTrue((keep / "note.txt").exists(), name)

    def test_a_killed_runs_checkout_is_forgotten_even_when_its_folder_is_gone(self) -> None:
        self.pushed_base()
        tip = self.commit("feat: add a", {"a.txt": "a\n"})
        left = Path(tempfile.mkdtemp(prefix="tidy-"))  # where a run makes its checkout
        self.addCleanup(self._remove, left)
        left.rmdir()
        self.git("worktree", "add", "-q", "--detach", str(left), tip)
        self.assertTrue((self.repo / ".git" / "worktrees" / left.name).is_dir())
        self._remove(left)
        self.killed_run(worktree=str(left))
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertFalse((self.repo / ".git" / "worktrees" / left.name).exists())

    def test_the_users_own_worktree_is_left_alone(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        mine = self.tmp / "tidy-mine"
        self.git("worktree", "add", "-q", "-b", "feat/mine", str(mine))
        (mine / "precious.txt").write_text("not committed\n", encoding="utf-8")
        self.killed_run(worktree=str(mine))
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue((mine / "precious.txt").exists())
        self.assertIn("feat/mine", self.git("worktree", "list"))
        self.assertTrue(any("it was left alone" in note for note in result["notes"]), result)

    def test_a_checkout_with_the_name_but_outside_the_temp_folder_is_left_alone(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        keep = self.tmp / "tidy-abcd1234"  # named as the script names its own, and on no branch
        self.git("worktree", "add", "-q", "--detach", str(keep))
        (keep / "note.txt").write_text("keep\n", encoding="utf-8")
        self.killed_run(worktree=str(keep))
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue((keep / "note.txt").exists())
        self.assertTrue(any("it was left alone" in note for note in result["notes"]), result)

    def test_a_folder_in_the_temp_folder_under_another_name_is_left_alone(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        keep = Path(tempfile.mkdtemp(prefix="my-notes-"))  # the user's own checkout, kept in the temp folder
        self.addCleanup(self._remove, keep)
        keep.rmdir()
        self.git("worktree", "add", "-q", "--detach", str(keep))  # on no branch, as the script's own are
        (keep / "note.txt").write_text("keep\n", encoding="utf-8")
        self.killed_run(worktree=str(keep))
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue((keep / "note.txt").exists())

    def test_a_file_and_a_branch_the_state_file_names_are_left_alone(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.git("branch", "work")
        precious = self.tmp / "precious.txt"
        precious.write_text("keep\n", encoding="utf-8")
        self.killed_run(index=str(precious), backup="refs/heads/work")
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue(precious.exists())
        self.assertIn("refs/heads/work", self.refs("refs/heads/"))

    def test_a_folder_with_the_name_and_the_place_but_not_this_repos_checkout_is_left_alone(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        elsewhere = (self.tmp / "elsewhere" / ".git" / "worktrees" / "x").as_posix()
        for pointer in (None, f"gitdir: {elsewhere}\n"):  # not a checkout; another repository's
            keep = Path(tempfile.mkdtemp(prefix="tidy-"))  # named as the script names its own
            self.addCleanup(self._remove, keep)
            (keep / "photo.txt").write_text("keep\n", encoding="utf-8")
            if pointer:
                (keep / ".git").write_text(pointer, encoding="utf-8")
            self.killed_run(worktree=str(keep))
            code, result = self.tidy("cleanup")
            self.assertEqual(code, 0, result)
            self.assertTrue((keep / "photo.txt").exists(), pointer)
            self.assertTrue(any("it was left alone" in note for note in result["notes"]), result)

    def test_the_users_worktree_named_like_a_throwaway_checkout_is_left_alone(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        mine = Path(tempfile.mkdtemp(prefix="tidy-"))  # in the temp folder, named as the script names its own
        self.addCleanup(self._remove, mine)
        mine.rmdir()
        self.git("worktree", "add", "-q", "-b", "feat/mine", str(mine))
        (mine / "precious.txt").write_text("not committed\n", encoding="utf-8")
        self.killed_run(worktree=str(mine))
        result = self.cleaned()
        self.assertTrue((mine / "precious.txt").exists())
        self.assertIn("feat/mine", self.git("worktree", "list"))
        self.assertTrue(any("it was left alone" in note for note in result["notes"]), result)

    def test_only_that_runs_own_backup_ref_is_deleted(self) -> None:
        self.pushed_base()
        tip = self.commit("Add a", {"a.txt": "a\n"})
        now = int(time.time())
        others = f"refs/tidy-backup/other/{now}"  # the undo of a run on another branch
        earlier = f"refs/tidy-backup/main/{now}"  # an undo of this branch, from an earlier commit
        own = f"refs/tidy-backup/main/{now + 1}"
        self.git("update-ref", others, tip)
        self.git("update-ref", earlier, f"{tip}~1")
        self.git("update-ref", own, tip)
        for named in (others, earlier):
            self.killed_run(backup=named)
            self.cleaned()
            self.assertIn(named, self.refs("refs/tidy-backup/"))
        self.killed_run(backup=own)
        self.cleaned()
        self.assertEqual(self.refs("refs/tidy-backup/"), sorted([others, earlier]))

    def test_a_file_that_says_the_branch_was_moved_writes_no_marker_by_itself(self) -> None:
        self.pushed_base()
        old = self.commit("wip", {"a.txt": "a\n"})
        self.git("commit", "-q", "--amend", "-m", "feat: add a")
        new = self.head()
        self.killed_run(orig=old, new=new)  # the same files, as after a real run, but no backup ref
        result = self.cleaned()
        self.assertEqual(self.refs("refs/tidied/"), [])
        self.assertTrue(any("no marker was written" in note for note in result["notes"]), result)
        tip = self.commit("wip", {"b.txt": "b\n"})
        undo = f"refs/tidy-backup/main/{int(time.time())}"
        self.git("update-ref", undo, new)  # a backup ref, but on a commit that holds other files
        self.killed_run(orig=new, new=tip, backup=undo)
        result = self.cleaned()
        self.assertEqual(self.refs("refs/tidied/"), [])
        self.assertTrue(any("no marker was written" in note for note in result["notes"]), result)
        self.assertEqual(self.refs("refs/tidy-backup/"), [undo])

    def test_an_earlier_runs_backup_ref_under_new_commits_writes_no_marker(self) -> None:
        self.pushed_base()
        old = self.commit("feat: add a", {"a.txt": "a\n"})
        undo = f"refs/tidy-backup/main/{int(time.time())}"
        self.git("update-ref", undo, old)  # as an earlier run left it
        for _ in range(3):  # then commits on top that change no file, so the files still match
            self.git("commit", "-q", "--allow-empty", "-m", "wip")
        self.killed_run(orig=old, new=self.head(), backup=undo)
        result = self.cleaned()
        self.assertEqual(self.refs("refs/tidied/"), [])
        self.assertTrue(any("no marker was written" in note for note in result["notes"]), result)

    def test_a_folder_where_the_state_file_goes_stops_with_the_way_out(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        (self.repo / ".git" / "tidy-state.json").mkdir()
        for call in (("inspect", "--no-fetch"), ("mark",), ("cleanup",)):
            with self.subTest(call[0]):
                stopped = self.assert_stopped(self.tidy(*call), "is a folder")
                self.assertIn("move the folder away", stopped["stop"])
        self.assertEqual(self.refs("refs/tidied/"), [])


class EnvironmentTests(Sandbox):
    """git sets GIT_DIR (and more) for the programs an alias or a hook starts. The script
    goes by the folder it runs in, so those never reach the throwaway checkout."""

    TWO = [{"message": "Add a", "paths": ["a.txt"]}, {"message": "Add b and c", "paths": ["b.txt", "c.txt"]}]

    def three(self) -> None:
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("Add b", {"b.txt": "b\n"})
        self.commit("wip", {"c.txt": "c\n"})

    def assert_checked_and_untouched(self, result: dict) -> None:
        self.write("a.txt", "edited, not committed\n")
        self.write("untracked.txt", "keep me\n")
        # In the throwaway checkout git must see that checkout, clean, not the real folder.
        code, applied = self.apply(result, self.TWO, "--check",
                                   'test -f a.txt && test -z "$(git status --porcelain)"')
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            self.env.pop(name, None)
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add a", "Add b and c"])
        self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "edited, not committed\n")
        self.assertEqual((self.repo / "untracked.txt").read_text(encoding="utf-8"), "keep me\n")
        status = [line.strip() for line in self.git("status", "--porcelain").split("\n")]
        self.assertEqual([line for line in status if "staged" not in line], ["M a.txt", "?? untracked.txt"])

    @unittest.skipUnless(has_bash(), "per-commit checks run in bash")
    def test_git_dir_and_work_tree_do_not_send_the_checks_to_the_real_folder(self) -> None:
        self.pushed_base()
        self.three()
        result = self.inspect()
        self.write("staged.txt", "staged, not committed\n")
        self.git("add", "staged.txt")
        self.env.update(GIT_DIR=str(self.repo / ".git"), GIT_WORK_TREE=str(self.repo),
                        GIT_INDEX_FILE=str(self.repo / ".git" / "index"))
        self.assert_checked_and_untouched(result)
        self.assertIn("A  staged.txt", self.git("status", "--porcelain").split("\n"))  # still staged

    def test_other_git_variables_do_not_change_the_answer(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        self.env["GIT_ICASE_PATHSPECS"] = "1"
        result = self.inspect()
        self.assertEqual([(f["path"], f["hunks"]) for f in result["files"]], [("a.txt", 1)])

    def test_an_object_folder_from_the_environment_stops_the_run(self) -> None:
        # With it set, the new commits would be stored outside the repository.
        self.pushed_base()
        tip = self.commit("feat: add a", {"a.txt": "a\n"})
        self.env["GIT_OBJECT_DIRECTORY"] = str(self.repo / ".git" / "objects")
        outcome = self.tidy("inspect")
        del self.env["GIT_OBJECT_DIRECTORY"]
        self.assert_stopped(outcome, "GIT_OBJECT_DIRECTORY is set")
        self.assertEqual(self.head(), tip)

    @unittest.skipUnless(has_bash(), "per-commit checks run in bash")
    def test_works_as_git_runs_an_alias_inside_a_linked_worktree(self) -> None:
        self.pushed_base()
        linked = self.tmp / "linked"
        self.git("worktree", "add", "-q", "-b", "feat/linked", str(linked))
        self.repo = linked
        self.three()
        result = self.inspect()
        self.env["GIT_DIR"] = self.git("rev-parse", "--absolute-git-dir")
        self.assert_checked_and_untouched(result)

    def test_git_dir_naming_another_repository_stops(self) -> None:
        self.pushed_base()
        tip = self.commit("feat: add a", {"a.txt": "a\n"})
        elsewhere = self.tmp / "elsewhere"
        self.git("init", "-q", str(elsewhere), cwd=self.tmp)
        self.env["GIT_DIR"] = str(elsewhere / ".git")
        outcome = self.tidy("inspect")
        del self.env["GIT_DIR"]
        self.assert_stopped(outcome, "GIT_DIR names")
        self.assertEqual(self.head(), tip)

    def test_a_common_dir_from_the_environment_does_not_change_the_answer(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        elsewhere = self.tmp / "elsewhere"
        self.git("init", "-q", str(elsewhere), cwd=self.tmp)
        self.env["GIT_COMMON_DIR"] = str(elsewhere / ".git")
        code, result = self.tidy("inspect")
        del self.env["GIT_COMMON_DIR"]
        self.assertEqual(code, 0, result)
        self.assertEqual([c["subject"] for c in result["commits"]], ["feat: add a"])


class RefusedRepositoryTests(Sandbox):
    """git can find a repository and still refuse to open it."""

    def test_a_folder_git_refuses_for_its_owner_is_not_called_no_repository(self) -> None:
        # As in a container that runs as another user than the one who owns the checkout.
        self.pushed_base()
        self.env["GIT_TEST_ASSUME_DIFFERENT_OWNER"] = "1"
        code, result = self.tidy("inspect")
        if code == 0:
            self.skipTest("this git does not check who owns the folder")
        self.assertEqual(code, 3, result)
        self.assertIn("dubious ownership", result["stop"])
        self.assertIn("safe.directory", result["stop"])  # git's own way out is passed on
        self.assertNotIn("is not a git repository", result["stop"])


class UsersSettingsTests(Sandbox):
    """Settings and hooks in the user's own git config that change what git prints or
    does: none of them changes what the script reads or touches."""

    def two_unpushed(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})

    @unittest.skipUnless(shutil.which("ssh-keygen"), "signs the commits with an ssh key")
    def test_a_line_about_the_signature_never_reaches_what_the_script_reads(self) -> None:
        self.pushed_base()
        key = self.tmp / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True,
                       capture_output=True)
        public = self.tmp / "key.pub"
        allowed = self.tmp / "allowed"
        allowed.write_text(f"me@example.com {public.read_text(encoding='utf-8')}", encoding="utf-8")
        for name, value in (("gpg.format", "ssh"), ("user.signingkey", public.as_posix()),
                            ("gpg.ssh.allowedSignersFile", allowed.as_posix()), ("commit.gpgsign", "true"),
                            ("log.showSignature", "true")):
            self.git("config", name, value)
        self.commit("feat: add a", {"a.txt": "a\n"}, body="Why a is needed.")
        tip = self.commit("feat: add b", {"b.txt": "b\n"})
        if "signature" not in self.git("log", "-1", "--format=%s").lower():
            self.skipTest("this git prints no line about an ssh signature")
        result = self.inspect()
        self.assertEqual([(c["subject"], c["body"]) for c in result["commits"]],
                         [("feat: add a", "Why a is needed."), ("feat: add b", "")])
        self.assertEqual(result["houseStyle"], ["chore: start the project"])
        code, marked = self.tidy("mark")
        self.assertEqual(code, 0, marked)
        self.assertEqual(self.head("refs/tidied/main"), tip)
        self.assertFalse(any("not authored by you" in note for note in marked["notes"]), marked)

    @unittest.skipUnless(shutil.which("ssh-keygen"), "signs the commits with an ssh key")
    def test_new_commits_are_signed_where_the_user_signs_theirs(self) -> None:
        self.pushed_base()
        key = self.tmp / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True,
                       capture_output=True)
        for name, value in (("gpg.format", "ssh"), ("user.signingkey", (self.tmp / "key.pub").as_posix()),
                            ("commit.gpgsign", "true")):
            self.git("config", name, value)
        try:
            self.commit("Add a", {"a.txt": "a\n"})
        except AssertionError:
            self.skipTest("this git cannot sign with an ssh key")
        self.commit("wip", {"b.txt": "b\n"})
        if "gpgsig" not in self.git("cat-file", "commit", "HEAD"):
            self.skipTest("this git did not sign the commit")
        code, applied = self.apply(self.inspect(), self.SPLIT)
        self.assertEqual(code, 0, applied)
        for rev in ("HEAD", "HEAD~1"):
            self.assertIn("gpgsig", self.git("cat-file", "commit", rev), rev)
        self.assertEqual(self.subjects(), ["Add a", "Add b"])

    @unittest.skipIf(git_version() < (2, 36), "git reset --no-refresh needs git 2.36")
    def test_apply_does_not_run_the_users_clean_filter_over_the_working_folder(self) -> None:
        self.pushed_base()
        runs = self.tmp / "runs.txt"
        self.git("config", "filter.count.clean", f"echo run >> '{runs.as_posix()}'; cat")
        self.git("config", "filter.count.smudge", "cat")
        files = {f"f{i}.txt": f"{i}\n" for i in range(12)}
        self.commit("wip", {".gitattributes": "*.txt filter=count\n", **files})
        self.commit("wip", {"g.txt": "g\n"})
        # A file changed in the same second as the index is one git reads again on every
        # status, through the filter. Past that second, the index is brought up to date.
        time.sleep(1.1)
        self.git("update-index", "-q", "--refresh")
        result = self.inspect()
        before = len(runs.read_text(encoding="utf-8").split())
        plan = [{"message": "Add the files", "paths": sorted([".gitattributes", "g.txt", *files])}]
        code, applied = self.apply(result, plan)
        self.assertEqual(code, 0, applied)
        self.assertLess(len(runs.read_text(encoding="utf-8").split()) - before, len(files))

    def test_the_users_split_index_is_left_whole(self) -> None:
        self.pushed_base()
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        self.git("config", "core.splitIndex", "true")
        self.git("config", "splitIndex.sharedIndexExpire", "now")
        self.git("update-index", "--split-index")
        self.write("staged.txt", "staged\n")
        self.git("add", "staged.txt")
        gitdir = self.repo / ".git"
        shared = sorted(p.name for p in gitdir.glob("sharedindex.*"))
        self.assertTrue(shared, "this git made no shared index, so this proves nothing")
        status = self.git("status", "--porcelain")
        code, applied = self.apply(self.inspect(), [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(sorted(p.name for p in gitdir.glob("sharedindex.*")), shared)
        self.assertEqual(self.git("status", "--porcelain"), status)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "staged.txt")

    @unittest.skipUnless(has_bash(), "per-commit checks run in bash")
    def test_the_users_checkout_hook_does_not_run_in_the_throwaway_checkout(self) -> None:
        self.two_unpushed()
        hook = self.repo / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\necho 'run the install first' >&2\nexit 1\n")
        hook.chmod(0o755)
        code, applied = self.apply(self.inspect(), self.SPLIT, "--check", "true")
        self.assertEqual(code, 0, applied)
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)

    @unittest.skipUnless(has_bash(), "per-commit checks run in bash")
    def test_checks_stop_where_git_would_run_them_in_the_real_folder(self) -> None:
        # core.worktree in the shared config, with extensions.worktreeConfig on: git then takes
        # every linked worktree, the throwaway checkout included, for the real folder.
        self.pushed_base()
        self.git("config", "core.worktree", self.repo.as_posix())
        self.git("config", "extensions.worktreeConfig", "true")
        self.commit("Add a", {"a.txt": "a\n"})
        tip = self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.write("a.txt", "edited, not committed\n")
        self.write("notes.txt", "keep me\n")
        split = [{"message": "Add a", "paths": ["a.txt"]}, {"message": "Add b", "paths": ["b.txt"]}]
        stopped = self.assert_stopped(self.apply(result, split, "--check", "true"),
                                      "does not keep a second checkout apart")
        self.assertIn("--no-check", stopped["next"])
        self.assertEqual(self.head(), tip)

        def untouched() -> None:
            self.assertEqual((self.repo / "a.txt").read_text(encoding="utf-8"), "edited, not committed\n")
            self.assertEqual((self.repo / "notes.txt").read_text(encoding="utf-8"), "keep me\n")
            self.assertTrue((self.repo / "b.txt").exists())

        untouched()
        self.assertEqual(len(self.git("worktree", "list").split("\n")), 1)
        code, applied = self.apply(result, split)  # --no-check never makes a second checkout
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add a", "Add b"])
        untouched()

    @unittest.skipUnless(has_bash(), "per-commit checks run in bash")
    def test_checks_still_run_inside_a_submodule(self) -> None:
        # A submodule's config names its work tree too, and git keeps that to the submodule's
        # own folder: a second checkout stays apart, so the checks run.
        self.pushed_base()
        lib = self.tmp / "lib.git"
        self.git("clone", "-q", "--bare", self.remote.as_uri(), str(lib), cwd=self.tmp)
        self.git("-c", "protocol.file.allow=always", "submodule", "--quiet", "add", lib.as_uri(), "lib")
        self.git("commit", "-q", "-m", "Add the library")
        self.repo = self.repo / "lib"
        self.assertTrue(self.git("config", "core.worktree"))
        self.git("switch", "-q", "-c", "feat/in-lib")
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        code, applied = self.apply(self.inspect(), [{"message": "Add a", "paths": ["a.txt"]},
                                                    {"message": "Add b", "paths": ["b.txt"]}],
                                   "--check", "test -f a.txt")
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.subjects(), ["Add a", "Add b"])
        self.assertEqual(len(applied["checks"]), 3)


class HousekeepingTests(Sandbox):
    """Old backup refs, and markers of branches that are gone, are removed along the way."""

    def test_old_backups_and_markers_of_deleted_branches_are_removed(self) -> None:
        tip = self.pushed_base()
        old = f"refs/tidy-backup/main/{int(time.time()) - 40 * 86400}"
        recent = f"refs/tidy-backup/main/{int(time.time()) - 86400}"
        for ref in (old, recent, "refs/tidied/main", "refs/tidied/feat/deleted"):
            self.git("update-ref", ref, tip)
        result = self.inspect()
        self.assertTrue(any("removed 1 backup ref" in note for note in result["notes"]), result)
        self.assertEqual(self.refs("refs/tidy-backup/"), [recent])
        self.assertEqual(self.refs("refs/tidied/"), ["refs/tidied/main"])

    def test_cleanup_with_nothing_to_do_says_so(self) -> None:
        self.pushed_base()
        code, result = self.tidy("cleanup")
        self.assertEqual((code, result["notes"]), (0, ["nothing to clean up"]))

    def test_cleanup_removes_old_backups(self) -> None:
        tip = self.pushed_base()
        old = f"refs/tidy-backup/main/{int(time.time()) - 40 * 86400}"
        self.git("update-ref", old, tip)
        code, result = self.tidy("cleanup")
        self.assertEqual(code, 0, result)
        self.assertTrue(any("removed 1 backup ref" in note for note in result["notes"]), result)
        self.assertEqual(self.refs("refs/tidy-backup/"), [])

    def test_a_marker_left_by_a_deleted_branch_does_not_block_a_new_one(self) -> None:
        tip = self.pushed_base()
        self.git("update-ref", "refs/tidied/feat", tip)  # branch `feat` is gone; `feat/x` is new
        self.git("switch", "-q", "-c", "feat/x")
        new = self.commit("feat: add a", {"a.txt": "a\n"})
        code, marked = self.tidy("mark")
        self.assertEqual((code, marked.get("marked")), (0, new), marked)
        self.assertEqual(self.refs("refs/tidied/"), ["refs/tidied/feat/x"])

    def test_apply_clears_a_marker_left_by_a_deleted_branch(self) -> None:
        tip = self.pushed_base()
        self.git("switch", "-q", "-c", "feat/x")
        self.commit("Add a", {"a.txt": "a\n"})
        self.commit("wip", {"b.txt": "b\n"})
        result = self.inspect()
        self.git("update-ref", "refs/tidied/feat", tip)  # branch `feat` is gone; its marker is in the way
        code, applied = self.apply(result, [{"message": "Add a and b", "paths": ["a.txt", "b.txt"]}])
        self.assertEqual(code, 0, applied)
        self.assertEqual(self.refs("refs/tidied/"), ["refs/tidied/feat/x"])


class CommandLineTests(Sandbox):
    """Options, the usage text, the plain-text output and the run log."""

    def test_options_may_come_before_the_subcommand(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        for args in (("--repo", str(self.repo), "inspect"), ("inspect", "--repo", str(self.repo)),
                     (f"--repo={self.repo}", "--format=json", "inspect")):
            with self.subTest(args):
                code, result = self.tidy(*args, cwd=self.tmp)
                self.assertEqual(code, 0, result)
                self.assertEqual(len(result["commits"]), 1)

    def test_help_prints_the_usage(self) -> None:
        for args in (("--help",), ("-h",), ("help",), ("inspect", "--help")):
            with self.subTest(args):
                code, result = self.tidy(*args, cwd=self.tmp)  # no repository needed
                self.assertEqual(code, 0, result)
                self.assertIn("inspect", result["usage"])

    def test_wrong_calls_stop_with_the_usage(self) -> None:
        self.pushed_base()
        self.assert_stopped(self.tidy(), "usage: tidy.py")
        self.assert_stopped(self.tidy("tidy-up"), "usage: tidy.py")
        self.assert_stopped(self.tidy("inspect", "--bogus"), "unknown option --bogus")
        self.assert_stopped(self.tidy("inspect", "--format", "yaml"), "--format is json or text")
        self.assert_stopped(self.tidy("apply", "--no-check"), "usage: tidy.py")
        self.assert_stopped(self.tidy("inspect", "--repo"), "--repo needs a value")
        self.assert_stopped(self.tidy("inspect", cwd=self.tmp), "is not a git repository")
        self.assert_stopped(self.tidy("inspect", "extra-word"), "inspect takes no argument")
        self.assert_stopped(self.tidy("inspect", "--no-check"), "inspect does not take --no-check")
        self.assert_stopped(self.tidy("mark", "HEAD", "HEAD~1"), "mark takes one argument")
        self.assert_stopped(self.tidy("mark", "--no-fetch"), "mark does not take --no-fetch")
        self.assert_stopped(self.tidy("inspect", "--put-back"), "inspect does not take --put-back")
        self.assert_stopped(self.tidy("cleanup", "--check", "true"), "cleanup does not take --check")
        self.assert_stopped(self.tidy("apply", "one.json", "two.json", "--no-check"), "apply takes one argument")
        self.assert_stopped(self.tidy("inspect", "--repo", str(self.tmp / "missing")), "is not a folder")

    def test_text_format_prints_plain_lines(self) -> None:
        self.pushed_base()
        proc = self.run_tidy("inspect", "--format", "text")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith("ok: True"), proc.stdout)

    def test_each_run_is_logged_inside_the_repository(self) -> None:
        self.pushed_base()
        self.inspect()
        log = self.repo / ".git" / "tidy" / "log.jsonl"
        record = json.loads(log.read_text(encoding="utf-8").strip().split("\n")[-1])
        self.assertEqual((record["tool"], record["cmd"], record["result"]), ("tidy", "inspect", "nothing"))

    def test_the_log_goes_where_tidy_log_says(self) -> None:
        self.pushed_base()
        elsewhere = self.tmp / "logs" / "tidy.jsonl"
        elsewhere.parent.mkdir()
        self.git("config", "tidy.log", elsewhere.as_posix())
        self.inspect()
        record = json.loads(elsewhere.read_text(encoding="utf-8").strip().split("\n")[-1])
        self.assertEqual((record["cmd"], record["result"]), ("inspect", "nothing"))
        self.assertFalse((self.repo / ".git" / "tidy" / "log.jsonl").exists())

    def test_check_and_no_check_together_are_refused(self) -> None:
        self.pushed_base()
        self.commit("feat: add a", {"a.txt": "a\n"})
        result = self.inspect()
        plan = self.plan(result, [{"message": "feat: add a", "paths": ["a.txt"]}])
        self.assert_stopped(self.tidy("apply", plan, "--check", "true", "--no-check"), "not both")


if __name__ == "__main__":
    unittest.main()
