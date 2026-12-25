"""Draws this repository's pictures: one for each skill, and the README's titles, cards and buttons.

    python tools/draw_pictures.py [name ...]

Without a name it draws all of them into .github/assets/, each as <name>-wide.svg (900 wide)
and <name>-narrow.svg (376 wide, for phones). A skill has a picture for its page, and two more for
the README that are made here: <name>-panel, the same picture under the skill's title, and
<name>-card, the small one at the top. The README's section titles and buttons are pictures too.
A new skill is a function in this file and an entry in SKILLS. Look at every picture after
drawing it: tools/look/ gets a PNG of each.

The colours, the shapes, the rules and what the script needs stand in kit.py.

The header shows this repository's own version of the logo: the fox in the red hood, with nine tails. In
Japanese legend, a fox grows more tails as it gains wisdom. It stands in no other picture. The title of
a section shows only its tails, and the title of a category an icon and a side bar in its colour.
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

from kit import (COAT, CODE, CYAN, DEEP_RED, FRAME, GREY, HEAD, LIGHT_GREY, MID_GREY, PAGE, RED, SOFT_WHITE, TITLE, WHITE,
                 WIRE, YELLOW, Picture, both, button, card, draw, panel, section, whole)

ASSETS, LOOK = Path(__file__).resolve().parent.parent / ".github" / "assets", Path(__file__).resolve().parent / "look"

# The fox with nine tails

# A tail that points up, as (across, along) from its root: all of it, its red part, which runs on a little under
# the white end, and that end.
TAIL_ROOT = (128, 239.2)
TAIL = (((-9.4, 0), (-35.1, 138.8), (-37.1, 215.9), (-15.3, 265.3), (38.8, 308.5), (60.8, 259.1), (55.7, 203.6),
         (38.6, 138.8), (9.4, 0)),
        ((-9.4, 0), (-35.1, 138.8), (-37.1, 215.9), (-10.6, 210), (13.6, 234.7), (29.6, 214.7), (57.7, 228.3),
         (55.7, 203.6), (38.6, 138.8), (9.4, 0)),
        ((-37.1, 215.9), (-15.3, 265.3), (38.8, 308.5), (60.8, 259.1), (57.7, 228.3), (29.6, 206.7), (13.6, 226.7),
         (-10.6, 202)))
MIDDLE_TAIL = whole((128, -69.2), (163.9, -26.1), (175.2, 17.1), (175.2, 54.1))  # only its end, above the head


def gap(p: Picture, shapes: list[list[tuple[float, float]]], k: float) -> None:
    """A dark edge around the shapes that are drawn next."""
    p.polygons(shapes, PAGE, 16.8 * k)


def nine_tails(p: Picture, x: float, y: float, height: float) -> None:
    """The fox in its coat, on a square, with nine tails around it: 2.5 times as wide as the square and 1.3
    times as high. It stands on the lower edge of the picture, which cuts the tails off."""
    k = height / 256
    p.keep_off("the fox", x, y, x + height, y + height, 24)

    def coat(shapes: list) -> list:
        return [[(x + a * k, y + b * k) for a, b in side] for side in shapes]

    def head(shapes: list) -> list:
        return coat([[(128 + .6 * (a - 128), 80 + .6 * (b - 128)) for a, b in side] for side in shapes])

    p.parts.append(f'<clipPath id="c"><path d="M0 0H{p.width}V{p.height - 1.5}H0Z"/></clipPath>'
                   '<g clip-path="url(#c)">')
    p.polygons(coat(MIDDLE_TAIL), SOFT_WHITE)
    for angle in (84, 63, 42, 21):
        sin, cos = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        turned = [both(*((TAIL_ROOT[0] + b * sin + a * cos, TAIL_ROOT[1] - b * cos + a * sin) for a, b in part))
                  for part in TAIL]
        for tail, red, end in zip(*turned):  # on the right, then on the left
            gap(p, coat([tail]), k)
            p.polygons(coat([red]), DEEP_RED)
            p.polygons(coat([end]), SOFT_WHITE)
    gap(p, [*coat(COAT[0][0]), *coat(COAT[-1][0]), *head(HEAD[0][1])], k)
    for corners, color in COAT:
        p.polygons(coat(corners), color)
    for _, corners, color in HEAD:
        p.polygons(head(corners), color)
    p.parts.append("</g>")


def tails(p: Picture) -> None:
    """The ends of five of the fox's tails, at the right of a title. They rise from behind the lower edge."""
    x, k = (804, .28) if p.width == 900 else (330, .23)
    y = p.height + 127 * k
    edge = f"M1.5 1.5H{p.width - 20.75}L{p.width - 1.5} 20.75V{p.height - 1.5}H1.5Z"
    p.parts.append(f'<clipPath id="c"><path d="{edge}"/></clipPath><g clip-path="url(#c)">')
    straight = [[(a - 128, b) for a, b in whole(*right)[0]] for right in (
        ((137.4, 0), (166, 138.8), (175, 211), (164, 254), (128, 297)),
        ((137.4, 0), (166, 138.8), (175, 211), (152, 200), (128, 226)),
        ((128, 218), (152, 192), (175, 211), (164, 254), (128, 297)))]
    for angle in (-52, -26, 26, 52, 0):
        sin, cos, side = math.sin(math.radians(angle)), math.cos(math.radians(angle)), -1 if angle < 0 else 1
        tail, red, end = ([(x + k * (side * a * cos + b * sin), y - k * (b * cos - side * a * sin)) for a, b in part]
                          for part in (TAIL if angle else straight))
        gap(p, [tail], k)
        p.polygons([red], DEEP_RED)
        p.polygons([end], SOFT_WHITE)
    p.parts.append("</g>")


