# Open Inference Verifier

Find out if the host you pay for an open model gives you that model's answers, and stop
sending it calls when it does not.

<p align="center">
  <img src="docs/figures/how-it-works.svg" width="100%" alt="A reference is made once for each model, from a source you trust. A session's answers are read against it, one at a time, and each answer moves a pointer on one scale. The reading stops at the first of two lines, Matches or Differs, and the result goes into a report. It reads Can't tell when the answers run out between the lines.">
</p>

When you buy inference for an open model, you get text back and a model name on the invoice.
Nothing in the text shows which model wrote it. A host can run a smaller model, a
lower-precision copy or other software under the same name, and you cannot see it in the
answers.

Open Inference Verifier (`oiv`) weighs the evidence that a session was served the way a
trusted reference for the same model is served. It reads a host's answers one at a time and
stops once the evidence suffices for Matches or for Differs. OIV runs as a local studio in your
browser. It lists the sessions you had with open models and verifies the ones you pick. It can
also stand between OpenCode and OpenRouter and refuse calls to a host that does not pass. The
program is early work. [spec/threats.md](spec/threats.md) says what it leaves open.

<p align="center">
  <img src="docs/figures/studio-session.png" width="100%" alt="A session open in the studio after it was verified. The list of sessions is on the left and the questions of the open session are in the middle. On the right the result reads Matches, enough after 56 of 440 answers, over a scale that shows the way the pointer took to the upper line, with two notes under it.">
</p>

<sub>A session that was verified, on made-up data.</sub>

## What you can do with it

| | In the studio | What happens |
|---|---|---|
| Audit | Sessions | You open a past session and press Verify inference. OIV reads the answers against a reference one at a time while you watch, until the evidence suffices. |
| Prove | Sessions | A host can send a proof with its answer. OIV verifies the proof on your machine, against the fingerprints you trust, from the model's maker or from somebody else you trust. |
| Pay | Guardrails | OpenCode's calls go to the cheapest host that passed a verification. OIV never sends a call it holds back, so you pay nothing for it. You did pay for the calls before it. |
| Report | Reports | Every verification leaves a report you can open, download and print. |
| Attest | Verification mechanisms, for the admin | You build a reference for a model from a host you trust. Its card shows a fingerprint of the answers and one hash over the weight files the model's maker published. |
| Attack | Attack, for the admin | You swap some answers for another model's and see if a mechanism judges too strictly or too loosely. |

## Quick start

You need Python 3.12 or newer and uv. So far the program runs on macOS only. Clone this
repository and run these from its folder.

```sh
uv sync
uv run oiv studio
```

`studio` serves local pages on port 8740 and opens them in a browser. On its first start it
writes the example config to `~/.config/oiv/config.toml`. That config lists the conversations
OpenCode saves on this machine. Its comments show how to add folders of other sessions and
references you already have.

1. Sessions holds one card for each past session. Press a card to open it.
2. Press a message to unfold it. OIV measures nothing yet.
3. In the Verification pane, press Verify inference. The pointer moves while OIV reads the
   answers.
4. The result reads Matches, Differs or Can't tell. Open the report from there.

## Sessions

The sidebar shows Sessions, Guardrails and Reports. A source in the config says where sessions
lie. OIV reads them in place and never changes them.

| Adapter | What it reads |
|---|---|
| `probe-runs` | Files with the answers to a set of test questions, one file for each session ([spec/probe-runs.md](spec/probe-runs.md)). |
| `opencode` | The conversations OpenCode saves on this machine. |
| `proofs` | Answers that came with a proof ([spec/proofs.md](spec/proofs.md)). |

- One dropdown picks a platform, OpenCode, Routstr or OpenRouter, with All platforms first. It
  lists the platforms that have a session. A `[[source]]` can name its `platform`
  ([spec/probe-runs.md](spec/probe-runs.md)).
- A second dropdown sorts the list by Last updated, Created or Name.
- Drag the edge of the list to change its width.
- A card shows the session's name, its project and the start of its first message. It carries
  the tag Active recently for 30 minutes after the session last changed.

