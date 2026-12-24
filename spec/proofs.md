# Answers with a proof

A host can send a proof along with an answer. A proof that holds shows that the answer fits
what the proof commits to, within the limits its verifier names. It speaks for this one answer
and says nothing about other answers of the same host.

A proof is verified without a reference, and the fingerprints of what you trust take a
reference's place. They come from the model's maker or from somebody else you trust, never
from the host.

Every proof system has a verifier of its own, so the program calls the one a source names. It
holds no proof system itself, and nothing in a data folder is ever run.

## A source in the config

```toml
[[source]]
name = "Proved answers"
adapter = "proofs"
runs = "/path/to/proofs"
verifier = "/path/to/open-inference-verifier/verifiers/flashprove-2"
model = "maker/model-name"
toys = false

[source.trusted]
weights = "the fingerprint of the weights you trust"
kit = "the fingerprint of the verifier key you trust"
```

`runs` is a folder with one folder in it for each answer, and `verifier` is the program that
is called. `model`, `toys` and `trusted` can be left out. `model` is what you call the model,
and it is shown in place of the name a folder gives.

`trusted` is a table of the fingerprints you trust, under the names the verifier knows them
by. Take each one from the model's maker or from somebody else you trust, and never from the
host. A proof counts for a model only when it holds against these values. Without the table
the verifier has nothing but what the host sent, and a proof that holds gets the result
Can't tell.

`toys` is `true` when the verifier may take a proof of a toy, a small model that is made to
try a proof system out. A proof that holds with toys allowed never counts, so leave the
setting out for a model you pay for.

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
| `question`, `answer`, `proof` | the name of each file, which lies in this folder | refused |
| `title` | what the session is called | the host's name |
| `host`, `model` | who answered and with which model, in the host's own words | shown as not named |
| `made_with` | the proof system and its version | not shown |
| `asked` | when it was asked, in seconds since 1970 | the session stands under Undated |
| `seconds_to_prove` | how long the proof took to make | not shown |
| `note` | one or two sentences a reader has to know about it | not shown |

A folder can hold more files, which are for the verifier.

## The verifier

The program is called with the folder.

```text
<verifier> <folder> [--answer <file>] [--proof <file>] [--trusted <file>] [--toys]
```

`--answer` and `--proof` name another answer or another proof to take in place of the one in
the folder. The Attack page uses them to try a changed copy, and the files in the folder stay
as they are.

`--trusted` names a JSON file that holds the source's `trusted` table. The program writes it
anew for each call, in a folder of its own and never in the host's. A verifier that gets it
must refuse a proof that is about other values, and it says `"pins": "buyer"` in its result.
`--toys` is given when the source allows toys.

The last line it prints is one JSON object.

| Field | What it holds |
|---|---|
| `verified` | `true` when the proof holds for this question and this answer, `false` when the proof itself failed, and `null` in every other case |
| `reason` | the verifier's own words, which the studio shows as they are |
| `found` | beside a `verified` of `null`, one word for a result that is neither a yes nor a no |
| `pins` | `buyer` when the proof was held against the values of `--trusted`, and `host` when it was held against values from the host's folder |
| `weak` | a list of what keeps a proof that holds from counting, each in a few words, such as `toys allowed` |
| `lines` | the verifier's own lines on what it held the proof against, each under a name |
| `model` | the fingerprint of the weights the proof is about, when there is one |
| `proof_ms` | milliseconds that verifying took, when it was measured |

`found` is one of these words.

| Word | What it means |
|---|---|
| `consistent` | the proof is accepted and the answer fits it, but the answers are too few to judge |
| `other` | the proof is about other values than the trusted ones |
| `not-passed` | the proof is accepted, but the answer did not pass, which accuses nobody |
| `alarm` | the proof is accepted, but the answer lies far past what the verifier allows |

A `verified` of `null` without one of these words means that the verifier could not tell.
The studio then shows its words and makes no report.

It ends with status 0 when the proof holds and with another status when it does not. A proof
counts as good only when both agree. A program that takes longer than 120 seconds is stopped.

The Attack page reads a result by what was changed. A changed proof is caught only when
`verified` is `false`. With a `verified` of `true` and with `consistent`, `not-passed` or
`alarm` the verifier accepted the changed bytes as a proof, so the change got through. A
changed answer is caught when `verified` is `false`. It is caught as well when `found` is
`not-passed` or `alarm`, unless the unchanged answer ended in one of these two. That case and
`other` show nothing about the change, so the page then says that the attack could not run.
It says the same when the proof of the unchanged answer did not hold either, since a verifier
that turns the original down turns a changed copy down as well.

