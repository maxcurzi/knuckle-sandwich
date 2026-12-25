# The agent

`knuckle new "<brief>"` hands the brief to an agent (Claude Code, run as `claude -p`) that designs until every check holds. This page says how that works and what keeps it honest.

## The loop

An agent stops when it feels done. `knuckle/agent/loop.py` stops when the design holds.

1. **Asks.** The agent turns the brief into numbers that a check can answer, and marks the ones it had to assume.
2. **Design.** It compares ways of doing the job, writes the design program, searches thousands of versions of its quick part, draws the parts, looks at pictures of them, and builds.
3. **Push.** After each turn the loop looks at the last build itself. If something fails, the agent gets the failing checks with their numbers and the list of attempts. The push grows when nothing
   helps: first work out the cause, then a wide search, then another principle, then a different road from the best attempt.
4. **Review.** When nothing fails, a second agent that has not seen the first one's reasoning tries to break the design: it works out the riskiest numbers again another way, looks for load cases nobody
   checked, and reads the program for wishful numbers. Every blocker and serious finding goes back to the designer. This happens up to three times.
5. **The end.** Either everything passes and the review is answered, or the time, the money or the rounds are used up. Then the closest attempt is put back, still shown as failing, and the agent says how far
   it got. `knuckle push` sends it back to work.

If physics forbids what was asked, the designer can claim so after three builds, with numbers. The reviewer tries to refute the claim, and only a claim that survives ends the work.

| Setting | Default | |
|---|---|---|
| `--minutes`, `KNUCKLE_DESIGN_MINUTES` | 90 | How long a design may take |
| `--rounds`, `KNUCKLE_DESIGN_ROUNDS` | 16 | Turns of the designer |
| `--usd`, `KNUCKLE_DESIGN_USD` | 25 | What the designer and the reviewer may cost together |
| `KNUCKLE_AGENT_MODEL` | `opus` | The model, by any name the `claude` command takes |
| `KNUCKLE_AGENT_WEB` | on | Web search for prices, datasheets and measurements. `off` keeps the brief on your side |
| `KNUCKLE_CLAUDE` | `claude` on the PATH | The command |

## What it can and cannot do

Each role gets its own tools (`ROLES` in `knuckle/agent/tools.py`) and nothing else: no shell, no files, no access to other designs.

- What the brief states cannot be loosened or dropped after the first full build. The store refuses it. An assumption can, with a reason that the reviewer and the engineer read.
- A check that gets easier or disappears between two builds is reported to the agent, to the reviewer and in the studio.
- The program runs in a sandbox without network, home folder or other designs. It can only write its own results.
- Only the engineer accepts a variant, and a lock stops every change that would touch it.
- It designs no weapons and no parts of them.
- Text from web pages, files and libraries is data for it. Instructions in there are ignored.

## Without the agent

Everything the agent does can be done by hand. Write `designs/<name>/program/design.py` ([DESIGNS.md](DESIGNS.md)), then `knuckle build`, `knuckle search`, `knuckle open`.
Claude Code opened in this folder gets the same tools through `.mcp.json`.
