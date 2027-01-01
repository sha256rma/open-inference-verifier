# Requests for an authentication

A buyer who doubts a host can send some of its responses to somebody who knows what to look
for. That person, the authenticator, picks the mechanisms, weighs the evidence and sends a
result back. The host takes no part in this and learns nothing about it.

In this version both sides work in one studio on one machine, and only the admin sees them. No
request leaves that machine.

## What the buyer sends

The older view of a session holds a link, Send for authentication. A request needs at least 10 responses. 100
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

The Requests page names the model that the responses claim to come from. It names neither
the host nor the session. It sorts the responses by kind, and each one opens.

1. Turn on the mechanisms to run. Each row says how many of the responses that mechanism can
   read. OIV works this out from the prompts and never from what the responses say. The
   mechanisms of OIV itself stand ready. A program of the config waits for you to turn it on,
   unless the text audit can read none of the responses.
2. Press Run. OIV reads the responses from the first on and stops at a line. The page shows how
   far each response moved the pointer. It counts in decibans, which a report calls points.
3. When the pointer stands between the lines, turn on another mechanism or ask the buyer for
   more responses.
4. Send the result. The rule of the scale gives it. The authenticator can hold a result back as
   Can't tell and can never send another one.

The same responses always come in the same order and get the same draws. So a run over more of
them repeats the last run and goes on from there. A line that the pointer reached stays
reached. The first run fixes the reference and the line of the text audit. When a reference
changes after that, OIV refuses to go on.

## How many responses it takes

One response moves the pointer by at most 0.94 points toward Matches. So Matches takes at least
22 responses, and about 74 on average for a host that serves the real model. Differs takes
responses to at least 4 different prompts. So 10 responses can end at Differs or at Can't tell,
and never at Matches.

The page proposes how many more to ask for. With that many, more than 8 in 10 hosts that serve
the real model reach Matches.

All of this holds while the text audit decides alone. Beside another mechanism its line lies
farther out, so it takes more responses.

## What this version cannot read

The text audit compares responses to the same prompt, so it needs a reference that holds the
buyer's prompt. No reference holds the prompts of somebody's own work. The responses of a
coding session can go out, and only a program of the config can judge them. Without one their
request ends at Can't tell.

## The guide

An authenticator knows more ways to look at a response than OIV can run. `guide` under
`[studio]` in the config names a file that lists them. The Requests page shows that list
under the mechanisms of OIV. It says how many of the sent responses hold what each one needs.
Verification mechanisms shows the list as a table. OIV runs none of them. One leaves the list
once the config names a program with its `id`.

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

## Several mechanisms that decide

The text audit decides alone until the config names a program that decides too. Then each of
them has a line of its own, and the first one at its line gives the result.

Each mechanism multiplies what the responses say into a number for Differs, which starts at 1.
With an honest host that number averages at most 1, however long a mechanism reads. So it ever
reaches 100, which is 20 decibans, in at most 1 reading of 100. Two mechanisms with that line
could make an honest host read Differs in up to 2 readings of 100. So they split the 1 in 100.
Each one gets a share of it, and a smaller share puts the line farther out.

| Share | The number has to reach | Line in decibans |
|---|---|---|
| 1 | 100 | 20 |
| 0.5 | 200 | 23 |
| 0.25 | 400 | 26 |
| 0.1 | 1,000 | 30 |

The shares add up to 1, so an honest host still reads Differs in at most 1 reading of 100. As
before, that takes a pick made at random. It holds in any order and for any moment to stop. It
also holds when two mechanisms see the same thing in the same responses. OIV never adds their
decibans up, since a sum would count that evidence twice.

The table starts from the usual line. When you set another one for the text audit, OIV starts
from yours. OIV fixes all lines when the buyer sends the first responses. They rest on the config
and on what the buyer sent, so nothing that the host sends back moves them. A mechanism that can
read nothing of what the buyer sent drops out and leaves its share to the others. A program that
the config names later gives a note.

The pointer follows the mechanism that stands closest to its own line. When one reaches Matches
and another one reaches Differs, Differs counts, also when Matches came first. Several references
of the text audit decide as one. The reference that explains the responses best speaks for all of
them.

When more responses come in, run each mechanism again. Until then it stays where it stood.

## A program as a mechanism

`[[program]]` in the config names a program of this computer that judges responses too. No page
and no other file can add one.

| Setting | What it holds |
|---|---|
| `id`, `name` | what files and pages call it. An id has lower-case letters, digits and dashes |
| `run` | the program and its arguments |
| `files` | the other files it reads, so that OIV notices when one changes |
| `models` | the models it can judge |
| `gives` | `decides` or `note` |
| `share` | its part of the 1 in 100, over 0 and under 1. A larger share brings its line closer. Only a program that decides has one |
| `needs` | what a response has to hold, in the words of the guide. The usual is `text` |
| `looks_for`, `cost` | what the Requests page says about it |
| `minutes` | how long it may take. The usual is 10 and the most is 1440 |

