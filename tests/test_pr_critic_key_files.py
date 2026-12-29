"""Check 1's second command must name the files that hold a private key, and no others.

A name such as `notes.bak` or `mark.asc` says nothing for certain, so the command looks inside
the file. This test reads it out of `references/secrets.md` and runs it in a shell.
"""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SECRETS = Path(__file__).resolve().parent.parent / "skills" / "pr-critic" / "references" / "secrets.md"


def fences(text: str) -> list[str]:
    return re.findall(r"```[a-z]*\n(.*?)\n```", text, re.S)


@unittest.skipUnless(shutil.which("sh"), "the checks need a POSIX sh")
class TheKeyCheckRunsInAShell(unittest.TestCase):
    """prepare.py reads the pattern in Python, and an agent on another host may run the command itself."""

    def test_it_names_the_files_that_hold_a_private_key(self) -> None:
        key = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n"
        files = {"deploy.old": key, "windows.bak": key.replace("\n", "\r\n"), "mark.asc": "\ufeff" + key, "id_rsa_ci.yml": "key: |\n  " + key,
                 "id_rsa_ci.json": '{"key": "' + key.replace("\n", "\\n") + '"}', "id_rsa_ci.ppk": "PuTTY-User-Key-File-3: ssh-rsa\n",
                 "notes.bak": "call them\n", "find.old": "grep -c '-----BEGIN PRIVATE KEY-----' x\n", "id_rsa_ci.pub": "ssh-rsa AAAA\n",
                 "service-accounts/prod.json": '{"private_key": "' + key.replace("\n", "\\n") + '"}', "service-accounts/names.json": "{}\n",
                 "inside.bak": '"{\\"private_key\\": \\"' + key.replace("\n", "\\\\n") + '\\"}"', "flat.bak": key.replace("\n", " ").replace("abc", "abcd" * 9), "coded.bak": base64.b64encode(key.encode()).decode() + "\n",
                 "cert.bak": base64.b64encode(b"-----BEGIN CERTIFICATE-----\n").decode() + "\n", "dos.bak": '"' + key.replace("\n", "\\r\\n") + '"'}
        command = next(x for x in fences(SECRETS.read_text(encoding="utf-8")) if "while IFS= read -r f" in x)
        with tempfile.TemporaryDirectory() as folder:
            def git(*args: str) -> str:
                return subprocess.run(["git", "-C", folder, "-c", "user.name=a", "-c", "user.email=a@example.com", "-c", "core.autocrlf=false", *args],
                                      check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "base")
            base = git("rev-parse", "HEAD")
            for name, text in files.items():
                (Path(folder) / name).parent.mkdir(exist_ok=True)
                (Path(folder) / name).write_bytes(text.encode("utf-8"))
            git("add", "-Af")
            git("commit", "-qm", "files")
            script = Path(folder) / ".git" / "check.sh"
            script.write_bytes(command.replace("<base>", base).replace("<head>", git("rev-parse", "HEAD")).encode())
            ran = subprocess.run([shutil.which("sh"), str(script)], cwd=folder, capture_output=True, text=True)
        self.assertEqual(ran.stderr, "")
        self.assertEqual(sorted(ran.stdout.split()), ["coded.bak", "deploy.old", "dos.bak", "flat.bak", "id_rsa_ci.json", "id_rsa_ci.ppk", "id_rsa_ci.yml", "inside.bak", "mark.asc", "service-accounts/prod.json", "windows.bak"])


@unittest.skipUnless(shutil.which("sh") and shutil.which("awk"), "the checks need a POSIX sh and awk")
class TheSampleCheckRunsInAShell(unittest.TestCase):
    def test_it_prints_names_and_lengths_and_no_value(self) -> None:
        command = next(x for x in fences(SECRETS.read_text(encoding="utf-8")) if x.startswith("awk '{ t=$0"))
        # Some awks refuse a stray sign after the last brace, and the check then prints nothing.
        self.assertTrue(command.endswith("}'"), command[-20:])
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "check.sh"
            script.write_bytes(command.encode())
            ran = subprocess.run([shutil.which("sh"), str(script)], input=b"API_KEY=abcdefghijkl\n# TOKEN=changeme\nplain\n", capture_output=True)
        self.assertEqual(ran.stderr, b"")
        self.assertEqual(ran.stdout.decode().splitlines(), ["line 1 API_KEY value_len=12", "line 2 TOKEN value_len=8 placeholder=yes", "1 more lines, not shown"])


if __name__ == "__main__":
    unittest.main()
