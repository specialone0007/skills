"""Drive pr-critic's prepare.py over a small Git repository and check what it writes.

The repository is made once per class. What matters most: no value of a secret reaches a file or
the output, the prompt carries the critic's rules word for word, and no old file is lost.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

if sys.version_info < (3, 11):
    raise unittest.SkipTest("PR Critic's scripts need Python 3.11")

SKILL = Path(__file__).resolve().parent.parent / "skills" / "pr-critic"
sys.path.insert(0, str(SKILL / "scripts"))

import comment  # noqa: E402
import prepare  # noqa: E402

ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com",
       "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"}
VALUE = "Zq8" + "x7Kd" * 8  # stands for a real key; it may never show up anywhere


class Repo(unittest.TestCase):
    """main with one file; feat/upload-retry adds source, a secret file, a sample env and a long literal."""

    @classmethod
    def git(cls, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=cls.root, env=ENV, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()

    @classmethod
    def put(cls, name: str, text: str) -> None:
        path = cls.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    @classmethod
    def setUpClass(cls) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve() / "app"
        cls.root.mkdir()
        cls.git("init", "-q", "-b", "main")
        cls.git("config", "core.autocrlf", "false")
        cls.put("src/queue.py", "import os\n\n\ndef limit():\n    return 3\n")
        cls.put(".env.shared", "MODE=dev\n")
        cls.git("add", "-A")
        cls.git("commit", "-qm", "start")
        cls.base = cls.git("rev-parse", "HEAD")
        cls.git("checkout", "-qb", "feat/upload-retry")
        cls.put("src/queue.py", "import os\n\n\ndef limit():\n    return int(os.environ.get(\"LIMIT\", \"3\"))\n\n\ndef host():\n    return os.environ[\"HOST\"]\n"
                f"\n\nAPI = \"{VALUE}\"\n")
        cls.put(".env.local", f"API_KEY={VALUE}\n")
        cls.put(".env.example", f"API_KEY={VALUE}\nDB_URL=postgres://localhost/app\n")
        cls.put(".env.shared", f"MODE=dev\nAPI_KEY={VALUE}\n")
        cls.put("Certs/Key.PEM", f"{VALUE}\n")
        cls.put("signing.asc", f"-----BEGIN PGP PRIVATE KEY BLOCK-----\n{VALUE}\n")
        cls.put("public.asc", "-----BEGIN PGP PUBLIC KEY BLOCK-----\nabc\n")
        cls.put("id_rsa_ci.pub", "ssh-rsa AAAA\n")
        cls.git("add", "-Af")
        cls.git("commit", "-qm", "feat: retry uploads")
        cls.head = cls.git("rev-parse", "HEAD")

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = self.root / ".git" / "pr-critic"
        if self.dir.exists():  # every test starts with an empty run folder
            self.dir.rename(Path(temp.name) / "old")
        self.dir.mkdir()
        self.input = Path(temp.name)
        was = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, was)

    def call(self, *args: str) -> tuple[int, dict]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = prepare.main([str(self.dir), *args])
        self.assertNotIn(VALUE, out.getvalue())
        return code, json.loads(out.getvalue())

    def ok(self, *args: str) -> dict:
        code, out = self.call(*args)
        self.assertEqual(code, 0, out)
        return out

    def begin(self, code: int = 0, **more) -> dict:
        (self.input / "body.txt").write_text("Retries failed uploads", encoding="utf-8")
        data = {"repo": "example-org/example-app", "place": "pr", "number": 8, "branch": "feat/upload-retry", "base": "main", "base_tip": self.base,
                "login": "octo-dev", "pr_head": self.head, "gate": 9, "mode": "auto", "via": "subagent", "body": str(self.input / "body.txt")} | more
        (self.input / "begin.json").write_text(json.dumps(data), encoding="utf-8")
        got, out = self.call("begin", str(self.input / "begin.json"))
        self.assertEqual(got, code, out)
        return out

    def read(self, name: str) -> str:
        return (self.dir / name).read_text(encoding="utf-8")

    def comment(self, action: str, name: str) -> dict:
        out = io.StringIO()
        with redirect_stdout(out):
            code = comment.main([str(self.dir), action, str(self.dir / name)])
        self.assertEqual(code, 0, out.getvalue())
        return json.loads(out.getvalue())


class ARound(Repo):
    def test_the_first_round_is_ready_for_the_critic_and_holds_no_value(self) -> None:
        self.assertEqual(self.begin()["run"], "first")
        out = self.ok("round", "1")
        self.assertEqual(sorted(out["secret_files"]), [".env.local", "Certs/Key.PEM", "signing.asc"])
        for f in self.dir.iterdir():
            if f.name != "diff-r1.patch":  # a source line is the critic's to read
                self.assertNotIn(VALUE, f.read_text(encoding="utf-8"), f.name)
        params, diff = self.read("params-r1.md"), self.read("diff-r1.patch")
        self.assertEqual(re.findall(r"^\+\+\+ b/(.*)$", diff, re.M), ["src/queue.py", "id_rsa_ci.pub", "public.asc"])  # no key in them after all
        for row in (f".env.example line 1 API_KEY value_len={len(VALUE)}\n", "DB_URL value_len=24 placeholder=yes", f".env.shared line 2 API_KEY value_len={len(VALUE)}",
                    f"API value_len={len(VALUE)} (src/queue.py:12)", "env read LIMIT src/queue.py:5 default: present", "env read HOST src/queue.py:9 default: none",
                    ".env.shared, already tracked on the base branch", "Retries failed uploads", f"- head sha: {self.head}", "public.asc"):
            self.assertIn(row, params)
        self.assertNotIn("public.asc,", params)  # named by the stat, never as a secret

    def test_the_prompt_carries_the_rules_word_for_word(self) -> None:
        self.begin()
        self.ok("round", "1")
        prompt, skill = self.read("critic-r1.md"), (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("\n## Rules\n" + skill.split("\n## Rules\n", 1)[1].split("\n## ", 1)[0].rstrip(), prompt)
        rules = (SKILL / "references" / "critic-rules.md").read_text(encoding="utf-8")
        self.assertEqual(tuple(re.findall(r"^## (.*)$", rules, re.M)), prepare.SECTIONS)
        self.assertIn(rules[rules.index("\n## "):].strip(), prompt)
        self.assertIn((SKILL / "references" / "findings.md").read_text(encoding="utf-8"), prompt)
        self.assertIn("findings-r1.json with your file-writing tool. That is the only file you may write", prompt)
        self.assertNotIn("{", prompt.split("## Rules")[0])
        self.ok("round", "1a", "codex exec")
        self.assertIn("Your final message is that object and nothing else.", self.read("critic-r1a.md"))
        self.assertIn("critic sandbox: read-only", self.read("params-r1a.md"))

    def test_a_whole_round_with_the_comment_script(self) -> None:
        self.begin(command="pr-critic", ci_failed=["build"], conflict=True)
        self.ok("round", "1")
        self.assertEqual(self.comment("start", "start.json")["next"], "critic")
        stub = self.read("stub-r1.md")
        self.assertIn("Already failed before this review: <code>build</code>", stub)
        self.assertIn("cannot be merged into <code>main</code> yet", stub)
        self.ok("posted", "31", "IC_kwDO", "2026-01-02T03:04:05Z")
        self.assertIn("- block comment id: 31\n- node id: IC_kwDO\n", self.read("params-r1.md"))
        self.assertIn("## Checks you ran\n- check 1", self.read("params-r1.md"))
        example = json.loads(re.search(r"```json\n(.*?)\n```", (SKILL / "references" / "findings.md").read_text(encoding="utf-8"), re.S)[1]) | {"checked": []}
        (self.dir / "out-r1.txt").write_text("thinking {x}\n" + json.dumps(example, indent=1) + "\ndone\npr-critic:exit 0\n", encoding="utf-8")
        out = self.ok("take", "1")
        self.assertEqual((out["model"], out["score"], out["problems"]), ("claude-opus-5-6", 7, 2))
        self.assertEqual(self.comment("round", "findings-r1.json")["next"], "end")  # the secret files end it
        self.assertIn("its word wins", self.call("take", "1", "gpt-5-codex", "flag")[1]["stop"])
        (self.dir / "findings-r1.json").write_text(json.dumps(example | {"model": "cannot tell"}), encoding="utf-8")
        self.assertEqual(self.ok("take", "1", "gpt-5-codex", "flag")["model"], "gpt-5-codex")
        self.assertEqual(json.loads(self.read("findings-r1.json"))["named"], "flag")

    def test_the_report_is_found_in_what_a_cli_prints(self) -> None:
        self.begin()
        self.ok("round", "1", "codex exec")
        prompt = self.read("critic-r1.md")
        own = json.dumps({"model": "gpt-5-codex", "score": 6, "problems": []}, indent=1)
        for name, printed, score in (("echo", f"{prompt}\n{own}\n", 6), ("twice", f"{own}\ntokens: 12\n{own}\n", 6), ("a log after it", own + '\n{"tokens": 9}\ndone {x}\n', 6),
                                     ("only the echo", prompt, None), ("cut off", f"{own}\n" + own.replace("6", "9")[:-3], None)):
            with self.subTest(name):
                (self.dir / "findings-r1.json").unlink(missing_ok=True)
                (self.dir / "out-r1.txt").write_text(printed, encoding="utf-8")
                self.assertEqual(self.call("take", "1")[1].get("score"), score)
                self.assertEqual((self.dir / "findings-r1.json").is_file(), score is not None)

    def test_nothing_is_kept_from_the_critic_without_a_word(self) -> None:
        """Every path the diff leaves out is a secret file, a sample that check 2 reads, or a name whose content decides."""
        p = prepare.Patterns()
        out = [e.split(")", 1)[1] for e in p.exclusions[1:]]
        self.assertGreater(len(out), 50)
        names = [e.replace("*", "a") for e in out] + [e.replace("*", "deep/a", 1).replace("*", "a") for e in out if e.startswith("*")] + [e.replace("*", "a/b") for e in out] + [".env-production", ".env_local", ".envs/.production/.postgres", "app/.ENV.Local", ".envrc", "id_ed25519", "x/id_ecdsa_ci", "a.tfstate.backup", "x/prod.tfvars.json", "docker/prod.env", "id_rsa.bak", "x/server.PEM.old", "a.key.orig", "secrets.json.backup", ".npmrc.bak"]
        for name in names:
            self.assertTrue(p.secret.search(name) or p.samples.search(name) or p.maybe.search(name), name)
        for name in (".env.example", ".env.local.example", "app/.env-sample", ".env_template"):
            self.assertTrue(p.sample.search(name) and p.samples.search(name), name)
        for name in ("id_rsa.bak", "x/server.PEM.old", "a.key.orig", "secrets.json.backup", ".npmrc.bak"):
            self.assertTrue(p.secret.search(name), name)
        for name in ("src/env.py", "app/secrets.py", "my.environment.ts", "id_rsa_ci.pub", "notes.bak"):
            self.assertFalse(p.secret.search(name), name)

    def test_a_name_that_says_nothing_is_decided_by_what_is_in_the_file(self) -> None:
        self.git("checkout", "-q", "main")
        self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", "names", "names-base")))
        key = f"-----BEGIN OPENSSH PRIVATE KEY-----\n{VALUE}\n"
        self.git("checkout", "-qb", "names-base")
        self.put("was.old", key)
        self.put("now.old", "nothing\n")
        self.put("still.old", key)
        self.put("cfg.old", "x = 1\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-qb", "names")
        for name, text in (("id_rsa.bak", "anything\n"), ("server.pem.bak", "anything\n"), ("id_rsa_backup.txt", "a comment\n" * 9 + key), ("deploy.old", key),
                           ("bom.asc", "\ufeff" + key), ("id_rsa_ci.yml", "key: |\n" + "".join(f"  {x}\n" for x in key.splitlines())),
                           ("id_rsa_ci.json", json.dumps({"key": key})), ("id_rsa_ci.ppk", f"PuTTY-User-Key-File-3: ssh-rsa\n{VALUE}\n"),
                           ("find.old", "grep -c '-----BEGIN PRIVATE KEY-----' \"$1\"\n"),
                           ("service-accounts/prod.json", json.dumps({"private_key": key.replace("\n", "\r\n")})), ("now.old", key), ("still.old", key + "# two\n"), ("service-accounts/names.json", "{}\n"), ("kubeconfig/ci.txt", key), ("kubeconfig/prod.yaml", "client-key-data: " + base64.b64encode(key.encode()).decode() + "\n"), ("id_rsa_ci.txt", key.replace("\n", " ") + "\n"),
                           ("id_rsa_ci.pub", "ssh-rsa AAAA\n"), ("notes.bak", "call them\n"), ("id_rsa_tools/[a] b.py", "x = 1\n"), ("was.old", "no key any more\n")):
            self.put(name, text)
        self.git("add", "-Af")
        self.git("rm", "-q", "cfg.old")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{base},vendor.old")  # a submodule: no file to read
        (self.root / "vendor.old").mkdir()
        self.git("commit", "-qm", "names")
        self.begin(branch="names", base="names-base", base_tip=base, pr_head=self.git("rev-parse", "HEAD"))
        out = self.ok("round", "1")
        self.assertEqual(sorted(out["secret_files"]), ["bom.asc", "deploy.old", "id_rsa.bak", "id_rsa_backup.txt", "id_rsa_ci.json", "id_rsa_ci.ppk", "id_rsa_ci.txt", "id_rsa_ci.yml", "kubeconfig/ci.txt", "kubeconfig/prod.yaml", "now.old", "server.pem.bak", "service-accounts/prod.json"])
        diff, params = self.read("diff-r1.patch"), self.read("params-r1.md")
        self.assertEqual(sorted(re.findall(r"^\+\+\+ b/(.*?)\t?$", diff, re.M)), ["find.old", "id_rsa_ci.pub", "id_rsa_tools/[a] b.py", "notes.bak", "service-accounts/names.json", "vendor.old"])
        self.assertIn("cfg.old, deleted, and left out of the diff", params)
        self.assertIn("still.old, already tracked on the base branch", params)
        self.assertIn("was.old, left out of the diff: the change adds no key, but the version on the base holds one", params)
        self.assertNotIn(VALUE, diff + params + self.read("critic-r1.md"))

    def test_the_checks_on_odd_lines(self) -> None:
        p = prepare.Patterns()
        began = time.monotonic()
        prepare.check_3(p, ["+++ b/a.txt", "@@ -0,0 +1 @@", "+" + "ab12" * 50000])
        self.assertLess(time.monotonic() - began, 5)
        self.assertIn("2fa_key value_len=24", prepare.check_3(p, ["+++ b/a.py", "@@ -0,0 +1 @@", '+x = {"2fa_key": "' + "a1" * 12 + '"}'])[0])
        for read, name in (('os.environ.get(name, "AKIAEXAMPLE")', None), ('os.getenv("HOST")', "HOST"), ("process.env.PORT", "PORT"), ('env::var("A_B")', "A_B"),
                           ('ENV.fetch("HOST", "X")', "HOST"), ("${HOST:-x}", "HOST"), ('os.LookupEnv("HOST")', "HOST"), ('ENV["HOST"]', "HOST")):
            m = next(p.read.finditer(read), None)
            if m:  # Ruby's ENV["X"] is not a read the pattern knows
                got = prepare.NAME.match(read[m.start():])
                self.assertEqual(got and got[1], name, read)
        self.assertEqual(prepare.unquoted('"b/we\\"ird\\\\x.py"'), 'b/we"ird\\x.py')

    def test_a_sample_file_hides_no_line(self) -> None:
        self.git("checkout", "-qb", "samples")
        self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", "samples")))
        self.put(".env.sample", f"api_key={VALUE}\n  export Db_Pass = {VALUE}\n#OLD={VALUE}\n# a comment: with a colon\n\n{VALUE}\nQz3xAb9==\n\"{VALUE}==\",\n# {VALUE}== old\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "sample")
        rows = prepare.check_2(self.root, prepare.Patterns(), "HEAD", [".env.sample"])
        self.assertEqual([r.split("value_len")[0].strip() for r in rows],
                         [".env.sample line 1 api_key", ".env.sample line 2 Db_Pass", ".env.sample line 3 OLD", ".env.sample, 3 more lines, not shown"])
        self.assertTrue(all(f"value_len={len(VALUE)}" in r for r in rows[:3]), rows)

    def test_a_secret_file_a_later_commit_deleted_still_blocks_the_push(self) -> None:
        self.git("checkout", "-q", "main")
        self.git("checkout", "-qb", "history")
        self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", "history")))
        self.put(".env.local", f"API_KEY={VALUE}\n")
        self.put("keys/a b.pem", f"{VALUE}\n")
        self.put("sign.asc", f"-----BEGIN PGP PRIVATE KEY BLOCK-----\n{VALUE}\n")
        self.put(".env.shared", "MODE=test\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "one")
        held = self.git("rev-parse", "HEAD")
        self.git("rm", "-q", ".env.local", "keys/a b.pem")
        self.put("sign.asc", "-----BEGIN PGP PUBLIC KEY BLOCK-----\nabc\n")
        self.put("src/new.py", "x = 1\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "two")
        none = {"branch": "history", "place": "file", "number": None, "pr_head": "none", "body": None}
        self.begin(**none)
        out = self.ok("round", "1")
        self.assertEqual(sorted(out["secret_files"]), [".env.local", "keys/a b.pem", "sign.asc"])
        self.assertEqual(sorted(json.loads(self.read("unpushed.json"))["files"]), sorted(out["secret_files"]))
        self.assertIn(".env.local, Critical: a commit that is not pushed yet holds it", self.read("params-r1.md"))
        self.assertNotIn(VALUE, self.read("params-r1.md") + self.read("diff-r1.patch") + self.read("critic-r1.md"))
        self.comment("start", "start.json")
        # once GitHub has that commit, deleting the file was the fix
        self.git("update-ref", "refs/remotes/origin/history", held)
        self.addCleanup(self.git, "update-ref", "-d", "refs/remotes/origin/history")
        out = self.ok("round", "1")
        self.assertEqual(out["secret_files"], [])
        # another remote holding it does not help: the push still sends it to this one
        self.git("update-ref", "-d", "refs/remotes/origin/history")
        self.git("update-ref", "refs/remotes/backup/history", held)
        self.addCleanup(self.git, "update-ref", "-d", "refs/remotes/backup/history")
        self.assertEqual(len(self.ok("round", "1")["secret_files"]), 3)
        # the PR's own head has it, though no remote branch is tracked here
        self.begin(**none | {"pr_head": held})
        self.assertEqual(self.ok("round", "1")["secret_files"], [])
        self.assertEqual(json.loads(self.read("unpushed.json"))["reset"], held)

    def test_a_key_that_a_later_commit_took_out_gets_a_row(self) -> None:
        self.git("checkout", "-q", "main")
        self.git("checkout", "-qb", "history")
        self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", "history")))
        self.put("src/a.py", f"API_KEY = \"{VALUE}\"\nTITLE = \"{'x1' * 20}\"\n")
        self.put(".env.example", f"API_KEY={VALUE}\n")
        self.put("old/gone.bak", f"api_token = \"{VALUE}\"\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "one")
        self.put("old/gone.bak", "x = 1\n")
        self.put("src/a.py", "import os\nAPI_KEY = os.environ[\"API_KEY\"]\n")
        self.put(".env.example", "API_KEY=changeme\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "two")
        self.begin(branch="history", place="file", number=None, pr_head="none", body=None)
        self.ok("round", "1")
        params = self.read("params-r1.md")
        self.assertRegex(params, r"  - API_KEY value_len=\d+ \(src/a\.py:1\), in commit [0-9a-f]{12}, which is not pushed yet, and gone")
        self.assertRegex(params, r"  - api_token value_len=\d+ \(old/gone\.bak:1\), in commit")
        self.assertRegex(params, r"  - \.env\.example line 1 API_KEY value_len=\d+, in commit")
        self.assertNotIn("TITLE", params)
        self.assertNotIn(VALUE, params)

    def test_a_file_the_base_already_tracks_is_judged_by_its_values(self) -> None:
        self.git("checkout", "-q", "main")
        self.git("checkout", "-qb", "kept")
        self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", "kept")))
        self.put(".npmrc", "save-exact=true\n")
        self.put("test/server.pem", "abc\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        self.put(".npmrc", f"save-exact=true\nengine-strict=true\n//registry.example.org/:_authToken={VALUE}\n")
        self.put("test/server.pem", f"{VALUE}==\n")
        self.git("add", "-Af")
        self.git("commit", "-qm", "edit")
        self.begin(branch="kept", place="file", number=None, pr_head="none", body=None, base_tip=base)
        out = self.ok("round", "1")
        self.assertEqual(out["secret_files"], [])
        params = self.read("params-r1.md")
        self.assertIn(f".npmrc line 3 _authToken value_len={len(VALUE)}", params)
        self.assertIn("test/server.pem, changed, content not shown", params)
        self.assertNotIn(VALUE, params + self.read("diff-r1.patch"))


    def two_commits(self, first, second) -> dict:
        """The base holds what `first` writes, and the change is what `second` does: the params and the diff are read back."""
        if not self.git("branch", "--list", "two"):
            self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", "two")))
        self.git("checkout", "-qfB", "two", "main")
        first()
        self.git("add", "-Af")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD")
        second()
        self.git("add", "-Af")
        self.git("commit", "-qm", "change")
        self.begin(branch="two", place="file", number=None, pr_head="none", body=None, base_tip=base)
        out = self.ok("round", "1")
        self.seen = self.read("params-r1.md") + self.read("diff-r1.patch") + self.read("critic-r1.md")
        self.assertNotIn(VALUE, self.seen)
        return out

    def test_a_private_key_put_into_a_tracked_file_is_critical(self) -> None:
        key = f"-----BEGIN PRIVATE KEY-----\n{VALUE}\n"

        def first() -> None:
            self.put(".npmrc", "save-exact=true\n")
            self.put("test/server.pem", "-----BEGIN CERTIFICATE-----\nabc\n")
            self.put("test/old.pem", key)

        def second() -> None:
            self.put(".npmrc", "save-exact=true\n" + key)
            self.put("test/server.pem", "-----BEGIN CERTIFICATE-----\nabc\n" + key)
            self.put("test/old.pem", key + "# a comment\n")
        out = self.two_commits(first, second)
        self.assertEqual(sorted(out["secret_files"]), [".npmrc", "test/server.pem"])
        self.assertIn(".npmrc, private key material", self.seen)
        self.assertIn("test/old.pem, already tracked on the base branch", self.seen)
        self.assertEqual(sorted(json.loads(self.read("unpushed.json"))["kept"]), [".npmrc", "test/server.pem"])

    def test_a_renamed_secret_file_is_still_one(self) -> None:
        key = f"-----BEGIN PRIVATE KEY-----\n{VALUE}\n"

        def first() -> None:
            self.put(".env.prod", f"A={VALUE}\nB=2\nC=3\n")
            self.put("deploy.bak", key)
            self.put("ci/.npmrc", "a=1\nb=2\nc=3\nd=4\ne=5\nf=6\ng=7\nh=8\ni=a long line of settings\nj=another long line of settings\n" * 2)
            self.put("secrets.txt", "")
            self.put(".env.docs", "HOST=\nPORT=\n")
            self.put("notes.old", "call them\n")

        def second() -> None:
            self.git("mv", ".env.prod", "settings [1].txt")
            self.git("mv", "deploy.bak", "deploy.txt")
            self.git("mv", "ci/.npmrc", "ci/npm.txt")
            self.put("ci/npm.txt", (self.root / "ci/npm.txt").read_text(encoding="utf-8") + key)
            self.git("mv", "secrets.txt", "empty.txt")
            self.git("mv", ".env.docs", ".env.example")
            self.git("mv", "notes.old", "notes.txt")
        out = self.two_commits(first, second)
        self.assertEqual(out["secret_files"], ["ci/npm.txt"])
        self.assertIn("settings [1].txt, renamed from .env.prod, already tracked on the base branch", self.seen)
        self.assertIn(f"settings [1].txt line 1 A value_len={len(VALUE)}", self.seen)
        self.assertIn("deploy.txt, renamed from deploy.bak, already tracked on the base branch", self.seen)
        self.assertIn("ci/npm.txt, renamed from ci/.npmrc, private key material", self.seen)
        self.assertIn("':(exclude,top,literal)settings [1].txt'", self.read("critic-r1.md"))
        self.assertIn("+++ b/notes.txt", self.read("diff-r1.patch"))
        self.assertNotIn("empty.txt, renamed", self.seen)
        self.assertEqual(json.loads(self.read("unpushed.json"))["kept"], ["ci/npm.txt"])

    def test_a_secret_file_the_change_adds_and_then_renames_is_critical(self) -> None:
        def second() -> None:
            self.put(".env.prod", f"A={VALUE}\nB=2\n")
            self.git("add", "-Af")
            self.git("commit", "-qm", "one")
            self.git("mv", ".env.prod", "a.txt")
            self.git("commit", "-qm", "two")
            self.git("mv", "a.txt", "b.txt")
        out = self.two_commits(lambda: self.put("x.txt", "x\n"), second)
        self.assertEqual(sorted(out["secret_files"]), [".env.prod", "a.txt", "b.txt"])
        self.assertIn("b.txt, renamed from .env.prod, Critical", self.seen)

    def commit(self, message: str = "more") -> None:
        self.git("add", "-Af")
        self.git("commit", "-qm", message)

    def test_a_key_taken_out_again_leaves_the_file_in_the_project(self) -> None:
        def second() -> None:
            self.put(".npmrc", f"a=1\n-----BEGIN PRIVATE KEY-----\n{VALUE}\n")
            self.commit()
            self.put(".npmrc", "a=1\n")
            self.put("y.txt", "y\n")
        out = self.two_commits(lambda: self.put(".npmrc", "a=1\n"), second)
        self.assertEqual(out["secret_files"], [".npmrc"])
        self.assertEqual(json.loads(self.read("unpushed.json"))["kept"], [".npmrc"])

    def test_a_renamed_secret_file_gives_no_row_that_sends_the_critic_to_it(self) -> None:
        for edited in (False, True):
            with self.subTest(edited=edited):
                def second() -> None:
                    if edited:
                        self.put(".env.prod", f"API_KEY={VALUE}\nB=2\nC=3\nD=4\n")
                        self.commit()
                    self.git("mv", ".env.prod", "settings.txt")
                self.two_commits(lambda: self.put(".env.prod", f"API_KEY={'' if edited else VALUE}\nB=2\nC=3\n"), second)
                self.assertIn(f"settings.txt line 1 API_KEY value_len={len(VALUE)}", self.seen)
                self.assertNotIn("gone from the newest one", self.read("params-r1.md"))

    def test_a_name_a_secret_file_had_in_between_is_never_opened(self) -> None:
        for last in ("moved", "deleted"):
            with self.subTest(last=last):
                def second() -> None:
                    self.git("mv", ".env.prod", "a.txt")
                    self.commit()
                    self.git("mv", "a.txt", "b.txt") if last == "moved" else self.git("rm", "-q", "a.txt")
                    self.put("z.txt", "z\n")
                self.two_commits(lambda: self.put(".env.prod", f"API_KEY={VALUE}\nB=2\n"), second)
                params = self.read("params-r1.md")
                self.assertIn("a.txt, renamed from .env.prod, in a commit that is not pushed yet, and gone from the newest one", params)
                self.assertIn(":(exclude,top,literal)a.txt", self.read("critic-r1.md"))
                (self.assertNotIn if last == "moved" else self.assertIn)("a.txt line 1 API_KEY", params)

    def test_what_the_base_renamed_is_not_the_changes(self) -> None:
        def first() -> None:
            self.put("secrets.json", "a setting\n" * 9)
            self.commit()
            (self.root / "app").mkdir(exist_ok=True)
            self.git("mv", "secrets.json", "app/config.json")
            self.commit()
            self.put("app/config.json", "a setting\n" * 9 + "edited on the base\n")

        def second() -> None:
            self.git("checkout", "-qb", "side", "two~2")  # started before the base renamed the file
            self.addCleanup(lambda: self.git("branch", "-qD", "side"))
            self.put("mine.txt", "mine\n")
            self.commit()
            for tip in ("two~1", "two"):
                self.git("merge", "-q", "--no-ff", "--no-edit", tip)
            self.git("checkout", "-qB", "two")
            self.put("app/config.json", "a setting\n" * 9 + "edited on the base\nand here\n")
        self.assertEqual(self.two_commits(first, second)["secret_files"], [])
        self.assertNotIn("app/config.json, renamed", self.seen)

    def test_a_merge_that_joins_both_sides_of_a_file_the_base_renamed(self) -> None:
        def first() -> None:
            self.put("secrets.json", "a setting\n" * 9 + "last\n")
            self.commit()
            (self.root / "app").mkdir(exist_ok=True)
            self.git("mv", "secrets.json", "app/config.json")
            self.put("app/config.json", "first on the base\n" + "a setting\n" * 9 + "last\n")

        def second() -> None:
            self.git("checkout", "-qb", "side", "two~1")
            self.addCleanup(lambda: self.git("branch", "-qD", "side"))
            self.put("secrets.json", "a setting\n" * 9 + "last\nmine\n")
            self.commit()
            self.git("merge", "-q", "--no-ff", "--no-edit", "two")
            self.assertIn("mine", (self.root / "app/config.json").read_text(encoding="utf-8"))
            self.git("checkout", "-qB", "two")
            self.put("z.txt", "z\n")
        out = self.two_commits(first, second)
        self.assertEqual(out["secret_files"], [])
        self.assertNotIn("app/config.json, renamed", self.seen)

    def test_a_later_edit_of_a_secret_file_the_change_added_is_no_excuse(self) -> None:
        self.git("checkout", "-qfB", "two", "main")
        self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", "two")))
        base = self.git("rev-parse", "HEAD")
        self.put(".env.prod", "A=\n")
        self.commit()
        pushed = self.git("rev-parse", "HEAD")
        self.put(".env.prod", f"A={VALUE}\n")
        self.commit()
        self.git("rm", "-q", ".env.prod")
        self.put("z.txt", "z\n")
        self.commit()
        self.begin(branch="two", base_tip=base, pr_head=pushed)
        self.assertEqual(self.ok("round", "1")["secret_files"], [".env.prod"])

    def test_a_secret_file_the_base_deleted_is_no_excuse(self) -> None:
        key = f"-----BEGIN PRIVATE KEY-----\n{VALUE}\n"

        def first() -> None:
            for name in (".env.prod", ".npmrc"):
                self.put(name, "A=1\n")
            self.commit()
            self.git("rm", "-q", ".env.prod", ".npmrc")
            self.put("x.txt", "x\n")

        def second() -> None:
            self.git("checkout", "-qb", "side", "two~1")
            self.addCleanup(lambda: self.git("branch", "-qD", "side"))
            self.put(".npmrc", "A=1\n" + key)
            self.commit()
            self.git("rm", "-q", ".npmrc")
            self.commit()
            self.git("merge", "-q", "--no-ff", "--no-edit", "two")
            self.git("checkout", "-qB", "two")
            self.put(".env.prod", "A=2\n")
        self.assertEqual(sorted(self.two_commits(first, second)["secret_files"]), [".env.prod", ".npmrc"])

    def test_a_base_file_edited_under_a_secret_name_is_the_bases(self) -> None:
        def second() -> None:
            self.git("mv", "app.json", "settings.env")
            self.put("settings.env", "a setting\n" * 9 + "more\n")
            self.commit()
            self.git("mv", "settings.env", "app.json")
        out = self.two_commits(lambda: self.put("app.json", "a setting\n" * 9), second)
        self.assertNotIn("app.json", out["secret_files"])
        self.assertIn("app.json, renamed from settings.env, already tracked on the base branch", self.seen)

    def test_a_file_that_was_a_secret_name_for_a_while_is_the_bases(self) -> None:
        def second() -> None:
            self.git("mv", "app.json", "secrets.json")
            self.commit()
            self.git("mv", "secrets.json", "app.json")
            self.commit()
            self.put("app.json", "a setting\n" * 9 + "more\n")
        self.two_commits(lambda: self.put("app.json", "a setting\n" * 9), second)
        self.assertNotIn("app.json, renamed", self.seen)

    def test_a_new_key_in_place_of_another_one_is_critical(self) -> None:
        def pem(name: str) -> str:
            return "-----BEGIN PRIVATE KEY-----\n" + (name * 40)[:40] + "\n-----END PRIVATE KEY-----\n"

        def wrapped(name: str, width: int, token: str = "d" * 20) -> str:
            text = base64.b64encode(pem(name).encode()).decode()
            return "key: |\n" + "".join(f"  {text[i:i + width]}\n" for i in range(0, len(text), width)) + f"token: {token}\n"

        def line(key: str, behind: str, encoded: bool = False) -> str:
            return json.dumps({"private_key": base64.b64encode(key.encode()).decode() if encoded else key, "id": behind * 24}) + "\n"

        def both(key: str, other: str, encoded: bool = False) -> str:
            return "A=" + line(key, "x", encoded).strip() + " B=" + line(other, "y", encoded)
        files = {"behind.env": (line(pem("Ab1"), "x"), line(pem("Ab1"), "y")), "behind64.env": (line(pem("Ab1"), "x", True), line(pem("Ab1"), "y", True)),
                 "comment.env": (f"K={json.dumps(pem('Ab1'))}\n", f"K={json.dumps(pem('Ab1'))} # {'word' * 6}\n"),
                 "two.env": (both(pem("Ab1"), pem("Cd2")), both(pem("Ab1"), pem("Ef3"))), "two64.env": (both(pem("Ab1"), pem("Cd2"), True), both(pem("Ab1"), pem("Ef3"), True)),
                 "swapped.pem": (pem("Ab1"), pem("Cd2")), "second.pem": (pem("Ab1"), pem("Ab1") + pem("Cd2")), "moved.pem": (pem("Ab1") + pem("Cd2"), pem("Cd2") + pem("Ab1")),
                 "beside.pem": (pem("Ab1"), "# a comment\n" + pem("Ab1") + "Subject: " + "x" * 30 + "\n"),
                 "service-account.json": (json.dumps({"private_key": pem("Ab1"), "id": "a" * 20}, indent=1), json.dumps({"private_key": pem("Ab1"), "id": "b" * 20}, indent=1)),
                 "long.env": tuple(f'githubAppPrivateKeyOfTheBot="{pem(x)}"\n' for x in ("Ab1", "Cd2")),
                 "same.env": tuple(f'{x}="{pem("Ab1")}"\n' for x in ("githubAppPrivateKeyOfTheBot", "anotherNameForThatPrivateKey")),
                 "secrets.yaml": (wrapped("Ab1", 64), wrapped("Cd2", 64)), "secrets.yml": (wrapped("Ab1", 64), wrapped("Ab1", 76, "c" * 20)),
                 "broken.pem": (pem("Ab1" * 9), pem("Ab1" * 9).replace("b1A", "b1A\n", 1)),
                 "service-account-2.json": (json.dumps({"private_key": pem("Ab1")}), json.dumps({"private_key": pem("Cd2")}))}
        out = self.two_commits(lambda: [self.put(k, v[0]) for k, v in files.items()], lambda: [self.put(k, v[1]) for k, v in files.items()])
        self.assertEqual(sorted(out["secret_files"]), ["long.env", "second.pem", "secrets.yaml", "service-account-2.json", "swapped.pem", "two.env", "two64.env"])

    def test_a_rename_inside_a_merge_is_seen(self) -> None:
        def second() -> None:
            self.put(".env.local", f"A={VALUE}\nB=2\n")
            self.commit()
            self.git("checkout", "-qb", "side", "HEAD~1")
            self.addCleanup(lambda: self.git("branch", "-qD", "side"))
            self.put("side.txt", "side\n")
            self.commit()
            self.git("checkout", "-q", "two")
            self.git("merge", "-q", "--no-ff", "--no-commit", "side")
            self.git("mv", ".env.local", "s.txt")
        out = self.two_commits(lambda: self.put("x.txt", "x\n"), second)
        self.assertEqual(sorted(out["secret_files"]), [".env.local", "s.txt"])

    def test_a_secret_file_whose_content_moves_without_a_rename_is_seen(self) -> None:
        def replaced() -> None:
            self.git("mv", ".env.prod", "settings.txt")
            self.put(".env.prod", "A=\n")

        def over() -> None:
            self.git("mv", "-f", ".env.prod", "used.txt")

        def copied() -> None:
            self.put("copy.txt", f"A={VALUE}\nB=2\n")
        for second, name in ((replaced, "settings.txt"), (over, "used.txt"), (copied, "copy.txt")):
            with self.subTest(name=name):
                def first() -> None:
                    self.put(".env.prod", f"A={VALUE}\nB=2\n")
                    self.put("used.txt", "in use\n")
                self.assertEqual(self.two_commits(first, second)["secret_files"], [])
                self.assertIn(f"{name}, renamed from .env.prod, already tracked on the base branch", self.seen)

    def test_an_ordinary_file_does_not_excuse_the_secret_file_that_replaced_it(self) -> None:
        def second() -> None:
            self.put(".env.prod", f"A={VALUE}\nB=2\n")
            self.commit()
            self.git("mv", "-f", ".env.prod", "used.txt")
        out = self.two_commits(lambda: self.put("used.txt", "in use\n"), second)
        self.assertEqual(sorted(out["secret_files"]), [".env.prod", "used.txt"])

    def test_an_older_key_in_a_renamed_file_blocks_the_push(self) -> None:
        settings = "".join(f"setting-{i}=a long line of settings\n" for i in range(20))

        def second() -> None:
            self.git("mv", ".npmrc", "npm.txt")
            self.put("npm.txt", settings + f"-----BEGIN PRIVATE KEY-----\n{VALUE}\n")
            self.commit()
            self.put("npm.txt", settings)
        self.assertEqual(self.two_commits(lambda: self.put(".npmrc", settings), second)["secret_files"], ["npm.txt"])

    def test_renames_that_hide_nothing_or_nothing_new(self) -> None:
        key = f"-----BEGIN PRIVATE KEY-----\n{VALUE}\n+/xyzzyplugh=\n"

        def first() -> None:
            self.put("deploy.pem", key)
            self.put("deploy.txt", "harmless\n")
            self.put("secrets.txt", "\n")
            self.put("a.txt", "one ordinary file\n")

        def second() -> None:
            self.git("rm", "-q", "deploy.txt")
            self.commit()
            self.git("mv", "deploy.pem", "deploy.txt")
            self.git("mv", "a.txt", "b.txt")
            self.put("blank.txt", "\n")
        out = self.two_commits(first, second)
        self.assertEqual(out["secret_files"], [])
        self.assertIn("deploy.txt, changed, content not shown", self.seen)
        self.assertNotIn("xyzzyplugh", self.seen)
        self.assertNotIn("blank.txt, renamed", self.seen)
        self.assertIn("b.txt", self.read("diff-r1.patch"))

    def test_a_persons_rename_limit_changes_nothing(self) -> None:
        body = "".join(f"line {i} of a file\n" for i in range(20))

        def first() -> None:
            self.put(".env.prod", body + f"A={VALUE}\n")
            for i in range(3):
                self.put(f"f{i}.txt", f"{i}\n" * 30)

        def second() -> None:
            self.git("mv", ".env.prod", "settings.txt")
            self.put("settings.txt", body + f"A={VALUE}\nB=2\n")
            for i in range(3):
                self.git("mv", f"f{i}.txt", f"g{i}.txt")
                self.put(f"g{i}.txt", f"{i}\n" * 31)
        self.git("config", "diff.renameLimit", "1")
        self.addCleanup(self.git, "config", "--unset", "diff.renameLimit")
        self.two_commits(first, second)
        self.assertIn("settings.txt, renamed from .env.prod", self.seen)

    def test_no_findings_is_said(self) -> None:
        self.assertIn("left no findings", self.call("take", "1")[1]["stop"])
        (self.dir / "out-r1.txt").write_text("no object here\n", encoding="utf-8")
        self.assertIn("holds no whole JSON report", self.call("take", "1")[1]["stop"])


class NothingLeaksWithAPush(Repo):
    """Secrets in commits that are not pushed yet, through both scripts, with the comment's own commands run as they stand."""

    again = False  # whether the critic sends the same findings a second time

    def branch(self, name: str) -> None:
        self.git("checkout", "-q", "main")
        self.git("checkout", "-qb", name)
        self.addCleanup(lambda: (self.git("checkout", "-qf", "feat/upload-retry"), self.git("branch", "-qD", name)))
        self.name = name

    def commit(self, message: str) -> str:
        self.git("add", "-Af")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def pushed(self, commit: str) -> None:
        self.git("update-ref", f"refs/remotes/origin/{self.name}", commit)
        self.addCleanup(self.git, "update-ref", "-d", f"refs/remotes/origin/{self.name}")

    def run_(self, problems: list = (), checked: list = (), score: int = 10, code: int = 0, notes: list = (), **more) -> dict:
        """One run up to its first result. Every run is on a new commit, or on one where a critic has to look again."""
        kind = self.begin(branch=self.name, place="file", number=None, pr_head="none", body=None)
        self.assertIn(kind["run"], ("first", "again"))
        self.ok("round", "1")
        self.assertEqual(self.comment("start", "start.json").get("next"), "critic")
        checks = [{"name": n, "state": "ok", "text": "Read"} for n in ("Commit Messages", "Other Places", "Environment", "Secrets", "Hidden Instructions")]
        report = {"model": "Opus 5.6", "score": score, "about": "Adds a script", "summary": "1 secret", "read": {"files": 1, "of": 1, "added": 1}, "not_read": [], "checks": checks, "behaviours": [],
                  "problems": list(problems), "checked": list(checked), "notes": list(notes)} | more
        (self.dir / "findings-r1.json").write_text(json.dumps(report), encoding="utf-8")
        self.ok("take", "1")
        for _ in range(1 + self.again):
            out = io.StringIO()
            with redirect_stdout(out):
                got = comment.main([str(self.dir), "round", str(self.dir / "findings-r1.json")])
        self.assertEqual(got, code, out.getvalue())
        return json.loads(out.getvalue())

    def page(self) -> str:
        (self.dir / "end.json").write_text(json.dumps({"pushed": False, "ci": None}), encoding="utf-8")
        text = Path(self.comment("end", "end.json")["post"]).read_text(encoding="utf-8")
        self.assertNotIn(VALUE, text + self.read("state.json") + self.read("unpushed.json"))
        return text

    def follow(self, text: str, folder: str = ".") -> None:
        for line in text.split("```text\n", 1)[1].split("```", 1)[0].strip().splitlines():
            args = shlex.split(line.strip())
            self.assertEqual(args[0], "git")
            subprocess.run([*args, *(["-qm", "again"] if args[1] == "commit" else [])], cwd=self.root / folder, env=ENV, check=True, capture_output=True)

    def sent(self) -> str:
        return self.git("log", "-p", "main..HEAD")

    def key(self, path: str = "src/a.py", lines: str = "1", **more) -> dict:
        rows = {"When": "Always", "Impact": "Anyone can use it", "Cause": "It is in the code", "Fix": "Read it from the environment"}
        return {"kind": "bug", "title": "A live credential is in the code", "path": path, "lines": lines, "key": True, "who": "When anyone reads it, the owner pays for it", "rule": "lasting harm",
                "rows": rows} | more

    GONE = {"n": 1, "now": "fixed", "seen": "src/a.py deleted", "fix": "It is out", "result": "No commit holds it"}

    def test_an_accepted_file_counts_as_unread_again_once_it_changed(self) -> None:
        self.branch("feat/accepted")
        for name in ("a", "b", "c"):
            self.put(f"src/{name}.py", "one = 1\n")
        head = self.commit("feat: add three files")
        left = [{"path": f"src/{name}.py", "reason": "too long", "reviewable": True} for name in ("a", "b", "c")]
        self.again = True  # a critic that left files out is sent back once
        self.run_(score=7, read={"files": 0, "of": 3, "added": 3}, not_read=left)
        (self.dir / "accept.json").write_text(json.dumps({"sha": head}), encoding="utf-8")
        self.assertEqual(self.comment("accept", "accept.json")["accepted"], ["src/a.py", "src/b.py", "src/c.py"])
        self.put("src/b.py", "one = 2\n")
        self.git("rm", "-q", "src/c.py")
        self.commit("fix: change one and delete one")
        self.assertEqual(self.begin(branch=self.name, place="file", number=None, pr_head="none", body=None)["run"], "again")
        self.ok("round", "1")
        self.assertEqual(json.loads(self.read("unpushed.json"))["accepted"], ["src/a.py"])
        self.comment("start", "start.json")
        self.assertEqual(json.loads(self.read("before-r1.json"))["accepted_unread"], ["src/a.py"])

    def test_a_secret_file_only_the_critic_knows(self) -> None:
        self.branch("own-name")
        self.put("tools/deploy_key", f"-----BEGIN PRIVATE KEY-----\n{VALUE}\n")
        self.put("src/a.py", "x = 1\n")
        self.commit("one")
        out = self.run_([{"kind": "secret", "path": "tools/deploy_key"}], score=5)
        self.assertEqual(out["next"], "end")
        text = self.page()
        # taken out on top only: the push would still send the older commit
        self.git("rm", "-q", "--cached", "tools/deploy_key")
        self.git("commit", "-qm", "out")
        self.assertIn("a push would publish it", self.run_(checked=[self.GONE], code=3)["errors"][0])
        self.git("reset", "-q", "--soft", "HEAD~1")
        self.put(".gitignore", "tools/deploy_key\n")
        self.follow(text, "src")
        self.assertNotIn(VALUE, self.sent())
        self.assertTrue((self.root / "tools/deploy_key").is_file())
        self.assertEqual(self.run_(checked=[self.GONE])["ending"], "passed")
        (self.root / "tools/deploy_key").unlink()

    def test_the_steps_work_after_the_key_in_the_file_was_replaced(self) -> None:
        self.branch("replaced")
        self.put(".env", f"API_KEY={VALUE}\n")
        self.put("src/a.py", "x = 1\n")
        self.commit("one")
        self.run_(score=5)
        text = self.page()
        self.put(".env", f"API_KEY=new{VALUE}\n")
        self.put(".gitignore", ".env\n")
        self.follow(text, "src")
        self.assertNotIn(VALUE, self.sent())
        self.assertEqual(self.run_(checked=[self.GONE])["ending"], "passed")
        (self.root / ".env").unlink()

    def test_a_key_in_the_code_blocks_until_no_commit_holds_it(self) -> None:
        self.branch("in-code")
        self.put("src/a.py", f"API = '{VALUE}'\nB = 2\n")
        self.commit("one")
        self.assertIn("a key is in a commit that is not pushed", self.run_([self.key()], score=5)["ending"])
        text = self.page()
        self.put("src/a.py", "import os\nAPI = os.environ['API']\nB = 2\n")
        self.commit("two")
        self.run_(checked=[self.GONE], code=3)
        # commits made again that still hold it are new ones, and still blocked
        self.git("commit", "-q", "--amend", "-m", "two again")
        self.run_(checked=[self.GONE], code=3)
        self.git("reset", "-q", "--soft", "HEAD~1")
        self.follow(text)
        self.assertNotIn(VALUE, self.sent())
        self.assertEqual(self.run_(checked=[self.GONE])["ending"], "passed")

    def test_a_key_read_on_an_older_commit(self) -> None:
        self.branch("older")
        self.put("src/a.py", f"import os\nAPI = '{VALUE}'\n")
        held = self.commit("one")
        self.put("src/a.py", "import os\nB = 2\n")
        self.commit("two")
        self.run_([self.key(lines="2", commit=held[:12])], score=5)
        self.run_(checked=[self.GONE], code=3)
        self.git("reset", "-q", "--soft", "main")
        self.commit("one commit")
        self.assertEqual(self.run_(checked=[self.GONE])["ending"], "passed")

    def test_a_key_that_is_pushed_is_an_ordinary_critical(self) -> None:
        self.branch("public")
        self.put("src/a.py", f"API = '{VALUE}'\n")
        first = self.commit("one")
        self.assertIn("ending", self.run_([self.key()], score=5))
        self.assertIn("Do Not Push", self.page())
        self.pushed(first)
        self.put("src/a.py", f"API = '{VALUE}'\nB = 2\n")
        self.commit("two")
        out = self.run_(checked=[{"n": 1, "now": "open"}], score=5)
        self.assertEqual((out["next"], out["score"]), ("fix", 5))
        self.assertIn("Key or password in the code", " ".join(out["open"]))
        # and one that is first seen when another commit touched the same file
        for f in list(self.dir.iterdir()):
            f.unlink() if f.is_file() else None
        self.assertEqual(self.run_([self.key()], score=5)["next"], "fix")

    def test_the_value_is_followed_not_its_line_or_its_file(self) -> None:
        def edited() -> None:
            self.put("src/a.py", f"import os\nCLIENT_ID = \"{VALUE}\"\n")

        def renamed() -> None:
            self.git("mv", "src/a.py", "src/b.py")

        for name, change, path in (("edited", edited, "src/a.py"), ("renamed", renamed, "src/b.py")):
            with self.subTest(name):
                self.branch(name)
                for f in list(self.dir.iterdir()):
                    f.unlink() if f.is_file() else None
                self.put("src/a.py", f"import os\nCLIENT = '{VALUE}'\n")
                self.commit("one")
                change()
                self.commit("two")
                self.run_([self.key(path, "2")], score=5)
                self.put(path, "import os\nCLIENT = os.environ['CLIENT']\n")
                self.git("add", "-A")
                self.git("commit", "-q", "--amend", "-m", "two")
                self.assertIn("a push would publish it", self.run_(checked=[self.GONE], code=3)["errors"][0])

    def test_a_secret_file_with_a_new_name_is_still_the_same_secret(self) -> None:
        self.branch("new-name")
        self.put("tools/deploy_key", f"-----BEGIN PRIVATE KEY-----\n{VALUE}\n")
        self.commit("one")
        self.run_([{"kind": "secret", "path": "tools/deploy_key"}], score=5)
        self.git("mv", "tools/deploy_key", "tools/ci_key")
        self.commit("two")
        self.run_(checked=[{"n": 1, "now": "open", "path": "tools/ci_key"}], score=5)
        self.assertIn("ci_key", self.page())
        self.git("rm", "-q", "tools/ci_key")
        self.put("docs/c.md", "c\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--amend", "-m", "two")
        self.run_(checked=[self.GONE], code=3)

    def test_a_key_named_one_line_off_goes_back_to_the_critic(self) -> None:
        self.branch("one-off")
        self.put("src/a.py", "import os\nTIMEOUT = 30\n")
        self.pushed(self.commit("one"))
        self.put("src/a.py", f"import os\nTIMEOUT = 30\nCLIENT = '{VALUE}'\n")
        self.commit("two")
        self.assertIn("src/a.py:2 does not look like a key", self.run_([self.key(lines="2")], score=5, code=3)["errors"][0])

    def test_a_pushed_key_that_was_only_moved_is_still_pushed(self) -> None:
        self.branch("moved")
        self.put("src/a.py", f"API = '{VALUE}'\n")
        self.pushed(self.commit("one"))
        self.put("src/a.py", f"def api():\n    API = \"{VALUE}\"\n")
        self.commit("two")
        self.assertEqual(self.run_([self.key(lines="2")], score=5)["next"], "fix")
        for f in list(self.dir.iterdir()):
            f.unlink() if f.is_file() else None
        self.put("src/a.py", f"API = f('{VALUE}', region='eu-west-1')\n")
        self.commit("three")
        self.run_([self.key()], score=5)
        text = self.page()
        self.assertIn("on GitHub already", text)
        self.assertNotIn("Skip this", text)

    def test_what_on_a_line_could_be_a_key(self) -> None:
        for line, config, want in ((f"API = '{VALUE}'", False, VALUE), (f'"token_name_number_12": "Bearer {VALUE}",', False, VALUE), ('password = "letmein"', False, "letmein"),
                                   ('cfg["password"] = "letmein"', False, "letmein"), ("password: letmein # dev", True, "letmein"), ("export DB_PASSWORD=hunter", False, "hunter"),
                                   ("mysqldump --password=S3cretPw db", False, "S3cretPw"), ("ENV DB_PASSWORD hunter2", False, "hunter2"),
                                   ("mysql -h db1.internal -pswordfish shop", False, "-pswordfish"), ("sshpass -p swordfish ssh app@host1", False, "swordfish"),
                                   ("curl -u admin:Sup3rPass https://api.example.com", False, "Sup3rPass"), ('url = "postgres://app:hunter2@db/x"', False, "hunter2"),
                                   ('os.environ.get("API_KEY", "swordfish")', False, "swordfish"), (f"{VALUE}==", True, f"{VALUE}=="),
                                   ('login(host="db1.prod.example.com", password="Sup3rSecret!")', False, "Sup3rSecret!")):
            self.assertIn(want, prepare.values_in(line, config), line)
        for line in ("TIMEOUT = 30", "import os", "limit = other(x)", "limit = other", "def load_all_2024(x):", "    return None", 'x = f("s3", "eu")'):
            self.assertEqual(prepare.values_in(line, False), [], line)

    def test_a_key_beside_text_that_is_public_or_stays(self) -> None:
        url = "https://api.weather-example.org/data/2.5/weather"
        safe = f'get("{url}", headers={{"x-api-key": os.environ["K"]}})\n'
        lines = ((f'get("{url}", headers={{"x-api-key": "{"0f1e2d3c" * 4}"}})\n', safe),
                 ('x = os.environ.get("DB_PASSWORD", "swordfish")\n', 'x = os.environ["DB_PASSWORD"]\n'),
                 ('connect(host="db1.prod.example.com", password="Sup3rSecret!")\n', 'connect(host="db1.prod.example.com", password=secret())\n'),
                 ('D = "Server=db1.prod.example.com;User=app;Password=hunter2;"\n', 'D = "Server=db1.prod.example.com;User=app;" + secret()\n'),
                 ('jwt.sign(p, "swordfish-secret", { algorithm: "HS256" })\n', 'jwt.sign(p, process.env.S, { algorithm: "HS256" })\n'),
                 ('boto3.client("s3", "eu", "Kq7Zp2Lm9Xc4Vb6Nt8Rd", region_name="eu-west-1")\n', 'boto3.client("s3", "eu", key(), region_name="eu-west-1")\n'),
                 ('auth = ["admin", "swordfish"]\n', 'auth = ["admin", secret()]\n'),
                 ('const pw = env === "test" ? "swordfish" : process.env.PW\n', "const pw = process.env.PW\n"),
                 ("export DB_PASSWORD=hunter\n", "export DB_PASSWORD=$(secret)\n"), ("ENV PASSWORD letmein\n", "ENV PASSWORD_FILE /run/x\n"))
        self.branch("beside")
        self.put("src/old.py", safe + 'NAMES = ["DB_PASSWORD", "db1.prod.example.com", "HS256", "eu-west-1", "admin"]\n')
        zero = self.commit("zero")
        self.pushed(zero)
        self.put("src/a.py", "".join(bad for bad, _ in lines))
        one = self.commit("one")
        problems = [{"path": "src/a.py", "inside": True, "seen": [{"commit": one, "path": "src/a.py", "lines": str(n)}]} for n in range(1, len(lines) + 1)]

        def states(head: str) -> list[bool]:
            sent = prepare.Sent(self.root, self.base, head, ["--not", zero])
            return [sent.state(x)[0] for x in problems]

        sent = prepare.Sent(self.root, self.base, one, ["--not", zero])
        for x, (bad, _) in zip(problems, lines):
            self.assertTrue(any(new for new, _, _ in sent.look(prepare.values_at(self.root, sent.commits, x["seen"][0])[1])), bad)
        self.assertNotIn(True, states(one))  # still there: the critic itself sees it
        self.put("src/a.py", "".join(good for _, good in lines))
        for (bad, _), blocked in zip(lines, states(self.commit("two"))):
            self.assertTrue(blocked, bad)
        self.git("reset", "-q", "--soft", zero)
        for (bad, _), blocked in zip(lines, states(self.commit("one commit"))):
            self.assertFalse(blocked, bad)

    def test_a_key_before_a_named_argument_through_the_whole_run(self) -> None:
        self.branch("sign")
        self.put("src/old.js", 'const a = { algorithm: "HS256" }\n')
        self.pushed(self.commit("zero"))
        self.put("src/a.js", 'jwt.sign(p, "swordfish-secret", { algorithm: "HS256" })\n')
        self.commit("one")
        self.assertEqual(self.run_([self.key("src/a.js")], score=5)["next"], "end")
        self.put("src/a.js", 'jwt.sign(p, process.env.S, { algorithm: "HS256" })\n')
        self.commit("two")
        self.again = True  # "HS256" stayed on the line, so the critic is asked once whether it is a key
        self.run_(checked=[self.GONE], code=3)
        self.git("reset", "-q", "--soft", "HEAD~2")
        self.commit("one commit")
        self.assertEqual(self.run_(checked=[self.GONE])["ending"], "passed")

    def test_two_keys_on_one_line_and_one_of_them_left(self) -> None:
        other = "Pw7" + "k2Lm" * 6
        self.branch("pair")
        self.put("src/a.py", f"login('{VALUE}', '{other}')\n")
        self.commit("one")
        self.run_([self.key()], score=5)
        self.put("src/a.py", f"login(secret(), '{other}')\n")
        self.git("commit", "-qa", "--amend", "-m", "one again")
        self.assertIn("a part of what stood on its line is still on this commit", self.run_(checked=[self.GONE], code=3)["errors"][0])
        self.again = True  # another question first, about wording, never uses this one up
        note = {"title": "A setting", "rows": {"Impact": f"password={VALUE}"}, "before": False}
        self.assertIn("a part of what stood on its line is still on this commit", self.run_(checked=[self.GONE], notes=[note], code=3)["errors"][0])
        self.again = False
        self.assertEqual(self.run_(checked=[{"n": 1, "now": "not fixed", "why": "The second password is still there"}], score=5)["next"], "end")

    def test_a_password_no_pattern_knows(self) -> None:
        self.branch("plain")
        self.put("deploy.txt", "ENV PASSWORD letmein\n")
        self.commit("one")
        self.again = True  # nothing there looks like a password, so the critic is asked once
        self.assertEqual(self.run_([self.key("deploy.txt")], score=5)["next"], "end")

    def test_a_secret_file_that_shares_a_name_with_the_code(self) -> None:
        self.branch("shares")
        self.put("tools/robot", f"project: acme-prod-284619-main\nkey: {VALUE}\n")
        self.put("src/a.py", "PROJECT = 'acme-prod-284619-main'\n")
        self.commit("one")
        self.run_([{"kind": "secret", "path": "tools/robot"}], score=5)
        self.put(".gitignore", "tools/robot\n")
        self.follow(self.page())
        self.assertEqual(self.run_(checked=[self.GONE])["ending"], "passed")
        (self.root / "tools/robot").unlink()

    def test_many_values_take_one_look(self) -> None:
        self.branch("many")
        self.put("tools/robot", "".join(f"{VALUE}{i}\n" for i in range(20000)))
        self.commit("one")
        self.run_([{"kind": "secret", "path": "tools/robot"}], score=5)
        self.put("src/a.py", "x = 1\n")
        self.commit("two")
        began = time.monotonic()
        self.run_(checked=[{"n": 1, "now": "open"}], score=5)
        self.assertLess(time.monotonic() - began, 30)

    def test_a_false_alarm_can_be_cleared_on_the_same_commit(self) -> None:
        self.branch("alarm")
        self.put("src/a.py", f"CACHE = '{VALUE}'\n")
        self.commit("one")
        self.run_([self.key()], score=5)
        self.assertIn("only the critic can take it off", self.page())
        self.assertEqual(self.run_(checked=[{"n": 1, "now": "dropped", "why": "It is a cache name"}])["ending"], "passed")

    def test_after_a_merge_no_command_is_given(self) -> None:
        self.branch("side")
        self.put("docs/b.md", "b\n")
        self.commit("side")
        self.branch("merged")
        self.put(".env", f"API_KEY={VALUE}\n")
        self.commit("one")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "side")
        self.run_(score=5)
        text = self.page()
        self.assertNotIn("git reset", text)
        self.assertIn("One of these commits is a merge", text)

    def test_signed_commits_are_read_too(self) -> None:
        with self.assertRaises(prepare.Stop):
            prepare.by_commit(b"gpg: Signature made\n\x01" + b"a" * 40 + b"\0.env\0", "\0")
        self.git("config", "log.showSignature", "true")
        self.addCleanup(self.git, "config", "--unset", "log.showSignature")
        self.assertEqual(prepare.git(self.root, "config", "log.showSignature").strip(), b"false")

    def test_a_placeholder_of_the_same_length_is_another_value(self) -> None:
        self.branch("masked")
        self.put("src/a.py", f"API_KEY = \"{VALUE}\"\n")
        self.put(".env.example", f"API_KEY={VALUE}\n")
        self.commit("one")
        self.put("src/a.py", f"API_KEY = \"{'x' * len(VALUE)}\"\n")
        self.put(".env.example", f"API_KEY={'x' * len(VALUE)}\n")
        self.commit("two")
        self.begin(branch=self.name, place="file", number=None, pr_head="none", body=None)
        self.ok("round", "1")
        params = self.read("params-r1.md")
        self.assertRegex(params, r"API_KEY value_len=\d+ \(src/a\.py:1\), in commit")
        self.assertRegex(params, r"\.env\.example line 1 API_KEY value_len=\d+, in commit")


