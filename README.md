# Open Inference Verifier

Find out if the host you pay for an open model gives you that model's answers, and stop
sending it calls when it does not.

<p align="center">
  <img src="docs/figures/how-it-works.svg" width="100%" alt="A reference is made once for each model, from a source you trust. A session's answers are read against it, one at a time, and each answer moves a pointer on one scale. The reading stops at the first of two lines, Matches or Differs, and the result goes into a report. It reads Can't tell when the answers run out between the lines.">
</p>

When you buy inference for an open model, you get text back and a model name on the invoice.
Nothing in the text shows which model wrote it. A host can run a smaller model, a
lower-precision copy or different software under the same name, and the buyer cannot see
it from the answers.

Open Inference Verifier (`oiv`) weighs the evidence that a session was served the way a
trusted reference for the same model is served. It reads a host's answers one at a time and
stops as soon as the evidence is enough for Matches or for Differs. It is a local studio in
your browser that lists the sessions you had with open models, verifies the ones you pick,
and can stand between OpenCode and OpenRouter and refuse the calls to a host that does not
pass. The program is early work, and [spec/threats.md](spec/threats.md) says what it leaves
open.

<p align="center">
  <img src="docs/figures/studio-session.png" width="100%" alt="A session open in the studio after it was verified. The list of sessions is on the left and the questions of the open session are in the middle. On the right the result reads Matches, enough after 56 of 440 answers, over a scale that shows the way the pointer took to the upper line, with two notes under it.">
</p>

<sub>A session that was verified, on made-up data.</sub>

## What you can do with it

| | In the studio | What happens |
|---|---|---|
| Attest | Verification mechanisms | You build a reference for a model from a host you trust. Its card shows a fingerprint of the answers and one hash over the weight files the model's maker published. |
| Audit | Sessions | You open a past session, pick the mechanisms and press Verify inference. The answers are read against the reference one at a time while you watch, until the evidence is enough. |
| Prove | Sessions | When a host sent a proof with its answer, the proof is verified on your machine. In place of a reference it needs the fingerprints of what you trust, from the model's maker or from somebody else you trust. |
| Pay | Guardrails | OpenCode's calls go to the cheapest host that passed a verification. A call that is held back is never sent, so nothing is paid for it, and the calls before it were paid. |
| Attack | Attack | You swap some answers for another model's and see if a mechanism is too strict or too loose. |
| Report | Reports | Every verification leaves a report you can open, download and print. |

## Quick start

You need Python 3.12 or newer and uv. The program has been run on macOS only so far.
Clone this repository and run these from its folder.

```sh
uv sync
uv run oiv studio
```

`studio` serves local pages on port 8740 and opens them in a browser. Its first start writes
the example config to `~/.config/oiv/config.toml`. As it stands, that config lists the
conversations OpenCode saves on this machine. Its comments show how to add folders of other
sessions and references you already have.

1. Sessions holds one card for each past session, newest first, and a press on a card opens
   it.
2. The questions or messages of the session unfold when you press them. Nothing is measured
   yet.
3. Pick the mechanisms on the right and press Verify inference. Each one shows what it finds
   while the answers are read.
4. The result reads Matches, Differs or Can't tell. From there you can open its report or
   attack it.

## Sessions

A source in the config says where sessions are kept. They are read in place and never changed.

| Adapter | What it reads |
|---|---|
| `probe-runs` | Files with the answers to a set of test questions, one file for each session ([spec/probe-runs.md](spec/probe-runs.md)). |
| `opencode` | The conversations OpenCode saves on this machine. |
| `proofs` | Answers that came with a proof ([spec/proofs.md](spec/proofs.md)). |

The list shows sessions by platform, which is OpenCode, Routstr or OpenRouter. A source can
name its platform ([spec/probe-runs.md](spec/probe-runs.md)).

A session that holds answers to a reference's questions is compared as it is, and nothing is
sent. An OpenCode session holds none of them, so its host has to be asked, which takes an
OpenRouter key that you add under Keys.

- OpenCode does not save which host answered. The studio reads OpenRouter's public price list
  and finds the host whose price fits what each call cost. When several hosts ask the same
  price it says so and names none.
- The page says how many short questions the host gets at most and what they cost at most
  before you press the button. The asking stops as soon as the evidence is enough, and nothing
  of your session is in the questions.

## Verification mechanisms

A mechanism holds one thing a host sends against what the real model sends for the same
question.

| Mechanism | What it compares | What it decides |
|---|---|---|
| Text audit | the host's answers with the real model's answers, one at a time on a scale | Matches or Differs |
| Token count | how many tokens the host counted in each question | nothing, it is a note |
| First-token probabilities | how likely the host's model found each first word | nothing, it is a note |
| Proof | nothing, since it verifies the proof a host sent along against the fingerprints you trust | Matches or Differs |

