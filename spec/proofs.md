# Answers with a proof

A host can send a proof along with an answer. The proof is a file which shows that a model
with exactly these weights gave exactly this answer to exactly this question. No reference is
needed to verify it.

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
fingerprint = "the fingerprint of the weights you trust"
```

`runs` is a folder with one folder in it for each answer, and `verifier` is the program that
is called. `model` and `fingerprint` can be left out. `model` is what you call the model, and
it is shown in place of the name a folder gives. `fingerprint` is that of the weights you
trust for this model, as the verifier reports it. Take it from the model's maker or from
somebody else you trust, and never from the host.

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
<verifier> <folder> [--answer <file>] [--proof <file>]
```

`--answer` and `--proof` name another answer or another proof to take in place of the one in
the folder. The Attack page uses them to try a changed copy, and the files in the folder stay
as they are.

The last line it prints is one JSON object.

| Field | What it holds |
|---|---|
| `verified` | `true` when the proof holds for this question and this answer, `false` when it does not, and `null` when that could not be told |
| `reason` | the verifier's own words, which the studio shows as they are |
| `model` | the fingerprint of the weights the proof is about, when there is one |
| `proof_ms` | milliseconds that verifying took, when it was measured |

It ends with status 0 when the proof holds and with another status when it does not. A proof
counts as good only when both agree. A program that takes longer than 120 seconds is stopped.

## FlashProve 2

`verifiers/flashprove-2` calls the client of FlashProve 2, a proof system whose code is at
github.com/anthropics/FlashProve. The client is built once as its README says and needs Node.
It is looked for in the folder the variable `FLASHPROVE_2` names, or else in
`~/.local/share/oiv/flashprove-2`.

A folder for it also holds `kit`, which says what is proved, and `given`, which is what the
host sent. Where they are there it holds `ids` and `requests`. Its question and its answer are
token numbers.

The client's last line says which parts it took on trust, and the studio shows that line
whole.

The fingerprint the program reports is the commitment to the weights that the client verified
the proof against. The folder's `ids` names it, and the client refuses a proof that is about
other commitments, so a host cannot have another fingerprint reported than the one its proof
is about. The verifier key has to be one that the client's own list names.

This program is enough for the example that comes with FlashProve 2. A folder that says its
model is a toy, with `"toy": true` in `about.json`, is verified with toys allowed, and the
client's line then says so. For a model that is no toy, the client also wants the digests of
the verifier key and of the tokenizer from somebody you trust, and this program does not
hand them on yet.

## What a proof says

A proof that holds says that the weights behind its fingerprint gave this answer. It does not
say which model those weights are, and a host can prove an answer of any weights it likes. So
the result depends on the fingerprint the source names in the config.

| The proof | The fingerprint it is about | Result |
|---|---|---|
| holds | the one the config names, whatever the case of its letters | Matches |
| holds | another one | Differs |
| holds | none that the verifier reported | Can't tell |
| holds | any, and the config names none | Can't tell |
| does not hold | any | Differs |

The name of the model comes from the config when it gives one. The name in a folder is the
host's own word.
