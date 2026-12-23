# Open Inference Verifier

Measure how closely a host's answers match a trusted reference for an open model, on your
own machine, from sessions you already have.

<p align="center">
  <img src="docs/figures/how-it-works.svg" width="100%" alt="A reference is made once for each model, from a source you trust. Every session is then replayed through rules that fire mechanisms. Each reading is measured against the reference, and the session gets a result.">
</p>

<sub>What is made once for each model, and what happens for every session. The program reads
a reference today and does not collect one yet.</sub>

When you buy inference for an open model, you get text back and a model name on the invoice.
Nothing in the text shows which model wrote it. A host can run a smaller model, a
lower-precision copy or different software under the same name, and the buyer cannot see
it from the answers.

Open Inference Verifier (`oiv`) weighs the evidence that a session was served the way a
trusted reference for the same model is served. It replays each session in the order its
answers arrived and runs three mechanisms on a schedule you set. Each reading is weighed in
decibans, a unit where 10 dB means an outcome is 10 times as common on one side as on the
other. This is early work that authenticates past sessions, and live sessions are not
built yet.

<p align="center">
  <img src="docs/figures/studio-session.png" width="100%" alt="A session's page in the studio. The result reads Matches, with its decibans. A dark strip shows every prompt as a lit hole, and under it each rule has a row of marks, one for each reading. The last bar is the running result.">
</p>

<sub>A session's page in the studio, on the made-up sessions the tests build. Lit holes are
prompts, each mark under the strip is a reading, and the last bar is the running result.</sub>

## What it does today

- It reads past sessions where they are, one file per session and one line per prompt
  ([spec/probe-runs.md](spec/probe-runs.md)).
- It pairs each session with the reference for its model and reasoning mode. A reference is
  a set of answers from a source you trust, plus honest runs of the same source
  ([spec/reference.md](spec/reference.md)).
- It replays each session in the order its answers arrived, through a rules file that says
  which mechanism runs on which answers and how often ([spec/rules.md](spec/rules.md)).
- Each time a rule fires, a mechanism measures the session against the reference and gives
  a reading. The reading is weighed in decibans, from how often the same reading was seen
  in other sessions on the reference's own service and in sessions elsewhere
  ([spec/reading.md](spec/reading.md)).
- It words each session's result as only what its reference can support.

Each of the three mechanisms compares one thing a host reports with what the reference
reported for the same prompt.

| Mechanism | What it compares | When the default rules run it |
|---|---|---|
| `token-count` | the prompt token count the host reported with the reference's count for the same prompt | on every prompt |
| `first-token` | the probabilities the host reported for the first answer token with the reference's | every 10 prompts, when the host returned probabilities |
| `text-audit` | the host's answers with the reference's answers to the same questions, as distributions | every 200 prompts |

## What a result means

A session's result comes from the latest readings of its rules, and it names the reference
by the label the config gives it. The 3 dB line is a setting in the rules file.

| Result | What it means |
|---|---|
| Matches, then the label | no reading points to a difference by 3 dB or more, and the strongest reading favors the reference's own service by 3 dB or more |
| Differs from, then the label | a reading points to a difference by 3 dB or more, and it is shown with the measured distance |
| Not enough answers yet | no reading reaches 3 dB in either direction |
| This session is the reference | the session holds the reference's own answers in the same order, so it is not scored |
| No reference loaded for this model | the config lists no reference for the session's model and reasoning mode |
| This file could not be read | the session's file could not be opened, or a line of it holds something the format does not allow, so the session is shown and is not scored |

<p align="center">
  <img src="docs/figures/decibans.svg" width="100%" alt="A scale from minus 20 dB to plus 20 dB. At minus 3 dB or lower a session differs from the reference. At plus 3 dB or higher it matches. In between there are not enough answers yet. One reading counts for 20 dB at most.">
</p>

A reading in decibans (dB) is ten times the base-10 logarithm of how much more often that
reading is seen on the reference's own service than elsewhere. 10 dB is a factor of 10,
20 dB is a factor of 100, and no single reading counts for more than 20 dB.

Readings are not added, because every mechanism reads the same answers. A reading that
points to a difference by 3 dB or more outranks every reading that points to a match,
because each mechanism looks at another property of a host, and matching on one does not
undo differing on another.

A result has limits, and a session's page shows them with its result.

- A match is evidence that a host serves what the reference's source serves. A difference
  is a measured distance from the reference. Neither one is a statement about a host's honesty.
- Every mechanism compares answers to questions the reference also answered. A prompt the
  reference never saw gives no reading today.
- A reference made of answers from a maker's own service shows how close a host's answers
  are to that service. It cannot show which weights a host runs, and a host can differ
  because of the software around the same weights.
