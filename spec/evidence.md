# Evidence

The studio reads a host's answers on one scale. Each answer moves a pointer, the pointer is
measured in points, and the reading stops when the pointer reaches one of two lines. This
page says where the points come from and what a reading may be taken to say, so that a
careful reader can trust the scale or attack it. The code is `src/oiv/evidence.py`.

<p align="center">
  <img src="../docs/figures/scale.svg" width="100%" alt="Two readings of made-up answers on the scale, each drawn as the way the pointer took between two dotted lines. The first reaches the upper line, Matches +20, after 115 answers. The second reaches the lower line, Differs −20, after 5 answers.">
</p>

## What is compared

A reference holds answers from a source you trust, many to each question
([reference.md](reference.md)). A host's answer to one of those questions is placed among the
reference's own answers to the same question, from the least usual to the most usual.

| Question | An answer is as usual as |
|---|---|
| one whose test lists the `one-word` statistic | its first word is common among the answers, without case and without punctuation at its edges |
| any other | it is alike to the other answers over its first 50 characters, which are counted after any white space at its start |

For a longer answer, alike is a count over every other answer and each of the 50 places. A
place counts when both answers hold the same character there. An answer that ends earlier
holds nothing from there on, and nothing counts as the same as nothing.

The place of an answer is a number over 0 and at most 1. It is the share of the answers to
that question that are less usual than it is, plus a part of the share that are as usual as
it is, with the new answer counted among those. The part is a number that is drawn for the
answer ([How equal answers are placed](#how-equal-answers-are-placed)). So the least usual
answers have the lowest places. An answer that was read joins the answers that the next one
is placed among.

Holding a host's answers against a sample from a reference is the setting of Model Equality
Testing (Gao, Liang and Guestrin, 2025), which tests two whole samples against each other and
finds the maximum mean discrepancy under a simple string kernel to work well. This scale
reads one answer at a time, so that it can stop as soon as the evidence is enough.

## How a place becomes points

Two things can be true of a host. It serves what the reference's source serves, and then the
place of an answer is spread evenly between 0 and 1. Or it gives an unusual answer some share
of the time, and then low places come up more often than high ones. The points of an answer
say how much more likely its place is under the first than under the second. Ten points are
odds of ten to one, twenty are odds of a hundred to one, and the points of several answers
add.

```text
points = -10 * log10((1 - SHARE) + SHARE * SHAPE * place ** (SHAPE - 1))
```

This is `Rule.points`. Points over 0 are toward Matches and points under 0 are toward
Differs.

| Name in the code | Value | What it means |
|---|---|---|
| `LINE` | 20 | points to either line, unless somebody set another line |
| `LINES` | 10 to 40 | the nearest and the farthest line somebody can set |
| `SHARE` | 0.3 | of the answers of a host that differs, the share that is unusual |
| `SHAPE` | 0.35 | how low the unusual ones lie, since their place p has the density `SHAPE * p ** (SHAPE - 1)` |
| `QUESTION_CAP` | 6 | points that one question can add toward Differs |
| `HOST_PART` | 4 | a question is read while the reference holds this many times the answers the host gave to it |
| `SETUP_LEAST` | 30 | answers to a question, in the median, that an honest run needs to get a scale of its own |
| `WIDTH` | 50 | characters of a longer answer that are compared |

The rule of a reading is its line, `SHARE`, `SHAPE` and `QUESTION_CAP`. It is fixed before the
first answer is read, and the report keeps it.

| Place | Points |
|---|---|
| 1 | +0.9 |
| 0.5 | +0.6 |
| 0.1 | -0.7 |
| 0.01 | -4.5 |
| 0.001 | -10.0 |

An answer adds points while its place is over about 0.2 and takes points away under that. No
answer adds more than the most usual one, so a reading at the usual line cannot reach Matches
in fewer than 22 answers. Over a place that is spread evenly an answer adds 0.27 points on
average, and at that rate the upper line is about 74 answers away.

The pointer is the sum over the questions. What a question gathered counts toward Differs up
to `QUESTION_CAP` points and no further, so a host that answers one question oddly every time
cannot be taken to the lower line by that question alone. At the usual line it takes 4
questions or more. The cap can only raise the pointer, which keeps the promise of the lower
line. It also means that a pointer at the upper line can stand for less than its points when
a question was cut.

## How equal answers are placed

Many answers are equally usual. A question with one usual answer has most of its answers on
the same word, and they share one stretch of places. An answer is placed inside the stretch
of its equals by a number over 0 and at most 1 that is drawn for it.

The number comes from the SHA-256 of the seed, the question's id and how many of the host's
answers to that question were read before this one (`drawn`). The three are joined by line
breaks, the first 8 bytes of the hash are read as a whole number, and that number plus 1 is
divided by 2 to the power of 64. So the seed fixes every draw before an answer is read, and
no draw depends on what an answer says. The draw stands in for a random number, and the
reasoning further down takes it as one.

| Reading | Its seed |
|---|---|
| a stored session | the start of the hash of the reference's answers, a slash and the session's id |
| a host that is asked now | the same start, and a random number made before the first question goes out |

A stored session held against the same reference is always read the same way. The report
keeps the seed, as `seed` in the detail of the reading ([results.md](results.md)).

## The order of reading

The order never looks at what an answer says.

- A stored session is read one answer to each question in turn. The first answer to each
  question comes first, then the second to each, and so on, with the questions in the order
  the session first asked them (`in_turn`). A session that holds every answer to one question
  in a row is read the same way as one that asked its questions in turn.
- A host that is asked now is read in the order its answers arrive. The questions go out in
  an order that is fixed before the first one is sent, with the answers to one question
  spread evenly over the run, and several calls are on their way at a time.

Because of the cap, the lower line needs several questions. Reading one answer to each
question first lets a reading stop after it looked at many questions, and not after many
answers to a few.

## What is passed over and counted

An answer that cannot be compared moves nothing. It is counted with the reason, and the
report keeps the counts as `passed`.

| Counted as | When |
|---|---|
| `failed` | the prompt failed or came back without an answer |
| `a question the reference does not hold` | the reference holds no answer to the question, in its own run or in an honest setup |
| `asked with other settings` | the session asked with another `temperature` or `max_tokens` than the reference's test has |
| `enough of this question` | the host gave as many answers to the question as can be read |
| `after the stop` | the pointer was at a line already |

A question is read while the reference holds `HOST_PART` times the answers the host gave to
it, and one answer to a question is always read. A reference with 20 answers to a question
reads 5 of the host's. Each answer that is read joins the answers the next one is placed
among, so a host with many answers to one question would soon be placed among its own.

A verification hands over no answer once the pointer is at a line, so its report counts
none under the last reason. The report says how many answers there were, as `total`, and how
many were read, as `answers`.

## When it stops

The reading stops at the first answer that brings the pointer to a line. The lines are
`LINE` points either way, unless somebody set another line between the two ends of `LINES`.

| Where the pointer is | Finding | Shown as |
|---|---|---|
| at or over the upper line | `match` | Matches |
| at or under the lower line | `differs` | Differs |
| between the lines when the answers run out | `not-enough` | Too little yet |

A host that is asked now is asked no further once the pointer is at a line. Calls that were
on their way by then are paid for, so they are waited for and kept, and they are not read.

The report keeps where the pointer stood after each answer, as `trail`. So a reading can be
held against a nearer line afterwards, and it stops where a reading at that line would have
stopped (`stop_at`). Against a farther line it stays as it was read. Mechanisms that share a
reference share one reading, which goes up to the farthest of their lines.

## Why an honest host seldom reaches the lower line

Take a host that serves what the reference's source serves, at the same settings. Its
answers to a question and the reference's answers to it are then draws from one source, and
no order of them is more likely than another, which is what exchangeable means.

1. The place of each new answer among the earlier ones is then spread evenly between 0 and 1
   and does not depend on the earlier places. This needs equal answers to be placed by a draw
   that is even and independent, which is what the seed is for. It is the result behind
   exchangeability martingales (Vovk, Nouretdinov and Gammerman, 2003).
2. The points stand for odds, and an answer multiplies the odds for Differs by
   `(1 - SHARE) + SHARE * SHAPE * place ** (SHAPE - 1)`. Over a place that is spread evenly
   this factor is 1 on average.
3. So the odds for Differs start at 1, never go under 0, and each answer multiplies them by a
   factor that is 1 on average whatever came before. Such a product is called a nonnegative
   martingale.
4. By Ville's inequality (Ville, 1939) the chance that a nonnegative martingale that starts
   at 1 ever reaches 100 is at most 1 in 100, and twenty points are odds of 100 to 1.
5. The cap only lowers the odds for Differs, so the bound holds with the cap.

For a line of L points the chance is at most `10 ** (-L / 10)`.

| Line | Chance that an honest host ever reaches the lower line |
|---|---|
| 10 | at most 10% |
| 20 | at most 1% |
| 40 | at most 0.01% |

The bound is about the whole way of the pointer and not about one moment, so it holds
however many answers are read and wherever the reading stops. It is worked out and not
measured, and `tests/test_evidence.py` holds the factor of step 2 and the lower line to it on
made-up answers.

The upper line carries no such bound for every changed host. The scale is held against one
kind of changed host, the one that gives an unusual answer 3 times in 10 (`SHARE`) and whose
unusual answers lie as low as `SHAPE` says. A host that changes less than that, or that
changes only where no question looks, can still read Matches.

## What each outcome may be taken to say

| Outcome | What it may be taken to say | What it does not say |
|---|---|---|
| Differs | If this host served what the reference's source serves, at these settings, a reading this low would come up with a chance of at most 1%, or of `10 ** (-L / 10)` at another line. | Why the answers differ. The host may run another version, another setup or another model. |
| Matches | No difference was found against a host that gives an unusual answer 3 times in 10. | Which weights the host runs, or that nothing was changed, since a smaller change reads the same. |
| Can't tell | The answers ran out before the evidence was enough, or nothing could be compared. | Anything for either side. |

No outcome names a cause, and none is a statement about a host's honesty. The points are
odds between two descriptions of a host's answers. They are not the chance that either
description is true, which would also depend on what somebody believed before the reading.

## The two notes and why they decide nothing

Two more mechanisms compare what a host reports about itself with what the reference holds.

| Mechanism | What the host reports |
|---|---|
| `token-count` | how many tokens it counted in each question |
| `first-token` | how likely its model found each first token |

They are notes beside the scale. A note finds `same` or `other`, shown as Same and Not the
same, and neither is an outcome. A host can report any number it likes, so a note never
counts toward Matches, and what a note finds takes no part in the result. With notes alone
nothing says when to stop, every answer is read and the result is Can't tell.

What a note finds can still explain a reading. A token count that is not the same shows that
the question was tokenized or wrapped in another way. The notes read the answers the scale
looked at, once the reading is over. [reading.md](reading.md) and [results.md](results.md)
say how each one measures.

## Several references and honest setups

A reference can hold honest runs beside its own answers. They are further samples of the
same source, kept in `honest`, or samples of the same model on other serving software, kept
in `altered` under the kind `honest-elsewhere`. Each of them that holds `SETUP_LEAST` answers
to a question or more, in the median, is a scale of its own.

- Every scale reads the same answers with the same draws, while it has room for the
  question.
- The pointer is the scale that stands highest, which is the setup that explains the answers
  best. The report names it as `leading` and lists every scale as `setups`.
- So answers that match one honest setup match, and they differ only when they differ from
  every setup the reference holds.
- A run with fewer answers gets no scale. Against a handful of answers every host looks
  usual, so such a run would keep every host from the lower line.
- A session that is one of the reference's honest runs is not held against itself.

Mechanisms on several references give one reading for each reference. The result is Matches
when one of them matches, Differs when every one that could be read differs, and Can't tell
otherwise (`outcome_of`). A proof counts in the same way ([proofs.md](proofs.md)).

Each setup and each reference that is added makes Matches easier to reach and Differs
harder. The bound on the lower line then holds for a host that serves what any one of them
serves.

## Limits

- A reading is a statement about the reference's source at the reference's settings, and it
  is only as good as that source. A source that changed after the reference was made reads
  an honest host as different.
- A host on other serving software can differ honestly, which is why a reference can hold
  honest setups, each a scale of its own. A setup the reference does not hold reads as a
  difference.
- A host that recognizes the questions can answer them well and serve something else
  otherwise ([threats.md](threats.md)).
- An answer is placed by how usual it is and never by how often it came. A host that saved
  one answer of the real model to each question and gives it again to every call reads
  Matches. The studio's Attack page shows this on a session of yours.
- Questions with one usual answer carry little. An answer that everybody gives is placed by
  the draw alone, so such a question tells mostly when a host answers otherwise.
- The reading order and the seed are fixed before reading, and the seed of a stored session
  never changes, so a reader cannot shop for a draw. The line has to be set before reading
  too. Picking a line after a look at the trail is outside the bound.
- A host that is asked again gives new answers, which is a new reading with a chance of its
  own. Over many readings of an honest host, as many as 1 in 100 can read Differs at the
  usual line.
- The bound takes the order as fixed before reading. For a host that is asked now the order
  of arrival can lean on how long an answer took, which the reasoning leaves out.
- The chance in the bound runs over the reference's answers as well as the host's. A
  reference that is an odd sample of its own source can read honest hosts lower than the
  bound says, again and again.

## Sources

```text
Vladimir Vovk, Ilia Nouretdinov and Alex Gammerman. Testing Exchangeability On-Line.
Proceedings of the Twentieth International Conference on Machine Learning (ICML 2003).

Jean Ville. Etude Critique de la Notion de Collectif. Thesis, 1939.

Irena Gao, Percy Liang and Carlos Guestrin. Model Equality Testing: Which Model Is This API
Serving? ICLR 2025.
```
