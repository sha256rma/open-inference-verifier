# Readings

This page describes the older reading, the way the program measured before the scale of
[evidence.md](evidence.md). `oiv replay` still uses all of it and weighs readings in decibans
with the modules under `src/oiv/score`. `oiv validate` uses its mechanisms. The studio reads
responses on the scale and weighs nothing in decibans. Of the mechanisms on this page it keeps
the token count and the first-token probabilities, as notes beside the scale
([results.md](results.md)).

A reading measures a session against a reference. A rule produces one each time it fires
([rules.md](rules.md)). `oiv replay` runs the rules on every past session and weighs each
reading in decibans. It then takes a session's result from the weighed readings.

<p align="center">
  <img src="../docs/figures/decibans.svg" width="100%" alt="A reading is weighed in decibans. At minus 3 dB or lower the session differs from the reference, at plus 3 dB or higher it matches, and in between there are not enough responses yet. One reading counts for 20 dB at most.">
</p>

The other sessions scored against the same reference set the weights of a session's readings.
A result keeps the weights it got, so later sessions do not change it. `oiv replay` works it
out again when the session's file, the rules file, the reference or the way sessions are
measured changes.

## What a reading holds

| Part | What it is |
|---|---|
| mechanism | `token-count`, `first-token` or `text-audit` |
| outcome | `match`, `differs` or `not-enough` |
| value | the measured number |
| unit | what the value is counted in, `questions`, `nats` or `z` |
| mark | the line the value is compared with |
| responses | how many responses the reading drew on |
| detail | the numbers behind the value, such as the distance per test |

An outcome of `differs` means the value is over the mark, and `match` means it is not.
`not-enough` means OIV could compare too little yet.

## Token count

A host reports how many tokens it counted in each prompt. The same model behind the same
chat template counts the same number for the same prompt. A different count on a known prompt
shows that the host tokenized or wrapped the prompt another way.

For each prompt, `token-count` takes the count the session reported most often and the count
the reference reported most often. The value counts the prompts where the two differ. The
mark is 0, so one differing prompt makes the reading `differs`. A prompt with no reported
count drops out.

In the studio the same count works as a note. It shows as Same or Not the same and decides
nothing.

## First-token probabilities

For a fixed prompt, the probabilities of the first response token do not depend on sampling. So
two requests to the same model report nearly the same numbers. Some hosts return these
numbers with a response, and a rule can ask for the responses that came with them.

- For each prompt, the reference's values are the median log probability of every token
  that at least half of its requests listed. A token stays when that median stands for a
  probability over 1%.
- A session's distance on a prompt is the mean gap in nats over those tokens. Each gap
  lies between its own median log probability and the reference's. A token the session
  listed in fewer than half of its requests takes the median of the lowest value each
  request listed.
- A prompt takes part once the session has 2 requests for it. The value is the mean
  distance over the prompts that take part.
- The mark is 3 times the largest distance that honest samples show. One kind of sample is
  each of 20 splits of the reference, with one half measured against the other. The other
  kind is each honest run, cut to the session's number of requests per prompt. When no
  honest run is left, 20 samples of the same size drawn from the splits stand in for them.

In the studio this distance is a note as well. [results.md](results.md) says how OIV judges it
on a few responses.

## Text audit

