# References

A reference is a set of answers from a source you trust, for one model, plus honest runs of
the same source. Every reading measures a session against a reference, and a result says
only what its reference can support.

## Kinds

| Kind | What the answers are | What a result can say |
|---|---|---|
| `maker-api` | Answers from the maker's own service. | How close a host's answers are to that service. It cannot show which weights a host runs, because a host can differ through the software around the same weights. |
| `own-gpu` | Answers from weights run on a machine the reference's builder controls, named by their hash. | How close a host's answers are to what those weights answer. It cannot speak for other weights, or for prompts unlike the ones it holds. |

A reference of kind `own-gpu` has to name the hash of the weights it ran, as `weights`,
and is refused without one. A reference of any other kind than these two is refused. Both
hold for a reference folder and for a `[[reference]]` entry in the config, whichever
adapter reads it.

## Honest runs

An honest run is a second, separate sample of answers from the reference's own source,
collected the way a session is. Two samples from one source differ by chance, and honest
runs show by how much. That spread is the yardstick a session is measured with.

- The text audit measures a session's distance in units of the spread of the honest runs,
  each cut to the number of answers per question the session has. It uses them when two
  or more are left after the session's own file is taken out, and samples drawn from the
  reference itself otherwise.
- The `first-token` mechanism sets its mark at 3 times the largest distance an honest
  sample shows.

A session whose file is one of a reference's honest runs is scored like any other
session, with its own file left out of its baseline.

## The service list

`same_service` lists the providers known to be the reference's own source, written the
way sessions report them in `prov`. A session whose provider is in the list is on the
reference's side when rates are counted, and every other session scored against the
reference is on the other side. Readings weigh 0 dB until both sides hold sessions.

## Seeds

`seed` fixes how a mechanism splits the reference's answers in halves, so the same session
gets the same reading on every run. `seeds` gives a mechanism a seed of its own under the
mechanism's name. The `text-audit` and `first-token` mechanisms each read their own entry
and fall back on `seed`. The `token-count` mechanism splits nothing and reads no seed.

## A reference as a folder

A reference with `adapter = "folder"` in the config is a folder of three parts. The
config's `path` names the folder.

```text
other-model.own-gpu/
  reference.json
  answers.jsonl
  honest/
    run-1.jsonl
```

### `reference.json`

```json
{
  "format": "oiv-reference/1",
  "id": "other-model.own-gpu",
  "label": "the published weights",
  "kind": "own-gpu",
  "model": "other-model",
  "weights": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "seed": 1,
  "seeds": {"first-token": 1},
  "reasoning": false,
  "same_service": ["own-machine"],
  "source": {"host": "own machine", "answers": 4},
  "tests": {
    "t1": {"temperature": 1.0, "max_tokens": 16, "statistics": ["one-word"]},
    "t3": {"temperature": 1.0, "max_tokens": 20, "statistics": ["hamming-50", "first-word"]}
  }
}
```

| Field | What it holds | When left out |
|---|---|---|
| `format` | `oiv-reference/1`. It is written when a reference is saved, and the loader does not read it yet. | nothing changes |
| `id` | The reference's name. | refused |
| `label` | The words that finish a result, as in "Matches the published weights". | the id |
| `kind` | `maker-api` or `own-gpu`. | refused |
| `model` | The model the answers came from. | refused |
| `weights` | The hash of the weights that ran. | refused for `own-gpu` |
| `seed` | A whole number. | 0 |
| `seeds` | A seed per mechanism name. | none |
| `reasoning` | `true` when the answers were collected with reasoning on. | `false` |
| `same_service` | The service list. | empty |
| `source` | Facts about where the answers came from, free in form. | empty |
| `tests` | For each test its request settings and the statistics the text audit uses for it. | refused |

A question belongs to the test its id starts with, so `t1-animal` is a question of test `t1`.

| Statistic | What it compares |
|---|---|
| `one-word` | The first word of each answer, without case and without punctuation or symbols at its edges, as a distribution over words. |
| `first-word` | The first word of each answer, lowercased and cut at 24 characters, as a distribution over words. |
| `hamming-50` | The first 50 characters of each answer, place by place. |
| `hamming-full` | The first 1000 characters of each answer, place by place. |