- No reference of a lower-precision copy or of another model has been measured, so those
  comparisons read `Not measured`.
- The rates behind every reading are counted from the sessions in your own data. With few
  sessions the readings stay small, and with no sessions on one side they read 0 dB.
- Those rates are counted from the same sessions they are then used on. Leaving every
  session of a route out of that route's own count reduces the problem and does not remove it.

## Quick start

You need Python 3.12 or newer and uv. The program has been run on macOS only so far.
Clone this repository and run these from its folder.

```sh
uv sync
mkdir -p ~/.config/oiv
cp config.example.toml ~/.config/oiv/config.toml
```

Edit the copy so that its sources point at your session files and its reference points at
your reference answers. The comments in `config.example.toml` explain each setting.

```sh
uv run oiv replay
```

`replay` reads every session, replays the ones that have no replay in the cache, and
prints how many sessions got each result. A second run replays nothing until a session
file, the rules or a reference changes.

```sh
uv run oiv studio
```

`studio` serves local pages on port 8740 and opens them in a browser. It lists every
session with its result. A session's page shows the running result, the readings of each
rule with the counts behind their weights, what the reference cannot say, and every
prompt and answer with every field the file saved. A rules page shows the active rules
and the file they came from.

<p align="center">
  <img src="docs/figures/studio-sessions.png" width="100%" alt="The studio's list of sessions. Each session is one tall row with its host, a sample prompt and answer, its result in decibans, and a dark strip of lit holes for its prompts.">
</p>

<sub>The list of sessions, on the same made-up data. Each row ends in a strip with one lit
hole for each prompt and a pale bar where the slowest rule fired.</sub>

```sh
uv run oiv validate
```

`validate` is for changes to a mechanism. It scores sessions again and lists every
difference from score files an earlier scoring run left behind, which the config names
under `[[validation]]`. With no such section it says so and exits with status 1.

| Command | What it adds |
|---|---|
| `uv run oiv replay --json` | prints every session's result as JSON |
| `uv run oiv replay --workers 0` | replays inside the command's own process, where the default is up to 10 worker processes |
| `uv run oiv studio --port 8741` | serves on another port than the config's |
| `uv run oiv studio --presenting` | starts with host names hidden |
| `uv run oiv studio --no-browser` | serves without opening a browser window |
| `uv run oiv validate --all` | lists every session, where the default lists only those that differ |
| `uv run oiv fetch --only model-name.maker-api` | fetches the references with the ids you name, where the default is every reference the service lists |
| `uv run oiv fetch --into /path/to/references` | writes the folders there, where the default is `references` in the cache folder |

Every command reads `~/.config/oiv/config.toml`, or the file the `OIV_CONFIG` variable
names, or the file you pass. A config with a section or a setting the program does not
know, or with a value of the wrong kind, is refused with a sentence that names it.

```sh
uv run oiv replay --config /path/to/config.toml
uv run oiv studio --config /path/to/config.toml
uv run oiv validate --config /path/to/config.toml
uv run oiv fetch --config /path/to/config.toml
```

## When something is wrong

A command that cannot go on says why in one line and ends with a status other than 0.

| Status | When |
|---|---|
| `0` | the command did its work |
| `1` | `validate` found a difference or no stored scores, a fetch failed, the cache could not be used, or a worker process stopped |
| `2` | there is no config, a flag was wrong or a needed setting was missing, or the config, the rules file, a file a source names or a reference could not be read |
| `130` | you pressed Ctrl-C |

Replays that were done before a stop are kept, and the next run carries on from there. A
cache file that is damaged is started over, since everything in it can be worked out again.
The one thing that changes is the letter each host is dealt for the presenting switch.

A session file with a line the format does not allow is still listed and shown with every
line. Its result reads "This file could not be read", with the line and what was found
there, and it is not scored until the file is mended. A reference with such a line is
refused, since every session is held against it.

The studio reads its files again when the config, the rules file, a routes or question
file, a reference or a run file it could not read changes on disk. When they cannot be
read, the pages keep showing the last read that worked, under a line that says what could
not be read again.

## Fetching references

A reference service hands out reference folders to whoever holds its token. No service is
part of this repository. `oiv fetch` downloads from one that speaks the format in
[spec/reference.md](spec/reference.md).

```sh
uv run oiv fetch --url https://service.example/references --token-file ~/.config/oiv/service-token
```

The token is read from a file, so it is never typed on a command line. The command holds
every file to the size and hash the service states, follows no redirect, and writes each
reference as a folder under `~/.cache/oiv/references`. It then prints a `[[reference]]`
entry for each folder, which you paste into the config. The address and the token file
can also be set in the config, under `[service]`, and then `uv run oiv fetch` is enough.

