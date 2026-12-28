# Probe-run files

A probe-run file holds one session. Each line is a JSON object for one prompt and what came
back for it. The lines follow the order in which the responses arrived. OIV reads these files
where they are and never copies them.

## Where files live

A source in the config names a folder of run files. A file can sit one folder down, and then
the folder's name becomes the session's tag. A file directly in the folder has no tag.

```text
<runs>/<tag>/<route>.jsonl
<runs>/<route>.jsonl
```

The file's name without `.jsonl` is the session's route, a name for the way its requests
reached a host. With a routes file, the name is a route key with each `:` written as `_`
and each `/` written as `-`. So the key `fp8:example/fp8` belongs to the file
`fp8_example-fp8.jsonl`.

## A source in the config

| Setting | What it is | When left out |
|---|---|---|
| `name` | The source's name. A session's id comes from this name and the file's place in the folder. So it stays the same from run to run. | required |
| `adapter` | What keeps the sessions. `probe-runs` is a folder of run files, as described here. `opencode` is the database in which OpenCode saves its conversations on this machine, which is read and never changed. `proofs` is a folder of responses that came with a proof ([proofs.md](proofs.md)). | `probe-runs` |
| `runs` | The folder of run files, or of responses with a proof. | required for `probe-runs` and `proofs` |
| `verifier` | The program that verifies a proof, for `proofs` ([proofs.md](proofs.md)). | required for `proofs` |
| `trusted` | A table of the fingerprints you trust, for `proofs`, under the names the verifier knows them by ([proofs.md](proofs.md)). A proof counts for the model only when it holds against them. | a proof that holds gets the result Can't tell |
| `toys` | `true` when the verifier may take a proof of a toy model, for `proofs`, which never counts. | `false` |
| `database` | The database, for `opencode`. | `~/.local/share/opencode/opencode.db`, where OpenCode puts it |
| `questions` | The prompt file, which gives each prompt its text and each test its request settings. | prompts have no text, only their prompt id |
| `routes` | The routes file, with details of each route. | sessions carry no route details |
| `proxy_db` | A local proxy's database, for what the proxy recorded about each response. | no proxy record is shown |
| `model` | The model the sessions asked for. | the model most responses reported |
| `via` | A router every session in the source went through, used when naming hosts. | a bare provider name is shown without a router |
| `settings` | Request settings per test, for a source whose settings differ from the prompt file. | the prompt file's settings |
| `platform` | The platform the studio lists the sessions under, which is `opencode`, `routstr` or `openrouter`. | the adapter `opencode` gives `opencode`, a `proxy_db` gives `routstr`, `via = "openrouter"` gives `openrouter`, and any other source has no platform |

The studio lists sessions by platform. A session without one shows under All platforms only.

An `opencode` source needs its name and nothing else. The settings `questions`, `routes`,
`proxy_db`, `model` and `settings` concern run files and change nothing for it.

## A line

A line with a `status` of 200 is a response. A line with any other status is a failed prompt.
It stays in the session, and OIV never scores it. OIV passes over a line that is not a JSON
object.

| Field | Type | What it holds |
|---|---|---|
| `ts` | number | When the prompt was sent, in seconds since 1970. |
| `t` | string | The test the prompt belongs to. |
| `q` | string | The prompt's id, which starts with its test and a hyphen, as in `t1-fruit`. |
| `status` | number | The HTTP status of the response. |
| `s` | number | Seconds the request took. |
| `a` | string | The response text. |
| `fin` | string | The finish reason the host reported. |
| `pt` | number | The prompt tokens the host counted. |
| `ct` | number | The response tokens the host counted. |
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

Of a failed line, OIV reads `ts`, `t`, `q`, `status`, `s` and `err`. The studio shows every
field of a line on its interaction, also fields this table does not know.

OIV never guesses at a field that holds another type of value than this table gives. Each of
these counts as the wrong type.

- a `status` that is not a whole number
- a `ts` that is not a count of seconds since 1970 a calendar can show (a time in
  milliseconds is not)
- a `t` or `q` that is not text
- in a response, an `a`, `model`, `prov`, `pt`, `ct`, `rt`, `msat`, `cost` or `lp` of another
  type