An opened message reads like a conversation. Each tool call shows as one plain line, such as
Ran a command, Read or Edited, and opens to its details. Thinking folds under its first words.
The model's text shows as formatted text.

The Verification pane holds one button, Verify inference. It names what OIV compares the answers
with, as "Compared with" and the reference's own label. After a verification it shows the
result and Open the report.

A session that holds answers to a reference's questions needs nothing sent. An OpenCode session
holds none of them, so OIV asks its host. That needs an OpenRouter key, which you add under Keys.

- OpenCode does not save which host answered. The studio reads OpenRouter's public price list
  and finds the host whose price fits what each call cost. When several hosts ask the same
  price, it says so and names none.
- Before you press the button, the page says how many short questions the host gets at most
  and what they cost at most. The asking stops once the evidence suffices. The questions hold
  nothing of your session.

A model with no verification offers Build a verification. That one page asks the real model's
maker a set of short questions through your OpenRouter key. When the maker does not serve the
model on OpenRouter, you choose a host you trust. The answers become the reference.

## Guardrails

Guardrails stand between a program on your machine and OpenRouter.

1. Press Connect OpenCode, or run `uv run oiv connect opencode`. Either one puts a small plugin
   into a folder of its own in OpenCode's config folder. OIV leaves your own config alone, and
   OpenCode needs no restart.
2. Turn Guardrails on. Choose how often OIV verifies a host again and what verifying may cost in
   an hour.
3. Use OpenCode as before. The model comes from each call. When a verification exists for it,
   OIV verifies the cheapest host first, and the call waits for the result. A host that Matches
   gets the calls. If it does not pass, the next verification moves one host up, from the
   cheapest to the dearest. When no host passes, OpenCode shows why and OIV never sends the
   call. A model without a verification goes on as it is, and the page offers to build one.

A hold stops the next call and nothing more. OIV never sends a refused call, so you pay nothing
for it. You did pay for the calls that went out before a verification failed. Unless you choose
another number, that makes at most 10 calls between two verifications. Calls on their way at the
same moment come on top. So do calls that go out while OIV asks the host again.

The questions of a verification cost money too, and the host under test gets it. You pay the
router and the router pays the host. So the dollars on a receipt and in a report show what the
router reported.

A verification can end with neither Matches nor Differs. For that host, the next try comes
after 1 minute, and after 2, 4 and 8 minutes when that happens again in a row. No verification
starts once those of the last hour cost what you allow, which is $1 unless you choose another
amount. A call whose bill never came counts as the most it can have cost. So the count never
comes to less than what you paid.

Every call leaves a receipt with its host, its tokens, the cost the router reported and the
report that allowed it.

While OpenCode is connected, it reaches OpenRouter through the studio only. While the studio is
off, a call ends at once with a sentence that says so, and OpenCode sends nothing. The plugin
lets a call go only to a studio that proved itself. So another program on the studio's port
gets no call and no key. This command takes the plugin out again, with the studio running or
not.

```sh
uv run oiv disconnect opencode
```

[spec/live.md](spec/live.md) says what OIV sends, holds back and keeps.

<p align="center">
  <img src="docs/figures/studio-live.png" width="100%" alt="The Guardrails page as it looked before. One card names the guarded host with its result and what happens to its calls, and a second one says that OpenCode is connected. Four figures count what was paid and held back, and a table holds a receipt for each call.">
</p>

## How a verification works

A host says which model it serves. OIV tests that claim with questions whose answers it already
holds.

1. Somebody builds a reference. A source you trust asks the real model a set of short
   questions, many times each, and keeps every answer. OIV calls those answers a reference.
2. OIV gets the host's answers to the same questions. A stored session may hold them already.
   Otherwise OIV asks the host through your OpenRouter key. Nothing of your session goes out.
3. Each answer moves a pointer. OIV places the host's answer among the reference's answers to
   the same question. A usual answer moves the pointer toward Matches. An unusual one moves it
   toward Differs.
4. OIV stops once the evidence suffices. The two lines stand 20 points either way, which is
   odds of 100 to 1, unless you set others. OIV stops at the first answer that brings the
   pointer to a line.