## FlashProve 2

`verifiers/flashprove-2` calls the client of FlashProve 2, a proof system whose code is at
github.com/anthropics/FlashProve. The client is built once as its README says and needs Node.
It is looked for in the folder the variable `FLASHPROVE_2` names, or else in
`~/.local/share/oiv/flashprove-2`. Take the client from somebody other than the host, since
whoever hands it out can have it say yes to anything.

A folder for it also holds `kit`, which says what is proved, `given`, which is what the host
sent, and where it is there `requests`. Its question and its answer are token numbers.

### What you trust

The `trusted` table is handed to the client as its file of commitments, so its names are the
client's own.

| Name | What it is |
|---|---|
| `weights` | the commitment to the weights |
| `kit` | the digest of the verifier key, which decides what function is proved |
| `safeguard` | the commitment to the safeguards, where the key has them |
| `text` | the digest of the tokenizer's folder |
| `vouched` | who vouches for the weights, in plain letters |
| `root` | a root in place of `weights`, where the client's guide names one |

A fingerprint is written in full, in small hex digits. The client refuses a table with a name
it does not know.

The folder's own `ids` is the host's word, and it is not read once the table is there.
Without the table the client gets `ids`, and the result says `"pins": "host"`, which never
counts.

The fingerprint the program reports as `model` is the one the client was given, repeated. The
client refuses a proof that is about other commitments than the ones it was given. So the
fingerprint says something only when it came from your table, and with the folder's `ids` it
is the host who chooses it. The client's lines for `verifier key`, `spec` and `model` are
handed on in `lines`, with the labels that the client's own build gives them.

The verifier key that counts is the one whose digest you name as `kit`. With toys allowed the
client also takes a key and programs that no list of its own names, which is one reason why
a pass with toys allowed never counts.

`toys` in the config decides if the client is called with `--toy`, and nothing in a folder
switches it on. The example that comes with FlashProve 2 is a toy. It is read with
`toys = true` and its two fingerprints in `trusted`, and its result is Can't tell.

### What the client says

The client's last line names in brackets what it took on trust, and the studio shows that
line whole. Four of its marks keep a pass from counting, and the program names them in `weak`.
They are `toys allowed`, `not shown sound`, `without the proved verifier` and
`the commit proofs alone`. The program adds `the host chose the seed of a sampled answer`
when the folder's `requests` has a temperature over 0, since the seed is the host's there.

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

- The question and the answer in a folder are the host's token numbers, and the program does
  not yet tie them to a text you sent.
- A full pass of FlashProve 2 judges a group of 30 answers and the program judges one. So one
  answer of a model that is no toy ends as consistent at best, unless the client finds it exact.
- The tokenizer's folder is not handed to the client yet, so a `text` in your table ends
  without a verdict.
- The host sees the text it proves, since the proof is made where the model runs.
- The client has to come from somebody other than the host.
- What is proved is a fixed-point form of the weights that the kit names. A proof that holds
  says that the answer fits this form within the limits the client's own line names.

## What a proof says

A proof that holds says that the answer fits what the proof commits to. It does not say which
model that is, and a host can prove an answer of anything it likes. So a proof counts for a
model only when it holds against the fingerprints you trust.

| What the verifier found | Result |
|---|---|
| the proof holds against your `trusted` values, and nothing about it is weak | Holds |
| the proof itself failed | Does not hold |
| the proof holds against the host's own values only | Can't tell |
| the proof holds, and the verifier does not say that it used your values | Can't tell |
| the proof holds, and something about it is weak | Can't tell |
| the proof is about other values than the trusted ones | Can't tell |
| the answer is consistent, and the answers are too few to judge | Can't tell |
| the proof is accepted, and the answer did not pass or lies far past its bar | Can't tell |

An answer whose proof is about other values is not proved for the weights you trust. That is
no proof that failed, since a host that commits the same weights under a key of its own gets
another fingerprint.

Where the verifier reports `model` and the table has `weights`, the two have to be equal as
well, whatever the case of their letters. A report keeps the three results as `match`,
`differs` and `unclear`.

The name of the model comes from the config when it gives one. The name in a folder is the
host's own word.
