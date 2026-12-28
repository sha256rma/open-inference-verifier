# The rules file

A rules file says which mechanism runs on which responses of a session, and how often. It
serves `oiv replay`, which still measures with the older reading ([reading.md](reading.md)).
The studio does not use it and reads responses on the scale of [evidence.md](evidence.md). The
file is TOML, with one `[[rule]]` table per rule and an optional `[result]` table.

The config names the file as `rules` under `[studio]`. When the config names none, the rules
in `src/oiv/rules/default.toml` run. OIV caches replays under a fingerprint of the file's text.
After a change, `oiv replay` replays every session again on its next run. While the file
stays the same, it replays no session twice.

## A rule

| Setting | What it does | When left out |
|---|---|---|
| `name` | Shown next to every reading the rule produces. No two rules can share it. | required |
| `mechanism` | The mechanism the rule runs, one of `token-count`, `first-token` and `text-audit`. Under a rule, `text-audit` means the text audit of the older reading, not the scale. | required |
| `every` | The rule fires on every Nth response that meets its conditions. N is a whole number of 1 or more. | 1 |
| `window` | Which responses the mechanism reads when the rule fires. | `"all"` |
| `when` | Conditions a response has to meet, written as a `[rule.when]` table under the rule. | no conditions |

A `window` of `"all"` reads every response the rule has taken in so far. `"this-prompt"`
reads the latest of them alone. A number reads that many of the latest ones.

## Conditions

A response has to meet every condition a rule lists. A rule with no conditions takes in
every response.

| Condition | A response meets it when |
|---|---|
| `tests` | its prompt's test, the `t` field of its line, appears in the list, as in `tests = ["t1", "t3"]` |
| `probabilities` | the host returned token probabilities with it, for `true`, or returned none, for `false` |
| `prompt_tokens` | the token count of its prompt falls inside the range |
| `answer_tokens` | its own token count falls inside the range |
| `session_turns` | the number of prompts the session has sent so far, this one included, falls inside the range |
| `session_tokens` | the prompt and response tokens of the session so far, this response included, fall inside the range |

Write a range as `{ min = 1, max = 9 }`. You can leave out either end, and both ends count as
inside. A response whose host reported no count does not meet a range on that count.

## Result settings

| Setting | What it does | When left out |
|---|---|---|
| `label_at` | The decibans a session's result needs, in either direction, before OIV calls the session a match or a difference. | 3.0 |
| `cap` | The most a single reading can count, in decibans, in either direction. | 20.0 |

Both go in the `[result]` table. [reading.md](reading.md) says how a reading gets its
decibans and how a session gets its result.

## How rules run

- OIV replays a session in the order of the lines in its file, which is the order the
  responses arrived.
- A failed prompt has no response to measure. It counts toward `session_turns`. OIV passes
  over it otherwise.
- Each rule counts the responses that met its conditions. It fires when that count reaches a
  multiple of `every`.
- At the end of a session, a rule that took in responses since it last fired fires once more.
  OIV marks that reading as final.
- When a rule gives the same outcome, value and mark several times in a row, OIV keeps the
  readings as one. It records the number of firings and the first and last prompt they
  span.
- OIV skips a rule for a session when the session's reference holds nothing the rule's
  mechanism can compare. A reference without token probabilities under a `first-token` rule
  is one such case. OIV records the skipped rule with the reason.

OIV refuses a file, with a message that names the problem, when the file holds one of these.

- an unknown setting, an unknown condition or an unknown mechanism
- a rule without a name, or a name used twice
- an `every` under 1
- a `window` that is none of the three forms

## Examples

### `src/oiv/rules/default.toml`

The rules that ship with the program run the token count on every prompt. They also run
first-token probabilities on every 10th response that came with probabilities, and the text audit
on every 200th response.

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

### A rule over the latest responses

This rule fires on every 10th response that came with probabilities and reads the latest 100 of
them. So an early stretch of a long session stops counting once the session moves on.

```toml
[[rule]]
name = "First-token probabilities on the latest 100 responses"
mechanism = "first-token"
every = 10
window = 100
[rule.when]
probabilities = true
```

### One mechanism for short prompts and another for long tasks

The first rule compares the token count of each short prompt of test `t1` on its own. The
second rule takes in responses of 20 tokens or more, from the session's 100th prompt on. It takes
a response only while the session's tokens so far lie between 5000 and 90000. It
fires on every 50th such response and reads the latest 400 of them. The session needs 5 dB
before OIV calls it a match or a difference.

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
