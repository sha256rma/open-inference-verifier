# Evidence

The studio reads a host's responses on one scale. Each response moves a pointer by some points,
and the reading stops when the pointer reaches one of two lines. This page says where the
points come from and what a reading may be taken to say. With it a careful reader can trust
the scale or attack it. The code lives in `src/oiv/evidence.py`.

<p align="center">
  <img src="../docs/figures/scale.svg" width="100%" alt="Two readings of made-up responses on the scale, each drawn as the way the pointer took between two dotted lines. The first reaches the upper line, Matches +20, after 115 responses. The second reaches the lower line, Differs −20, after 5 responses.">
</p>


## What is compared

A reference holds responses from a source you trust, many to each prompt
([reference.md](reference.md)). OIV places a host's response to one of those prompts among
the reference's own responses to it. It ranks them from the least usual to the most usual.

| Prompt | A response is as usual as |
|---|---|
| one whose test lists the `one-word` statistic | its first word is common among the responses, without case and without punctuation at its edges |
| any other | it is alike to the other responses over its first 50 characters, which OIV counts after any white space at its start |

For a longer response, alike is a count over every other response and each of the 50 places. A
place counts when both responses hold the same character there. A response that ends earlier
holds nothing from there on, and nothing counts as the same as nothing.

The place of a response is a number over 0 and at most 1. It starts with the share of the
responses to that prompt that are less usual than it is. To that OIV adds a part of the share
that are as usual as it is, with the new response among those. OIV draws that part for
each response ([How equal responses are placed](#how-equal-responses-are-placed)). So the least
usual responses have the lowest places. Each response that OIV reads joins the responses it places
the next one among.

Holding a host's responses against a sample from a reference is the setting of Model Equality
Testing (Gao, Liang and Guestrin, 2025). That work tests two whole samples against each
other. It finds that the maximum mean discrepancy under a simple string kernel works well.
This scale reads one response at a time, so it can stop as soon as the evidence is enough.

Zhu and others (2025) published the use of ranks before this program did. Their test ranks a
host's responses against those of the real model, and the ranks spread evenly when both behave the
same. They run the real model on a machine of their own. OIV reads a stored reference in its place.

## How a place becomes points

Two things can be true of a host. It may serve what the reference's source serves, and then
the place of a response spreads evenly between 0 and 1. Or it may give an unusual response some
share of the time, and then low places come more often than high ones. The points of a
response say how much more likely its place is under the first than under the second. Ten
points are odds of ten to one, and twenty are odds of a hundred to one. The points of
several responses add.

```text
points = -10 * log10((1 - SHARE) + SHARE * SHAPE * place ** (SHAPE - 1))
```

This is `Rule.points`. Points over 0 lean toward Matches, and points under 0 lean toward
Differs.

| Name in the code | Value | What it means |
|---|---|---|
| `LINE` | 20 | points to either line, unless somebody set another line |
| `LINES` | 10 to 40 | the nearest and the farthest line somebody can set |
| `SHARE` | 0.3 | of the responses of a host that differs, the share that is unusual |
| `SHAPE` | 0.35 | how low the unusual ones lie, since their place p has the density `SHAPE * p ** (SHAPE - 1)` |
| `QUESTION_CAP` | 6 | points that one prompt can add toward Differs |
| `HOST_PART` | 4 | OIV reads a prompt while the reference holds this many times the responses the host gave to it |
| `SETUP_LEAST` | 30 | responses to a prompt, in the median, that an honest run needs to get a scale of its own |
| `WIDTH` | 50 | characters of a longer response that OIV compares |

The rule of a reading consists of its line, `SHARE`, `SHAPE` and `QUESTION_CAP`. OIV fixes it
before it reads the first response, and the report keeps it.

| Place | Points |
|---|---|
| 1 | +0.9 |
| 0.5 | +0.6 |
| 0.1 | -0.7 |
| 0.01 | -4.5 |
| 0.001 | -10.0 |

A response adds points while its place is over about 0.2 and takes points away under that.
No response adds more than the most usual one. So a reading at the usual line cannot reach
Matches in fewer than 22 responses. Over a place that spreads evenly, a response adds 0.27 points
on average. At that rate the upper line lies about 74 responses away.

The pointer is the sum over the prompts. Each prompt can pull it toward Differs by
`QUESTION_CAP` points at most. So a host that responds to one prompt oddly every time cannot
reach the lower line through that prompt alone. At the usual line it takes 4 prompts or
more. The cap can only raise the pointer, which keeps the promise about the lower line. It
also means that a pointer at the upper line can stand for less than its points when OIV cut
a prompt.

## How equal responses are placed

Many responses are equally usual. A prompt with one usual response has most of its responses on
the same word, and they share one stretch of places. Inside the stretch of its
equals, OIV places a response by a drawn number over 0 and at most 1.

The number comes from the SHA-256 of three things. They are the seed, the prompt's id and
the count of the host's earlier responses to that prompt that OIV read (`drawn`). OIV joins
the three with line breaks. It reads the first 8 bytes of the hash as a whole number. It adds 1
to that number and divides by 2 to the power of 64. So the seed fixes every draw before OIV
reads a response, and no draw depends on what a response says. The draw stands in for a random
number, and the reasoning further down takes it as one.

| Reading | Its seed |
|---|---|
| a stored session | the start of the hash of the reference's responses, a slash and the session's id |
| a host that OIV asks now | the same start, and a random number made before the first prompt goes out |

OIV reads a stored session against the same reference the same way every time. The report
keeps the seed, as `seed` in the detail of the reading ([results.md](results.md)).

## The order of reading

The order never looks at what a response says.

- OIV reads a stored session one response to each prompt in turn. The first response to each
  prompt comes first, then the second to each, and so on. The prompts follow the order
  the session first sent them (`in_turn`). A session with every response to one prompt
  in a row reads the same as one that sent its prompts in turn.
- OIV reads a host that it asks now in the order the responses arrive. OIV fixes the order of
  the prompts before it sends the first one. That order spreads the responses to one
  prompt evenly over the run. OIV keeps several calls on their way at a time.

Because of the cap, the lower line needs several prompts. One response to each prompt
first lets a reading stop after many prompts, and not after many responses to a few.

## What is passed over and counted

A response that OIV cannot compare moves nothing. OIV counts it with the reason, and the
report keeps the counts as `passed`.

| Counted as | When |
|---|---|
| `failed` | the prompt failed or came back without a response |
| `a question the reference does not hold` | the reference holds no response to the prompt, in its own run or in an honest setup |
| `asked with other settings` | the session asked with another `temperature` or `max_tokens` than the reference's test has |
| `enough of this question` | the host gave as many responses to the prompt as OIV can read |
| `after the stop` | the pointer already stood at a line |

OIV reads a prompt while the reference holds `HOST_PART` times the responses the host gave
to it. It always reads one response to a prompt. A reference with 20 responses to a prompt
reads 5 of the host's. Each response that OIV reads joins the responses it places the next one
among. So without this limit, OIV would soon place a host's many responses to one prompt
among its own.

Once the pointer reaches a line, a verification hands over no more responses, so its report
counts none under the last reason. The report gives the number of responses as `total` and the
number OIV read as `answers`.

## When it stops

The reading stops at the first response that brings the pointer to a line. Each line lies
`LINE` points away, unless somebody set another line between the two ends of `LINES`.

| Where the pointer is | Finding | Shown as |
|---|---|---|
| at or over the upper line | `match` | Matches |
| at or under the lower line | `differs` | Differs |
| between the lines when the responses run out | `not-enough` | Too little yet |

Once the pointer reaches a line, OIV stops asking a host it asks now. The calls already on
their way cost money, so OIV waits for them and keeps them, but does not read them.

The report keeps where the pointer stood after each response, as `trail`. So OIV can hold a
reading against a nearer line afterwards. It stops where a reading at that line would have
stopped (`stop_at`). Against a farther line, a reading stays as OIV read it. Mechanisms
that share a reference share one reading, which goes up to the farthest of their lines.

OIV can also work out each step of a kept reading again. A step gives the place of the response
and the points it added. A report's page shows them ([results.md](results.md)).

## Why an honest host seldom reaches the lower line

Take a host that serves what the reference's source serves, at the same settings. Its
responses to a prompt and the reference's responses to it then come as draws from one source.
No order of them is more likely than another, and that is what exchangeable means.

1. The place of each new response among the earlier ones then spreads evenly between 0 and 1.
   It does not depend on the earlier places. This needs a draw that is even and independent
   to place equal responses, and the seed gives that draw. It is the result behind
   exchangeability martingales (Vovk, Nouretdinov and Gammerman, 2003).
2. The points stand for odds. A response multiplies the odds for Differs by
   `(1 - SHARE) + SHARE * SHAPE * place ** (SHAPE - 1)`. Over a place that spreads evenly,
   this factor averages 1.
3. So the odds for Differs start at 1 and never go under 0. Each response multiplies them by a
   factor that averages 1 whatever came before. Such a product is called a nonnegative
   martingale.
4. Ville's inequality (Ville, 1939) bounds such a martingale. A nonnegative martingale that
   starts at 1 ever reaches 100 with a chance of at most 1 in 100. Twenty points are odds of
   100 to 1.
5. The cap only lowers the odds for Differs, so the bound holds with the cap.

For a line of L points the chance is at most `10 ** (-L / 10)`.

| Line | Chance that an honest host ever reaches the lower line |
|---|---|
| 10 | at most 10% |
| 20 | at most 1% |
| 40 | at most 0.01% |

The bound covers the whole way of the pointer and not one moment. So it holds however many
responses OIV reads and wherever the reading stops. The bound comes from reasoning, not from a
measurement. `tests/test_evidence.py` holds the factor of step 2 and the lower line to it on
made-up responses.

The upper line carries no such bound for every changed host. The scale weighs responses
against one kind of changed host. That host gives an unusual response 3 times in 10 (`SHARE`),
and its unusual responses lie as low as `SHAPE` says. A host that changes less than that, or that
changes only where no prompt looks, can still read Matches.

## What each outcome may be taken to say

| Outcome | What it may be taken to say | What it does not say |
|---|---|---|
| Differs | Suppose this host served what the reference's source serves, at these settings. Then a reading this low would come up with a chance of at most 1%, or of `10 ** (-L / 10)` at another line. | Why the responses differ. The host may run another version, another setup or another model. |
| Matches | OIV found no difference against a host that gives an unusual response 3 times in 10. | Which weights the host runs, or that nothing changed, since a smaller change reads the same. |
| Can't tell | The responses ran out before OIV had enough evidence, or OIV could compare nothing. | Anything for either side. |

No outcome names a cause, and none is a statement about a host's honesty. The points are
odds between two descriptions of a host's responses. They are not the chance that either
description is true, which would also depend on what somebody believed before the reading.

## The two notes and why they decide nothing

Two more mechanisms compare what a host reports about itself with what the reference holds.

| Mechanism | What the host reports |
|---|---|
| `token-count` | how many tokens it counted in each prompt |
| `first-token` | how likely its model found each first token |

They are notes beside the scale. A note finds `same` or `other`, shown as Same and Not the
same, and neither is an outcome. A host can report any number it likes, so a note never
counts toward Matches. What a note finds takes no part in the result. With notes alone,
nothing says when to stop, so OIV reads every response and the result is Can't tell.

What a note finds can still explain a reading. A token count that differs shows that the
host cut the prompt into tokens, or wrapped it, another way. Once the reading ends, the
notes read the responses the scale looked at. [reading.md](reading.md) and
[results.md](results.md) say how each one measures.

## Several references and honest setups

A reference can hold honest runs beside its own responses. They are further samples of the
same source, kept in `honest`. Or they are samples of the same model on other serving
software, kept in `altered` under the kind `honest-elsewhere`. A run that holds `SETUP_LEAST`
responses to a prompt or more, in the median, gets a scale of its own.

- Every scale reads the same responses with the same draws, while it has room for the
  prompt.
- The pointer follows the scale that stands highest, which belongs to the setup that
  explains the responses best. The report names it as `leading` and lists every scale as
  `setups`.
- So responses that match one honest setup match. They differ only when they differ from
  every setup the reference holds.
- A run with fewer responses gets no scale. Against a handful of responses every host looks
  usual, so such a run would keep every host from the lower line.
- OIV does not hold a session against itself when the session is one of the reference's
  honest runs.

Mechanisms on several references give one reading for each reference. The result is Matches
when one of them matches, and Differs when every one that OIV could read differs. Otherwise
it is Can't tell (`outcome_of`). A proof counts in the same way
([proofs.md](proofs.md)).

Each added setup and each added reference makes Matches easier to reach and Differs harder.
The bound on the lower line then holds for a host that serves what any one of them serves.

## Limits

- A reading speaks about the reference's source at the reference's settings, and it is only
  as good as that source. A source that changed after the reference was made reads an honest
  host as different.
- A host on other serving software can differ honestly. That is why a reference can hold
  honest setups, each a scale of its own. A setup the reference does not hold reads as a
  difference.
- A host that recognizes the prompts can respond to them well and serve something else
  otherwise ([threats.md](threats.md)).
- OIV places a response by how usual it is and never by how often it came. A host that saved
  one response of the real model to each prompt and gives it again to every call reads
  Matches. The studio's Attack page shows this on a session of yours.
- Prompts with one usual response carry little. The draw alone places a response that
  everybody gives, so such a prompt tells mostly when a host responds otherwise.
- OIV fixes the reading order and the seed before it reads, and the seed of a stored session
  never changes. So a reader cannot shop for a draw. You must set the line before reading
  too. Picking a line after a look at the trail falls outside the bound.
- A host that you ask again gives new responses, which makes a new reading with a chance of
  its own. Over many readings of an honest host, as many as 1 in 100 can read Differs at the
  usual line.
- The bound takes the order as fixed before reading. For a host that OIV asks now, the order
  of arrival can lean on how long a response took. The reasoning leaves that out.
- The chance in the bound runs over the reference's responses as well as the host's. A
  reference can hold an odd sample of its own source. It can then read honest hosts lower
  than the bound says, again and again.

## Sources

```text
Vladimir Vovk, Ilia Nouretdinov and Alex Gammerman. Testing Exchangeability On-Line.
Proceedings of the Twentieth International Conference on Machine Learning (ICML 2003).

Jean Ville. Etude Critique de la Notion de Collectif. Thesis, 1939.

Irena Gao, Percy Liang and Carlos Guestrin. Model Equality Testing: Which Model Is This API
Serving? ICLR 2025.

Xiaoyuan Zhu, Yaowen Ye, Tianyi Qiu, Hanlin Zhu, Sijun Tan, Ajraf Mannan, Jonathan Michala,
Raluca Ada Popa and Willie Neiswanger. Auditing Black-Box LLM APIs with a Rank-Based Uniformity
Test. arXiv 2506.06975, 2025.
```
