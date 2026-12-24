# The Watcher: Reading The PR Comment While A Manual Run Waits

`manual` mode waits on GitHub with a read-only watcher that the host runs in the background and that wakes the agent when it exits; a host with no background commands ends the turn instead, and looks at GitHub first on the next message. Either way the chat answers too.

Write this script to `<run folder>/wait.sh` with your file-writing tool; with only a shell, use a quoted heredoc (`<<'EOF'`), so nothing inside it expands. Then run `sh <run folder>/wait.sh <run folder> <checks>`, the run folder as an absolute path. It only reads. Each check is one GraphQL query, 1 point of GitHub's 5,000 an hour: the comment, its 👎 reactions, and the PR's state and head. It prints one line and exits when something changed. `720` checks, a minute apart, is 12 hours; `1` looks once.

```sh
d=$1; n=${2:-720}
v() { sed -n "s/^$1: //p" "$d/wait.md" | head -n 1; }
repo=$(v repo); pr=$(v pr); node=$(v 'comment node'); me=$(v login)
start=$(v 'run started'); head=$(v 'pr head'); tag=$(v state)
c='node(id:$id){...on IssueComment{body isMinimized reactions(content:THUMBS_DOWN,last:50){nodes{createdAt user{login}}}}}'
k='("hidden " + ($x.node.isMinimized | tostring)), ($x.node.reactions.nodes[] | "down " + (.user.login // "unknown") + " " + .createdAt), "body", $x.node.body'
if [ "$pr" = none ]; then
  q='query($id:ID!){'"$c"'}'; j='.data as $x | "pr NONE", '"$k"; want='pr NONE'
  set -- -f query="$q" -f id="$node"
else
  q='query($id:ID!,$o:String!,$r:String!,$n:Int!){'"$c"' repository(owner:$o,name:$r){pullRequest(number:$n){state headRefOid}}}'
  j='.data as $x | ("pr " + $x.repository.pullRequest.state + " " + $x.repository.pullRequest.headRefOid), '"$k"; want="pr OPEN $head"
  set -- -f query="$q" -f id="$node" -f o="${repo%/*}" -f r="${repo#*/}" -F n="$pr"
fi
i=0; f=0
while [ "$i" -lt "$n" ]; do
  [ "$(v state)" = "$tag" ] || { echo "pr-critic:wait superseded"; exit 0; }
  if gh api graphql "$@" --jq "$j" > "$d/live.txt" 2> "$d/wait-err.txt"; then
    f=0
    sed '/^body$/q' "$d/live.txt" > "$d/live-head.txt"
    grep -qx "$want" "$d/live-head.txt" || { echo "pr-critic:wait pr-changed"; exit 0; }
    grep -qx 'hidden true' "$d/live-head.txt" && { echo "pr-critic:wait hidden"; exit 0; }
    awk -v me="$me" -v t="$start" '$1 == "down" && $2 == me && $3 > t { hit = 1 } END { exit !hit }' "$d/live-head.txt" && { echo "pr-critic:wait stop"; exit 0; }
    sed '1,/^body$/d' "$d/live.txt" | tr -d '\r' > "$d/live-body.lf"
    cmp -s "$d/live-body.lf" "$d/seen-body.lf" || { echo "pr-critic:wait edited"; exit 0; }
  elif grep -q 'Could not resolve' "$d/wait-err.txt"; then
    echo "pr-critic:wait gone"; exit 0
  else
    f=$((f + 1)); [ "$f" -lt 10 ] || { echo "pr-critic:wait error"; exit 0; }
  fi
  i=$((i + 1)); [ "$i" -lt "$n" ] && sleep 60
done
[ "$f" -eq 0 ] || { echo "pr-critic:wait error"; exit 0; }
if [ "$n" -eq 1 ]; then echo "pr-critic:wait none"; else echo "pr-critic:wait timeout"; fi
```

The line it prints only wakes you; the decision always comes from your own read. On Claude Code the watcher runs through the Bash tool's background option. A host that caps a command's life ends the watcher early; that is the `timeout` row below.

| It prints | You do |
|---|---|
| `edited` | Run the two checks of `references/manual.md` § Who Can Answer On The PR, And How You Check. An answer: take it. Ticks changed but `word` is empty: copy `live-body.lf` to `seen-body.lf` and start the watcher again. Anything else: `putback` as that section says, then start the watcher again. |
| `stop` | Take the stop. |
| `pr-changed` | The PR was merged, closed, or got a commit you did not push. Push nothing: run the script's `end` with `"pushed": false` and `"ending": "changed"`, post `block-last.md`, and name your unpushed commits in chat. |
| `hidden` or `gone` | Write nothing to GitHub. Say so in chat with the chat words, as `references/manual-chat.md` gives them; only chat answers count for the rest of this wait. |
| `timeout` | Look once more, then show the still-waiting line from `references/manual-chat.md` and the card again. Edit nothing. |
| `error` | GitHub could not be read: 10 checks failed in a row, or the last check did. Start it once more. A second `error`: say so in chat with the chat words; only chat answers count for the rest of this wait. |
| `superseded` | Nothing: this wait was already answered. |
| `none` | Nothing changed on GitHub; it comes only from a one-look run whose look worked. |

When the person writes in chat while the watcher runs: stop the watcher (the host's task-stop tool, or `kill` its process), look once with `1`, then read the message.

On a host that cannot run a command in the background, there is no watcher: end the turn with the card, and on the next message, whatever it says, look once before reading it.
