# Probe-run files

A probe-run file holds one session. Each line is a JSON object for one prompt and what came
back for it, and the lines are in the order the answers arrived. The program reads these
files where they are and never copies them.

## Where files live

A source in the config names a folder of run files. A file sits either one folder down,
where the folder's name becomes the session's tag, or directly in the folder with no tag.

```text
<runs>/<tag>/<route>.jsonl
<runs>/<route>.jsonl
```

The file's name without `.jsonl` is the session's route, a name for the way its requests
reached a host. When the source has a routes file, the name is a route key with `:`
written as `_` and `/` written as `-`, so the key `fp8:example/fp8` belongs to the file
`fp8_example-fp8.jsonl`.

## A source in the config

| Setting | What it is | When left out |
|---|---|---|
| `name` | The source's name. A session's id is made from this name and the file's place in the folder, so it stays the same from run to run. | required |
| `adapter` | What keeps the sessions. `probe-runs` is a folder of run files, as described here. `opencode` is the database in which OpenCode saves its conversations on this machine, which is read and never changed. `proofs` is a folder of answers that came with a proof ([proofs.md](proofs.md)). | `probe-runs` |
| `runs` | The folder of run files, or of answers with a proof. | required for `probe-runs` and `proofs` |
| `verifier` | The program that verifies a proof, for `proofs` ([proofs.md](proofs.md)). | required for `proofs` |
| `trusted` | A table of the fingerprints you trust, for `proofs`, under the names the verifier knows them by ([proofs.md](proofs.md)). A proof counts for the model only when it holds against them. | a proof that holds gets the result Can't tell |
| `toys` | `true` when the verifier may take a proof of a toy model, for `proofs`, which never counts. | `false` |
| `database` | The database, for `opencode`. | `~/.local/share/opencode/opencode.db`, where OpenCode puts it |
| `questions` | The question file, which gives each question its text and each test its request settings. | prompts have no text, only their question id |
| `routes` | The routes file, with details of each route. | sessions carry no route details |
| `proxy_db` | A local proxy's database, for what the proxy recorded about each response. | no proxy record is shown |
| `model` | The model the sessions asked for. | the model most answers reported |
| `via` | A router every session in the source went through, used when naming hosts. | a bare provider name is shown without a router |
| `settings` | Request settings per test, for a source whose settings differ from the question file. | the question file's settings |
| `platform` | The platform the studio lists the sessions under, which is `opencode`, `routstr` or `openrouter`. | the adapter `opencode` gives `opencode`, a `proxy_db` gives `routstr`, `via = "openrouter"` gives `openrouter`, and any other source has no platform |

The studio lists sessions by platform. A session without one shows under All platforms only.

An `opencode` source needs its name and nothing else. The settings `questions`, `routes`,
`proxy_db`, `model` and `settings` are about run files and change nothing there.

## A line

A line with a `status` of 200 is an answer. A line with any other status is a failed
prompt, which stays in the session and is never scored. A line that is not a JSON object
is passed over.

| Field | Type | What it holds |
|---|---|---|
| `ts` | number | When the prompt was sent, in seconds since 1970. |
| `t` | string | The test the question belongs to. |
| `q` | string | The question's id, which starts with its test and a hyphen, as in `t1-fruit`. |
| `status` | number | The HTTP status of the response. |
| `s` | number | Seconds the request took. |
| `a` | string | The answer text. |
| `fin` | string | The finish reason the host reported. |
| `pt` | number | The prompt tokens the host counted. |
| `ct` | number | The answer tokens the host counted. |
| `rt` | number | The reasoning tokens the host counted. |
| `msat` | number | The cost in millisats. |
| `cost` | number | The cost in dollars, for a source that is billed in dollars and has no `msat`. |
| `model` | string | The model the response reported. |
| `prov` | string | The provider the response reported. |
| `fp` | string or null | The system fingerprint the response reported. |
| `id` | string | The response id. |
| `r` | string | The reasoning text, when the host returned one. |
| `lp` | list | Token probabilities, when the host returned them. |
| `err` | string | The error text of a failed prompt. |

Of a failed line, `ts`, `t`, `q`, `status`, `s` and `err` are read. Every field of a line
is shown on its interaction in the studio, including fields this table does not know.

A field that holds another type of value than this table gives is not guessed at. That
goes for a `status` that is not a whole number, a `ts` that is not a count of seconds
since 1970 a calendar can show (a time in milliseconds is not), a `t` or `q` that is not
text, and an answer whose `a`, `model`, `prov`, `pt`, `ct`, `rt`, `msat`, `cost` or `lp`
holds the wrong type. The session is shown with every line and is not scored until the file is
mended. The program names the first such line and what was found there, for example
`pt holds text where a number is meant`, and says how many more lines there are. In
`oiv replay` the session's result then reads "This file could not be read". A
reference with such a line is refused, since every session is held against it.

