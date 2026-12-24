# References

A reference is a set of answers from a source you trust, for one model, plus honest runs of
the same source. Every reading measures a session against a reference, and a result says
only what its reference can support.

## Kinds

| Kind | What the answers are | What a result can say |
|---|---|---|
| `maker-api` | Answers from the maker's own service. | How close a host's answers are to that service. It cannot show which weights a host runs, because a host can differ through the software around the same weights. |
| `trusted-host` | Answers from a host that whoever built the reference trusts. | How close a host's answers are to that host's. It cannot show which weights either of the two runs. |
| `own-gpu` | Answers from weights run on a machine the reference's builder controls, named by their hash. | How close a host's answers are to what those weights answer. It cannot speak for other weights, or for prompts unlike the ones it holds. |

A reference of kind `own-gpu` has to name the hash of the weights it ran, as `weights`,
and is refused without one. A reference of any other kind than these three is refused. Both
hold for a reference folder and for a `[[reference]]` entry in the config, whichever
adapter reads it.

A reference built in the studio is of kind `trusted-host` when its answers came from a host on
a router, from a server you named or from a past session. It is kept as a folder in
`references` in the studio's data folder.

## Honest runs

An honest run is a second, separate sample of answers from the reference's own source,
collected the way a session is. Two samples from one source differ by chance, and honest
runs show by how much.

- The text audit places a session's answers among the reference's own answers and needs no
  honest run for that. An honest run that holds 30 answers to a question or more, in the
  median, is a scale of its own beside the reference's, and the pointer stands where the
  highest scale does ([evidence.md](evidence.md)).
- The `first-token` note sets its mark at 3 times the largest distance an honest sample
  shows.
- The older reading behind `oiv replay` measures a session's distance in units of the spread
  of the honest runs, each cut to the number of answers per question the session has. It
  uses them when two or more are left after the session itself is taken out, and samples
  drawn from the reference itself otherwise ([reading.md](reading.md)).

A session that is one of a reference's honest runs is scored like any other session and
is left out of its own baseline. A session that is the reference's own run is not scored.
A session is known as a run by its answers. The two are one run when they hold the same
questions and answers in the same order, wherever the file sits and whatever it is named.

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
config's `path` names the folder. Two more parts are optional, `questions.json` and
`altered/`, and a folder without them is a whole reference.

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
| `format` | `oiv-reference/1`. It is written when a reference is saved, and the loader does not read it yet. | nothing changes |
| `id` | The reference's name, as text. | refused |
| `label` | The words that finish a result, as in "Matches the published weights". | the id |
| `kind` | `maker-api`, `trusted-host` or `own-gpu`. | refused |
| `model` | The model the answers came from, as text. | refused |
| `weights` | The hash of the weights that ran, as text. | refused for `own-gpu` |
| `seed` | A whole number. | 0 |
| `seeds` | A seed per mechanism name, each a whole number. | none |
| `reasoning` | `true` when the answers were collected with reasoning on, and `false` when not. | `false` |
| `same_service` | The service list, as a list of text. | empty |
| `source` | Facts about where the answers came from, in a table that is free in form. | empty |
| `tests` | For each test a table with its request settings, each a number, and under `statistics` the list of the statistics the text audit uses for it. | refused |

A question belongs to the test its id starts with, so `t1-fruit` is a question of test `t1`.

| Statistic | What it compares |
|---|---|
| `one-word` | The first word of each answer, without case and without punctuation or symbols at its edges, as a distribution over words. |
| `first-word` | The first word of each answer, lowercased and cut at 24 characters, as a distribution over words. |
| `hamming-50` | The first 50 characters of each answer, place by place. |
| `hamming-full` | The first 1000 characters of each answer, place by place. |

A folder is held to these shapes when it is loaded, and so is every line of its answer
files. A file that breaks one is refused in a sentence that names the file and the field,
and for an answer file the line too. `statistics` may name the four statistics of this
table and no other. `null` counts as left out for `weights` and for a request setting, and
a whole number may be written with a point, as `12.0`.

### `answers.jsonl`

One line per answer, in the order the answers arrived.

```jsonl
{"q": "t1-fruit", "a": "Pear", "pt": 12, "first": {"Pe": -0.1, "Apple": -2.5}}
{"q": "t3-rivers", "a": " Rivers carry silt to the sea", "pt": 30}
{"q": "t1-fruit", "a": "Apple", "pt": 12, "first": {"Pe": -0.2, "Apple": -2.0}}
{"q": "t3-rivers", "a": " Rivers run cold under ice", "pt": 30}
```

