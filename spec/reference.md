# References

A reference is a set of responses from a source you trust, for one model. It also holds honest
runs of the same source. OIV measures every session against a reference. A result says only
what its reference can support.

## Kinds

| Kind | What the responses are | What a result can say |
|---|---|---|
| `maker-api` | Responses from the maker's own service. | How close a host's responses come to that service. It cannot show which weights a host runs. A host can differ through the software around the same weights. |
| `trusted-host` | Responses from a host that whoever built the reference trusts. | How close a host's responses come to that host's. It cannot show which weights either host runs. |
| `own-gpu` | Responses from weights that run on a machine the reference's builder controls. The responses name the weights by their hash. | How close a host's responses come to what those weights give. It cannot speak for other weights, or for prompts unlike the ones the reference holds. |

A reference of kind `own-gpu` must name the hash of its weights as `weights`. OIV refuses it
without one. OIV refuses a reference of any other kind. Both rules hold for a reference
folder and for a `[[reference]]` entry in the config, whichever adapter reads it.

The studio saves a reference it builds as a folder in `references` in its data folder. It
gives the kind `trusted-host` when the responses came from a router host, a server you named
or a past session.

## Honest runs

An honest run is a second, separate sample of responses from the reference's own source. You
collect it the way you collect a session. Two samples from one source differ by chance, and
honest runs show by how much.

- The text audit places a session's responses among the reference's own responses and needs no
  honest run for that. An honest run with 30 responses to a prompt or more, in the median,
  forms a scale of its own. The pointer stands where the highest
  scale does ([evidence.md](evidence.md)).
- The `first-token` note sets its mark at 3 times the largest distance an honest sample
  shows.
- The older reading behind `oiv replay` measures a session's distance in units of the spread
  of the honest runs. It cuts each run to the number of responses per prompt the session
  has. It uses the runs when two or more remain after OIV takes out the session itself.
  Otherwise it uses samples drawn from the reference itself ([reading.md](reading.md)).

OIV scores a session that is one of a reference's honest runs like any other session. It
leaves that session out of its own baseline. OIV does not score a session that is the
reference's own run. OIV knows a run by its responses. Two sessions make one run when they hold
the same prompts and responses in the same order. The file's place and name do not matter.

## The service list

`same_service` lists the providers known to be the reference's own source. Write each one the
way sessions report it in `prov`. A session whose provider is in the list stands on the
reference's side when OIV counts rates. Every other session scored against the reference
stands on the other side. Readings weigh 0 dB until both sides hold sessions.

## Seeds

`seed` fixes how a mechanism splits the reference's responses in halves. The same session then
gets the same reading on every run. `seeds` gives a mechanism a seed of its own under the
mechanism's name. The `text-audit` and `first-token` mechanisms each read their own entry and
fall back on `seed`. The `token-count` mechanism splits nothing and reads no seed.

## A reference as a folder

A reference with `adapter = "folder"` in the config comes as a folder, and the config's `path`
names it. It needs `reference.json` and `answers.jsonl`. `honest/`, `questions.json` and
`altered/` are optional, and a folder without them is a whole reference. The names of files and
fields keep older words. In them `answers` means responses and `questions` means prompts.