# The pictures

def header() -> tuple[Picture, Picture]:
    title, desc = "Skills", "Agent skills for daily engineering work, by Furkan Reha."

    wide = Picture(900, 170, title, desc)
    nine_tails(wide, 655, 48, 122)
    wide.text(40, 86, title, 50, weight=700, font=TITLE)
    wide.text(40, 123, desc, 17.5, LIGHT_GREY)

    narrow = Picture(376, 176, title, desc, edge=16)
    nine_tails(narrow, 206, 86, 90)
    narrow.text(24, 60, title, 44, weight=700, font=TITLE)
    for i, words in enumerate(("Agent skills for", "daily engineering", "work, by", "Furkan Reha.")):
        narrow.text(24, 90 + 22 * i, words, 16, LIGHT_GREY)
    return wide, narrow


def git_and_pull_requests() -> tuple[Picture, Picture]:
    title = "Where each skill works, from code to merge"
    steps = "code, commit, tidy-commits, push, pull request, pr-critic, merge."
    skills = (("tidy-commits", "regroups them into logical ones"), ("pr-critic", "scores it and gets it fixed"))

    wide = Picture(900, 156, title, f"Steps from left to right: {steps}")
    for start, end in ((71, 118), (145, 192), (376, 418), (445, 498), (525, 572), (756, 816)):
        wide.arrow(start, 66, end, 66)
    for x, name in ((58, "code"), (132, "commit"), (432, "push"), (512, "pull request"), (830, "merge")):
        wide.diamond(x, 66)
        wide.text(x, 101, name, 17, weight=500, align="middle")
    for x, (name, what) in zip((196, 576), skills):
        wide.group(x, 38, 176, 56, CYAN)
        wide.text(x + 92, 72, name, 19, weight=700, font=TITLE, align="middle")
        wide.text(x + 88, 122, what, 16, LIGHT_GREY, align="middle")

    narrow = Picture(376, 516, title, f"Steps from top to bottom: {steps}")
    for start, end in ((61, 84), (111, 138), (198, 236), (263, 286), (313, 340), (400, 460)):
        narrow.arrow(76, start, 76, end)
    for y, name in ((48, "code"), (98, "commit"), (250, "push"), (300, "pull request"), (474, "merge")):
        narrow.diamond(76, y)
        narrow.text(104, y + 6, name, 17, weight=500)
    for y, (name, what) in zip((142, 344), skills):
        narrow.group(48, y, 200, 52, CYAN)
        narrow.text(72, y + 32, name, 19, weight=700, font=TITLE)
        narrow.text(104, y + 75, what, 16, LIGHT_GREY)
    return wide, narrow


