# Authentications

A buyer who doubts a host can send some of its responses to somebody who knows what to look
for. That person, the authenticator, picks the mechanisms, weighs the evidence and sends a
result back. The host takes no part in this and learns nothing about it.

In this version both sides work in one studio on one machine, and only the admin sees them. No
request leaves that machine.

## What the buyer sends

A session holds a link, Send for authentication. A request needs at least 10 responses. 100
stand ready at first, and at most 300 go out at once.

OIV picks those that stand ready at random. It starts with the prompts that a mechanism can
read. It takes one response to each prompt before a second to any. It never looks at what a
response says. The session itself fixes the pick, so the same session gives the same pick each
time. A larger pick starts with the smaller one. Nobody can draw again until a pick suits them.

The buyer can also choose by hand, and the request says so. At the usual line an honest host
reads Differs in at most 1 reading of 100 ([evidence.md](evidence.md)). That holds for a pick
made at random. Somebody who sends only the odd responses can make an honest host read Differs.
The report of such a request leaves that promise out.

### What a copy holds

Each response goes out as an exact copy.

| Every copy | What it holds |
|---|---|
| `index` | the place of the response in its session |
| `kind` | what sort of response it is, such as `one-word`, `text`, `code` or `tools` |
| `prompt`, `response` | the two texts |

| A response to a test's prompt also has | What it holds |
|---|---|
| `test`, `question` | the test and the id of its prompt |
| `settings` | what the request asked for, such as the temperature |
| `reasoning`, `finish` | the thinking and the reason the response ended |
| `prompt_tokens`, `completion_tokens`, `reasoning_tokens` | the counts the host reported |
| `first_token` | how likely the host's model found each first word |

| A message of a coding session also has | What it holds |
|---|---|
| `steps` | one entry for each call to the model |
| `parts` | in each step the texts, the thinking and the tool calls with what came back |
| `finish`, `error`, `helper` | how the step ended, and if a helper of the program made it |
| `input`, `cache_read`, `cache_write`, `output`, `reasoning` | the counts of tokens |

It leaves out the host, the time and the price. It hides nothing else, so it holds what the
buyer typed and what a tool read from their files.

## What the authenticator does

The Authenticate page names the model that the responses claim to come from. It names neither
the host nor the session. It sorts the responses by kind, and each one opens.

1. Turn on the mechanisms to run. Each row says how many of the responses that mechanism can
   read. OIV works this out from the prompts and never from what the responses say.
2. Press Run. OIV reads the responses from the first on and stops at a line. The page shows how
   far each response moved the pointer. It counts in decibans, which a report calls points.
3. When the pointer stands between the lines, turn on another mechanism or ask the buyer for
   more responses.
4. Send the result. The rule of the scale gives it. The authenticator can hold a result back as
   Can't tell and can never send another one.

The same responses always come in the same order and get the same draws. So a run over more of
them repeats the last run and goes on from there. A line that the pointer reached stays
reached. The first run fixes the reference and the line of each mechanism. When a reference
changes after that, OIV refuses to go on.

## How many responses it takes

One response moves the pointer by at most 0.94 points toward Matches. So Matches takes at least
22 responses, and about 74 on average for a host that serves the real model. Differs takes
responses to at least 4 different prompts. So 10 responses can end at Differs or at Can't tell,
and never at Matches.

The page proposes how many more to ask for. With that many, more than 8 in 10 hosts that serve
the real model reach Matches.

## What this version cannot read

The text audit compares responses to the same prompt, so it needs a reference that holds the
buyer's prompt. No reference holds the prompts of somebody's own work. The responses of a
coding session can go out, and their request can only end at Can't tell.

## The guide

An authenticator knows more ways to look at a response than OIV can run. `guide` under
`[studio]` in the config names a file that lists them. The Authenticate page shows that list
under the mechanisms of OIV. It says how many of the sent responses hold what each one needs.
Verification mechanisms shows the list as a table. OIV runs none of them.

The file holds one JSON object on each line. `id`, `name`, `looks_for`, `runs_on` and `cost` are
text. `gives` says `decides` or `note`. `needs` is a list of words from this table. `measured` and
`source` can stand there too, and OIV skips every other field.

| Word | A response holds it when its copy has |
|---|---|
| `text` | a response that is not empty |
| `prompt` | the text of its prompt |
| `request` | the settings of its request. No message of a coding session has them |
| `prompt_count` | the count of tokens in the prompt |
| `response_count` | the count of tokens in the response |
| `seed` | a seed in its settings |
| `probabilities` | how likely each word was. No copy has this, since OIV keeps the first word's alone |
| `times` | the time of its first and its last word. No copy has them |
| `signature` | what a host signed. No copy has one |
| `maths` | OIV cannot tell. The mechanism reads only responses to maths prompts |
| `long_context` | OIV cannot tell. The mechanism reads only responses to prompts with a long context |

## The file of a request

The studio keeps one JSON file for each request, `authentications/<id>.json` in its data folder.
Only its owner can read the file. It holds the copies and with them every prompt and response
that went out. Delete on the Authenticate page removes it.

| Field | What it holds |
|---|---|
| `format` | `oiv-authentication/1` |
| `id`, `at` | the name of the request and when the buyer first sent responses, in seconds since 1970 |
| `model` | the model the responses claim to come from |
| `kind`, `reasoning` | the kind of session, and if the model thinks before it responds |
| `sent` | the copies, one list for each time the buyer sent some |
| `record` | every step, the oldest first |
| `parts`, `references` | what each mechanism found in its last run and what OIV compared with, as in a report ([results.md](results.md)) |
| `report` | the id of the report once the request ended |
| `buyer` | the session, its source, its host, when it began and the hash of its file. The Authenticate page never shows them |

### The record

Each step has `did` and `at`, and these.

| Step | What it holds |
|---|---|
| `sent` | `count` responses `of` so many that the session offered, `how` the buyer picked them, and the `digest`, a SHA-256 of the copies |
| `ran` | the `mechanisms`, how many responses they `read` `of` those sent, where the pointer stood `before` and `after`, and the `outcome` |
| `asked` | the `count` of responses the authenticator wants |
| `ended` | the `outcome` that went back to the buyer |

The report of a request keeps the record too, so a buyer can see how the result came about.