```text
other-model.own-gpu/
  reference.json
  answers.jsonl
  honest/
    run-1.jsonl
  questions.json
  altered/
    smaller-model--other-model-small.jsonl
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
| `format` | `oiv-reference/1`. OIV writes it when it saves a reference. The loader does not read it yet. | nothing changes |
| `id` | The reference's name, as text. | refused |
| `label` | The words that finish a result, as in "Matches the published weights". | the id |
| `kind` | `maker-api`, `trusted-host` or `own-gpu`. | refused |
| `model` | The model the responses came from, as text. | refused |
| `weights` | The hash of the weights that ran, as text. | refused for `own-gpu` |
| `seed` | A whole number. | 0 |
| `seeds` | A seed per mechanism name, each a whole number. | none |
| `reasoning` | `true` when the responses came with reasoning on, and `false` when not. | `false` |
| `same_service` | The service list, as a list of text. | empty |
| `source` | Facts about where the responses came from, in a table of any shape. | empty |
| `tests` | For each test, a table of request settings, each a number. Under `statistics` it lists the statistics the text audit uses for the test. | refused |

A prompt belongs to the test its id starts with. `t1-fruit` belongs to test `t1`.

| Statistic | What it compares |
|---|---|
| `one-word` | The first word of each response, without case and without punctuation or symbols at its edges, as a distribution over words. |
| `first-word` | The first word of each response, lowercased and cut at 24 characters, as a distribution over words. |
| `hamming-50` | The first 50 characters of each response, place by place. |
| `hamming-full` | The first 1000 characters of each response, place by place. |

OIV holds a folder to these shapes when it loads it, and every line of its response files too.
It refuses a file that breaks one. The refusal names the file and the field, and the line
too for a response file. `statistics` may name the four statistics of this table and no
other. `null` counts as left out for `weights` and for a request setting. A whole number may
carry a point, as `12.0`.

### `answers.jsonl`

One line per response, in the order the responses arrived.

```jsonl
{"q": "t1-fruit", "a": "Pear", "pt": 12, "first": {"Pe": -0.1, "Apple": -2.5}}
{"q": "t3-rivers", "a": " Rivers carry silt to the sea", "pt": 30}
{"q": "t1-fruit", "a": "Apple", "pt": 12, "first": {"Pe": -0.2, "Apple": -2.0}}
{"q": "t3-rivers", "a": " Rivers run cold under ice", "pt": 30}
```

| Field | What it holds | When left out |
|---|---|---|
| `q` | The prompt's id, as text. | refused |
| `a` | The response text. | an empty response |
| `pt` | The prompt tokens the source counted, a whole number. | the response takes no part in the token count |
| `first` | The tokens the source listed for the first place in the response, each with its log probability in nats. | the response takes no part in `first-token` |

Each line is one JSON object. OIV skips blank lines. `null` counts as left out for `a`,
`pt` and `first`. A log probability must be a number, and OIV refuses `NaN` and `Infinity`.

The four lines show the format and are far too few to score with. The text audit leaves out a
prompt with fewer than 8 reference responses.

### `honest/run-1.jsonl`

Each file in `honest` holds one honest run, in the format of `answers.jsonl`. The file's
name without `.jsonl` names the run.

```jsonl
{"q": "t1-fruit", "a": "Pear", "pt": 12}
{"q": "t3-rivers", "a": " Rivers bend east past the mill", "pt": 30}
```

### `questions.json`

The text and the settings of each prompt, in the format of a
[prompt file](probe-runs.md#the-prompt-file). The studio needs it to send a host the same
prompts. It uses them for a session with no responses to them and for live calls. The file is
optional. A reference without it still measures a session that holds such responses.

```json
{
  "name": "fruit and rivers",
  "tests": {
    "t1": {
      "temperature": 1.0,
      "max_tokens": 16,
      "statistics": ["one-word"],
      "questions": [
        {"id": "t1-fruit", "text": "Name one fruit. One word."}
      ]
    },
    "t3": {
      "temperature": 1.0,
      "max_tokens": 20,
      "statistics": ["hamming-50", "first-word"],
      "questions": [
        {"id": "t3-rivers", "text": "Continue this paragraph about rivers."}
      ]
    }
  }
}
```

| Field | What it holds | When left out |
|---|---|---|
| `name` | The name of the set of prompts, as text. | the file's name without `.json` |
| `tests` | For each test, its request settings, its `statistics` and its `questions`. | refused |
| `temperature`, `max_tokens` | The settings the test sends each prompt with, each a number. | refused |
| `statistics` | The statistics of the test, as in `reference.json`. | the ones that go with the test's name, or none |
| `questions` | The `id` and the `text` of each prompt. The id matches the `q` of its responses. | refused |

A host that knows the prompts beforehand could prepare for them. Keep the file from the
hosts you mean to ask.

### `altered/smaller-model--other-model-small.jsonl`

Each file in `altered` holds one run of a known change of the model, in the format of the
honest runs. These are the attacks a reference comes with. The studio's Attack page offers
them. They show which changes a mechanism can tell from the model itself. The folder is
optional.

```jsonl
{"q": "t1-fruit", "a": "Banana", "pt": 12}
{"q": "t3-rivers", "a": " A river is a long body of water", "pt": 30}
```

The file's name starts with the kind of the change and two hyphens. What follows, without
`.jsonl`, names the change.

| Kind | What responded in place of the model |
|---|---|
| `smaller-model` | A smaller model under this model's name. |
| `4-bit` | The same weights, rounded to 4 bits. |
| `8-bit` | The same weights, rounded to 8 bits. |
| `fine-tune` | The weights after more training. |
| `hidden-prompt` | The model with instructions added that whoever asks does not see. |
| `reasoning-on` | The model with reasoning on, where the reference has it off. |
| `honest-elsewhere` | The model itself on other serving software. This is no attack. |

A run of the kind `honest-elsewhere` is honest. The text audit reads it as an honest setup
when it holds 30 responses to a prompt or more, in the median. Responses that match it match
([evidence.md](evidence.md)). The Attack page does not offer it. No mechanism reads the
other kinds, so they change no result.

You may keep a change of another kind under a word of its own. OIV refuses a file whose name
does not start with a kind and two hyphens.

## A reference in the config

| Setting | What it is | When left out |
|---|---|---|
| `id` | The reference's name. | required |
| `label` | The words that finish a result. | the folder's label, or the id for `probe-runs` |
| `kind` | `maker-api`, `trusted-host` or `own-gpu`. OIV refuses any other kind. | the folder's kind, or `maker-api` for `probe-runs` |
| `model` | The model. OIV pairs a session with the first reference listed for its model and reasoning mode. | required |
| `adapter` | `folder` or `probe-runs`. | `folder` |
| `path` | The folder, for the `folder` adapter. | required for `folder` |
| `reference_run` | The file of reference responses, for the `probe-runs` adapter. | required for `probe-runs` |
| `honest_runs` | The files of the honest runs, for the `probe-runs` adapter. | no honest runs |
| `questions` | The prompt file, for the `probe-runs` adapter. | each test takes the statistics that go with its name |
| `same_service` | The service list. | the folder's list, or empty for `probe-runs` |
| `seed`, `seeds` | The seeds, for the `probe-runs` adapter. | 0 and none |
| `weights` | The hash of the weights, shown with the reference. | the folder's hash, or none for `probe-runs`, where `own-gpu` needs it |

A folder says what its responses are. For a folder reference, `kind`, `weights` and `model`
come from the folder's `reference.json`. OIV refuses an entry that gives another value for
one of them, because the kind decides the words a result may use. OIV compares model names
without a maker's prefix and without regard to case. `label` and `same_service` are yours to
set. Each comes from the folder when the entry leaves it out. The mechanisms take `tests`,
`seed`, `seeds` and the responses from the folder. Pairing takes the reasoning mode from there
too. OIV keeps the reference's results under the entry's `id`.

When it reads the config, OIV refuses an entry with a setting not in this table. It also
refuses a value of the wrong type. This holds for every section.

## A reference read from probe-run files

With `adapter = "probe-runs"`, OIV reads a reference in place from files in the format of
[probe-runs.md](probe-runs.md). It makes no copy. `reference_run` names the file of reference
responses, `honest_runs` the files of the honest runs and `questions` the prompt file.

- A file that one of these three settings names has to exist. OIV refuses the reference
  otherwise, since silently leaving out a file would change what OIV holds a session against.
- OIV leaves out failed lines. The tests are the ones the reference holds responses to.
- A test takes its statistics from the prompt file. When the file lists none, test `t1`
  takes `one-word`, `t2` takes `hamming-50`, `t3` takes `hamming-50` and `first-word`,
  and `t4` takes `hamming-full`. A test with another name and no list stays out of the
  text audit.
- The reference counts as a reasoning reference when more than half of its responses report
  reasoning tokens.
- OIV shows the session that holds the responses of `reference_run`, in the same order, as the
  reference. It does not score that session.

## References from a reference service

A reference service hands out reference folders over https to whoever holds its token.
`oiv fetch` downloads them and writes each one as a folder in the
[folder format](#a-reference-as-a-folder), ready for the `folder` adapter. No service
belongs to this repository. The command contacts only the address you give it. The studio
fetches the same way from a trusted source you add on its Verification mechanisms page.

### What a service responds

A service has one address. The list of references lives there. OIV sends every request as a
`GET`. It carries the token in an `Authorization` header, as the word `Bearer`, a space and
the token. The program names itself in a `User-Agent` header, as `oiv`.

| Request | Response |
|---|---|
| the address | The list of references, as JSON. |
| the address, then `/`, an id, `/` and a file's path | The bytes of that file. |

OIV asks for the list at the address exactly as you give it. An address that ends in `/`
keeps it. OIV asks for a file one `/` under the address and never doubles a closing `/`.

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
| `format` | `oiv-reference-service/1`. OIV refuses a list in another format. |
| `references` | One entry for each reference the token may fetch. |
| `id` | The reference's name. Its folder on this machine takes the same name. |
| `label`, `kind`, `model`, `reasoning`, `same_service`, `weights` | They repeat what the reference's `reference.json` says, so you can read a list without a download. The program takes the values from `reference.json` itself. |
| `files` | Every file of the reference. Each has its `path`, its size in `bytes` and the `sha256` of its bytes as 64 hex digits. Size and hash describe the bytes as served. |

A reference holds `reference.json`, `answers.jsonl` and the honest runs. The honest runs
are files in `honest/` with a plain name that ends in `.jsonl`. The list names each file as
it is, or as a gzip file with `.gz` after its name. OIV keeps a gzip file unpacked under the
name without that ending, so `answers.jsonl.gz` arrives as `answers.jsonl`. Unpacked, the
files make the folder format. A service hands out neither `questions.json` nor altered runs.
OIV refuses a list that names one.

| Status | What it means |
|---|---|
| 200 | The list, or the file. |
| 401 | The service finds no token, or a wrong one. |
| 403 | The token may not fetch the list or that file. |
| 404 | No reference has that id, or the reference has no file at that path. |
| 503 | The service has no token set, so it hands out nothing. |

When a file causes the failure, the command names the file. For a status not in this table
and not a redirect, the command says to try again later.

### What the command refuses

The command refuses each case in one line that says what to do. A fetch that fails or that
you stop from the keyboard leaves every reference folder as it was. Folders it had already
moved into place give way to the earlier copies again. The command removes folders the fetch
made. Where it cannot put an earlier copy back, the refusal says where it keeps the copy.

- An address that does not start with `https://`. Plain `http://` works for `127.0.0.1` and
  `localhost` only, for a service on the same machine.