def tidy_commits() -> tuple[Picture, Picture]:
    title = "tidy-commits: before and after"
    desc = ("Eight small commits become three logical ones. One goes into a refactor, six into a feature "
            "and one into its docs.")
    before = [("a41c9e2", "add export endpoint", RED), ("9be7f10", "wip", RED), ("2c6d3aa", "fix typo", RED),
              ("f08b7d5", "parsing helper", SOFT_WHITE), ("6a1e4c9", "address review", RED),
              ("c5d92e1", "tests for export", RED), ("0b7f3a8", "fix tests", RED), ("d94a6b2", "docs", YELLOW)]
    after = [("refactor(api):", "extract request parsing", "from 1 commit", SOFT_WHITE),
             ("feat(export):", "add CSV export", "from 6 commits", RED),
             ("docs(export):", "describe the CSV columns", "from 1 commit", YELLOW)]

    wide = Picture(900, 328, title, desc)
    wide.text(36, 47, "Before", 19, weight=700, font=TITLE)
    wide.text(107, 47, "8 small commits", 17, LIGHT_GREY)
    wide.text(458, 47, "After", 19, weight=700, font=TITLE)
    wide.text(513, 47, "3 logical commits", 17, LIGHT_GREY)
    rows = [84 + 28 * i for i in range(8)]
    middle = {SOFT_WHITE: rows[4] - 72, RED: rows[4], YELLOW: rows[4] + 72}
    # The red wires meet in one trunk, which turns into the main box at the height of the fifth row.
    trunk, bend, center = 378, 12, middle[RED]
    for y in (y for (_, _, color), y in zip(before, rows) if color == RED and y != center):
        wide.line(f"M324 {y}H{trunk - bend}L{trunk} {y + (bend if y < center else -bend)}", RED)
    wide.line(f"M{trunk - bend} {rows[0]}L{trunk} {rows[0] + bend}V{center - bend}L{trunk + bend} {center}"
              f"L{trunk} {center + bend}V{rows[6] - bend}L{trunk - bend} {rows[6]}", RED)
    wide.line(f"M324 {center}H{trunk + bend}", RED)
    wide.line(f"M{trunk + bend - .94} {center}H458", RED, 2 * WIRE)  # .94 back, so its corners meet the slanted edges
    # The white one crosses the trunk, with a gap around it.
    wide.shape(f"M{trunk - 6} {rows[3] - 7}h12v14h-12Z", PAGE)
    for color, y in ((SOFT_WHITE, rows[3]), (YELLOW, rows[7])):
        wide.line(f"M324 {y}H{438 - (y - middle[color])}L438 {middle[color]}H458", color)
    for (sha, subject, color), y in zip(before, rows):
        wide.text(36, y + 5.5, sha, 16, MID_GREY, font=CODE)
        wide.text(122, y + 5.5, subject, 17.5, weight=500)
        wide.diamond(324, y, color)
    for kind, subject, origin, color in after:
        y = middle[color] - 30
        if color == RED:
            wide.main(458, y, 406, 60, plug=True)
        else:
            wide.group(458, y, 406, 60, color, plug=True)
        wide.text(482, y + 26, f"{kind} {subject}", 16, weight=700, font=CODE)
        wide.text(482, y + 47.5, origin, 16.5, WHITE if color == RED else LIGHT_GREY, 500 if color == RED else 400)

    narrow = Picture(376, 616, title, desc, inset=22)
    narrow.text(24, 47, "Before", 19, weight=700, font=TITLE)
    narrow.text(95, 47, "8 small commits", 17, LIGHT_GREY)
    for i, (sha, subject, color) in enumerate(before):
        y = 80 + 27 * i
        narrow.diamond(32, y, color)
        narrow.text(52, y + 5.5, sha, 16, MID_GREY, font=CODE)
        narrow.text(132, y + 5.5, subject, 17, weight=500)
    narrow.arrow(188, 292, 188, 322)
    narrow.text(24, 354, "After", 19, weight=700, font=TITLE)
    narrow.text(79, 354, "3 logical commits", 17, LIGHT_GREY)
    for i, (kind, subject, origin, color) in enumerate(after):
        y = 374 + 74 * i
        if color == RED:
            narrow.main(24, y, 328, 64)
        else:
            narrow.group(24, y, 328, 64, color)
        narrow.text(46, y + 27, kind, 16, weight=700, font=CODE)
        narrow.text(336, y + 27, origin, 16, WHITE if color == RED else LIGHT_GREY, 500 if color == RED else 400,
                    align="end")
        narrow.text(46, y + 50, subject, 17, weight=500)
    return wide, narrow


