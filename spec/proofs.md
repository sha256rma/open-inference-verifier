# Responses with a proof

A host can send a proof along with a response. A proof that holds shows that the response fits
what the proof commits to, within the limits its verifier names. It speaks for this one response
and says nothing about other responses of the same host.

OIV needs no reference to verify a proof. The fingerprints of what you trust take a
reference's place. They come from the model's maker or from somebody else you trust, never
from the host.

Every proof system has a verifier of its own, so OIV calls the one a source names. OIV holds
no proof system itself and never runs anything from a data folder.

## A source in the config

```toml
[[source]]
name = "Proved responses"
adapter = "proofs"
runs = "/path/to/proofs"
verifier = "/path/to/open-inference-verifier/verifiers/flashprove-2"
model = "maker/model-name"
toys = false

[source.trusted]
weights = "the fingerprint of the weights you trust"
kit = "the fingerprint of the verifier key you trust"
```

`runs` names a folder with one folder in it for each response, and `verifier` names the program
that OIV calls. You can leave out `model`, `toys` and `trusted`. `model` holds what you call
the model, and the studio shows it in place of the name a folder gives.

`trusted` is a table of the fingerprints you trust, under the names the verifier knows them
by. Take each one from the model's maker or from somebody else you trust, and never from the
host. A proof counts for a model only when it holds against these values. Without the table
the verifier has nothing but what the host sent, and a proof that holds gets the result
Can't tell.

Set `toys` to `true` to let the verifier take a proof of a toy. A toy is a small model made
to try a proof system out. A proof that holds with toys allowed never counts, so leave the setting out
for a model you pay for.

## A folder

```text
first-example/
  about.json
  question.txt
  answer.txt
  proof
```

### `about.json`

```json
{
  "format": "oiv-proof/1",
  "title": "First example",
  "host": "Example",
  "model": "model-name",
  "made_with": "Example Proofs 1.0",
  "question": "question.txt",
  "answer": "answer.txt",
  "proof": "proof",
  "asked": 1800000000,
  "seconds_to_prove": 12.5,
  "note": "A made-up example."
}
```

| Field | What it holds | When left out |
|---|---|---|
| `format` | `oiv-proof/1` | refused |
| `question`, `answer`, `proof` | the name of each file in this folder | refused |
| `title` | the session's name | the host's name |
| `host`, `model` | who responded and with which model, in the host's own words | shown as not named |
| `made_with` | the proof system and its version | not shown |
| `asked` | when it was asked, in seconds since 1970 | the session stands under Undated |
| `seconds_to_prove` | how long the proof took to make | not shown |
| `note` | one or two sentences a reader needs | not shown |

A folder can hold more files for the verifier.

## The verifier

OIV calls the program with the folder.

```text
<verifier> <folder> [--answer <file>] [--proof <file>] [--trusted <file>] [--toys]
```

`--answer` and `--proof` name another response or another proof to take in place of the one in
the folder. The Attack page uses them to try a changed copy, and the files in the folder stay
as they are.

`--trusted` names a JSON file that holds the source's `trusted` table. OIV writes it anew for
each call, in a folder of its own and never in the host's. A verifier that gets it must
refuse a proof about other values, and it says `"pins": "buyer"` in its result. OIV passes
`--toys` when the source allows toys.

The verifier prints one JSON object as its last line.

| Field | What it holds |
|---|---|
| `verified` | `true` when the proof holds for this prompt and this response. `false` when the proof itself failed. `null` in every other case |
| `reason` | the verifier's own words, which the studio shows as they stand |
| `found` | beside a `verified` of `null`, one word for a result that is neither a yes nor a no |
| `pins` | `buyer` when the verifier held the proof against the values of `--trusted`. `host` when it held the proof against values from the host's folder |
| `weak` | a list of what keeps a proof that holds from counting, each in a few words, such as `toys allowed` |
| `lines` | the verifier's own lines on what it held the proof against, each under a name |
| `model` | the fingerprint of the weights the proof is about, when there is one |
| `proof_ms` | milliseconds that verifying took, when the verifier measured it |

`found` takes one of these words.

| Word | What it means |
|---|---|
| `consistent` | the verifier accepts the proof and the response fits it, but the responses are too few to judge |
| `other` | the proof is about other values than the trusted ones |
| `not-passed` | the verifier accepts the proof, but the response did not pass, which accuses nobody |
| `alarm` | the verifier accepts the proof, but the response lies far past what it allows |

A `verified` of `null` without one of these words means that the verifier could not tell.
The studio then shows its words and makes no report.

The program ends with status 0 when the proof holds and with another status when it does not.
A proof counts as good only when both agree.
OIV stops a program that takes longer than 120 seconds.

The Attack page reads a result by what it changed. It catches a changed proof only when
`verified` is `false`. With a `verified` of `true`, or with `consistent`, `not-passed` or
`alarm`, the verifier took the changed bytes as a proof. The change got through. The
page catches a changed response when `verified` is `false`. It also catches one when `found` is
`not-passed` or `alarm`, unless the unchanged response ended in one of these two. That case and
`other` show nothing about the change, so the page says that the attack could not run. It
says the same when the proof of the unchanged response did not hold either. A verifier that
turns the original down turns a changed copy down as well.