- An address with a user name, a query or a fragment, or with a character outside visible
  ASCII.
- A redirect. Requests go straight to the host in the address and never through a proxy.
  The token reaches that host and no other.
- A certificate this machine does not trust. Python finds the trusted certificates on the
  machine. The `SSL_CERT_FILE` variable names another set. The refusal names that variable
  only where another set can help. It leaves the variable out for a certificate meant for
  another name, out of date or signed by no authority.
- A token file with no token, or with anything but one token. One token means one line of
  at most 4,096 characters of visible ASCII with no spaces. The program reads the token from
  a file, so you never type it on a command line. The program never prints it. Where a
  service sends the token back, the refusal shows `[token]` in its place.
- A list or a `reference.json` with the token in one of its names. A name goes into requests
  and onto the screen.
- A service that responds too slowly. The command waits 30 s to connect and 30 s for each
  piece of a response. One request gets 120 s. One fetch gets 900 s in all.
- A list with no references in it, and an id given to `--only` that the list does not
  have.
- An id that fails the plain-name rule. A plain name holds letters, digits, dots, dashes and
  underscores. It starts with a letter or a digit and has at most 100 characters. This keeps
  every file inside the reference's own folder.
- A path other than `reference.json`, `answers.jsonl` and a plain name that ends in `.jsonl`
  inside `honest/`. Each may carry `.gz` after it. OIV matches these names letter for
  letter, so it refuses `Reference.json`.
