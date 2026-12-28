# Results

A verification reads a set of responses against one reference and gives one of three results.
It needs the responses and the reference and nothing else, so other sessions change nothing.
The studio works this way for past sessions, for a host it asks now and for live calls.

`oiv replay` and `oiv validate` still measure the way the program did before this scale, with
z-scores and marks. `oiv replay` also weighs what it finds in decibans with the modules under
`src/oiv/score`. [reading.md](reading.md) describes that older reading. The rest of
this page covers the scale of [evidence.md](evidence.md), which the studio reads with.

## The three results

| Shown | When |
|---|---|
| Matches | the scale reached its upper line against one reference or more |
| Differs | the scale reached its lower line against every reference it could be read against |
| Can't tell | anything else, such as responses that ran out between the lines, nothing to compare, or notes alone |

The scale is the mechanism named Text audit, `text-audit` in a report. It reads the responses
one at a time and moves a pointer measured in points. It stops at the first of two lines
([evidence.md](evidence.md)). Only the scale says that responses match or differ. In an
authentication a program of the config can decide beside it ([authentication.md](authentication.md)).
OIV holds a response that came with a proof against that proof and nothing else. The proof counts
like a reading of the scale ([proofs.md](proofs.md)).

A report words its result in one or two sentences. They say what OIV saw and accuse nobody.

```text
OIV found a difference from the maker's service. It cannot say why. The host may run another
version, another setup or another model.
```

## What one mechanism finds

| In a report | Shown | When |
|---|---|---|
| `match` | Matches | the pointer reached the upper line, or a proof holds for the weights you trust |
| `differs` | Differs | the pointer reached the lower line, or a proof does not hold or is about other weights |
| `not-enough` | Too little yet | the responses ran out between the lines, or a note got less than it needs |
| `cannot` | Can't run | nothing could be measured, and the finding says what is missing |
| `same` | Same | a note found what the reference holds |
| `other` | Not the same | a note found something else |

The last two rows come from notes. They give no outcome and play no part in the result.
A mechanism that cannot run counts for neither side. It says what is missing, for example
token probabilities the host did not report.

## Lines and marks

| Mechanism | What is measured | The usual line or mark |
|---|---|---|
| `text-audit` | where the pointer stands, in points | 20 points either way |
| `token-count` | the number of prompts where the host counted another number of tokens than the reference | 0, so one prompt is enough |
| `first-token` | the mean distance in nats between the probabilities for the first token | 3 times the largest distance an honest sample shows |

You can set a line between 10 and 40 points. A farther line takes more responses, and an honest
host reaches the lower one less often ([evidence.md](evidence.md)). Where a kept number fits no
line of this scale, OIV uses the usual line. A mark kept from the older measure is such a
number. A note finds Same while its value stays at or under its mark, and Not the same over it.

OIV keeps a line or a mark that you moved on the Attack page for that mechanism. It uses the
new value from then on, for past sessions and live calls. Mechanisms that share a reference
share one reading, which goes up to the farthest of their lines. Each mechanism then finds
what its own line would have stopped at.

## The notes

`token-count` and `first-token` compare what a host reports about itself with what the
reference holds. [reading.md](reading.md) says how each distance works out. A host can
report any number it likes, so a note never counts toward Matches
([evidence.md](evidence.md)).

The notes read the responses the scale looked at. The scale reads one response to each prompt
before it reads a second to any. With few responses, OIV judges first-token probabilities on the
first response to each prompt. Few means that a prompt has fewer than ten responses, or that
the reference holds fewer than thirty.

- The value says how rare each response's distance is among the honest responses to the same
  prompt.
- The line is the value that 1% of 4,000 pretend sessions pass. OIV draws a pretend session
  from the reference's honest runs, with the same prompts.
- It takes 10 prompts or more, each with 6 honest responses or more.
- Where the honest runs of a reference hold less, OIV uses the usual yardstick, which needs
  two responses to a prompt.

## What a host is asked