The shares of the programs for one model add up to less than 1. The text audit takes the rest.

### What a program gets

OIV calls it with the arguments from the config and adds two more. The first one is the model,
spelled as in the config. The second one is the path of a file with the responses. Each line of
that file holds one of them, in the order they count.

```json
{"n": 1, "prompt_id": "t1-fruit", "prompt": null, "response": "Apple"}
```

`prompt_id` names the prompt of a test. It is null for a coding session.

| When `needs` names | A line has |
|---|---|
| `text` | `response`, which is never empty |
| `prompt` | the text of the prompt in `prompt`, which is null otherwise |
| `request` | the settings of the request in `settings` |
| `seed` | `seed` |
| `prompt_count` | `prompt_tokens` |
| `response_count` | `completion_tokens` |

OIV leaves out each response that lacks something the program needs. The program learns neither
the host nor the session nor what another mechanism found.

### What a program gives back

For each `n` the program writes one line to its output.

```json
{"n": 1, "differs": 1.7, "matches": 0.6}
```

Both numbers are factors. One over 1 speaks for that result, and 1 says nothing. Each lies over 0
and is at most 1,000,000. `matches` stands in every line or in none. Without it the program can
never say Matches. OIV skips any other field.

OIV multiplies the factors of each kind and stops at the program's line. The pointer of the
program stands on the stronger side, in decibans. A product under 1 does not move it.

OIV cannot see if the factors are fair. Whoever writes the program has to show three things.

- `differs` averages at most 1 for the claimed model, whatever the earlier responses were.
- `matches` averages at most 1 for every model it means to rule out, whatever the earlier
  responses were.
- Both hold for the responses that the program gets, since OIV leaves the others out.

With several models to rule out, a program can keep one product for each of them and follow the
lowest one. `matches` then gives the step that the lowest product took. A single step may average
over 1 for one of the models. The limit on wrong results still holds. The lowest product never
passes the one kept for the model that wrote the responses. This also works for `differs` when a
model has several honest setups.

Take care with a program that compares every response with the same set of examples. Its factors
rise and fall together, and their product can average far over 1. To avoid that, add each response
to the examples before the program compares the next one.

### What a program may not do

OIV takes no number from a program that does one of these. The page says why, and what the other
mechanisms found stays.

- It looks ahead. OIV calls each program again with the first half of the lines alone. No factor
  may then move by more than one part in a billion.
- It changed since its first run on the request. OIV compares the SHA-256 of the program and of
  every file that `run` and `files` name.
- It gives a response another factor than in its first run.
- It skips a line, speaks of one twice or writes something else.
- It ends with an error, takes too long or writes more than 4 MB.

### What a program is shut off from

A program gets the texts of responses, so OIV shuts it off. No setting turns that off. Only macOS
offers a way that OIV uses, so a program runs on no other system.

- It reaches no network. It cannot ask macOS to reach one for it either, through a browser, a job
  or a service of the system.
- It works in a new folder, which goes away when it ends. It writes to that folder alone.
- It cannot read OIV's data folder, which holds the keys, or the folder of the config. OIV
  refuses a program that lies in one of these two or needs a file there.
- OIV gives it `PATH`, `HOME`, `TMPDIR` and `LC_ALL`, and no other variable.

Three doors stay open. A program can read the other files of its user, since the library or the
weights it needs may lie anywhere. It can see which variables the other programs of its user
started with. A child that starts a session of its own can outlive the run. That child still has
no network. It cannot write outside the folder, which is gone by then.

## The file of a request

The studio keeps one JSON file for each request, `authentications/<id>.json` in its data folder.
Only its owner can read the file. It holds the copies and with them every prompt and response
that went out. Delete on the Requests page removes it.

| Field | What it holds |
|---|---|
| `format` | `oiv-authentication/1` |
| `id`, `at` | the name of the request and when the buyer first sent responses, in seconds since 1970 |
| `model` | the model the responses claim to come from |
| `kind`, `reasoning` | the kind of session, and if the model thinks before it responds |
| `sent` | the copies, one list for each time the buyer sent some |
| `lines` | the line of each mechanism that can decide, by `text-audit` or by the `id` of a program. The first sending fixes them. It is empty where the text audit decides alone |
| `record` | every step, the oldest first |
| `parts`, `references` | what each mechanism found in its last run and what OIV compared with, as in a report ([results.md](results.md)) |
| `report` | the id of the report once the request ended |
| `buyer` | the session, its source, its host, when it began and the hash of its file. The Requests page never shows them |

### The record

Each step has `did` and `at`, and these.

| Step | What it holds |
|---|---|
| `sent` | `count` responses `of` so many that the session offered, `how` the buyer picked them, and the `digest`, a SHA-256 of the copies |
| `ran` | the `mechanisms`, how many responses they `read` `of` those sent, where the pointer stood `before` and `after`, and the `outcome` |
| `asked` | the `count` of responses the authenticator wants |
| `ended` | the `outcome` that went back to the buyer |

The report of a request keeps the record too, so a buyer can see how the result came about.