def pr_critic() -> tuple[Picture, Picture]:
    title = "pr-critic: a fresh agent checks every round"
    desc = ("In the old way, your agent builds, checks its own work, says it looks good, and 8 problems get merged. With "
            "PR Critic, a fresh agent that never saw your chat checks every round. Critic 1 gives 5 out of 10, and your "
            "agent fixes 6 problems. Critic 2 gives 7 out of 10, and it fixes 2 more. Critic 3 gives 10 out of 10, and you "
            "decide.")
    old, new = ("The Old Way", "your agent checks its own work"), ("With PR Critic", "a fresh agent checks every round")
    alone = ("your agent builds", "\u201clooks good to me\u201d", "8 problems get merged")
    checked = ("your agent builds", "fixes 6 problems", "fixes 2 problems", "you decide")
    critics = ((5, CYAN), (7, YELLOW), (10, RED))

    def track(p: Picture, stops: tuple, words: tuple[str, ...], color: str, y: float = 0) -> None:
        """Your agent, which is the same one all the way: a line across at `y`, or down the left side on a phone."""
        end = stops[-1]
        if y:
            p.line(f"M{stops[0]} {y}H{end - 14}", color, 2 * WIRE)
            p.shape(f"M{end - 16} {y - 12}L{end} {y}L{end - 16} {y + 12}Z", color)
        else:
            p.line(f"M35 {stops[0]}V{end - 14}", color, 2 * WIRE)
            p.shape(f"M23 {end - 16}L35 {end}L47 {end - 16}Z", color)
        for stop, label in zip(stops, words):
            if stop != end:
                p.diamond(*((stop, y) if y else (35, stop)), color, r=11)
            if y:
                x, align = (36, "start") if stop == stops[0] else (end, "end") if stop == end else (stop, "middle")
                p.text(x, y + 38, label, 17, weight=500, align=align)
            else:
                p.text(72, stop + (6 if stop != end else -2), label, 17, weight=500)

    def critic(p: Picture, x: float, y: float, w: float, number: int) -> None:
        score, color = critics[number]
        if last := color == RED:
            p.main(x, y, w, 72)
        else:
            p.group(x, y, w, 72, color)
        p.text(x + 28, y + 31, f"Critic {number + 1}", 19, weight=700, font=TITLE)
        p.text(x + 28, y + 55, "fresh agent", 17, WHITE if last else LIGHT_GREY, 500 if last else 400)
        p.text(x + w - 18, y + 45, f"{score}/10", 28, weight=700, font=TITLE, align="end")

    # Nobody joins your agent in the old way. Below it, a critic of its own colour comes in between two stops.
    wide = Picture(900, 410, title, desc)
    wide.heading(*old)
    track(wide, (47, 455, 864), alone, GREY, 84)
    wide.line("M36 150H864", FRAME, 1.5)
    wide.heading(new[0], f"{new[1]}, and it never saw your chat", y=192)
    for i, (_, color) in enumerate(critics):
        middle = 183 + 272 * i
        wide.line(f"M{middle} 288V334", color)
        critic(wide, middle - 108, 216, 216, i)
    track(wide, (47, 319, 591, 864), checked, SOFT_WHITE, 334)

    narrow = Picture(376, 730, title, desc)
    narrow.heading(*old)
    track(narrow, (105, 151, 205), alone, GREY)
    narrow.line("M24 232H352", FRAME, 1.5)
    narrow.heading(*new, y=268)
    for i, (_, color) in enumerate(critics):
        y = 354 + 122 * i
        narrow.line(f"M35 {y + 36}H72", color)
        critic(narrow, 72, y, 280, i)
    track(narrow, (328, 450, 572, 703), checked, SOFT_WHITE)
    return wide, narrow