A host can report any token count and any probability it likes, so those two are notes beside
the result and never count toward a match ([spec/evidence.md](spec/evidence.md)).

The first three need a reference, a set of answers known to come from the real model. You
choose who gives you references, one trusted source at a time. It can be a reference service,
somebody else's service that you add on the page, or yourself.

Press Add a mechanism to build one of your own in four steps.

1. Choose what the new mechanism compares with the reference.
2. Choose whose answers count as the real model's. That can be a host on OpenRouter, a server
   of your own, a past session with many answers to each question, or a reference you have.
3. Choose what is asked, where the model can write new questions so that they stand in no
   list a host could have learned from. A host that is verified often sees all of them in
   time, and what it cannot know is which of them come next.
4. See what it costs at most and start the run, in which every question is asked many times
   and the answers become the reference. Where token probabilities are compared as well, a
   few more answers show how much the numbers of the same model vary.

The new mechanism then works on past sessions and in Guardrails like the others.

<p align="center">
  <img src="docs/figures/studio-mechanisms.png" width="100%" alt="The page of verification mechanisms. The trusted source is on top, and a table lists each mechanism with what a host has to send for it, the models it is for, its source and a switch.">
</p>

## Guardrails

Guardrails stand between a program on your machine and OpenRouter.

1. Press Connect OpenCode, or run `uv run oiv connect opencode`. Either one puts a small
   plugin into a folder of its own in OpenCode's config folder. Your own config stays as it
   is, and OpenCode needs no restart.
2. Turn Guardrails on. Choose how often a host gets verified again and what verifying may cost
   in an hour.
3. Use OpenCode as before. The model comes from each call. When a verification exists for it,
   the cheapest host gets verified first, and the call waits for the result. A host that
   Matches gets the calls. One that does not moves the next verification one host up, from
   the cheapest to the dearest. When no host passed, OpenCode shows why and the call is never
   sent. A model without a verification goes on as it is, and the page offers to build one.

A hold stops the next call and nothing more. A call that is refused is never sent, so nothing
is paid for it. The calls that went out before a verification failed were paid. Unless you
choose another number, that is at most 10 calls between two verifications. Calls that are on
their way at the same moment or go out while the host is asked again come on top.

The questions of a verification cost money too, and that money goes to the host that gets
verified. You pay the router and the router pays the host, so the dollars on a receipt and in
a report are what the router reported.

A host that could not be verified gets asked again after 1 minute, and after 2, 4 and 8
minutes when that happens again in a row. No verification starts once those of the last hour
cost what you allow, which is $1 unless you choose another amount. A call whose bill never came
counts as the most it can have cost, so the count is never less than what was paid.

Every call leaves a receipt with its host, its tokens, the cost the router reported and the
report that allowed it.

While OpenCode is connected it reaches OpenRouter through the studio only. While the studio is
off, a call ends at once with a sentence that says so, and nothing is sent. The plugin lets a
call go only to a studio that proved itself, so another program on the studio's port gets no
call and no key. This command takes the plugin out again, with the studio running or not.

```sh
uv run oiv disconnect opencode
```

[spec/live.md](spec/live.md) says what is sent, held back and kept.

<p align="center">
  <img src="docs/figures/studio-live.png" width="100%" alt="The Guardrails page as it looked before. One card names the guarded host with its result and what happens to its calls, and a second one says that OpenCode is connected. Four figures count what was paid and held back, and a table holds a receipt for each call.">
</p>

## What a result means

Each answer moves a pointer toward Matches or toward Differs, and the reading stops at the
first of two lines. The lines stand 20 points either way, which is odds of 100 to 1, unless
you set others.

<p align="center">
  <img src="docs/figures/scale.svg" width="100%" alt="Two readings of made-up answers on the scale, each drawn as the way the pointer took between two dotted lines. The first reaches the upper line, Matches +20, after 115 answers. The second reaches the lower line, Differs −20, after 5 answers.">
</p>

| Result | What it means |
|---|---|
| Matches | the pointer reached the upper line, so no difference was found against a host that gives an unusual answer 3 times in 10 |
| Differs | the pointer reached the lower line, which a host that serves what the reference's source serves reaches with a chance of at most 1% |
| Can't tell | the answers ran out between the lines, or too little could be compared |

[spec/evidence.md](spec/evidence.md) says where the points come from and why the 1% holds.
[spec/results.md](spec/results.md) lists the lines, the notes, what a host is asked and what a
report keeps.

### What a result cannot say

- No result says why, and none is a statement about a host's honesty. A host that differs
  may run another version, another setup or another model.
- A host that changed less than the scale looks for, or only where no question looks, can
  still read Matches.