Under `oiv replay` and `oiv validate` the name `text-audit` stands for the measure that the
scale replaced. The reference and the session each hold many responses to every prompt.
`text-audit` measures how far the session's responses to a prompt lie from the reference's
responses to it, as two samples. It sets that against how far apart honest samples land. Testing
two samples with the maximum mean discrepancy under a string kernel follows Model Equality
Testing (Gao, Liang and Guestrin, 2025). That work stands among the
[sources of evidence.md](evidence.md#sources).

1. A generator started from the reference's seed splits the reference's responses to each
   prompt in half, 20 times.
2. For each split, OIV compares the session's responses to a prompt with one half. A
   prompt takes part when the session has 2 or more responses to it and the reference has
   8 or more.
3. The statistics that the reference lists for the prompt's test say how to compare
   responses ([reference.md](reference.md)). `one-word` and `first-word` compare the two
   distributions of words with the Jensen-Shannon divergence in bits. `hamming-50` and
   `hamming-full` compare the strings place by place, over the first 50 and the first 1000
   characters after leading spaces. They use the unbiased estimate of the squared maximum
   mean discrepancy. Its kernel counts the places where two strings hold the same character.
4. OIV averages the distances over the prompts of a test. That gives one number per
   statistic.
5. Each number becomes a z-score, its distance from the mean of honest samples in units
   of their spread. The honest samples are the reference's honest runs, each cut to the
   session's number of responses per prompt. That needs 2 or more runs without the session
   itself. Otherwise OIV draws 60 samples from the halves of the reference that the session
   is not compared with.
6. OIV adds the z-scores and divides by the square root of their number. The value is the
   median of that sum over the 20 splits, and the smallest and the largest sum form its band.

The mark is 2.772, and a reading is `differs` when its value is over it. Each reading also
notes a value over a stricter mark of 3.937, which does not change its outcome.

## From a reading to decibans

A reading's weight says how much more often its outcome comes up on the reference's own
service than elsewhere. OIV counts both rates from the other sessions scored against the
same reference.

- A point is a number of responses a rule had taken in, rounded down to a multiple of the
  rule's `every`.
- At a point, every other session adds the reading the same rule had in force for it
  there. A session that ended before the point adds its last reading. A session whose
  rule had not fired by then adds nothing.
- OIV leaves out every session of the route of the session it weighs. So a session never
  helps set its own rates.
- A session stands on the reference's side when its provider appears in the reference's
  `same_service` list. Otherwise it stands on the other side.
- The rate on a side is the share of its sessions with the same outcome as the reading.

A rule can give the same reading several times in a row. OIV keeps it as one reading held over
a stretch of the session. It weighs that reading at the point where the rule first took it.
It weighs it again at each later point of the stretch where any session took a reading. The
weight listed for it is the last of these.

OIV then takes each rate at the cautious end of a one-sided 95% range. That end moves the two
rates toward each other. An outcome seen in none of n sessions gets the rate 3/n. One seen in
all of n gets 1 - 3/n. Counts in between get the exact binomial bound, which is
never tighter than the bound for none.

The weight is `10 * log10(rate on the reference's side / rate on the other side)`. It is
positive when the outcome is more common on the reference's side. OIV holds it within 20 dB in
either direction unless the rules file sets another `cap`.

| A reading weighs 0 dB when | The note it carries |
|---|---|
| its outcome is `not-enough` | nothing comparable yet |
| one side holds no sessions | too few sessions to compare with |
| the outcome is as common on one side as on the other | this outcome is as common on both sides |
| the two rates stop pointing the same way once each is taken at its cautious end | too few sessions to hold this reading up |

Take 10 sessions on the reference's side that all matched and 40 on the other side that all
differed. Each route holds two sessions. OIV weighs a session on the reference's side against 8
and 40. Its match appeared in 8 of 8 and in 0 of 40. OIV takes the rates as 1 - 3/8 and 3/40,
and the reading weighs `10 * log10(0.625 / 0.075)`, about +9.2 dB. OIV weighs a session on the
other side against 10 and 38. Its difference appeared in 0 of 10 and in 38 of 38. OIV takes the
rates as 3/10 and 1 - 3/38, and the reading weighs about -4.9 dB. The side with fewer sessions
limits how much a reading can weigh.

OIV counts the rates from the same sessions it then weighs. Leaving a route out of its own
count reduces that problem and does not remove it.

## From readings to a result

A session's result comes from one of the latest readings of its rules. OIV does not add the
weights. Every mechanism reads the same responses, so adding would count the same evidence
more than once. Readings that draw on separate evidence would add, and no rule produces
such readings yet.

- When a latest reading points to a difference by `label_at` decibans or more, the result
  comes from the strongest such reading. It outranks every reading that points to a match,
  however strong. Each mechanism looks at another property of a host, and matching on one
  does not undo differing on another.
- Otherwise the result comes from the latest reading with the largest weight in either
  direction.

Without the first rule a match would outweigh every difference in most data. A difference can
weigh no more than the number of sessions on the reference's own service allows. A match can
weigh no more than the number of sessions elsewhere allows. Sessions on the reference's own
service are usually far fewer.

The result gets a label once it reaches `label_at` decibans in either direction. That is 3 dB
unless the rules file sets another value.

## How a result is worded

`oiv replay` words the result of a session in one of these ways.

| Shown | When |
|---|---|
| Matches, then the reference's label | the result is at or over `label_at` |
| Differs from, then the reference's label | the result is at or under minus `label_at` |
| Not enough responses yet | the result is in between, or no reading has a weight yet |
| Not enough other sessions yet | there are readings, and none of the latest has a weight because too few other sessions are scored on the same reference |
| This session is the reference | the session holds the reference's own responses, in the same order |
| No reference exists for this model yet | no reference is listed for the session's model and reasoning mode |
| This file could not be read | the session's file could not be opened, or a line of it holds something the format does not allow |

No wording calls a host altered, dishonest or anything of the kind. A match is evidence that a
host serves what the reference's source serves. A difference is a measured distance from the
reference. A reference that cannot be read stops the command, which names it.