OIV shows the session with every line and does not score it until the file is mended. It names
the first such line and what it found there, for example
`pt holds text where a number is meant`. It also says how many more such lines there are. In
`oiv replay` the session's result then reads "This file could not be read". OIV refuses a
reference with such a line, since it holds every session against that reference.

Inside `lp`, an entry of another shape is passed over, as a token the host did not list. So
is a log probability that is not a finite number. Half of a two-part character in a
prompt or a response becomes the replacement character. OIV can neither save nor measure
such text.

`lp` has one entry per response token. An entry holds the token the host chose and its log
probability in nats. It also holds the tokens with log probabilities that the host returned
for that place in the response. The `first-token` mechanism reads the list of the first entry.

### `runs/day1/wl_node_example.jsonl`

```jsonl
{"ts": 1800000000.0, "t": "t1", "q": "t1-fruit", "status": 200, "s": 1.5, "a": "Pear", "fin": "stop", "pt": 12, "ct": 3, "rt": 0, "msat": 40.0, "model": "vendor/model-name", "prov": "router:Example", "fp": null, "id": "resp-1", "lp": [["Pe", -0.1, [["Pe", -0.1], ["Apple", -2.5]]], ["ter", -0.2, [["ter", -0.2]]]]}
{"ts": 1800000002.0, "t": "t1", "q": "t1-fruit", "status": 429, "s": 0.4, "err": "upstream said no"}
{"ts": 1800000004.0, "t": "t3", "q": "t3-rivers", "status": 200, "s": 2.1, "a": " Rivers carry silt to the sea", "fin": "length", "pt": 30, "ct": 20, "rt": 7, "msat": 55.0, "model": "vendor/model-name", "prov": "router:Example", "fp": null, "id": "resp-2", "r": "The paragraph is about rivers."}
```

## What is worked out from a file

- The session takes the name of the provider most of its responses reported. A `prov` of
  `router:Name` reads `Name via Router`, and `generic:host` reads as that host. A bare name
  reads as itself, with the source's `via` router added. The `[display]` tables in the
  config give routers, hosts and providers the names a person reads.
- The session's model is the source's `model`, or the model most responses reported.
- The session counts as a reasoning session when more than half of its responses report
  reasoning tokens. OIV pairs a session with a reference for the same model and the same
  reasoning mode.
- Cost is the sum of `msat` where lines hold it, and of `cost` in dollars where they do not.

## The prompt file

The prompt file is a JSON file with one entry per test. Each test holds its request
settings and its prompts, and a prompt holds its id and its text. A test can also list
the statistics the text audit uses for it, which [reference.md](reference.md) names. The file
keeps an older word, so a test's `questions` lists its prompts.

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

The routes file is a JSON object with one entry per route key. The details under a key can
take any shape, and the session's page shows them.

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

A source can name the SQLite database of a local proxy that sat between the client and the
hosts. OIV opens the database read-only and reads four of its tables.

| Table | Columns read |
|---|---|
| `requests` | `request_id`, `method`, `path`, `requested_model_id`, `stream`, `mode`, `started_at`, `ended_at`, `duration_ms`, `outcome`, `http_status`, `final_base_url`, `attempt_count`, `retry_count`, `failover_count`, `provider_count`, `error_type`, `error_code`, `error_message`, `upstream_response_id` |
| `request_attempts` | `attempt_id`, `request_id`, `ordinal`, `kind`, `base_url`, `model_id`, `model_path`, `started_at`, `headers_received_at`, `ended_at`, `http_status`, `outcome`, `failure_phase`, `error_type`, `error_code`, `error_message`, `upstream_response_id` |
| `request_events` | `event_id`, `request_id`, `attempt_id`, `sequence`, `timestamp`, `type`, `base_url`, `data` |
| `usage_tracking` | `id`, `timestamp`, `model_id`, `base_url`, `request_id`, `cost`, `sats_cost`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `provider`, `upstream_response_id`, `base_msats`, `input_msats`, `output_msats`, `total_msats`, `total_usd`, `remaining_balance_msats`, `attestation` |

OIV never reads another table or another column, and it leaves out a column the database
lacks. It matches a line's `id` with `upstream_response_id` in `requests` and in
`usage_tracking`. The request's attempts and events follow by `request_id`, attempts in the
order of `ordinal` and events in the order of `sequence`. An interaction then shows the
request, its attempts with any retries, its events and its usage. They stand next to the
fields of its line.
