# Open Inference Verifier

Find out if the host of an open model gives you that model's responses. Stop sending it calls
when it does not.

<p align="center">
  <img src="docs/figures/how-it-works.svg" width="100%" alt="A reference is made once for each model, from a source you trust. A session's responses are read against it, one at a time, and each response moves a pointer on one scale. The reading stops at the first of two lines, Matches or Differs, and the result goes into a report. It reads Can't tell when the responses run out between the lines.">
</p>

A host can serve a smaller model or a lower-precision copy under the model's name. Its text
does not show that.

Open Inference Verifier (`oiv`) compares a host's responses with a trusted reference for the same
model. It weighs the evidence that the host serves that model the way the reference does. A
local studio in your browser verifies the sessions you pick and can refuse calls to a host that
fails. OIV is early work. [spec/threats.md](spec/threats.md) says what it leaves open.

<p align="center">
  <img src="docs/figures/studio-session.png" width="100%" alt="A coding session open in the studio. Cards in the middle show what its model did, such as commands, edits and responses. On the right a tray holds ten frames. Six of them are filled with small pictures of samples, and the other four say what they need, such as a long response.">
</p>

<sub>Samples of a session on their way to an authentication, on made-up data.</sub>

## What you can do with it

| | In the studio | What happens |
|---|---|---|
| Audit | Sessions | Pick samples of what a model did in a coding session. |
| Audit | Authenticate | See the samples side by side, with the mechanisms that can read them. |
| Audit | Requests, for the admin | Read responses that a buyer sent and send a result back. |
| Prove | Sessions, for the admin | OIV verifies a host's proof against fingerprints from the model's maker or from somebody else you trust. |
| Pay | Guardrails | OpenCode's calls go only to the cheapest host that passed. |
| Report | Reports | Every verification leaves a report to open, download and print. |
| Attest | Verification mechanisms, for the admin | Build a reference for a model from a source you trust. |
| Attack | Attack, for the admin | See if a mechanism judges too strictly or too loosely. |

## Quick start

You need Python 3.12 or newer and uv. So far it runs on macOS only. In a clone of this
repository, run these.

```sh
uv sync
uv run oiv studio
```

`studio` serves local pages on port 8740 and opens them in a browser. Its first start writes
the example config to `~/.config/oiv/config.toml`, which lists OpenCode's conversations.

1. Press a session card to open it.
2. Drag what the model did into the ten frames, or press the plus on a card.
3. Press Authenticate. The next page shows your samples as pictures and lists the mechanisms.

The mechanisms on that page do not run yet. To see a result today, turn on the admin pages, open a
session, press Older view and press Verify inference. The result reads Matches, Differs or Can't
tell.

## Sessions

The sidebar shows Sessions and Authenticate, with Guardrails, Reports and Keys at its foot. The
config says where sessions lie, and OIV never changes them.

| Adapter | What it reads |
|---|---|
| `probe-runs` | Files with the responses to a set of test prompts, one file for each session ([spec/probe-runs.md](spec/probe-runs.md)). |
| `opencode` | The conversations OpenCode saves on this machine. |
| `proofs` | Responses that came with a proof ([spec/proofs.md](spec/proofs.md)). |

The list shows coding sessions. Untick Coding to see all of them. One dropdown picks a platform, OpenCode, Routstr or OpenRouter, or All platforms. A
`[[source]]` can name its `platform` ([spec/probe-runs.md](spec/probe-runs.md)). Another sorts
by Last updated, Created or Name. Drag the list's edge to resize it. A card shows the session's
name, its project and the start of its first message. The tag Active recently stays for 30
minutes after the last change.

An open session shows each thing its model did as a card, under the prompt it belongs to. Press a
card to read all of it. Buttons on top narrow the page down to one kind or one model. The tray on
the right has ten frames, and each says which kind of sample it needs. Authenticate opens once
every frame is full. You can add more samples, up to 40, and it costs the same.
[spec/samples.md](spec/samples.md) says what fits each frame and why.