Inside `lp`, an entry in another shape and a log probability that is not a finite number
are passed over, as a token the host did not list. Half of a two-part character in a
question or an answer is replaced by the replacement character, since such text can be
neither saved nor measured.

`lp` has one entry per answer token. An entry is the token the host chose, its log
probability in nats, and the list of tokens with log probabilities the host returned for
that place in the answer. The first entry's list is what the `first-token` mechanism reads.

### `runs/day1/wl_node_example.jsonl`

```jsonl
{"ts": 1800000000.0, "t": "t1", "q": "t1-fruit", "status": 200, "s": 1.5, "a": "Pear", "fin": "stop", "pt": 12, "ct": 3, "rt": 0, "msat": 40.0, "model": "vendor/model-name", "prov": "router:Example", "fp": null, "id": "resp-1", "lp": [["Pe", -0.1, [["Pe", -0.1], ["Apple", -2.5]]], ["ter", -0.2, [["ter", -0.2]]]]}
{"ts": 1800000002.0, "t": "t1", "q": "t1-fruit", "status": 429, "s": 0.4, "err": "upstream said no"}
{"ts": 1800000004.0, "t": "t3", "q": "t3-rivers", "status": 200, "s": 2.1, "a": " Rivers carry silt to the sea", "fin": "length", "pt": 30, "ct": 20, "rt": 7, "msat": 55.0, "model": "vendor/model-name", "prov": "router:Example", "fp": null, "id": "resp-2", "r": "The paragraph is about rivers."}
```

## What is worked out from a file

- The session takes the name of the provider most of its answers reported. A `prov` of
  `router:Name` reads "Name via Router", `generic:host` reads as that host, and a bare
  name reads as itself, with the source's `via` router added. The `[display]` tables in
  the config give routers, hosts and providers the names a person reads.
- The session's model is the source's `model`, or the model most answers reported.
- The session counts as a reasoning session when more than half of its answers report
  reasoning tokens. A session is paired with a reference for the same model and the same
  reasoning mode.
- Cost is the sum of `msat` where lines hold it, and of `cost` in dollars where they do not.

## The question file

The question file is a JSON file with one entry per test. Each test holds its request
settings and its questions, and a question holds its id and its text. A test can also list the statistics
the text audit uses for it, which [reference.md](reference.md) names.

### `questions.json`

```json
{
  "tests": {
    "t1": {
      "temperature": 1.0,
      "max_tokens": 16,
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

## The routes file

The routes file is a JSON object with one entry per route key. The details under a key
are free in form and are shown on the session's page.

### `routes.json`

```json
{
  "wl:node:example": {
    "group": "approved",
    "node": "https://node.example",
    "upstream": "https://router.example/api/v1",
    "endpoint": "example",
    "model_path": "wl:node:example"
  },
  "fp8:example/fp8": {
    "group": "declares fp8",
    "node": "https://node.example",
    "upstream": "https://router.example/api/v1",
    "endpoint": "example/fp8",
    "model_path": "fp8:example/fp8"
  }
}
```

## The proxy database

A source can name the SQLite database of a local proxy that sat between the client and
the hosts. The database is opened read-only, and four of its tables are read.

| Table | Columns read |
|---|---|
| `requests` | `request_id`, `method`, `path`, `requested_model_id`, `stream`, `mode`, `started_at`, `ended_at`, `duration_ms`, `outcome`, `http_status`, `final_base_url`, `attempt_count`, `retry_count`, `failover_count`, `provider_count`, `error_type`, `error_code`, `error_message`, `upstream_response_id` |
| `request_attempts` | `attempt_id`, `request_id`, `ordinal`, `kind`, `base_url`, `model_id`, `model_path`, `started_at`, `headers_received_at`, `ended_at`, `http_status`, `outcome`, `failure_phase`, `error_type`, `error_code`, `error_message`, `upstream_response_id` |
| `request_events` | `event_id`, `request_id`, `attempt_id`, `sequence`, `timestamp`, `type`, `base_url`, `data` |
| `usage_tracking` | `id`, `timestamp`, `model_id`, `base_url`, `request_id`, `cost`, `sats_cost`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `provider`, `upstream_response_id`, `base_msats`, `input_msats`, `output_msats`, `total_msats`, `total_usd`, `remaining_balance_msats`, `attestation` |

No other table and no other column is ever read, and a column the database lacks is left
out. A line's `id` is matched with `upstream_response_id` in `requests` and in `usage_tracking`.
The request's attempts and events follow by `request_id`, attempts in the order of
`ordinal` and events in the order of `sequence`. An interaction then shows the request,
its attempts with any retries, its events and its usage next to the fields of its line.