- A result is only as good as its reference. One made from a host's answers shows how close
  others are to that host, and not which weights it runs.
- A host can differ from the maker's own service because of the software around the same
  weights. A reference can hold answers from such honest setups, and answers that match one
  of them match.
- An honest host reads Differs in at most 1 reading in 100 at the usual line. Ask the host
  again before you act on one result.
- A proof reads Holds, Does not hold or Can't tell. One that holds shows that the answer fits
  what the proof commits to, within the limits its verifier names. It counts for a model only
  when it holds against fingerprints you got from somebody other than the host and named in
  the config. It speaks for this one answer and says nothing about other answers of the same
  host.
- A host can tell the questions of a verification from the calls of a program. The questions
  are short, and the reference fixes the set they are drawn from. A host can answer them with
  the real model and the other calls with another one, and no result shows that. It can also
  give an answer of the real model that it saved again and again. The scale takes every
  answer by itself, so such a session reads Matches, and the Attack page shows it.

## Commands

| Command | What it does |
|---|---|
| `uv run oiv studio` | serves the studio and opens it in a browser |
| `uv run oiv studio --port 8741` | serves on another port than the config's |
| `uv run oiv studio --no-browser` | serves without opening a browser window |
| `uv run oiv connect opencode` | has OpenCode send its calls to OpenRouter through the studio |
| `uv run oiv connect opencode --port 8741` | connects it to a studio that runs on another port than the config's |
| `uv run oiv disconnect opencode` | has OpenCode call OpenRouter directly again |
| `uv run oiv fetch` | downloads references from the service the config names |
| `uv run oiv fetch --only model-name.maker-api` | downloads the references with the ids you name |
| `uv run oiv fetch --into /path/to/references` | writes the folders there, where the default is `references` in the cache folder |
| `uv run oiv replay` | runs every past session through a rules file, with the older reading, and prints how many got each result |
| `uv run oiv replay --json` | prints every session's result as JSON |
| `uv run oiv replay --workers 0` | replays inside the command's own process, where the default is up to 10 worker processes |
| `uv run oiv validate` | scores sessions again and lists every difference from score files an earlier scoring run left behind |
| `uv run oiv validate --all` | lists every session, where the default lists only those that differ |

Every command reads `~/.config/oiv/config.toml`, or the file the `OIV_CONFIG` variable
names, or the file you pass. When there is none at the usual place, `studio` writes the
example there, and `connect`, `disconnect` and `fetch` go on with what the program takes when
nothing is set. A file you pass has to be there, and none is written in its place. A config
with a section or a setting the program does not know, or with a value of the wrong kind, is
refused with a sentence that names it.

```sh
uv run oiv studio --config /path/to/config.toml
uv run oiv connect --config /path/to/config.toml
uv run oiv disconnect --config /path/to/config.toml
uv run oiv fetch --config /path/to/config.toml
uv run oiv replay --config /path/to/config.toml
uv run oiv validate --config /path/to/config.toml
```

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

A service you add on the Verification mechanisms page is fetched in the same way, into the
studio's own data folder, and needs no entry in the config.

## Replaying every session

`oiv replay` is for work on many sessions at once, and it still uses the older reading and
not the scale. It runs each past session through a rules file that says which mechanism runs
on which answers and how often, and weighs each reading in decibans by how common it is among
your other sessions ([spec/reading.md](spec/reading.md)). The studio uses neither the rules
nor these weights.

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

Name the file under `[studio]` in the config as `rules`. [spec/rules.md](spec/rules.md) lists
every setting. A second run replays nothing until a session file, the rules or a reference
changes.

## Privacy

Everything runs on your machine, and the studio listens on 127.0.0.1 only. It sends something
in these cases and no others.

| When | Where it goes | What is in it |
|---|---|---|
| You verify a session whose host has to be asked, build a mechanism from a host, or Guardrails verify a host | the router, or the server you named | test questions and your key |
| OpenCode is connected | OpenRouter | the calls as OpenCode made them, with the host that passed and your key |
| You press Show the hosts or Find the host, or Guardrails start a verification with a list older than an hour | OpenRouter's public list | the model's name |
| You press Look them up | OpenRouter's public list and Hugging Face | the model's name |
| You run `oiv fetch` or add a trusted source | the address you gave | that service's token |

- Your past sessions are read where they are. Nothing of them is sent anywhere, and nothing is
  copied into this repository.
- What you make in the studio is kept in `~/.local/share/oiv`, which is keys, questions,
  references, answers to test questions, reports, receipts and your choices. A report and a
  receipt hold no prompt and no answer. Everything there can be read by its owner alone.
