# Results

A verification reads a set of answers against one reference and gives one of three results.
It needs the answers and the reference and nothing else, so other sessions change nothing.
The studio works this way for past sessions, for a host that is asked now and for live calls.

`oiv replay` and `oiv validate` still measure the way the program did before this scale, with
z-scores and marks, and `oiv replay` weighs what it finds in decibans with the modules under
`src/oiv/score`. That is the older reading, which [reading.md](reading.md) describes. The
rest of this page is about the scale of [evidence.md](evidence.md), which is what the studio
reads with.

## The three results

| Shown | When |
|---|---|
| Matches | the scale reached its upper line against one reference or more |
| Differs | the scale reached its lower line against every reference it could be read against |
| Can't tell | anything else, such as answers that ran out between the lines, nothing to compare, or notes alone |

The scale is the mechanism named Text audit, `text-audit` in a report. It reads the answers
one at a time, moves a pointer measured in points and stops at the first of two lines
([evidence.md](evidence.md)). It alone says that answers match or differ. A proof that came
with an answer is held against that proof and nothing else, and it counts like a reading of
the scale ([proofs.md](proofs.md)).

A report words its result in one or two sentences, which say what was seen and accuse nobody.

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

The last two are what a note finds. They are no outcome, and they take no part in the result.
A mechanism that cannot run counts for neither side. It says what is missing, for example
token probabilities the host did not report.

## Lines and marks

| Mechanism | What is measured | The usual line or mark |
|---|---|---|
| `text-audit` | where the pointer stands, in points | 20 points either way |
| `token-count` | the number of questions where the host counted another number of tokens than the reference | 0, so one question is enough |
| `first-token` | the mean distance in nats between the probabilities for the first token | 3 times the largest distance an honest sample shows |

A line can be set between 10 and 40 points. A farther line takes more answers, and an honest
host reaches the lower one less often ([evidence.md](evidence.md)). A number that is no line
of this scale, such as a mark of the measure before it, is passed over and the usual line is
used. A note finds Same while its value is at or under its mark, and Not the same over it.

A line or a mark that was moved on the Attack page is kept for that mechanism and used from
then on, for past sessions and live calls. Mechanisms that share a reference share one
reading. It goes up to the farthest of their lines, and each mechanism finds what its own
line would have stopped at.

## The notes

`token-count` and `first-token` compare what a host reports about itself with what the
reference holds, and [reading.md](reading.md) says how each distance is worked out. A host
can report any number it likes, so a note never counts toward Matches
([evidence.md](evidence.md)).

The notes read the answers the scale looked at, and the scale reads one answer to each
question before a second to any. With fewer than ten answers to a question, or with a
reference that holds fewer than thirty, first-token probabilities are judged on the first
answer to each question.

- The value says how rare each answer's distance is among the honest answers to the same
  question.
- The line is the value that 1% of 4,000 pretend sessions pass. A pretend session is drawn
  from the reference's honest runs and has the same questions.
- It takes 10 questions or more, each with 6 honest answers or more.
- A reference whose honest runs hold less than that is read with the usual yardstick, which
  needs two answers to a question.

## What a host is asked

A session that holds no answer to a question of the reference says nothing about its host, so
the host is asked. The questions go to that one host through the router, each on a connection
of its own and without a system prompt. Reasoning is as the reference was made, which is off
where the trusted source has such a reference.

| For | Asked at most |
|---|---|
| the text audit | 240 answers, spread over up to 120 questions, those first that the reference itself answers in the most ways |
| first-token probabilities | 40 questions in all, once each, when the host reports probabilities |
| the token count alone | 10 questions, once each |

The asking stops as soon as the pointer is at a line, so a host is asked no more than the
evidence takes. Calls that were on their way by then are paid for and kept. A question is
asked no more often than the scale can read it, which is once for every 4 answers the
reference holds to it.

The button says how many requests that makes at most and what they cost at most. The asking
stops before it goes over that. A guarded host is asked in an order that is drawn anew each time, and
with another pick of questions where the reference holds more than a run asks, so that it
does not know which ones come next.

## Reports

Every verification leaves a report, one JSON file in the studio's data folder.

| Field | What it holds |
|---|---|
| `format` | `oiv-report/2` |
| `id`, `at` | the report's name and when it was made, in seconds since 1970 |
| `kind` | `session` or `live` |
| `outcome` | `match`, `differs` or `unclear` |
| `host`, `model`, `session` | whose answers were compared |
| `answers`, `total` | how many answers were read, and how many there were. A session's answers count once however many references read them, and `answers` is then what the reading took that needed the most. Answers a host was asked for add up over the references |
| `reference` | for each reference its id, label, kind, model, weights, the source it came from and the hash of its answers |
| `mechanisms` | for each mechanism its `name`, `method`, `outcome`, `value`, `mark`, `unit`, `answers`, `detail` and `why` |
| `asked` | what the host was asked for this and what that cost |
| `seal` | the SHA-256 of everything else in the report, written with sorted keys and no spaces |

For the text audit, `value` is where the pointer stood, `mark` is the line and `detail` holds
the reading.

| In `detail` | What it holds |
|---|---|
| `rule` | what was fixed before the first answer, as `line`, `share`, `shape` and `question_cap` |
| `seed` | what fixed how equal answers were placed |
| `outcome`, `position` | where the reading ended |
| `read`, `questions` | how many answers were read, and to how many questions |
| `trail` | where the pointer stood after each answer |
| `leading`, `setups` | the honest setup the pointer stands for, and every setup that was a scale |
| `passed` | how many answers were passed over, by the reason |

A report in `oiv-report/1`, the format from before the scale, is still read and is shown in
its own words. Every mechanism decided then, and none stopped early.

A report holds no prompt and no answer, and with the rule and the seed the same answers and
the same reference give the same trail again. The seal shows when a file was damaged or
changed by hand. It is no signature, because whoever changes a report can work out a new seal.