| Field | What it holds | When left out |
|---|---|---|
| `q` | The question's id, as text. | refused |
| `a` | The answer text. | an empty answer |
| `pt` | The prompt tokens the source counted, a whole number. | the answer takes no part in the token count |
| `first` | The tokens the source listed for the first place in the answer, each with its log probability in nats. | the answer takes no part in `first-token` |

Each line is one JSON object, and blank lines are skipped. `null` counts as left out for
`a`, `pt` and `first`. A log probability is a number, which `NaN` and `Infinity` are not.

The four lines show the format and are far too few to score with. The text audit leaves
out a question with fewer than 8 reference answers.

### `honest/run-1.jsonl`

Each file in `honest` is one honest run, in the format of `answers.jsonl`. The file's name
without `.jsonl` names the run.

```jsonl
{"q": "t1-fruit", "a": "Pear", "pt": 12}
{"q": "t3-rivers", "a": " Rivers bend east past the mill", "pt": 30}
```

### `questions.json`

The text and the settings of each question, in the format of a
[question file](probe-runs.md#the-question-file). The studio needs it to ask a host the same
questions, for a session that holds no answers to them and for live calls. The file is
optional, and a reference without it still measures a session that holds such answers.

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
| `name` | What the set of questions is called, as text. | the file's name without `.json` |
| `tests` | For each test its request settings, its `statistics` and its `questions`. | refused |
| `temperature`, `max_tokens` | The settings each question of the test is asked with, each a number. | refused |
| `statistics` | The statistics of the test, as in `reference.json`. | the ones that go with the test's name, or none |
| `questions` | The `id` and the `text` of each question, where the id is the `q` of its answers. | refused |

A host that knows the questions beforehand could prepare for them, so keep the file from
the hosts you mean to ask.

### `altered/smaller-model--other-model-small.jsonl`

Each file in `altered` is one run of a known change of the model, in the format of the
honest runs. These are the attacks a reference comes with. The studio's Attack page offers
them, and they show which changes a mechanism can tell from the model itself. The folder is
optional.

```jsonl
{"q": "t1-fruit", "a": "Banana", "pt": 12}
{"q": "t3-rivers", "a": " A river is a long body of water", "pt": 30}
```

The file's name starts with the kind of the change and two hyphens. What follows, without
`.jsonl`, names the change.

| Kind | What answered in place of the model |
|---|---|
| `smaller-model` | A smaller model under this model's name. |
| `4-bit` | The same weights, rounded to 4 bits. |
| `8-bit` | The same weights, rounded to 8 bits. |
| `fine-tune` | The weights after more training. |
| `hidden-prompt` | The model with instructions added that whoever asks does not see. |
| `reasoning-on` | The model with reasoning on, where the reference has it off. |
| `honest-elsewhere` | The model itself on other serving software, which is no attack. |

A run of the kind `honest-elsewhere` is honest, so the text audit reads it as an honest setup
when it holds 30 answers to a question or more, in the median. Answers that match it match
([evidence.md](evidence.md)), and the Attack page does not offer it. No mechanism reads the
other kinds, so they change no result.

A change of another kind may be kept under a word of its own. A file whose name does not
start with a kind and two hyphens is refused.

## A reference in the config

| Setting | What it is | When left out |
|---|---|---|
| `id` | The reference's name. | required |
| `label` | The words that finish a result. | the folder's label, or the id for `probe-runs` |
| `kind` | `maker-api`, `trusted-host` or `own-gpu`, and any other kind is refused. | the folder's kind, or `maker-api` for `probe-runs` |
| `model` | The model. A session is paired with the first reference listed for its model and reasoning mode. | required |
| `adapter` | `folder` or `probe-runs`. | `folder` |
| `path` | The folder, for the `folder` adapter. | required for `folder` |
| `reference_run` | The file of reference answers, for the `probe-runs` adapter. | required for `probe-runs` |
| `honest_runs` | The files of the honest runs, for the `probe-runs` adapter. | no honest runs |
| `questions` | The question file, for the `probe-runs` adapter. | each test takes the statistics that go with its name |
| `same_service` | The service list. | the folder's list, or empty for `probe-runs` |
| `seed`, `seeds` | The seeds, for the `probe-runs` adapter. | 0 and none |
| `weights` | The hash of the weights, shown with the reference. | the folder's hash, or none for `probe-runs`, where it is refused for `own-gpu` |

A folder says what its answers are. For a folder reference `kind`, `weights` and `model`
come from the folder's `reference.json`, and an entry that gives another value for one of
them is refused, because the words a result may use follow from the kind. Model names are
compared without a maker's prefix and without regard to case. `label` and `same_service`
are yours to set, and each comes from the folder when the entry leaves it out. The
mechanisms take `tests`, `seed`, `seeds` and the answers from the folder, and pairing
takes the reasoning mode from there too. The entry's `id` is the name the program keeps
the reference's results under.

An entry with a setting that is not in this table, or with a value of the wrong kind, is
refused when the config is read. That holds for every section of the config.

## A reference read from probe-run files

With `adapter = "probe-runs"` a reference is read in place from files in the format of
[probe-runs.md](probe-runs.md), with no copy made. `reference_run` names the file of
reference answers, `honest_runs` the files of the honest runs and `questions` the
question file.

- A file that one of these three settings names has to exist. The reference is refused
  otherwise, since a file left out in silence would change what a session is held against.
- Failed lines are left out, and the tests are the ones the reference answered.
- A test takes its statistics from the question file. When the file lists none, test `t1`
  takes `one-word`, `t2` takes `hamming-50`, `t3` takes `hamming-50` and `first-word`,
  and `t4` takes `hamming-full`. A test with another name and no list stays out of the
  text audit.
- The reference counts as a reasoning reference when more than half of its answers report
  reasoning tokens.
- The session that holds the answers of `reference_run`, in the same order, is shown as
  the reference and is not scored.

## References from a reference service

A reference service hands out reference folders over https to whoever holds its token.
`oiv fetch` downloads them and writes each one as a folder in the
[folder format](#a-reference-as-a-folder), ready for the `folder` adapter. No service is
part of this repository. The command contacts only the address you give it. The studio
fetches in the same way from a trusted source you add on its Verification mechanisms page.

### What a service answers

A service has one address, the address of its list of references. Every request is a `GET`
that carries the token in an `Authorization` header, as the word `Bearer`, a space and the
token. The program names itself in a `User-Agent` header, as `oiv`.

| Request | Answer |
|---|---|
| the address | The list of references, as JSON. |
| the address, then `/`, an id, `/` and a file's path | The bytes of that file. |

The list is asked for at the address exactly as you give it, so an address that ends in `/`
is asked for with it. A file is asked for one `/` under the address, and a closing `/` of
the address is not doubled.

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
| `format` | `oiv-reference-service/1`, and a list in another format is refused. |
| `references` | One entry for each reference the token may fetch. |
| `id` | The reference's name. Its folder on this machine takes the same name. |
| `label`, `kind`, `model`, `reasoning`, `same_service`, `weights` | What the reference's `reference.json` says, repeated so that a list can be read without a download. The program takes them from `reference.json` itself. |
| `files` | Every file of the reference. Each has its `path`, its size in `bytes` and the `sha256` of its bytes as 64 hex digits. Size and hash describe the bytes as served. |

The files of a reference are `reference.json`, `answers.jsonl` and the honest runs, which
are files in `honest/` with a plain name that ends in `.jsonl`. Each is listed as it is, or
as a gzip file with `.gz` after its name. A gzip file is kept unpacked under the name
without that ending, so `answers.jsonl.gz` arrives as `answers.jsonl`. Unpacked, the files
are the folder format. A service hands out neither `questions.json` nor altered runs, and a
list that names one is refused.

| Status | What it means |
|---|---|
| 200 | The list, or the file. |
| 401 | The token is missing or wrong. |
| 403 | The token is not one that may fetch the list, or that file. |
| 404 | No reference has that id, or the reference has no file at that path. |
| 503 | The service has no token set, so it hands out nothing. |

When a file is the trouble, the command names the file. For a status that is not in this
table and is not a redirect, it says to try again later.

### What the command refuses

Each refusal is one line that says what to do. A fetch that is refused, that fails or that
is stopped from the keyboard leaves every reference folder as it was. Folders it had
already moved into place give way to the earlier copies again, and folders it made are
removed. Where an earlier copy cannot be put back, the refusal says where it is kept.

- An address that does not start with `https://`, or one with a user name, a query or a
  fragment in it, or with a character that is not visible ASCII. Plain `http://` is taken
  for `127.0.0.1` and `localhost` only, for a service on the same machine.
- A redirect. Requests go straight to the host in the address and never through a proxy,
  so the token reaches that host and no other.
- A certificate this machine does not trust. The trusted certificates are the ones Python
  finds on the machine, and the `SSL_CERT_FILE` variable names another set. The refusal
  names that variable only where another set can help, and not for a certificate that is
  for another name, out of date or signed by no authority.
- A token file that is missing, empty or holds anything but one token, which is one line
  of at most 4,096 characters of visible ASCII with no spaces. The token is read from a
  file so that it is never typed on a command line, and the program never prints it.
  Where a service sends the token back, the refusal shows `[token]` in its place. A list
  or a `reference.json` with the token in one of its names is refused, since a name goes
  into requests and onto the screen.
- A service that is too slow. The command waits 30 s to connect and 30 s for each piece of
  an answer. One request gets 120 s, and one fetch gets 900 s in all.
- A list with no references in it, and an id given to `--only` that the list does not
  have.
- An id that is not a plain name. A plain name is letters, digits, dots, dashes and
  underscores, starts with a letter or a digit and is at most 100 characters long, so
  nothing can land outside the reference's own folder.
- A file a service does not hand out, which is any path other than `reference.json`,
  `answers.jsonl` and a plain name that ends in `.jsonl` inside `honest/`, each as it is or
  with `.gz` after it. The names are spelled in exactly these letters, so `Reference.json` is
  refused.
- A list larger than 1 MB, a file larger than 50 MB as served, and a file larger than
  250 MB once unpacked.
- A reference that lists more than 64 honest runs, and a fetch whose files come to more
  than 1 GB in all, as the list states them or once unpacked. `--only` fetches fewer
  references at a time.
- A fetch whose files, as the list states them, need more room than is free where the
  folders go. The refusal says how much is needed and how much is free.
- A file whose size or hash is not what the list states.
- A list that names an id or a file twice, or that leaves out `reference.json` or
  `answers.jsonl` for a reference. Two names that differ only in the case of their letters
  count as one, because some file systems keep them as one.
- A folder that does not load as a reference, that names itself differently from its
  entry in the list, or whose names are not text a screen can show. Loading holds the
  folder to the shapes of the [folder format](#a-reference-as-a-folder), so a folder that
  was fetched is one that replays.
- A fetch into a place where something other than a reference folder already has the
  reference's name, and what is there is left alone.
- A place that cannot be written to. The refusal gives what the system reported and the
  advice that fits it, which is to free some space only when the disk is full.

### Where the folders land

Each reference becomes a folder named by its id inside `~/.cache/oiv/references`, or inside
`references` in the cache folder the config names. `--into` names another place, and
`--only` fetches the ids it lists where the default is every reference the service lists.
Nothing is moved into place until every file of every reference asked for has its stated
size and hash and every folder loads. A fetch that succeeds replaces an earlier copy of a
reference as a whole.

Every folder the command makes is for your account alone, with mode 0700. That holds for
the cache folder too when a fetch is the first to need it.

While it works, a fetch keeps its files beside the references, in a folder named
`.fetching-` and a few more characters, and removes it when it ends. A fetch that is
killed leaves that folder behind. The next fetch into the same place removes it once
nothing has been written to it for 900 s, which is longer than a fetch may run. An earlier
copy that the killed fetch had moved aside goes back to its place first, when nothing else
has taken that place. A folder in which a fetch said it kept an earlier copy is never
removed.

### The settings and the entry

The address and the token file come from `--url` and `--token-file`, or from the config.

```toml
[service]
url = "https://service.example/references"
token_file = "~/.config/oiv/service-token"
```

A token file that other accounts on the machine can read gets one line of warning, with
the `chmod 600` that keeps it to your account, and the fetch goes on. No flag takes the
token itself. A word the command does not know is refused without being repeated, since it
may be a token.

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
agree. An `own-gpu` reference gets a `weights` line too. On a screen that cannot show a
character of the entry, the character is written the way TOML escapes it, as in `\u00e9`,
and the entry pastes to the same values.

The command also reads the entry the config already has for a folder it fetched.

- An entry that agrees with the folder in everything it states needs no change, and the
  command says so.
- An entry whose `kind`, `weights` or `model` is not the folder's has to be replaced. The
  next replay would refuse the config, so the command prints the entry to put in its
  place.
- An entry that differs only in `label` or `same_service` stays, since the config keeps
  its own there. The command says that the folder's value changed and prints the entry as
  the folder has it.

When a fetch replaces an earlier copy that was collected with the other reasoning mode,
the command says so in one line, because sessions are paired by model and reasoning mode.