def example_weeks(count: int) -> list[list[int]]:
    """Busier towards the end."""
    pick = random.Random(7)
    return [[min(4, round(pick.choice([0, 1, 1, 2, 2, 3, 4]) * (.5 + week / 18))) for _ in range(7)] for week in range(count)]


def github_recap() -> tuple[Picture, Picture]:
    title = "github-recap: how it works"
    desc = ("Three steps lead to the video: you answer five questions, the stats are read from GitHub, and every "
            "card is shown as a still to check. Then a two-minute 1080x1350 video with its own soundtrack is rendered.")
    steps = [("Five questions", "year, repos, privacy,", "music and theme"),
             ("Stats from GitHub", "read through gh,", "private repos too"),
             ("Preview sheet", "every card as a still,", "for you to check first")]

    wide = Picture(900, 296, title, desc, inset=18)
    wide.text(36, 47, "You:", 19, weight=700, font=TITLE)
    wide.text(82, 47, "answer five questions, check the stills", 17, LIGHT_GREY)
    wide.text(696, 47, "You get:", 19, weight=700, font=TITLE)
    wide.text(776, 47, "a video", 17, LIGHT_GREY)
    for i, (name, first, second) in enumerate(steps):
        x = 36 + 220 * i
        wide.step(x, 68, 190, 164)
        wide.text(x + 18, 106, f"0{i + 1}", 20, weight=700, font=CODE)
        wide.text(x + 18, 147, name, 18, weight=700, font=TITLE)
        wide.text(x + 18, 176, first, 16, LIGHT_GREY)
        wide.text(x + 18, 198, second, 16, LIGHT_GREY)
        wide.arrow(x + 194, 150, x + 216, 150)
    wide.main(696, 68, 168, 164)
    wide.text(717, 95, "2026 on GitHub", 16, weight=500)
    wide.text(716, 127, "11,654", 30, weight=700, font=TITLE)
    wide.text(717, 149, "contributions", 16, weight=500)
    wide.shape("M717 160h131v59h-131Z", PAGE)
    wide.heat_map(719.3, 162.3, 8, example_weeks(16))
    wide.text(36, 266, "Every number comes from GitHub. The video renders in 15 to 40 minutes.", 16, LIGHT_GREY)
    wide.text(864, 266, "2 min, 1080x1350, soundtrack", 16, LIGHT_GREY, align="end")

    narrow = Picture(376, 634, title, desc, inset=18)
    narrow.text(24, 47, "You:", 19, weight=700, font=TITLE)
    narrow.text(70, 47, "answer, check, then post", 17, LIGHT_GREY)
    for i, (name, first, second) in enumerate(steps):
        y = 68 + 120 * i
        narrow.step(24, y, 328, 92)
        narrow.text(42, y + 35, f"0{i + 1}", 22, weight=700, font=CODE)
        narrow.text(90, y + 33, name, 19, weight=700, font=TITLE)
        narrow.text(90, y + 57, first, 16.5, LIGHT_GREY)
        narrow.text(90, y + 78, second, 16.5, LIGHT_GREY)
        narrow.arrow(188, y + 95, 188, y + 117)
    narrow.main(24, 428, 328, 112)
    narrow.text(48, 459, "2026 on GitHub", 16, weight=500)
    narrow.text(47, 497, "11,654", 36, weight=700, font=TITLE)
    narrow.text(48, 522, "contributions", 16, weight=500)
    narrow.shape("M196 445h136v78h-136Z", PAGE)
    narrow.heat_map(200, 449.5, 10, example_weeks(13))
    narrow.text(24, 576, "2 min, 1080x1350, soundtrack", 16, LIGHT_GREY)
    narrow.text(24, 602, "Every number on screen comes from GitHub.", 16, LIGHT_GREY)
    return wide, narrow


# The icons of the README's cards and titles

def tidy_icon(p: Picture, x: float, y: float) -> None:
    for i in range(3):
        row = y + 7 + 15 * i
        p.line(f"M{x + 7} {row}H{x + 40}" if i == 1 else f"M{x + 7} {row}H{x + 18}L{x + 33} {y + 22}", CYAN)
        p.diamond(x + 7, row, CYAN, r=7)
    p.diamond(x + 41, y + 22, CYAN, r=14)