- A list larger than 1 MB. A file larger than 50 MB as served. A file larger than 250 MB
  once unpacked.
- A reference that lists more than 64 honest runs. A fetch whose files come to more than
  1 GB in all, as the list states them or once unpacked. `--only` fetches fewer references
  at a time.
- A fetch that needs more room than the place for the folders has free, going by the sizes
  the list states. The refusal says how much it needs and how much is free.
- A file whose size or hash differs from the list.
- A list that names an id or a file twice, or that leaves out `reference.json` or
  `answers.jsonl` for a reference. Two names that differ only in the case of their letters
  count as one, because some file systems keep them as one.
- A folder that does not load as a reference. A folder that names itself differently from
  its entry in the list. A folder with names that a screen cannot show as text.
  Loading holds the folder to the shapes of the [folder format](#a-reference-as-a-folder).
  A folder that OIV fetched therefore replays.
- A fetch into a place where something other than a reference folder already has the
  reference's name. OIV leaves what stands there alone.
- A place OIV cannot write to. The refusal gives what the system reported and the advice
  that fits. It says to free some space only when the disk is full.

### Where the folders land

Each reference becomes a folder named by its id inside `~/.cache/oiv/references`, or inside
`references` in the cache folder the config names. `--into` names another place. `--only`
fetches the ids it lists. The default fetches every reference the service lists. OIV moves
nothing into place until every file you asked for has its stated size and hash. Every
folder must load too. A fetch that succeeds replaces an earlier copy of a reference
as a whole.

Every folder the command makes belongs to your account alone, with mode 0700. That holds for
the cache folder too when a fetch first needs it.

While it works, a fetch keeps its files beside the references, in a folder named
`.fetching-` and a few more characters. It removes that folder when it ends. A fetch that
dies leaves the folder behind. The next fetch into the same place removes it once nothing
has written to it for 900 s. No fetch runs that long. The next fetch first puts back an
earlier copy that the dead fetch moved aside, when nothing else has taken that place. OIV never
removes a folder in which a fetch said it kept an earlier copy.

### The settings and the entry

The address and the token file come from `--url` and `--token-file`, or from the config.

```toml
[service]
url = "https://service.example/references"
token_file = "~/.config/oiv/service-token"
```

The command warns in one line about a token file that other accounts on the machine can
read. The line carries the `chmod 600` that keeps the file to your account. The fetch goes
on. No flag takes the token itself. The command refuses a word it does not know, without
repeating it, since it may be a token.

The command prints a `[[reference]]` entry for each folder it wrote. Paste it into the
config yourself, in place of an earlier entry with the same id. The program never edits the
config.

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

The command writes the entry from the folder's own `reference.json`, so the config and the
folder agree. An `own-gpu` reference gets a `weights` line too. Where a screen cannot show a
character of the entry, the command writes it the way TOML escapes it, as in `\u00e9`. The
entry pastes to the same values.

The command also reads the entry the config already has for a folder it fetched.

- An entry that agrees with the folder in everything it states needs no change. The command
  says so.
- An entry whose `kind`, `weights` or `model` differs from the folder's needs replacing. The
  next replay would refuse the config, so the command prints the entry to put in its place.
- An entry that differs only in `label` or `same_service` stays, since the config keeps its
  own there. The command says that the folder's value changed. It prints the entry as the
  folder has it.

When a fetch replaces an earlier copy made with the other reasoning mode, the command says
so in one line. OIV pairs sessions by model and reasoning mode.