<p align="center">
  <img src="docs/figures/scale.svg" width="100%" alt="Two readings of made-up answers on the scale, each drawn as the way the pointer took between two dotted lines. The first reaches the upper line, Matches +20, after 115 answers. The second reaches the lower line, Differs −20, after 5 answers.">
</p>

| Result | What it says | What it does not say |
|---|---|---|
| Matches | the pointer reached the upper line. OIV found no difference against a host that gives an unusual answer 3 times in 10 | which weights the host runs. A smaller change, or one where no question looks, can read the same |
| Differs | the pointer reached the lower line. A host that serves what the reference's source serves gets there with a chance of at most 1% | why the answers differ. The host may run another version, another setup or another model |
| Can't tell | the answers ran out between the lines, or OIV could compare too little | anything for either side |

Two notes travel with a result. A host can report any number it likes, so a note never counts
toward Matches ([spec/evidence.md](spec/evidence.md)).

- Token count. A model cuts each question into pieces called tokens, and the host reports how
  many it counted. The same model counts the same number for the same question.
- First-token probabilities. Some hosts report how likely the model found the first piece of
  its answer. The same model reports nearly the same numbers each time.

What a result cannot say.

- No result says why, and none speaks about a host's honesty.
- A result can only be as good as its reference. A reference made from a host's answers shows
  how close others come to that host, and not which weights it runs.
- A host can differ from the maker's own service because of the software around the same
  weights. A reference can hold answers from such honest setups, and answers that match one of
  them match.
- An honest host reads Differs in at most 1 reading in 100 at the usual line. Ask the host
  again before you act on one result.
- A proof reads Holds, Does not hold or Can't tell. One that holds shows that the answer fits
  what the proof commits to, within the limits its verifier names. It counts for a model only
  when it holds against fingerprints from somebody other than the host, named in the config.
  It speaks for this one answer and says nothing about other answers of the same host.
- OIV judges a host on test questions. A host can tell the two apart. Test questions stay
  short, and the reference fixes the set they come from. A host can answer them with the real
  model and other calls with another model, and no result shows that. It can also give a saved
  answer of the real model again and again. The scale takes every answer by itself, so such a
  session reads Matches. The Attack page shows it.

[spec/evidence.md](spec/evidence.md) says where the points come from and why the 1% holds.
[spec/results.md](spec/results.md) lists the lines, the notes, what OIV asks a host and what a
report keeps. [spec/threats.md](spec/threats.md) lists every limit.

## Admin pages

Two pages serve the owner who builds and tests verifications. They show only with
`admin = true` under `[studio]` in the config. Without it their addresses answer "not found",
and no page links to them. The admin also sees the list of mechanisms in a session's
Verification pane, with a switch for each.

### Verification mechanisms

A mechanism holds one thing a host sends against what the real model sends for the same
question.

| Mechanism | What it compares | What it decides |
|---|---|---|
| Text audit | the host's answers with the real model's answers, one at a time on a scale | Matches or Differs |
| Token count | how many tokens the host counted in each question | nothing, it is a note |
| First-token probabilities | how likely the host's model found each first word | nothing, it is a note |
| Proof | nothing, since it verifies the proof a host sent along against the fingerprints you trust | Matches or Differs |

The first three need a reference, a set of answers known to come from the real model. You
choose who gives you references, one source at a time, under Reference source. It can be a
reference service, somebody else's service that you add on the page, or yourself.

Press Add a mechanism to build one of your own in four steps.

1. Choose what the new mechanism compares with the reference.
2. Choose whose answers count as the real model's. That can be a host on OpenRouter, a server
   of your own, a past session with many answers to each question, or a reference you have.
3. Choose what OIV asks. The model can write new questions, so they stand in no list a host
   could have learned from. A host that OIV verifies often sees all of them in time. It cannot
   know which of them come next.
4. See what it costs at most and start the run. OIV asks every question many times, and the
   answers become the reference. Where token probabilities count as well, a few more answers
   show how much the numbers of the same model vary.

The new mechanism then works on past sessions and in Guardrails like the others.