A session with no response to a prompt of the reference says nothing about its host, so OIV
asks the host. It sends the prompts to that one host through the router, each on its
own connection and without a system prompt. Reasoning stays as it was when the
reference was made, which is off where the trusted source has such a reference.

| For | Asked at most |
|---|---|
| the text audit | 240 responses, spread over up to 120 prompts, those first that the reference itself responds to in the most ways |
| first-token probabilities | 40 prompts in all, once each, when the host reports probabilities |
| the token count alone | 10 prompts, once each |

OIV stops asking as soon as the pointer reaches a line, so it asks no more than the evidence
needs. Calls already on their way still cost money, so OIV waits for their responses and keeps
them. OIV sends a prompt at most once for every 4 responses the reference holds to it, since the
scale cannot read more.

The button says how many requests that makes at most and what they cost at most. OIV stops
asking before it goes over that. It asks a guarded host in a new random order each time. Where
the reference holds more prompts than a run sends, it also makes a new pick of prompts. That
way the host does not know which ones come next.

## Reports

Every verification leaves a report, one JSON file in the studio's data folder.

| Field | What it holds |
|---|---|
| `format` | `oiv-report/2` |
| `id`, `at` | the report's name and when OIV made it, in seconds since 1970 |
| `kind` | `session` or `live` |
| `outcome` | `match`, `differs` or `unclear` |
| `host`, `model`, `session` | whose responses OIV compared |
| `answers`, `total` | how many responses OIV read, and how many there were. A session's responses count once however many references read them, and `answers` is then what the reading took that needed the most. Responses a host was asked for add up over the references |
| `reference` | for each reference its id, label, kind, model, weights, the source it came from and the hash of its responses |
| `mechanisms` | for each mechanism its `name`, `method`, `outcome`, `value`, `mark`, `unit`, `answers`, `detail` and `why`, and `run` when OIV asked the host |
| `asked` | what OIV asked the host for this and what that cost |
| `authentication` | how the result came about, when a buyer sent the responses to an authenticator |
| `seal` | the SHA-256 of everything else in the report, written with sorted keys and no spaces |

For the text audit, `value` holds where the pointer stood, `mark` holds the line and `detail`
holds the reading.

| In `detail` | What it holds |
|---|---|
| `rule` | what OIV fixed before the first response, as `line`, `share`, `shape` and `question_cap` |
| `seed` | what fixed how OIV placed equal responses |
| `outcome`, `position` | where the reading ended |
| `read`, `questions` | how many responses OIV read, and to how many prompts |
| `trail` | where the pointer stood after each response |
| `leading`, `setups` | the honest setup the pointer stands for, and every setup that was a scale |
| `passed` | how many responses OIV passed over, by the reason |

In `authentication`, `id` names the request with the responses. `record` lists every step with its
time, from the first sending to the result. `held_back` names what the evidence said when the
authenticator sent Can't tell in its place, and is null otherwise.

Where a program could decide, `authentication` also holds `lines`. There `lines` gives the line of
each mechanism by its name, in points. It also names one that nobody ran.

A program has the method `program`. Its `value` holds where its pointer stood, and its `mark` holds
its line.

| In `detail` of a program | What it holds |
|---|---|
| `hashes` | the SHA-256 of the program and of each file it reads |
| `places` | which of the responses it read, counted from 0 |
| `trail` | where its pointer stood after each of these |
| `differs`, `matches` | its two factors for each of these. `matches` is null when it gives none |

OIV still reads a report in `oiv-report/1`, the format from before the scale. It shows that
report in its own words. Every mechanism decided then, and none stopped early.

The fields keep older words. In them `answers` means responses and `questions` means prompts.

A report holds no prompt and no response. With the rule and the seed, the same responses and the
same reference give the same trail again. So the studio opens each response beside the
reference's own responses to the same prompt, with the points it added. It takes these texts
from the session and the reference each time. For an authentication it takes them from the copies
in the request. When they do not give the same trail, the page says so.

```text
OIV can no longer show the responses. They changed or are gone, or what OIV compared them with did.
```

The seal shows a file that someone damaged or
changed by hand. It is no signature, because whoever changes a report can work out a new seal.