A session that is not about code can be authenticated too. The page then says that this is
experimental.

<p align="center">
  <img src="docs/figures/studio-authenticate.png" width="100%" alt="The Authenticate page. Ten samples stand in a grid as small pictures. Commands look like dark screens, code keeps its indents and thinking is a string of dots. A list on the right names the mechanisms under who can run them, and those that need an expert are red. The pointer rests on one of them, and the samples it does not read have faded.">
</p>

<sub>Ten samples on the Authenticate page, on made-up data.</sub>

### Older view

With `admin = true` in the config, a session links to its older view. In an opened message there,
each tool call reads as one plain line, such as Ran a command, Read or Edited. It opens to its
details. Thinking folds under its first words. The model's text shows formatted.

The Verification pane holds one button, Verify inference. It says "Compared with" and the
reference's own label. A result comes with Open the report. For an OpenCode session, OIV sends
the host short prompts through the OpenRouter key you add under Keys. The pane first says how
many prompts it sends at most and what they cost. They hold nothing of your session. OpenCode
does not save which host responded, so the studio finds the host whose public price fits each
call's cost. When several hosts ask that price, it names none.

A model with no verification offers Build a verification. That page sends the model's maker, or
a host you trust, short prompts through your OpenRouter key. The responses become the
reference.

## Guardrails

Guardrails stand between OpenCode and OpenRouter.

1. Press Connect OpenCode, or run `uv run oiv connect opencode`. OpenCode needs no restart.
2. Turn Guardrails on. Choose how often OIV verifies a host again and what verifying may cost
   in an hour.
3. Use OpenCode as before. OIV verifies the cheapest host first, and the call waits. A host
   that Matches gets the calls, else OIV tries the next host up. When none passes, OpenCode
   shows why. A model without a verification goes on as it is.

OIV verifies calls in the chat form that OpenCode uses. Claude Code and Codex send theirs in other
forms. OIV refuses those for a model it can verify, and says why.

A hold stops the next call and nothing more. You pay nothing for a refused call. You did pay
for the calls before it, at most 10 calls between two verifications unless you choose another
number. Calls on their way at the same moment come on top. So do calls that go out while OIV
asks the host again. The host under test gets paid for its responses. You pay the router and the
router pays the host, so a receipt shows what the router reported.

A verification can end with neither Matches nor Differs. That host's next try comes after 1
minute, and after 2, 4 and 8 minutes when that happens again in a row. No new verification
starts once the last hour's runs reach your limit, which is $1 unless you choose another
amount.

Every call leaves a receipt. While the studio is off, OpenCode's calls end at once with a
sentence that says so. The plugin sends calls only to a studio that proves itself, so a program
that takes its port gets nothing. This command takes the plugin out, with the studio running or
not.

```sh
uv run oiv disconnect opencode
```

[spec/live.md](spec/live.md) holds the details.

<p align="center">
  <img src="docs/figures/studio-live.png" width="100%" alt="The Guardrails page with Guardrails on. One card reads Verified for a model through one host, with the hosts listed cheapest first. A second card reads Not verified for a model without a verification. Under them you choose how often OIV verifies again and what that may cost in an hour. Four figures count the calls paid and held back, and a side card says that OpenCode is connected.">
</p>

<sub>Guardrails with one verified host, on made-up data.</sub>

## How a verification works

1. A source you trust sends the real model short prompts, many times each. Its responses form a
   reference.
2. OIV takes the host's responses to the same prompts from a session, or asks the host.
3. OIV places each response among the reference's responses to the same prompt. A usual response
   moves a pointer toward Matches, and an unusual one toward Differs.
4. OIV stops at the first response that brings the pointer to a line. The lines stand 20 points
   either way, which is odds of 100 to 1, unless you set others.

<p align="center">
  <img src="docs/figures/scale.svg" width="100%" alt="Two readings of made-up responses on the scale, each drawn as the way the pointer took between two dotted lines. The first reaches the upper line, Matches +20, after 115 responses. The second reaches the lower line, Differs −20, after 5 responses.">