<p align="center">
  <img src="docs/figures/studio-mechanisms.png" width="100%" alt="The page of verification mechanisms. The reference source is on top, and a table lists each mechanism with what a host has to send for it, the models it is for, its source and a switch.">
</p>

### Attack

The Attack page takes one verified session. It swaps some answers for another model's and
shows what a mechanism makes of honest and attacked sessions. There you can move the line of
the text audit or the mark of a note. OIV uses the new value from then on
([spec/results.md](spec/results.md)).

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

Every command reads `~/.config/oiv/config.toml`, or the file the `OIV_CONFIG` variable names,
or the file you pass. When none lies at the usual place, `studio` writes the example there.
`connect`, `disconnect` and `fetch` then go on with what the program takes when nothing is set.
A file you pass has to exist, and OIV writes none in its place. A config with a section or a
setting the program does not know, or with a value of the wrong kind, is refused with a
sentence that names it.

```sh
uv run oiv studio --config /path/to/config.toml
uv run oiv connect --config /path/to/config.toml
uv run oiv disconnect --config /path/to/config.toml
uv run oiv fetch --config /path/to/config.toml
uv run oiv replay --config /path/to/config.toml
uv run oiv validate --config /path/to/config.toml
```

## Fetching references

A reference service hands out reference folders to whoever holds its token. This repository
holds no service. `oiv fetch` downloads from one that speaks the format in
[spec/reference.md](spec/reference.md).

```sh
uv run oiv fetch --url https://service.example/references --token-file ~/.config/oiv/service-token
```

The command reads the token from a file, so you never type it on a command line. It holds every
file to the size and hash the service states and follows no redirect. It writes each reference
as a folder under `~/.cache/oiv/references`. Then it prints a `[[reference]]` entry for each
folder, which you paste into the config. You can also set the address and the token file in the
config, under `[service]`, and then `uv run oiv fetch` suffices.

A fetch that fails or is stopped from the keyboard leaves the folder as it was. The folders the
command makes are for this account alone. The command says so in one line when other accounts
can read the token file.

A service you add on the Verification mechanisms page works the same way. OIV fetches into the
studio's own data folder, and the service needs no entry in the config.

## Replaying every session

`oiv replay` works on many sessions at once, and it still uses the older reading and not the
scale. It runs each past session through a rules file. The file says which mechanism runs on
which answers and how often. The command weighs each reading in decibans by how common it is
among your other sessions ([spec/reading.md](spec/reading.md)). The studio uses neither the
rules nor these weights.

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
| You verify a session whose host OIV has to ask, build a verification from a host, or Guardrails verify a host | the router, or the server you named | test questions and your key |
| OpenCode is connected | OpenRouter | the calls as OpenCode made them, with the host that passed and your key |
| You press Show the hosts or Find the host, or Guardrails start a verification with a list older than an hour | OpenRouter's public list | the model's name |
| You press Look them up | OpenRouter's public list and Hugging Face | the model's name |
| You run `oiv fetch` or add a reference source | the address you gave | that service's token |

- OIV reads your past sessions where they are. It sends nothing of them anywhere and copies
  nothing into this repository.
- The studio keeps what you make in `~/.local/share/oiv`, which means keys, questions,
  references, answers to test questions, reports, receipts and your choices. A report and a
  receipt hold no prompt and no answer. Only the owner can read anything there.
- The cache folder (`~/.cache/oiv` unless the config says otherwise) keeps what OIV can work
  out again. That means a summary of each session, readings, results and a few facts about each
  reference. It holds none of your prompts and answers. `oiv validate` saves its last table
  beside the database as `validation.txt`. The database and the table can be read by their
  owner alone. When you remove a session file, OIV erases what it kept for it on its next run.
- `oiv fetch` writes each reference it downloads as a folder under `~/.cache/oiv/references`,
  or under the folder you name with `--into`. A reference holds the answers the service
  collected, each with its question's id, and nothing of yours.
- Deleting the cache folder removes the cache and the references fetched into it. A folder you
  named with `--into` is yours to delete.
- The studio refuses requests addressed to another host name and forms sent by another site.
  Its pages load nothing from other origins. Fonts, styles and scripts come from the studio
  itself.