## FlashProve 2

`verifiers/flashprove-2` calls the client of FlashProve 2, a proof system whose code lives at
github.com/anthropics/FlashProve. Build the client once as its README says, and install Node
for it.
The program looks for it in the folder the variable `FLASHPROVE_2` names, or else in
`~/.local/share/oiv/flashprove-2`. Take the client from somebody other than the host, since
whoever hands it out can have it say yes to anything.

A folder for it also holds `kit`, which says what the proof covers, and `given`, which holds
what the host sent. Some folders hold `requests` too. Its prompt and its response come as
token numbers.

### What you trust

OIV hands the `trusted` table to the client as its file of commitments, so its names come
from the client.

| Name | What it is |
|---|---|
| `weights` | the commitment to the weights |
| `kit` | the digest of the verifier key, which decides what function the proof covers |
| `safeguard` | the commitment to the safeguards, where the key has them |
| `text` | the digest of the tokenizer's folder |
| `vouched` | who vouches for the weights, in plain letters |
| `root` | a root in place of `weights`, where the client's guide names one |

Write a fingerprint in full, in small hex digits. The client refuses a table with a name it
does not know.

The folder's own `ids` holds the host's word, and the program does not read it once the table
is there.
Without the table the client gets `ids`, and the result says `"pins": "host"`, which never
counts.

The fingerprint the program reports as `model` is the one the client got, repeated. The
client refuses a proof about other commitments than the ones it got. So the fingerprint says
something only when it came from your table, since with the folder's `ids` the host chooses it.
`lines` passes on the client's lines for `verifier key`, `spec` and `model`, with the labels
that the client's own build gives them.

The verifier key that counts is the one whose digest you name as `kit`. With toys allowed the
client also takes a key and programs that no list of its own names. That is one reason why a
pass with toys allowed never counts.

`toys` in the config decides if the client gets `--toy`, and nothing in a folder switches it
on. The example that comes with FlashProve 2 is a toy. OIV reads it with
`toys = true` and its two fingerprints in `trusted`, and its result is Can't tell.

### What the client says

The client's last line names in brackets what it took on trust, and the studio shows that
line whole. Four of its marks keep a pass from counting, and the program names them in `weak`.
They are `toys allowed`, `not shown sound`, `without the proved verifier` and
`the commit proofs alone`. The program adds `the host chose the seed of a sampled response`
when the folder's `requests` has a temperature over 0, since the seed comes from the host
there.

| The client ends with | The program says | Result |
|---|---|---|
| 0 and `PASSED` | `verified` is `true` | Holds, when nothing is weak and the table was used |
| 1 and `NO` | `verified` is `false` | Does not hold |
| 1 and `NO`, about other commitments | `found` is `other` | Can't tell |
| 2 and `NOT PASSED` | `found` is `not-passed` | Can't tell |
| 4 and `ALARM` | `found` is `alarm` | Can't tell |
| 6 and `CONSISTENT` | `found` is `consistent` | Can't tell |
| 3 and `NO VERDICT` | `verified` is `null` | none, and the studio shows the client's line |
| 5 and `PENDING` | `verified` is `null` | none, and the studio shows the client's line |
| a status that does not fit its last line | `verified` is `null` | none, since a client that broke is no proof that failed |

### Limits

- The prompt and the response in a folder are the host's token numbers. The program does not
  yet tie them to a text you sent.
- A full pass of FlashProve 2 judges a group of 30 responses and the program judges one. So one
  response of a model that is no toy ends as consistent at best, unless the client finds it exact.
- The tokenizer's folder is not handed to the client yet, so a `text` in your table ends
  without a verdict.
- The host sees the text it proves, since the proof is made where the model runs.
- The client has to come from somebody other than the host.
- The proof covers a fixed-point form of the weights that the kit names. A proof that holds
  says that the response fits this form within the limits the client's own line names.

## What a proof says

A proof that holds says that the response fits what the proof commits to. It does not say which
model that is, and a host can prove a response of anything it likes. So a proof counts for a
model only when it holds against the fingerprints you trust.

| What the verifier found | Result |
|---|---|
| the proof holds against your `trusted` values, and nothing about it is weak | Holds |
| the proof itself failed | Does not hold |
| the proof holds against the host's own values only | Can't tell |
| the proof holds, and the verifier does not say that it used your values | Can't tell |
| the proof holds, and something about it is weak | Can't tell |
| the proof is about other values than the trusted ones | Can't tell |
| the response is consistent, and the responses are too few to judge | Can't tell |
| the verifier accepts the proof, and the response did not pass or lies far past its bar | Can't tell |

A response whose proof is about other values is not proved for the weights you trust. That is
no proof that failed. A host that commits the same weights under a key of its own gets
another fingerprint.

Where the verifier reports `model` and the table has `weights`, the two must match as well,
whatever the case of their letters. A report keeps the three results as `match`, `differs`
and `unclear`.

The model's name comes from the config when it gives one. The name in a folder is the host's
own word.