- The cache folder (`~/.cache/oiv` unless the config says otherwise) keeps what can be worked
  out again, which is a summary of each session, readings, results and a few facts about each
  reference. It holds none of your prompts and answers. `oiv validate` saves its last table
  beside the database as `validation.txt`. The database and the table can be read by their owner
  alone. What the program kept for a session file is erased the next time it runs after that
  file is removed.
- `oiv fetch` writes each reference it downloads as a folder under
  `~/.cache/oiv/references`, or under the folder you name with `--into`. A reference
  holds the answers the service collected, each with its question's id, and nothing of
  yours.
- Deleting the cache folder removes the cache and the references fetched into it. A
  folder you named with `--into` is yours to delete.
- The studio refuses requests addressed to another host name and forms sent by another site,
  and its pages load nothing from other origins. Fonts, styles and scripts come from the studio
  itself.
- Secrets are masked before anything is shown. Some are known by their shape, namely
  ecash tokens (`cashuA...`), private keys (`nsec1...`), API keys (`sk-...`), the
  credentials after `Bearer` or `Basic`, the credentials after an `Authorization` header,
  and the user and password inside an address. Others are known by the name they are kept
  under, such as `token`, `api_key`, `authorization`, `mnemonic` or `password`. The name
  counts at any depth of a structure, in text that holds JSON, and in a `name=value` pair.
  A secret under a longer name such as `service_token`, or after such a name in a header
  line of plain text, is masked only when the value has one of those shapes. An answer's
  token probabilities are left out when its tokens spell out masked text.
- Connecting OpenCode writes one folder, `plugins/oiv` in OpenCode's config folder. It holds
  the plugin, the studio's address and a secret that the plugin and the studio know each other
  by. The studio keeps its copy of the secret with its keys. Both copies can be read by their
  owner alone, the secret is never sent or shown, and disconnecting removes both.
- A key you save goes into a file only you can read, and pages show its last four characters.
  The key OpenCode sends with a call is used for that call and for the verification that the
  call starts or makes due, and it is kept nowhere. A verification you start on the page uses
  the key you saved.
- OpenCode's database is opened read-only, and the place where it keeps its own keys is never
  read. Of a project only the id, the name and the folder are read. A card shows how a session
  begins, and that text is read each time and never saved. A proxy database, when the config
  names one, is opened read-only too, and four tables of it are read by name.

## When something is wrong

A command that cannot go on says why in one line and ends with a status other than 0.

| Status | When |
|---|---|
| `0` | the command did its work |
| `1` | `validate` found a difference or no stored scores, a fetch failed, a folder could not be used, the studio's port was taken, or a worker process stopped |
| `2` | a config that was named or needed is not there, a flag was wrong or a needed setting was missing, or the config, the rules file, a file a source names or a reference could not be read |
| `130` | you pressed Ctrl-C |

Replays that were done before a stop are kept, and the next run carries on from there. A
cache file that is damaged is started over, since everything in it can be worked out again.

A session file with a line the format does not allow is still listed and shown with every
line. It is not compared until the file is mended. A reference with such a line is refused,
since every session is held against it.

The studio reads its files again when the config, the rules file, a routes or question file,
OpenCode's database or a run file it could not read changes on disk, and when a run file is
added or removed. When they cannot be read, the pages keep showing the last read that worked,
under a line that says what could not be read again. A reference is looked up each time a
session is opened, so one that was added or mended shows on the next page.

A verification that stops without a result says why, and the button is there again. Building a
mechanism that was stopped goes on from the answers that are there, and nothing is paid for
twice.

## What is not built yet

- A reference from weights on your own GPU, collected by this program. References of that kind
  load and work, and another program has to collect their answers.
- A reference service. `oiv fetch` and the studio read from one, and none is part of this
  repository.
- Proofs for real traffic. No host the program knows of sends proofs yet, so the `proofs`
  adapter reads answers that lie in a folder. The program for FlashProve 2 judges one answer
  where that system judges a group, and it does not yet tie the proved token numbers to a
  text you sent ([spec/proofs.md](spec/proofs.md)).
- More rules for Guardrails than the one that picks the cheapest host that passed.
- Reports signed by whoever made them. A report carries a hash that shows when its file was
  changed, and that is no signature.
- A desktop wrapper around the studio.

## Tests

```sh
uv run pytest
```

The tests run on made-up data and on a stand-in for the router on this machine, and they send
nothing anywhere. They cover the readers with decoy secrets next to the data, redaction, the
scale and each mechanism, building a reference, the live gate, attacks, reports, every page,
odd and broken files, these docs, and rules the repository keeps for itself.

## License

The code is under the MIT license, in `LICENSE`. The studio's fonts are Atkinson
Hyperlegible Next and Atkinson Hyperlegible Mono, under the SIL Open Font License 1.1.
The font files and their license texts are in `src/oiv/studio/static/fonts`.
