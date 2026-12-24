# Results

A verification compares a set of answers with one reference and gives one of three results.
It needs the answers and the reference and nothing else, so other sessions change nothing.
The studio works this way for past sessions and for live calls. `oiv replay` weighs readings
in another way ([reading.md](reading.md)).

## The three results

Each mechanism measures how far the answers lie from the reference and holds that distance
against a mark.

| Shown | When |
|---|---|
| Matches | at least one of the chosen mechanisms could measure, and none is over its mark |
| Differs | at least one of them is over its mark |
| Can't tell | none of them could measure |

A mechanism that cannot run says what is missing, for example token probabilities the host
did not report, and it does not count for either side. One mechanism over its mark is enough
for Differs, because each one looks at another property of a host, and matching on one does
not undo differing on another.

## Marks

The marks come from the reference's own honest runs, which are further samples from the same
source ([reference.md](reference.md)).

| Mechanism | What is measured | The usual mark |
|---|---|---|
| `token-count` | the number of questions where the host counted another number of tokens than the reference | 0, so one question is enough |
| `first-token` | the mean distance in nats between the probabilities for the first token | 3 times the largest distance an honest sample shows |
| `text-audit` | a z-score, which is the distance between the two sets of answers in units of the spread of honest samples | 2.772 |

How each distance is worked out stands in [reading.md](reading.md). The Attack page shows
where the mark lies between honest sessions and attacked ones. A mark moved there is kept for
that mechanism and used from then on, for past sessions and live calls.

## Few answers

A past test session can hold twenty answers to each question. A host that is asked now gives
one to eight, since every question costs money. The usual yardsticks are made for many answers
and are too narrow for a few, so they would call honest hosts different. With fewer than ten
answers to a question, or with a reference that holds fewer than thirty, the yardstick is
drawn for the size at hand.

- Pretend sessions are drawn from the honest runs. Each has the same questions as the session
  and as many answers to each. What they score shows how far an honest session of this size
  lies from the reference by chance alone.
- A question is judged on one answer for every 6 honest ones the reference holds, and further
  answers are left out. Past that the pretend sessions would share too many answers with one
  another.
- The text audit uses 400 pretend sessions. Its z-score is the session's distance from their
  mean in units of their spread, and the mark is the same as for many answers. It needs 2
  answers to each of 10 questions or more.
- First-token probabilities are judged on the first answer to each question. The value says
  how rare each answer's distance is among honest ones, and the line is the value that 1% of
  4,000 pretend sessions pass. It needs 10 questions or more.

## What a host is asked

A session that holds no answer to a question of the reference says nothing about its host, so
the host is asked. The questions go to that one host through the router, each on a connection
of its own, without a system prompt and with reasoning off.

| For | Asked |
|---|---|
| the text audit | 25 questions, each up to 8 times, the ones the reference itself answers in the most ways |
| first-token probabilities | 40 questions in all, once each, when the host reports probabilities |
| the token count alone | 10 questions, once each |

The button says how many requests that makes and what they cost at most. The asking stops
before it goes over that. A guarded host gets another pick of questions each time, so that it
does not know which ones come.

## Reports

Every verification leaves a report, one JSON file in the studio's data folder.

| Field | What it holds |
|---|---|
| `format` | `oiv-report/1` |
| `id`, `at` | the report's name and when it was made, in seconds since 1970 |
| `kind` | `session` or `live` |
| `outcome` | `match`, `differs` or `unclear` |
| `host`, `model`, `session` | whose answers were compared |
| `answers`, `total` | how many answers were read |
| `reference` | for each reference its id, label, kind, model, weights, the source it came from and the hash of its answers |
| `mechanisms` | for each method its outcome, value, mark, unit and the numbers behind it |
| `asked` | what the host was asked for this and what that cost |
| `seal` | the SHA-256 of everything else in the report, written with sorted keys and no spaces |

A report holds no prompt and no answer. The seal shows when a file was damaged or changed by
hand. It is no signature, because whoever changes a report can work out a new seal.