</p>

| Result | What it says | What it does not say |
|---|---|---|
| Matches | the pointer reached the upper line. OIV found no difference against a host that gives an unusual response 3 times in 10 | which weights the host runs. A smaller change, or one where no prompt looks, can read the same |
| Differs | the pointer reached the lower line. An honest host gets there with a chance of at most 1% | why the responses differ. The host may run another version, another setup or another model |
| Can't tell | the responses ran out between the lines, or OIV could compare too little | anything for either side |

Token counts and first-token probabilities ride along as notes. A host can report any number,
so a note never counts toward Matches ([spec/evidence.md](spec/evidence.md)).

Every response of a reading opens in its report. You see the prompt, the host's response, the
real model's responses to the same prompt and the points. OIV takes these texts from the
session and the reference, so the report file holds none of them.

<p align="center">
  <img src="docs/figures/studio-report.png" width="100%" alt="The evidence part of a report. On the left the pointer's way over 86 responses ends on the upper line, Matches +20, with a ring around response 41. On the right stands that response. The prompt asks for one thing from shelf 17, this host said Rope, the real model said blanket 27 times and saddle 13 times and never rope, and the pointer moved down by 6 points.">
</p>

<sub>One response behind a result, on made-up data.</sub>

- A result can only be as good as its reference. One made from a host's responses says how close
  others come to that host.
- Other software around the same weights can change responses. A reference can hold such honest
  setups, and responses that match one of them match.
- An honest host reads Differs in at most 1 reading in 100 at the usual line. Ask the host
  again before you act on one result.
- A proof reads Holds, Does not hold or Can't tell. It counts for a model only against
  fingerprints from somebody other than the host, named in the config. It speaks for its one
  response alone.
- OIV judges a host on test prompts, never on your calls. A host can tell the two apart. It
  can respond to the prompts with the real model and to your calls with another. Repeating one
  saved response of the real model also reads Matches.

[spec/evidence.md](spec/evidence.md) explains the points and the 1%.
[spec/results.md](spec/results.md) lists the lines, the notes and what a report keeps.

## Admin pages

Four pages serve the owner. They show only with `admin = true` under `[studio]` in the config.
Without it their addresses respond with "not found", and no page links to them. The admin also
sees each mechanism and its switch in a session's Verification pane.

### Requests

A buyer can send responses of a session to somebody who knows what to look for. So far both
work in one studio, for the admin alone, and no request leaves your machine.

1. In the older view of a session, press Send for authentication. At least 10 responses go out. OIV picks them at
   random unless you choose them by hand.
2. The Requests page shows them sorted by kind, without the host's name. Turn on the
   mechanisms to run, and watch how far each response moves the pointer.
3. Ask the buyer for more responses, or send the result that the evidence gives. You can hold a
   result back as Can't tell and never send another one.

`guide` under `[studio]` names a list of mechanisms that OIV cannot run yet. The page then says
which of the responses hold what each one needs.

`[[program]]` names a program of your computer that judges responses too. It runs without a
network, and OIV fixes its line before anybody reads a response.

[spec/authentication.md](spec/authentication.md) says what goes out and what a request keeps.

### Hot models

This page lists open models that many people want, with what a host gains from a cheaper copy.
Another program writes the list, one file a day. `models` under `[studio]` in the config names
its folder. OIV reads the files and opens no connection for this page. A number that nobody
read shows as missing, with the reason.

### Verification mechanisms

A mechanism compares one thing a host sends with what the real model sends.

| Mechanism | What it compares | What it decides |
|---|---|---|
| Text audit | the host's responses with the real model's responses, one at a time on a scale | Matches or Differs |
| Token count | how many tokens the host counted in each prompt | nothing, it is a note |
| First-token probabilities | how likely the host's model found each first word | nothing, it is a note |
| Proof | nothing, since it verifies the proof a host sent along against the fingerprints you trust | Matches or Differs |