### `answers.jsonl`

One line per answer, in the order the answers arrived.

```jsonl
{"q": "t1-animal", "a": "Otter", "pt": 12, "first": {"Ot": -0.1, "Cat": -2.5}}
{"q": "t3-en-0", "a": " Rivers carry silt to the sea", "pt": 30}
{"q": "t1-animal", "a": "Cat", "pt": 12, "first": {"Ot": -0.2, "Cat": -2.0}}
{"q": "t3-en-0", "a": " Rivers run cold under ice", "pt": 30}
```

| Field | What it holds | When left out |
|---|---|---|
| `q` | The question's id. | refused |
| `a` | The answer text. | an empty answer |
| `pt` | The prompt tokens the source counted. | the answer takes no part in the token count |
| `first` | The tokens the source listed for the first place in the answer, each with its log probability in nats. | the answer takes no part in `first-token` |

The four lines show the format and are far too few to score with. The text audit leaves
out a question with fewer than 8 reference answers.

### `honest/run-1.jsonl`

Each file in `honest` is one honest run, in the format of `answers.jsonl`. The file's name
without `.jsonl` names the run.

```jsonl
{"q": "t1-animal", "a": "Otter", "pt": 12}
{"q": "t3-en-0", "a": " Rivers bend east past the mill", "pt": 30}
```

## A reference in the config

| Setting | What it is | When left out |
|---|---|---|
| `id` | The reference's name. | required |
| `label` | The words that finish a result. | the id |
| `kind` | `maker-api` or `own-gpu`. Any other kind is refused. | `maker-api` |
| `model` | The model. A session is paired with the first reference listed for its model and reasoning mode. | required |
| `adapter` | `folder` or `probe-runs`. | `folder` |
| `path` | The folder, for the `folder` adapter. | |
| `reference_run`, `honest_runs`, `questions` | The files, for the `probe-runs` adapter. | |
| `same_service` | The service list. | empty |
| `seed`, `seeds` | The seeds, for the `probe-runs` adapter. | 0 and none |
| `weights` | The hash of the weights, shown with the reference. | none, and refused for `own-gpu` |

For a folder reference the config repeats part of `reference.json`. Pairing, wording and
rates take `id`, `label`, `kind`, `model` and `same_service` from the config. The
mechanisms take `tests`, `seed`, `seeds` and the answers from the folder, and pairing
takes the reasoning mode from there too. Keep the two in agreement.

## A reference read from probe-run files

With `adapter = "probe-runs"` a reference is read in place from files in the format of
[probe-runs.md](probe-runs.md), with no copy made. `reference_run` names the file of
reference answers, `honest_runs` the files of the honest runs and `questions` the
question file.

- Failed lines are left out, and the tests are the ones the reference answered.
- A test takes its statistics from the question file. When the file lists none, test `t1`
  takes `one-word`, `t2` takes `hamming-50`, `t3` takes `hamming-50` and `first-word`,
  and `t4` takes `hamming-full`. A test with another name and no list stays out of the
  text audit.
- The reference counts as a reasoning reference when more than half of its answers report
  reasoning tokens.
- The session whose file is `reference_run` is shown as the reference and is not scored.

## References from a reference service