class TheRunFolder(Repo):
    def test_a_folder_given_from_here_reaches_the_critic_in_full(self) -> None:
        self.begin()
        full, self.dir = self.dir, self.dir.relative_to(self.root)
        out = self.ok("round", "1")
        self.assertEqual(Path(out["prompt"]), full / "critic-r1.md")
        self.assertIn((full / "params-r1.md").as_posix(), Path(out["prompt"]).read_text(encoding="utf-8"))

    def ran(self, **more) -> None:
        self.begin(**more)
        self.ok("round", "1")
        if more.get("place") == "issue" and not more.get("number"):
            self.ok("issue", "14")
        self.comment("start", "start.json")
        if more.get("place") != "file":
            self.ok("posted", "31", "IC_kwDO", "2026-01-02T03:04:05Z")

    def test_again_keeps_the_comment_and_puts_the_rounds_away(self) -> None:
        self.ran()
        out = self.begin()
        self.assertEqual((out["run"], out["comment_id"]), ("ask", "31"))
        self.assertTrue((self.dir / "params-r1.md").is_file())  # nothing moved before the answer
        out = self.begin(comment_live=True)
        self.assertEqual((out["run"], out["comment_id"]), ("again", "31"))
        self.assertTrue((self.dir / "run-1" / "params-r1.md").is_file() and (self.dir / "state.json").is_file())
        self.ok("round", "1")
        self.assertIn("before-r1.json", self.read("critic-r1.md"))
        self.assertIn("- block comment id: 31\n", self.read("params-r1.md"))
        self.assertEqual(self.comment("start", "start.json")["run"], 2)

    def test_what_was_just_written_there_is_not_an_older_run(self) -> None:
        self.dir.mkdir(exist_ok=True)
        (self.dir / "body.txt").write_text("Retries failed uploads", encoding="utf-8")
        self.assertEqual(self.begin(body=str(self.dir / "body.txt"))["run"], "first")
        self.assertTrue((self.dir / "body.txt").is_file())
        self.assertFalse([d for d in self.dir.iterdir() if d.name.startswith("stale-")])

    def test_a_comment_that_is_gone_starts_a_first_run(self) -> None:
        self.ran()
        out = self.begin(comment_live=False)
        self.assertEqual((out["run"], out["comment_id"]), ("first", None))
        self.assertEqual(len([d for d in self.dir.iterdir() if d.name.startswith("stale-")]), 1)

    def test_a_waiting_manual_run_is_never_run_over(self) -> None:
        self.ran(mode="manual")
        (self.dir / "wait.md").write_text("state: waiting r1\n", encoding="utf-8")
        self.assertEqual(self.begin(mode="manual", comment_live=True)["run"], "waiting")
        self.assertEqual(self.begin(mode="review only", comment_live=True)["run"], "again")

    def test_a_wait_ends_when_somebody_commits(self) -> None:
        self.ran(mode="manual")
        (self.dir / "wait.md").write_text("repo: a/b\nstate: waiting r1\n", encoding="utf-8")
        state = self.read("state.json")
        self.git("commit", "-q", "--allow-empty", "-m", "by hand")
        self.addCleanup(self.git, "reset", "-q", "--hard", self.head)
        out = self.begin(mode="manual", comment_live=True)
        self.assertEqual(out["run"], "again")
        self.assertIn("new commit", " ".join(out["moved"]))
        self.assertNotIn("waiting", self.read("wait.md"))
        # an older version's run has no state.json, so nothing could take the answer
        (self.dir / "wait.md").write_text("state: waiting r1\n", encoding="utf-8")
        (self.dir / "state.json").unlink()
        self.assertEqual(self.begin(mode="manual", comment_live=True)["run"], "first")
        self.assertTrue(state)

    def test_two_branches_never_share_a_comment(self) -> None:
        self.ran()
        self.git("checkout", "-qb", "fix/other")
        self.addCleanup(lambda: (self.git("checkout", "-q", "feat/upload-retry"), self.git("branch", "-qD", "fix/other")))
        out = self.begin(branch="fix/other", number=9)
        self.assertEqual((out["run"], out["comment_id"]), ("first", None))
        self.assertTrue((self.dir / "branch-feat+upload-retry" / "state.json").is_file())
        self.ok("round", "1")
        self.git("checkout", "-q", "feat/upload-retry")
        out = self.begin(comment_live=True)
        self.assertEqual((out["run"], out["comment_id"]), ("again", "31"))
        self.assertTrue((self.dir / "branch-fix+other" / "params-r1.md").is_file())

    def test_a_branch_where_only_begin_ran_loses_nothing(self) -> None:
        self.ran()
        self.git("checkout", "-qb", "fix/other")
        self.addCleanup(lambda: (self.git("checkout", "-q", "feat/upload-retry"), self.git("branch", "-qD", "fix/other")))
        for _ in range(2):  # and never an older copy the second time
            self.git("checkout", "-q", "fix/other")
            self.begin(branch="fix/other", number=9)
            self.git("checkout", "-q", "feat/upload-retry")
            out = self.begin(comment_live=True)
            self.assertEqual((out["run"], out["comment_id"]), ("again", "31"), out)
            self.assertEqual(json.loads(self.read("facts.json"))["start"]["number"], 8)
            self.ok("round", "1")
            self.assertIn("- node id: IC_kwDO\n", self.read("params-r1.md"))
        self.assertFalse([d.name for d in self.dir.iterdir() if d.name.startswith("branch-")])

    def test_an_again_run_cut_off_before_its_first_round_keeps_everything(self) -> None:
        self.ran()
        for _ in range(2):
            out = self.begin(comment_live=True)
            self.assertEqual((out["run"], out["comment_id"]), ("again", "31"), out)
        self.git("checkout", "-qb", "fix/other")
        self.addCleanup(lambda: (self.git("checkout", "-q", "feat/upload-retry"), self.git("branch", "-qD", "fix/other")))
        self.begin(branch="fix/other", number=9)
        self.assertTrue((self.dir / "branch-feat+upload-retry" / "state.json").is_file())
        self.git("checkout", "-q", "feat/upload-retry")
        self.assertEqual(self.begin(comment_live=True)["comment_id"], "31")

    def test_with_no_pr_a_scored_run_is_picked_up_without_its_last_page(self) -> None:
        none = {"place": "file", "number": None, "pr_head": "none", "body": None}
        self.ran(**none)
        self.assertEqual(self.begin(**none)["run"], "first")  # no critic had scored it
        self.ok("round", "1")
        self.comment("start", "start.json")
        state = json.loads(self.read("state.json")) | {"rounds": [{"score": 8, "sha": self.head}]}
        (self.dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(self.begin(**none)["run"], "again")

    def test_a_new_pr_never_gets_the_old_ones_comment(self) -> None:
        self.ran()
        out = self.begin(number=12, comment_live=True)
        self.assertEqual((out["run"], out["comment_id"]), ("first", None))

    def test_an_older_copy_of_a_branch_never_wins(self) -> None:
        self.ran()
        old = self.dir / "branch-feat+upload-retry"
        old.mkdir()
        (old / "state.json").write_text("{}", encoding="utf-8")
        self.git("checkout", "-qb", "fix/other")
        self.addCleanup(lambda: (self.git("checkout", "-q", "feat/upload-retry"), self.git("branch", "-qD", "fix/other")))
        self.begin(branch="fix/other", number=9)
        self.assertIn("run_id", json.loads((old / "state.json").read_text(encoding="utf-8")))

    def test_a_replacement_critic_reads_the_commit_that_is_scored(self) -> None:
        self.ran()
        self.git("commit", "-q", "--allow-empty", "-m", "more")
        self.addCleanup(self.git, "reset", "-q", "--hard", self.head)
        self.assertIn("another commit than the one", self.call("round", "1a")[1]["stop"])
        self.git("reset", "-q", "--hard", self.head)
        self.ok("round", "1a")

    def test_a_waiting_run_comes_back_with_its_own_facts(self) -> None:
        self.ran(mode="manual")
        (self.dir / "wait.md").write_text("state: waiting r1\n", encoding="utf-8")
        self.git("checkout", "-qb", "fix/other")
        self.addCleanup(lambda: (self.git("checkout", "-q", "feat/upload-retry"), self.git("branch", "-qD", "fix/other")))
        self.begin(branch="fix/other", number=9)
        self.assertIn("checked-out branch is", self.moved_away("round", "2"))
        self.assertEqual(self.begin(mode="manual")["run"], "waiting")
        self.assertEqual(json.loads(self.read("facts.json"))["start"]["mode"], "manual")

    def moved_away(self, *args: str) -> str:
        self.git("checkout", "-q", "feat/upload-retry")
        return self.call(*args)[1]["stop"]

    def test_no_pr_stays_on_this_machine_until_an_issue_is_asked_for(self) -> None:
        self.assertEqual(self.begin(place="file", number=None, pr_head="none", body=None)["place"], "file")
        self.ok("round", "1")
        self.assertIn("feat: retry uploads", self.read("params-r1.md"))
        start = json.loads(self.read("start.json"))
        self.assertEqual((start["place"], start.get("number"), start["linked"]), ("file", None, False))

    def test_an_issue_is_reused_and_then_handed_to_the_pr(self) -> None:
        self.begin(place="issue", number=None, pr_head="none")
        self.assertIn("issue first", self.call("round", "1")[1]["stop"])
        self.ok("issue", "14")
        self.ok("round", "1")
        self.comment("start", "start.json")
        self.ok("posted", "31", "IC_kwDO", "2026-01-02T03:04:05Z")
        out = self.begin(place="file", number=None, pr_head="none", comment_live=True)
        self.assertEqual((out["run"], out["place"], out["number"]), ("again", "issue", 14))
        state = json.loads(self.read("state.json")) | {"rounds": [{"score": 8, "sha": self.head}]}
        (self.dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.ok("round", "1")
        out = self.begin()
        self.assertEqual((out["run"], out["comment_id"], out["earlier"]), ("first", None, {"issue": 14, "score": 8, "sha": self.head}))


class WhatItRefuses(Repo):
    def test_the_ground_has_to_be_right(self) -> None:
        self.assertIn("checked-out branch is", self.begin(3, branch="fix/other")["stop"])
        self.assertIn("base branch itself", self.begin(3, place="file", number=None, base="feat/upload-retry")["stop"])
        self.assertIn("nothing to review", self.begin(3, base_tip=self.head)["stop"])
        self.assertIn("needs number", self.begin(3, number=None)["stop"])
        self.assertIn("a branch name of", str(self.begin(3, base="main;x")["errors"]))
        self.put("src/queue.py", "changed\n")
        self.addCleanup(self.git, "checkout", "-q", "--", "src/queue.py")
        self.assertIn("uncommitted changes", self.begin(3)["stop"])

    def test_calls_out_of_order(self) -> None:
        self.assertIn("run `begin` first", self.call("round", "1")[1]["stop"])
        self.assertEqual(self.call("round")[0], 3)
        self.begin()
        self.assertIn("goes there", self.call("issue", "4")[1]["stop"])
        self.assertIn("critic starts", self.call("round", "1", "telepathy")[1]["stop"])

    def test_only_the_run_folder_of_this_tree(self) -> None:
        self.dir = self.input
        self.assertIn("Run this from the working tree", self.begin(3)["stop"])


if __name__ == "__main__":
    unittest.main()