The first three need a reference. Under Reference source you pick who gives them, such as a
reference service or yourself. Add a mechanism builds one in four steps.

1. Choose what it compares with the reference.
2. Choose whose responses count as the real model's, such as a host, a server or a past session.
3. Choose the prompts. The model can write new ones that no host learned.
4. Start the run, which shows its most cost first.

<p align="center">
  <img src="docs/figures/studio-mechanisms.png" width="100%" alt="The page of verification mechanisms as the admin sees it. The reference source is on top. A table lists each mechanism with what a host has to send for it, its models, its source and a switch. Every mechanism has an ATTACK button, and the admin pages sit at the bottom of the left bar.">
</p>

<sub>The admin's page of mechanisms, on made-up data.</sub>

### Attack

The Attack page swaps responses of a verified session for another model's and shows what each
mechanism makes of that. A line or mark you move there holds from then on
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

Every command reads `~/.config/oiv/config.toml`, the file in `OIV_CONFIG`, or the file you
pass. If the usual file is missing, `studio` writes the example there, and the other commands
use built-in settings. OIV refuses a config that holds a section or a setting it does not know,
or a value of the wrong kind. The refusal names what it found.

```sh
uv run oiv studio --config /path/to/config.toml
uv run oiv connect --config /path/to/config.toml
uv run oiv disconnect --config /path/to/config.toml
uv run oiv fetch --config /path/to/config.toml
uv run oiv replay --config /path/to/config.toml
uv run oiv validate --config /path/to/config.toml
```

## Fetching references

`oiv fetch` downloads reference folders from a service that speaks the format in
[spec/reference.md](spec/reference.md).  This repository holds no service.

```sh
uv run oiv fetch --url https://service.example/references --token-file ~/.config/oiv/service-token
```

The token stays in a file, off the command line. The command holds each file to the size and
hash the service states and follows no redirect. It writes references under
`~/.cache/oiv/references` and prints a `[[reference]]` entry for the config. With `[service]`
set, `uv run oiv fetch` suffices.

A fetch that fails or is stopped from the keyboard leaves the folder as it was. The folders are
for this account alone. The command warns when other accounts can read the token file.

## Replaying every session

`oiv replay` works on many sessions at once and still uses the older reading. A rules file says
which mechanism runs on which responses. The command weighs each reading in decibans against your
other sessions ([spec/reading.md](spec/reading.md)). The studio uses neither the rules nor
these weights.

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

Name the file as `rules` under `[studio]` in the config. [spec/rules.md](spec/rules.md) lists
every setting. A second run replays nothing until a session file, the rules or a reference
changes.

## Privacy

Everything runs on your machine, and the studio listens on 127.0.0.1 only. It sends only in
these cases.

| When | Where it goes | What is in it |
|---|---|---|
| OIV sends a host prompts, to verify it or to build a verification | the router, or the server you named | test prompts and your key |
| OpenCode is connected | OpenRouter | the calls as OpenCode made them, with the host that passed and your key |
| You press Show the hosts or Find the host, or Guardrails start a verification with a list older than an hour | OpenRouter's public list | the model's name |
| You press Look them up | OpenRouter's public list and Hugging Face | the model's name |
| You run `oiv fetch` or add a reference source | the address you gave | that service's token |

- OIV sends nothing of your past sessions anywhere.
- The studio keeps what you make in `~/.local/share/oiv`. Only the owner can read it. A report
  and a receipt hold no prompt and no response. A request for an authentication does hold prompts
  and responses, the ones you sent. So does an authentication, which keeps the samples you
  picked.
- The cache folder (`~/.cache/oiv` unless the config says otherwise) keeps what OIV can work
  out again. It holds none of your prompts and responses. `oiv validate` saves its last table
  beside the database as `validation.txt`. The database and the table can be read by their
  owner alone.
