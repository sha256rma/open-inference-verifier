# The rules file

A rules file says which mechanism runs on which answers of a session, and how often. It is
for `oiv replay`, which still measures with the older reading ([reading.md](reading.md)). The
studio does not use it and reads answers on the scale of [evidence.md](evidence.md). The file
is TOML, with one `[[rule]]` table per rule and an optional `[result]` table.

The config names the file as `rules` under `[studio]`. When the config names none, the
rules in `src/oiv/rules/default.toml` run. Replays are cached under a fingerprint of the
file's text. After a change every session is replayed again the next time `oiv replay` runs,
and while the file stays as it is no session is replayed twice.

## A rule

| Setting | What it does | When left out |
|---|---|---|
| `name` | Shown next to every reading the rule produces, and no two rules can share it. | required |
| `mechanism` | The mechanism the rule runs, one of `token-count`, `first-token` and `text-audit`. Under a rule, `text-audit` is the text audit of the older reading and not the scale. | required |
| `every` | The rule fires on every Nth answer that meets its conditions, where N is a whole number of 1 or more. | 1 |
| `window` | Which answers the mechanism reads when the rule fires. | `"all"` |
| `when` | Conditions an answer has to meet, written as a `[rule.when]` table under the rule. | no conditions |

A `window` of `"all"` reads every answer the rule has taken in so far. `"this-prompt"`
reads the latest of them alone. A number reads that many of the latest ones.

## Conditions

An answer has to meet every condition a rule lists. A rule with no conditions takes in
every answer.

| Condition | An answer meets it when |
|---|---|
| `tests` | its prompt's test, the `t` field of its line, is in the list, as in `tests = ["t1", "t3"]` |
| `probabilities` | the host returned token probabilities with it, for `true`, or returned none, for `false` |
| `prompt_tokens` | the token count of its prompt is inside the range |
| `answer_tokens` | its own token count is inside the range |
| `session_turns` | the number of prompts the session has sent so far, this one included, is inside the range |
| `session_tokens` | the prompt and answer tokens of the session so far, this answer included, are inside the range |

A range is written `{ min = 1, max = 9 }`. Either end can be left out, and both ends count
as inside. An answer whose host reported no count does not meet a range on that count.

## Result settings

| Setting | What it does | When left out |
|---|---|---|
| `label_at` | The decibans a session's result needs, in either direction, before the session is called a match or a difference. | 3.0 |
| `cap` | The most a single reading can count, in decibans, in either direction. | 20.0 |

Both go in the `[result]` table. [reading.md](reading.md) says how a reading gets its
decibans and how a session gets its result.

## How rules run

- A session is replayed in the order of the lines in its file, which is the order its
  answers arrived.
- A failed prompt has no answer to measure. It counts toward `session_turns` and is
  otherwise passed over.
- Each rule keeps its own count of the answers that met its conditions, and fires when
  that count reaches a multiple of `every`.
- When a session ends and a rule has taken in answers since it last fired, the rule fires
  one more time, and that reading is marked as final.
- When a rule gives the same outcome, value and mark several times in a row, the readings
  are kept as one, with the number of firings and the first and last prompt they span.
- A rule is skipped for a session when the session's reference holds nothing the rule's
  mechanism can compare, such as a reference without token probabilities under a
  `first-token` rule. The skipped rule is recorded with the reason.

A file is refused, with a message that names the problem, when it holds an unknown
setting, an unknown condition, an unknown mechanism, a rule without a name, a name used
twice, an `every` under 1 or a `window` that is none of the three forms.

## Examples

### `src/oiv/rules/default.toml`

The rules that ship with the program run the token count on every prompt, first-token
probabilities on every 10th answer that came with probabilities, and the text audit on
every 200th answer.

```toml
[result]
label_at = 3.0
cap = 20.0

[[rule]]
name = "Token count on every prompt"
mechanism = "token-count"
every = 1
window = "all"

[[rule]]
name = "First-token probabilities every 10 prompts"
mechanism = "first-token"
every = 10
window = "all"
[rule.when]
probabilities = true

[[rule]]
name = "Text audit every 200 prompts"
mechanism = "text-audit"
every = 200
window = "all"
```

### A rule over the latest answers

This rule fires on every 10th answer that came with probabilities and reads the latest 100
of them, so an early stretch of a long session stops counting once the session has moved on.

```toml
[[rule]]
name = "First-token probabilities on the latest 100 answers"
mechanism = "first-token"
every = 10
window = 100
[rule.when]
probabilities = true
```

### One mechanism for short prompts and another for long tasks

The first rule compares the token count of each short prompt of test `t1` on its own. The
second rule takes in answers of 20 tokens or more, from the session's 100th prompt on,
while the session's tokens so far are between 5000 and 90000. It fires on every 50th such
answer and reads the latest 400 of them. The session needs 5 dB before it is called a
match or a difference.

```toml
[result]
label_at = 5.0

[[rule]]
name = "Token count on short prompts"
mechanism = "token-count"
window = "this-prompt"
[rule.when]
tests = ["t1"]
prompt_tokens = { max = 40 }

[[rule]]
name = "Text audit on long tasks"
mechanism = "text-audit"
every = 50
window = 400
[rule.when]
answer_tokens = { min = 20 }
session_turns = { min = 100 }
session_tokens = { min = 5000, max = 90000 }
```