- OIV masks secrets before it shows anything. It knows some by their shape, namely ecash tokens
  (`cashuA...`), private keys (`nsec1...`), API keys (`sk-...`), the credentials after `Bearer`
  or `Basic`, the credentials after an `Authorization` header, and the user and password inside
  an address. It knows others by the name they are kept under, such as `token`, `api_key`,
  `authorization`, `mnemonic` or `password`. The name counts at any depth of a structure, in
  text that holds JSON, and in a `name=value` pair. A secret under a longer name such as
  `service_token`, or after such a name in a header line of plain text, is masked only when the
  value has one of those shapes. OIV leaves out an answer's token probabilities when its tokens
  spell out masked text.
- Connecting OpenCode writes one folder, `plugins/oiv` in OpenCode's config folder. It holds the
  plugin, the studio's address and a secret by which the plugin and the studio know each other.
  The studio keeps its copy of the secret with its keys. Only the owner can read either copy.
  OIV never sends or shows the secret, and disconnecting removes both copies.
- A key you save goes into a file only you can read, and pages show its last four characters.
  OIV uses the key OpenCode sends with a call for that call and for the verification that the
  call starts or makes due. It keeps that key nowhere. A verification you start on the page uses
  the key you saved.
- OIV opens OpenCode's database read-only and never reads the place where OpenCode keeps its own
  keys. Of a project it reads only the id, the name and the folder. A card shows how a session
  begins. OIV reads that text each time and never saves it. It opens a proxy database, when the
  config names one, read-only too, and reads four of its tables by name.

## When something is wrong

A command that cannot go on says why in one line and ends with a status other than 0.

| Status | When |
|---|---|
| `0` | the command did its work |
| `1` | `validate` found a difference or no stored scores, a fetch failed, a folder could not be used, the studio's port was taken, or a worker process stopped |
| `2` | a config that was named or needed is not there, a flag was wrong or a needed setting was missing, or the config, the rules file, a file a source names or a reference could not be read |
| `130` | you pressed Ctrl-C |

Replays that finished before a stop are kept, and the next run carries on from there. A damaged
cache file is started over, since OIV can work out everything in it again.

OIV still lists a session file with a line the format does not allow, and shows every line. It
is not compared until the file is mended. OIV refuses a reference with such a line, since it
holds every session against it.

The studio reads its files again when the config, the rules file, a routes or question file,
OpenCode's database or a run file it could not read changes on disk, and when a run file is
added or removed. When it cannot read them, the pages keep showing the last read that worked,
under a line that says what could not be read again. A reference is looked up each time a
session is opened, so one you added or mended shows on the next page.

A verification that stops without a result says why, and the button comes back. A build of a
mechanism that you stopped goes on from the answers it has, and you pay for nothing twice.

## What is not built yet

- A reference from weights on your own GPU, collected by this program. References of that kind
  load and work, and another program has to collect their answers.
- A reference service. `oiv fetch` and the studio read from one, and this repository holds none.
- Proofs for real traffic. No host the program knows of sends proofs yet, so the `proofs`
  adapter reads answers that lie in a folder. The program for FlashProve 2 judges one answer
  where that system judges a group. It does not yet tie the proved token numbers to a text you
  sent ([spec/proofs.md](spec/proofs.md)).
- More rules for Guardrails than the one that picks the cheapest host that passed.
- Reports signed by whoever made them. A report carries a hash that shows when somebody changed
  its file, and that is no signature.
- A desktop wrapper around the studio.

## Tests

```sh
uv run pytest
```

The tests run on made-up data and on a stand-in for the router on this machine. They send
nothing anywhere. They cover the readers with decoy secrets next to the data, redaction, the
scale and each mechanism, building a reference, the live gate, attacks, reports, every page,
odd and broken files, these docs, and rules the repository keeps for itself.

## License

The code is under the MIT license, in `LICENSE`. The studio's fonts are Atkinson Hyperlegible
Next and Atkinson Hyperlegible Mono, under the SIL Open Font License 1.1. The font files and
their license texts lie in `src/oiv/studio/static/fonts`.