- `oiv fetch` writes each reference it downloads as a folder under `~/.cache/oiv/references`,
  or under the folder you name with `--into`. A reference holds nothing of yours. Deleting the
  cache folder removes the cache and the references fetched into it. A folder you named with
  `--into` is yours to delete.
- The studio refuses requests to another host name and forms from another site, and loads
  nothing from elsewhere.
- OIV masks secrets before it shows anything. It knows some by their shape. These are ecash
  tokens (`cashuA...`), private keys (`nsec1...` and blocks that say `PRIVATE KEY`) and API keys
  (`sk-...`). It also knows the tokens of services that programmers use, which start with `gh`,
  `github_pat_`, `AKIA`, `xox`, `AIza` or `hf_`. It masks the credentials after `Bearer`, `Basic`
  or an `Authorization` header, and the user and password inside an address.
- It knows other secrets by their name, such as `token`, `api_key`, `authorization`, `mnemonic`
  or `password`. The name counts at any depth, in text that holds JSON and in a `name=value`
  pair. In a header line of plain text it also counts for cookies and for names that end in
  `api-key`. OIV masks a secret under any other name, such as `service_token`, only when its
  value has one of those shapes. OIV leaves out token probabilities that spell out masked text.
- Connecting OpenCode writes one folder, `plugins/oiv` in OpenCode's config folder. It holds
  the plugin, the studio's address and a secret that the plugin and the studio share. Only the
  owner can read either copy. OIV never sends or shows it, and disconnecting removes both.
- A key you save goes into a file only you can read. Pages show its last four characters. OIV
  uses an OpenCode call's key for that call and any verification it starts or makes due. It
  keeps the key nowhere. A verification you start on the page uses the key you saved.
- OIV opens OpenCode's database read-only and never reads OpenCode's own keys. Of a project it
  reads only the id, the name and the folder. It never saves the start of a session that a card
  shows. It opens a proxy database read-only too, and reads four of its tables by name.

## When something is wrong

A command that cannot go on says why in one line and ends with a status other than 0.

| Status | When |
|---|---|
| `0` | the command did its work |
| `1` | `validate` found a difference or no stored scores. A fetch failed. A folder could not be used. The studio's port was taken. A worker process stopped. |
| `2` | A config that was named or needed is not there. A flag was wrong, or a needed setting was missing. The config, the rules file, a file a source names or a reference could not be read. |
| `130` | you pressed Ctrl-C |

Replays done before a stop are kept, and the next run carries on from there. A damaged cache
file is started over.

OIV lists a session file with a line the format does not allow and shows every line. It is not
compared until the file is mended. OIV refuses a reference with such a line.

The studio reads its files again when one of these changes.

- the config
- the rules file
- a routes or prompt file
- OpenCode's database
- a run file it could not read

It does the same when a run file is added or removed. If that fails, the pages keep the last
read that worked, under a line that says what could not be read again. A reference is looked up
each time a session is opened.

A verification that stops without a result says why, and the button comes back. A stopped build
goes on from the responses it has, and you pay for nothing twice.

## What is not built yet

- The mechanisms on the Authenticate page. It lists them and runs none.
- A reference from weights on your own GPU, collected by this program. Another program has to
  collect such responses.
- A reference service. `oiv fetch` and the studio read from one.
- Proofs for real traffic. No known host sends proofs yet, so the `proofs` adapter reads a
  folder. The program for FlashProve 2 judges one response. It does not yet tie the proved tokens
  to a text you sent ([spec/proofs.md](spec/proofs.md)).
- More rules for Guardrails than the one that picks the cheapest host that passed.
- Signed reports. A report's hash shows a changed file but signs nothing.
- A desktop wrapper around the studio.

## Tests

```sh
uv run pytest
```

The tests use made-up data and send nothing anywhere.

## License

The code is under the MIT license, in `LICENSE`. The studio's fonts are Atkinson Hyperlegible
Next and Atkinson Hyperlegible Mono, under the SIL Open Font License 1.1. The font files and
their license texts lie in `src/oiv/studio/static/fonts`.