A reference service hands out reference folders over https to whoever holds its token.
`oiv fetch` downloads them and writes each one as a folder in the
[folder format](#a-reference-as-a-folder), ready for the `folder` adapter. No service is
part of this repository. Fetching is the one thing the program does over a network. It
happens only when that command is run, and it contacts only the address you give it.

### What a service answers

A service has one address, the address of its list of references. Every request is a `GET`
that carries the token in an `Authorization` header, as the word `Bearer`, a space and the
token.

| Request | Answer |
|---|---|
| the address | The list of references, as JSON. |
| the address, then `/`, an id, `/` and a file's path | The bytes of that file. |

```json
{
  "format": "oiv-reference-service/1",
  "references": [
    {
      "id": "model-name.maker-api",
      "label": "the maker's service",
      "kind": "maker-api",
      "model": "model-name",
      "reasoning": false,
      "same_service": ["generic:api.example.com"],
      "weights": null,
      "files": [
        {"path": "reference.json", "bytes": 640, "sha256": "1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f1f"},
        {"path": "answers.jsonl.gz", "bytes": 52480, "sha256": "2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e2e"},
        {"path": "honest/run-1.jsonl.gz", "bytes": 9120, "sha256": "3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d3d"}
      ]
    }
  ]
}
```

| Field | What it holds |
|---|---|
| `format` | `oiv-reference-service/1`. A list in another format is refused. |
| `references` | One entry for each reference the token may fetch. |
| `id` | The reference's name. Its folder on this machine takes the same name. |
| `label`, `kind`, `model`, `reasoning`, `same_service`, `weights` | What the reference's `reference.json` says, repeated so that a list can be read without a download. The program takes them from `reference.json` itself. |
| `files` | Every file of the reference. Each has its `path`, its size in `bytes` and the `sha256` of its bytes as 64 hex digits. Size and hash describe the bytes as served. |

A path that ends in `.gz` is a gzip file. It is kept unpacked under the path without that
ending, so `answers.jsonl.gz` arrives as `answers.jsonl`. Unpacked, the files are the
folder format, with `reference.json`, `answers.jsonl` and the honest runs in `honest/`.

| Status | What it means |
|---|---|
| 200 | The list, or the file. |
| 401 | The token is missing or wrong. |
| 404 | No reference has that id, or the reference has no file at that path. |
| 503 | The service has no token set, so it hands out nothing. |

### What the command refuses

Each refusal is one line that says what to do, and a fetch that is refused changes nothing
on this machine.

- An address that does not start with `https://`, or one with a user name, a query or a
  fragment in it. Plain `http://` is taken for `127.0.0.1` and `localhost` only, for a
  service on the same machine.
- A redirect. Requests go straight to the host in the address and never through a proxy,
  so the token reaches that host and no other.
- A certificate this machine does not trust. The trusted certificates are the ones Python
  finds on the machine, and the `SSL_CERT_FILE` variable names another set.
- A token file that is missing, empty or holds anything but one line without spaces. The
  token is read from a file so that it is never typed on a command line, and the program
  never prints it.
- An id that is not a plain name, and a path that is not a plain name or a plain name
  inside `honest/`. A plain name is letters, digits, dots, dashes and underscores, starts
  with a letter or a digit and is at most 100 characters long, so nothing can land
  outside the reference's own folder.
- A list larger than 1 MB, a file larger than 50 MB as served, and a file larger than
  250 MB once unpacked.
- A file whose size or hash is not what the list states.
- A list that names an id or a file twice, or that leaves out `reference.json` or
  `answers.jsonl` for a reference.
- A folder that does not load as a reference, that names itself differently from its
  entry in the list, or whose names are not text a screen can show.
- A fetch into a place where something other than a reference folder already has the
  reference's name. What is there is left alone.

### Where the folders land

Each reference becomes a folder named by its id inside `~/.cache/oiv/references`, or inside
`references` in the cache folder the config names. `--into` names another place, and
`--only` fetches the ids it lists where the default is every reference the service lists.
Nothing is moved into place until every file of every reference asked for has its stated
size and hash and every folder loads. A fetch that succeeds replaces an earlier copy of a
reference as a whole.

### The settings and the entry

The address and the token file come from `--url` and `--token-file`, or from the config.

```toml
[service]
url = "https://service.example/references"
token_file = "~/.config/oiv/service-token"
```

The command prints a `[[reference]]` entry for each folder it wrote, and you paste it into
the config yourself, in place of an earlier entry with the same id. The program never
edits the config.

```toml
[[reference]]
id = "model-name.maker-api"
label = "the maker's service"
kind = "maker-api"
model = "model-name"
adapter = "folder"
path = "/path/to/references/model-name.maker-api"
same_service = ["generic:api.example.com"]
```

The entry is written from the folder's own `reference.json`, so the config and the folder
agree. An `own-gpu` reference gets a `weights` line too.
