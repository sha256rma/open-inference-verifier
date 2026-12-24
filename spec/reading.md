# Readings

This page describes the older reading, which is how the program measured before the scale
of [evidence.md](evidence.md). `oiv replay` still uses all of it, with the weights in
decibans that the modules under `src/oiv/score` work out, and `oiv validate` uses its
mechanisms. The studio reads answers on the scale and weighs nothing in decibans. Of the
mechanisms on this page it keeps the token count and the first-token probabilities, as notes
beside the scale ([results.md](results.md)).

A reading is one measurement of a session against a reference. A rule produces one each
time it fires ([rules.md](rules.md)). `oiv replay` runs the rules on every past session,
weighs each reading in decibans, and takes a session's result from its weighed readings.

<p align="center">
  <img src="../docs/figures/decibans.svg" width="100%" alt="A reading is weighed in decibans. At minus 3 dB or lower the session differs from the reference, at plus 3 dB or higher it matches, and in between there are not enough answers yet. One reading counts for 20 dB at most.">
</p>

A session's readings are weighed by the other sessions scored against the same reference. A
result is kept with the weights it was given, so it stays as it was whatever sessions are added
later. It is worked out again when the session's file, the rules file, the reference or the way
sessions are measured changes.

## What a reading holds

| Part | What it is |
|---|---|
| mechanism | `token-count`, `first-token` or `text-audit` |
| outcome | `match`, `differs` or `not-enough` |
| value | the measured number |
| unit | what the value is counted in, `questions`, `nats` or `z` |
| mark | the line the value is compared with |
| answers | how many answers the reading drew on |
| detail | the numbers behind the value, such as the distance per test |

An outcome of `differs` means the value is over the mark, `match` means it is not, and
`not-enough` means too little could be compared yet.

## Token count

A host reports how many tokens it counted in each prompt. The same model behind the same
chat template counts the same number for the same prompt, so a different count on a known
prompt shows that the prompt was tokenized or wrapped in another way.

For each question, `token-count` takes the count the session reported most often and the
count the reference reported most often. The value is the number of questions where the
two differ, and the mark is 0, so one differing question makes the reading `differs`. A
prompt whose host reported no count is passed over.

In the studio the same count is a note, which is shown as Same or Not the same and decides
nothing.

## First-token probabilities

For a fixed prompt the probabilities of the first answer token do not depend on sampling,
so two requests to the same model report nearly the same numbers. Some hosts return these
numbers with an answer, and a rule can ask for the answers that came with them.

- For each question, the reference's values are the median log probability of every token
  that at least half of its requests listed, kept when that median stands for a
  probability over 1%.
- A session's distance on a question is the mean gap in nats between its own median log
  probability and the reference's, over those tokens. A token the session listed in fewer
  than half of its requests takes the median of the lowest value each request listed.
- A question takes part once the session has 2 requests for it. The value is the mean
  distance over the questions that take part.
- The mark is 3 times the largest distance that honest samples show. Those samples are 20
  splits of the reference, where one half is measured against the other, and each honest
  run cut to the session's number of requests per question. When no honest run is left,
  20 samples of the same size drawn from the splits stand in for them.

In the studio this distance is a note as well, and [results.md](results.md) says how it is
judged on a few answers.

## Text audit