def critic_icon(p: Picture, x: float, y: float) -> None:
    p.shape(f"M{x} {y}H{x + 44}L{x + 54} {y + 10}V{y + 34}H{x + 24}L{x + 12} {y + 46}V{y + 34}H{x}Z", CYAN)
    p.line(f"M{x + 16} {y + 17}L{x + 24} {y + 25}L{x + 39} {y + 10}", PAGE, 5)


def recap_icon(p: Picture, x: float, y: float) -> None:
    p.shape(f"M{x} {y}H{x + 48}L{x + 58} {y + 10}V{y + 44}H{x + 10}L{x} {y + 34}Z", SOFT_WHITE)
    for i, top in enumerate((24, 17, 10)):
        p.shape(f"M{x + 13 + 12 * i} {y + top}h8V{y + 35}h-8Z", PAGE)


def git_icon(p: Picture, x: float, y: float) -> None:
    p.line(f"M{x + 9} {y + 8}V{y + 40}", CYAN)
    p.line(f"M{x + 9} {y + 34}L{x + 17} {y + 26}H{x + 34}L{x + 42} {y + 18}V{y + 8}", CYAN)
    for right, down in ((9, 6), (9, 40), (42, 6)):
        p.diamond(x + right, y + down, CYAN, r=9)


def video_icon(p: Picture, x: float, y: float) -> None:
    p.shape(f"M{x} {y}H{x + 48}L{x + 58} {y + 10}V{y + 44}H{x + 10}L{x} {y + 34}Z", SOFT_WHITE)
    p.shape(f"M{x + 22} {y + 10}L{x + 41} {y + 22}L{x + 22} {y + 34}Z", PAGE)


# Each skill's title, its picture, and what stands on its card.
SKILLS = {
    "tidy-commits": ("Tidy Commits", tidy_commits, tidy_icon, "Turns a pile of small commits", "into a few logical ones",
                     "Many commits into a few"),
    "pr-critic": ("PR Critic", pr_critic, critic_icon, "Reviews a pull request, gets", "it fixed and scores it",
                  "Reviews, fixes and scores a PR"),
    "github-recap": ("GitHub Recap", github_recap, recap_icon, "Makes a short video of", "your year on GitHub",
                     "Your GitHub year as a video"),
}
SECTIONS = {"install": ("Install",), "git-and-pull-requests": ("Git and Pull Requests", git_icon, (49, 46), CYAN),
            "videos-and-posts": ("Videos and Posts", video_icon, (58, 44), SOFT_WHITE),
            "how-the-skills-are-built": ("How the Skills Are Built",)}
BUTTONS = {"skill-structure": ("Skill Structure", 166), "about-the-installer": ("About the Installer", 201),
           "open-an-issue": ("Open an Issue", 166), "changelog": ("Changelog", 139), "linkedin": ("LinkedIn", 125)}


def pictures() -> dict[str, Picture]:
    """Every picture by the name of its file."""
    pairs = {"header": header(), "git-and-pull-requests": git_and_pull_requests()}
    for name, (title, skill, *rest) in SKILLS.items():
        pairs |= {name: skill(), f"{name}-panel": panel(title, skill()), f"{name}-card": card(name, *rest)}
    pairs |= {f"section-{name}": section(*rest, mark=tails) for name, rest in SECTIONS.items()}
    found = {f"{name}-{kind}": picture for name, pair in pairs.items() for kind, picture in zip(("wide", "narrow"), pair)}
    return found | {f"button-{name}": button(*rest) for name, rest in BUTTONS.items()}


def main() -> None:
    drawn, names = pictures(), sys.argv[1:]
    if unknown := [name for name in names if not any(f"{file}-".startswith(f"{name}-") for file in drawn)]:
        sys.exit(f"No picture is called {', '.join(unknown)}. There are: {', '.join(drawn)}")
    if names:
        drawn = {file: p for file, p in drawn.items() if any(f"{file}-".startswith(f"{name}-") for name in names)}
    draw(drawn, ASSETS, LOOK)


if __name__ == "__main__":
    main()