A fetch that fails or is stopped from the keyboard leaves the folder as it was. The
folders the command makes are for this account alone, and the command says so in one line
when other accounts can read the token file.

## Rules

Rules decide which mechanism runs when. The rules that ship with the program run the token
count on every prompt, first-token probabilities every 10 prompts and the text audit every
200. A rules file of your own can tie a mechanism to the kind of prompt or to how long a
session has run.

```toml
[[rule]]
name = "Token count on short prompts"
mechanism = "token-count"
window = "this-prompt"
[rule.when]
prompt_tokens = { max = 40 }

[[rule]]
name = "Text audit on long sessions"
mechanism = "text-audit"
every = 50
[rule.when]
session_turns = { min = 100 }
```

Name the file under `[studio]` in the config as `rules`. Changing it replays every session.
[spec/rules.md](spec/rules.md) lists every setting.

## Privacy

- Session files, question files and reference answers are read where they are. Nothing is
  copied into this repository.
- The program makes no network requests, with one exception. `oiv fetch` contacts the one
  service address you give it, and it sends that service its token and nothing about
  your sessions.
- The program writes in one place, the cache folder (`~/.cache/oiv` unless the config
  says otherwise). Its database holds each session's summary with six sample prompts and
  answers, its readings, a few facts about each reference and the letter each host was
  dealt for the presenting switch. `oiv validate` saves its last table beside the database
  as `validation.txt`. Secrets in the samples are masked before they are saved, and the
  database and the table can be read by their owner alone.
  What it kept for a session file is erased the next time the program runs after that
  file is removed. A host's letter stays with the host's name, so that a host keeps its
  letter, until the cache folder is deleted.
- `oiv fetch` writes each reference it downloads as a folder under
  `~/.cache/oiv/references`, or under the folder you name with `--into`. A reference
  holds the answers the service collected, each with its question's id, and nothing of
  yours.
- Deleting the cache folder removes the cache and the references fetched into it. A
  folder you named with `--into` is yours to delete.
- The studio listens on 127.0.0.1 only, refuses requests addressed to another host name,
  and its pages load nothing from other origins. Fonts, styles and scripts come from the
  studio itself.
- Secrets are masked before anything is shown. Some are known by their shape, namely
  ecash tokens (`cashuA...`), private keys (`nsec1...`), API keys (`sk-...`), the
  credentials after `Bearer` or `Basic`, the credentials after an `Authorization` header,
  and the user and password inside an address. Others are known by the name they are kept
  under, such as `token`, `api_key`, `authorization`, `mnemonic` or `password`. The name
  counts at any depth of a structure, in text that holds JSON, and in a `name=value` pair.
  A secret under a longer name such as `service_token`, or after such a name in a header
  line of plain text, is masked only when the value has one of those shapes. An answer's
  token probabilities are left out when its tokens spell out masked text.
- A proxy database, when the config names one, is opened read-only, and four tables of it
  are read by name.
- A presenting switch replaces host names with Host A, Host B and so on, for when others
  can see the screen. Letters are dealt at random, and a host keeps its letter from one
  run to the next.
  - It hides known host names inside stored text, in any case. That includes the model
    name a host reported, while a model named in your config is shown whole.
  - It hides every address from its host to its end, since a path can name a service as
    surely as a host name does.
  - It hides the columns of a proxy record that name a host.
  - It hides the folders above every file a page names, since those name the machine and
    the person who uses it. That goes for a session's file, the rules file, the config and
    any file named in a line about what could not be read. A path your config does not
    name is found by its shape, so one with a space in it is hidden only up to the space.

## What is not built yet

- Collecting a reference from weights on your own GPU. The folder format and its loader are
  in place and tested on made-up data, and no real session has been scored against such a
  reference yet.
- A reference service. `oiv fetch` reads from one, and none is part of this repository.
- Live sessions, where rules fire while a session runs.
- Agents that choose which mechanism to run.
- Signed readings.
- A desktop wrapper around the studio.

## Tests

```sh
uv run pytest
```

The tests run on made-up data. They cover the readers with decoy secrets next to the data,
redaction, each mechanism, the rules engine, the arithmetic of readings, the studio's
pages, odd and broken files, the fetch command against made-up services on this machine,
these docs, and rules the repository keeps for itself.

## License

The code is under the MIT license, in `LICENSE`. The studio's fonts are Atkinson
Hyperlegible Next and Atkinson Hyperlegible Mono, under the SIL Open Font License 1.1.
The font files and their license texts are in `src/oiv/studio/static/fonts`.
