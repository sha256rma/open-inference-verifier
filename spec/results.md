# Results

A verification reads a set of answers against one reference and gives one of three results.
It needs the answers and the reference and nothing else, so other sessions change nothing.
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
| Can't tell | anything else, such as answers that ran out between the lines, nothing to compare, or notes alone |

The scale is the mechanism named Text audit, `text-audit` in a report. It reads the answers
one at a time and moves a pointer measured in points. It stops at the first of two lines
([evidence.md](evidence.md)). Only the scale says that answers match or differ. OIV holds an
answer that came with a proof against that proof and nothing else. The proof counts like a
reading of the scale ([proofs.md](proofs.md)).

A report words its result in one or two sentences. They say what OIV saw and accuse nobody.

```text
These answers do not look like the maker's service. This does not say why. The host may run
another version, another setup or another model.
```

## What one mechanism finds

| In a report | Shown | When |
|---|---|---|
| `match` | Matches | the pointer reached the upper line, or a proof holds for the weights you trust |
| `differs` | Differs | the pointer reached the lower line, or a proof does not hold or is about other weights |
| `not-enough` | Too little yet | the answers ran out between the lines, or a note got less than it needs |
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
| `token-count` | the number of questions where the host counted another number of tokens than the reference | 0, so one question is enough |
| `first-token` | the mean distance in nats between the probabilities for the first token | 3 times the largest distance an honest sample shows |

You can set a line between 10 and 40 points. A farther line takes more answers, and an honest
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

The notes read the answers the scale looked at. The scale reads one answer to each question
before it reads a second to any. With few answers, OIV judges first-token probabilities on the
first answer to each question. Few means that a question has fewer than ten answers, or that
the reference holds fewer than thirty.

- The value says how rare each answer's distance is among the honest answers to the same
  question.
- The line is the value that 1% of 4,000 pretend sessions pass. OIV draws a pretend session
  from the reference's honest runs, with the same questions.
- It takes 10 questions or more, each with 6 honest answers or more.
- Where the honest runs of a reference hold less, OIV uses the usual yardstick, which needs
  two answers to a question.

## What a host is asked

A session with no answer to a question of the reference says nothing about its host, so OIV
asks the host. It sends the questions to that one host through the router, each on its
own connection and without a system prompt. Reasoning stays as it was when the
reference was made, which is off where the trusted source has such a reference.

| For | Asked at most |
|---|---|
| the text audit | 240 answers, spread over up to 120 questions, those first that the reference itself answers in the most ways |
| first-token probabilities | 40 questions in all, once each, when the host reports probabilities |
| the token count alone | 10 questions, once each |

OIV stops asking as soon as the pointer reaches a line, so it asks no more than the evidence
needs. Calls already on their way still cost money, so OIV waits for their answers and keeps
them. OIV asks a question at most once for every 4 answers the reference holds to it, since the
scale cannot read more.

The button says how many requests that makes at most and what they cost at most. OIV stops
asking before it goes over that. It asks a guarded host in a new random order each time. Where
the reference holds more questions than a run asks, it also makes a new pick of questions. That
way the host does not know which ones come next.

## Reports

Every verification leaves a report, one JSON file in the studio's data folder.

| Field | What it holds |
|---|---|
| `format` | `oiv-report/2` |
| `id`, `at` | the report's name and when OIV made it, in seconds since 1970 |
| `kind` | `session` or `live` |
| `outcome` | `match`, `differs` or `unclear` |
| `host`, `model`, `session` | whose answers OIV compared |
| `answers`, `total` | how many answers OIV read, and how many there were. A session's answers count once however many references read them, and `answers` is then what the reading took that needed the most. Answers a host was asked for add up over the references |
| `reference` | for each reference its id, label, kind, model, weights, the source it came from and the hash of its answers |
| `mechanisms` | for each mechanism its `name`, `method`, `outcome`, `value`, `mark`, `unit`, `answers`, `detail` and `why` |
| `asked` | what OIV asked the host for this and what that cost |
| `seal` | the SHA-256 of everything else in the report, written with sorted keys and no spaces |

For the text audit, `value` holds where the pointer stood, `mark` holds the line and `detail`
holds the reading.

| In `detail` | What it holds |
|---|---|
| `rule` | what OIV fixed before the first answer, as `line`, `share`, `shape` and `question_cap` |
| `seed` | what fixed how OIV placed equal answers |
| `outcome`, `position` | where the reading ended |
| `read`, `questions` | how many answers OIV read, and to how many questions |
| `trail` | where the pointer stood after each answer |
| `leading`, `setups` | the honest setup the pointer stands for, and every setup that was a scale |
| `passed` | how many answers OIV passed over, by the reason |

OIV still reads a report in `oiv-report/1`, the format from before the scale. It shows that
report in its own words. Every mechanism decided then, and none stopped early.

A report holds no prompt and no answer. With the rule and the seed, the same answers and the
same reference give the same trail again. The seal shows a file that someone damaged or
changed by hand. It is no signature, because whoever changes a report can work out a new seal.
