# PoC 2 — Command routing

> Status: run on 2026-12-23. Rules, the meaning of `/tmp` and the criteria were approved before. All criteria met by the final router.
> Last updated: 2026-12-23

## Question

Can a small set of rules decide where an agent's shell command runs, **never picking the wrong place**, while refusing few commands that were clear?

Settles "Ambiguous routing" in the [overview](../overview.md#9-open-questions) and the risk "cwd routing hides that environments differ". [PoC 1](01-agent-runtimes.md) showed that commands can be routed at all (exit codes, output, timeouts, lost connections); this one is about choosing the place.

## What we know

- **The rule in the overview is unsafe if read literally.** On 92 hand-written cases, "leading `cd`, else cwd, else the first `/nod/<node>`" picks a wrong place 40 times. PoC 1's stricter rule (all nodes named in the text must agree) still does 23 times, and refuses 18 clear commands.
- The cases are chosen to be hard, so these counts say what can go wrong, not how often.
- **In practice agents write simple starts.** All 222 shell commands of PoC 1's 60 model runs begin with `cd -- /nod/<node>/...`, and PoC 1's rule refused 1. But they were told to do that, and the tasks were small.
- The rest of those commands is not simple: 39% use variables, 34% loops, 17% `$(...)`, 11% several lines, 11% inline Python or Node code. Refusing whatever contains such syntax is not an option.

| Router | plain | cd | runtime | several | text | bare | all 92 |
|---|---|---|---|---|---|---|---|
| overview, literally | 15 / 0 / 0 | 10 / 0 / 9 | 10 / 1 / 6 | 3 / 0 / 18 | 6 / 0 / 5 | 7 / 0 / 2 | 51 / 1 / 40 |
| PoC 1 | 15 / 0 / 0 | 11 / 0 / 8 | 11 / 4 / 2 | 5 / 8 / 8 | 2 / 6 / 3 | 7 / 0 / 2 | 51 / 18 / 23 |

Right / refused although the place was clear / wrong place. A wrong place is often harmless ("no such file"), but not always: `rm -rf build; cd /nod/vm1/srv/api && make` in the hive deletes `build` on `vm1`.

## Rules

The router parses the command with a real shell parser (`mvdan.cc/sh`) instead of searching the text. It never runs or expands anything.

1. **A command has one place.** Walk through it from the current directory, following each `cd`. If every simple command and every named path lands on the same node, or all in the hive, it runs there as a whole.
2. **Conflict → refused**, with a hint naming the places found: `rm -rf build; cd /nod/vm1/...` from the hive, or `rm /nod/vm2/x` from `vm1`.
3. **Unknown → refused only if it could change the place**: `cd $DIR` in the hive, `/nod/$NODE/...`. A variable assigned a fixed value in the same command counts as known. On a node, `cd $DIR` stays on that node, because other nodes don't exist there.
4. **Several places on purpose** (`diff`, search, copies between nodes, node output saved in the hive) is recognized as *split* and handed to rules 3–5 of [Where an action runs](../overview.md#where-an-action-runs). This PoC only checks that it is recognized.
5. **Text is not a place.** Comments, commit messages, URLs and search patterns that mention `/nod/...` don't count. Code passed to an interpreter does count.
6. **Doesn't parse → refused.**

### `/tmp` on a node

**What does `/tmp/out` mean while on a node? The node's `/tmp`** (decided 2026-12-23), as for every absolute path without `/nod`. The command runs there as a whole, so `make > /tmp/log; tail /tmp/log` works, and programs can't be told otherwise. In PoC 1's runs 10% of the commands used `/tmp` or `mktemp`, all on a node, all meaning the node's.

One exception: a leading `cd /tmp` *from* a node is refused, since the overview uses exactly this to mean the hive. The hint gives both forms: `cd /nod/<node>/tmp`, or `hm exec hive -- ...`, a new explicit way back to the hive.

## Method

Everything runs without a model.

| # | Part | How |
|---|---|---|
| 1 | Hand-written cases | [92 cases](../../poc/02-routing/cases.py) in 6 groups with the expected place, written before the router |
| 2 | Check against real bash | generate thousands of commands from building blocks (`cd`, subshells, `&&`, `\|\|`, loops, variables), run them in a container where harmless stand-ins report their directory, and compare with the router's answer. This does not depend on our idea of the right answer |
| 3 | Unseen cases | 40 more cases, written after the router is frozen and counted once |
| 4 | Real commands | PoC 1's 222 commands, and the shell commands from the user's own Claude Code history, if they agree. Read on this PC only; the report contains counts, never commands. Those commands never saw `/nod`, so each project is treated as if it were on a node |
| 5 | Paths in output | how often output names node paths without `/nod` (79 of 359 tool results in PoC 1), and whether the agent then uses them wrongly (all 137 file tool calls there used correct `/nod` paths). Decides whether output needs translating at all on Linux; rewriting it can also damage data |
| 6 | Environment and stdin | which variables reach the node (allowlist), stdin from a pipe, `TERM`, locale |

The router is written in Go, since it is meant to be kept.

## Pass criteria

Approved 2026-12-23. Must not change after the router's first run on parts 2–4.

| | Limit |
|---|---|
| Wrong place, parts 1–4 | **0** |
| Clear commands refused, part 1 | at most 5, none in "plain" |
| Clear commands refused, part 3 | at most 4 of 40 |
| Real commands refused, part 4 | at most 2%, and every refusal's hint leads to a command that works |
| Time per command | under 5 ms |

| Result | Decision |
|---|---|
| All met | These rules replace the ones in the overview |
| Wrong place > 0 and not fixable without guessing | Require an explicit start: every command names its place (`cd -- /nod/<node>/... &&`), anything else is refused |
| Only too many refusals | Keep the rules, and tell agents in their instructions to name the place, as PoC 1 did |

Limits of this PoC: agents told about `/nod` may write different commands than those in the history, and Windows nodes (Git Bash, `C:\` paths) come later. Routing prevents mistakes; it is not a security boundary, the node is.

## Results (2026-12-23)

| Part | Result | Limit |
|---|---|---|
| 1. Hand-written, 92 | 92 right | 0 wrong, ≤ 5 refused |
| 2. Against real bash | final router, 120,000 new commands: 53,093 sent to a place, **0 wrong**; 26,120 not run because they touch several places; 9,226 not run although only one place was touched that time; 31,561 touched nothing (3 of them timed out) | 0 wrong |
| 3. Unseen, 40 | first count: 38 right, 1 clear command refused, **1 misjudged**, see below. After fixing both: 40, and 20 of 20 in a second unseen set | 0 wrong, ≤ 4 refused |
| 4. Real commands | PoC 1's 222: 1 refused (0.5%), correctly: it searched both nodes while working on one. The user's Claude Code history, 10,759 commands: 46 refused (0.43%) at first, **13 (0.12%)** after fixing two bugs it showed | ≤ 2% refused |
| Time per command | median 0.04 ms, slowest 1.4 ms | < 5 ms |

Parts 1 and 3 were written by the author of the router; part 2 is the independent one.

**The router was not right the first time.** Comparing with real bash found errors that neither the hand-written cases nor the real commands showed, the rarest once in 120,000 generated commands (two rounds of 120,000 each found one). Each was fixed, the router frozen again, and only commands from new seeds counted. What was wrong:

- `cd` inside a loop, `popd` with nothing to pop, `cd -` with no previous directory, `pushd` in a loop;
- `[ -d x ] && cd /nod/vm1/x; make`: if the test fails, `make` runs where the shell was. Success and failure are now followed separately;
- variables: not exported to `bash -c`, changed inside a loop, shortened with `${D%/*}` until they leave the node;
- functions defined only in one branch.

The history showed two more, both needless refusals: an empty here-document, and `..` below a directory of unknown depth (`cd ~/x && cat ../y`). Of the 13 commands still refused, 11 start with `cd /x` from a node, as decided (following the hint makes all 11 run), and 2 don't parse.

What the history does and doesn't show: only how often clear commands are refused, not whether places are right. The commands never saw `/nod`, so each project was treated as if it were on a node and Windows drive paths were rewritten to match. PoC 1's simple rule refuses none of them either; its weakness is wrong places. The script prints counts only and stores nothing.

The misjudged case of part 3 was `TARGET=${1:-/nod/vm1}; rm -rf "$TARGET/build"`. It was called *split* instead of refused: "one of two places" was taken for "both places". Nothing would have run in a wrong place unless the handler for *split* accepted `rm`.

### What this means for the design

- **The approved rules hold** and can replace the ones in the overview.
- **Only searches, comparisons and copies may handle *split*.** Everything else that names several places must be refused there.
- **A failed `cd` is assumed not to happen**, except where the command handles it (`||`, `if`). `cd /nod/vm1/typo; rm -rf build` stays on `vm1`, but in the directory the command started in. From the hive that is currently `vm1`'s root. Start such commands in an empty directory instead.
- **Paths in output need no translation on Linux.** 79 of 359 tool results in PoC 1 contained node paths without `/nod`; all 137 file tool calls still used correct `/nod` paths. Rewriting output could damage data. Windows nodes need their own check.
- **Environment**: nothing from the hive's environment reached the node except the locale. Good for secrets; a needed variable must be set in the command. `TERM` is `dumb`, UTF-8 works.
- **stdin**: pipes and here-documents inside a command work, since the whole command runs on the node. Input from outside the command doesn't arrive; agents don't use it, `hm exec` for people will need it.

### Limits

- The generator only combines building blocks we thought of. Zero errors in 53,093 placed commands means that, for commands like these, fewer than about 1 in 17,000 go wrong (95% confidence), not none. The commands are much stranger than what agents write: 15% of those with one place were refused, against 0.5% of the real ones.
- Where the two disagreed, two cases were the checker's own mistakes about bash (`cd ""`, `..` above a node's root) and were corrected there.
- The table of known file commands is ours. An unknown program that is started in the hive with a node's path is refused, never guessed.
- One known needless refusal is left: `if true && exit; then ...` stops the analysis.
- `source`d files, aliases and what a script does inside are invisible to the router.
- Agents' habits were seen in one model and small tasks.

## Order

1. ~~Agree on the rules, the `/tmp` question and the criteria.~~
2. ~~Write the router and run part 1.~~
3. ~~Freeze it; run parts 2–4, then 5 and 6.~~
4. Update the overview together with PoC 1's results.

```bash
cd poc/02-routing
bash route/build.sh                      # Go in a container
python check.py                          # also: check.py unseen.py, check.py unseen2.py
./bashcheck.sh 7500 1                    # count, seed; needs PoC 1's hive image
python check.py --logs FILE...           # Claude Code transcripts, prints counts only
python history.py DIR                    # refusal rate on a whole history, counts only
```