Under `oiv replay` and `oiv validate` the name `text-audit` stands for the measure that the
scale took the place of. Each question is asked many times, of the reference and of the
session. `text-audit` measures how far the session's answers to a question are from the
reference's answers to it, as two samples, and sets that against how far apart honest samples
land. Testing two samples of answers with the maximum mean discrepancy under a string kernel
follows Model Equality Testing (Gao, Liang and Guestrin, 2025), which stands among the
[sources of evidence.md](evidence.md#sources).

1. The reference's answers to each question are split in half 20 times, by a generator
   started from the reference's seed.
2. For each split, the session's answers to a question are compared with one half. A
   question takes part when the session has 2 or more answers to it and the reference has
   8 or more.
3. The statistics the reference lists for the question's test say how answers are
   compared ([reference.md](reference.md)). `one-word` and `first-word` compare the two
   distributions of words with the Jensen-Shannon divergence in bits. `hamming-50` and
   `hamming-full` compare the strings place by place, over the first 50 and the first
   1000 characters after leading spaces are dropped, with the unbiased estimate of the
   squared maximum mean discrepancy under a kernel that counts the places where two
   strings hold the same character.
4. The distances are averaged over the questions of a test, which gives one number per
   statistic.
5. Each number becomes a z-score, its distance from the mean of honest samples in units
   of their spread. The honest samples are the reference's honest runs, each cut to the
   session's number of answers per question, when 2 or more are left after the session
   itself is taken out. Otherwise they are 60 samples drawn from the halves of the
   reference that the session is not compared with.
6. The z-scores are added and divided by the square root of how many there are. The value
   is the median of that sum over the 20 splits, and the smallest and the largest are
   kept as its band.

The mark is 2.772, and a reading is `differs` when its value is over it. Each reading also
notes a value over a stricter mark of 3.937, which does not change its outcome.

## From a reading to decibans

A reading's weight says how much more often its outcome is seen on the reference's own
service than elsewhere. Both rates are counted from the other sessions scored against the
same reference.

- A point is a number of answers a rule had taken in, rounded down to a multiple of the
  rule's `every`.
- At a point, every other session adds the reading the same rule had in force for it
  there. A session that ended before the point adds its last reading, and a session whose
  rule had not fired by then adds nothing.
- Every session of the same route as the session being weighed is left out, so a session
  never helps set its own rates.
- A session is on the reference's side when its provider is in the reference's
  `same_service` list, and on the other side when it is not.
- The rate on a side is the share of its sessions with the same outcome as the reading.

A rule that gives the same reading several times in a row keeps it as one reading held
over a stretch of the session. Such a reading is weighed at the point it was first taken
at, and again at each later point of its stretch where any session took a reading. The
weight listed for it is the last of these.

Each rate is then taken at the cautious end of a one-sided 95% range, the end that moves
the two rates toward each other. An outcome seen in none of n sessions gets the rate 3/n,
and an outcome seen in all of n gets 1 - 3/n. Counts in between get the exact binomial
bound, which is never tighter than the bound for none.

The weight is `10 * log10(rate on the reference's side / rate on the other side)`. It is
positive when the outcome is more common on the reference's side, and it is held within
20 dB in either direction unless the rules file sets another `cap`.

| A reading weighs 0 dB when | The note it carries |
|---|---|
| its outcome is `not-enough` | nothing comparable yet |
| one side holds no sessions | too few sessions to compare with |
| the outcome is as common on one side as on the other | this outcome is as common on both sides |
| the two rates stop pointing the same way once each is taken at its cautious end | too few sessions to hold this reading up |

Take 10 sessions on the reference's side that all matched and 40 on the other side that
all differed, with two sessions to a route. A session on the reference's side is weighed
against 8 and 40. Its match was seen in 8 of 8 and in 0 of 40, the rates are taken as
1 - 3/8 and 3/40, and the reading weighs `10 * log10(0.625 / 0.075)`, about +9.2 dB. A
session on the other side is weighed against 10 and 38. Its difference was seen in 0 of
10 and in 38 of 38, the rates are taken as 3/10 and 1 - 3/38, and the reading weighs
about -4.9 dB. The side with fewer sessions limits how much a reading can weigh.

The rates are counted from the same sessions they are then used on. Leaving a route out of
its own count reduces that problem and does not remove it.

## From readings to a result

A session's result is one of the latest readings of its rules. The weights are not added,
because every mechanism reads the same answers and adding would count the same evidence
more than once. Readings that draw on separate evidence would add, and no rule produces
such readings yet.

- When a latest reading points to a difference by `label_at` decibans or more, the result
  is the strongest such reading. It outranks every reading that points to a match, however
  strong, because each mechanism looks at another property of a host, and matching on one
  does not undo differing on another.
- Otherwise the result is the strongest of the latest readings, the one whose weight is
  largest in either direction.

Without the first rule a match would outweigh every difference in most data. A difference
can weigh no more than the number of sessions on the reference's own service allows, a
match no more than the number of sessions elsewhere allows, and there are usually far
fewer of the first.

The result gets a label once it reaches `label_at` decibans in either direction, which is
3 dB unless the rules file sets another value.

## How a result is worded

`oiv replay` words the result of a session in one of these ways.

| Shown | When |
|---|---|
| Matches, then the reference's label | the result is at or over `label_at` |
| Differs from, then the reference's label | the result is at or under minus `label_at` |
| Not enough answers yet | the result is in between, or no reading has a weight yet |
| Not enough other sessions yet | there are readings, and none of the latest has a weight because too few other sessions are scored on the same reference |
| This session is the reference | the session holds the reference's own answers, in the same order |
| No reference exists for this model yet | no reference is listed for the session's model and reasoning mode |
| This file could not be read | the session's file could not be opened, or a line of it holds something the format does not allow |

No wording calls a host altered, dishonest or anything of the kind. A match is evidence that
a host serves what the reference's source serves, and a difference is a measured distance from
the reference. A reference that cannot be read stops the command, which names it.
