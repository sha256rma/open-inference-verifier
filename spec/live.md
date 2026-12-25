# Guardrails

The studio can stand between a program on your machine and OpenRouter. The program sends its
calls to `http://127.0.0.1:8740/v1`, and the studio passes them on to
`https://openrouter.ai/api/v1`. With Guardrails on, a call goes only to a host whose answers
matched the real model. OIV refuses a call that finds no such host, before the call leaves
your machine.

## The one rule

Guardrails have one switch and two settings. Verify again every 5, 10, 25 or 50 calls, and
spend at most a set amount an hour on verifying. Each setting saves when it changes. A change
keeps what OIV verified so far.

1. OIV takes the model of a chat call from the call itself. It refuses a call that names no
   model, with these words.
   "This call names no model, so Guardrails cannot verify it."
2. Without a mechanism that reads the answers and targets the model, the call goes on as it
   came. Its receipt says "No verification for this model yet." When such a mechanism exists
   and cannot run, OIV refuses the call and gives the reason.
3. Otherwise the hosts of the model form a ladder, cheapest first. Cheapest means the lowest
   blended price, (3 x prompt + completion) / 4. Ties go by tag. OIV leaves out a host that
   the list marks as down. For a call with tools, it also leaves out hosts that take no tools.
   The ladder comes from the router's public list. OIV reads that list again only when a
   verification starts and its kept copy is older than one hour. When that read fails, OIV
   keeps using the old copy.
4. The call goes to the host in use when three things hold. That host read Matches. Its
   result is younger than one day. Fewer calls than your setting went to it since. OIV sets
   `provider` to that one host and forbids others, and sets `usage` to ask for the cost. It
   removes the fields `models`, `route` and `preset`, so the router cannot send the call
   elsewhere.
5. Otherwise a verification falls due, and the call waits for it. OIV walks up the ladder from
   the cheapest host. It skips a host that read Differs in the past day. It also skips a host
   whose last verification ended with neither Matches nor Differs, until that host's wait ends.
   Matches makes a host the host in use, and the call goes to it. Any other result moves on to
   the next host. One waiting call has at most 3 hosts verified. Then OIV refuses it, and the
   next call goes on from there. A host may still be in use when a walk starts. Then the walk
   tries at most 2 cheaper hosts, then the host in use, then the dearer ones.
6. When no host on the ladder passes, OIV refuses the call before it leaves your machine.

A verification asks a host questions of the reference. It judges the answers as any other
verification does ([results.md](results.md)). Every mechanism that is on and can ask takes
part. Token counts and first-token probabilities run beside a mechanism that reads the
answers. Alone they verify nothing. The asking stops as soon as the evidence suffices. Calls
that come at the same moment wait for the same verification. What OIV verified survives a
restart of the studio.

Let calls through on the page sends the calls of a held model on as they came, until a host
passes. Their receipts read Let through. Meanwhile OIV keeps walking up the ladder.

## What is paid

A hold stops the next call and nothing more. A refused call never reaches a host, so you pay
nothing for it. You did pay for the calls that went out before a verification failed. Between
two verifications that makes at most as many calls as you chose, which is 10 unless you choose
another number. Calls on their way at the same moment come on top. So do calls that go out
while OIV asks the host again.

You also pay for the questions of a verification, at the host's usual price, to the host that
OIV verifies. A host that fails still gets paid for its answers.

You pay the router and the router pays the host, so no money goes from OIV to a host. The
dollars in a receipt and in a report show what the router reported for the call or for the
questions. OIV has no second source for them.

## What verifying may cost

A verification can end with neither Matches nor Differs. OIV then waits before it asks that
host again. The next try comes after 1 minute, and after 2, 4 and 8 minutes when that happens
again in a row. Later tries come every 8 minutes. A call that comes during the wait does not
ask that host. Matches or Differs starts the count anew. Verify now on the page skips the
waits.

You choose the hourly limit for verifying from $0.25, $1, $5 and $25. It stays $1 unless you
choose another amount. The limit counts every host and every model together. Every run of
questions counts, however it ended. A run counts as what the router reported. A call whose
bill never came counts as the most it can have cost. A run that broke and left no figure
counts as the most OIV planned it to cost. So the count never comes to less than what you paid.

Once the runs of the last hour reach the limit, no verification starts. It waits until enough
of those runs turn older than an hour. OIV asks the run that reaches the limit in full. So an
hour can cost more than you chose, by what one verification costs.

A host in use keeps its calls until its next verification falls due. When one falls due and
the limit blocks it, OIV refuses the call. The refusal names the time the next verification
can start and adds "You can raise the limit in Guardrails." Trust never stretches by itself.

## A refused call

OIV answers a refused call with status 422, a body like this and the header
`x-should-retry: false`. So the program shows the words and does not try again by itself.

```json
{"error": {"code": 422, "message": "No host of model-x passed. This call was not sent, so you paid nothing for it. Open Guardrails in Open Inference Verifier, then write continue here."}}
```

When OIV cannot reach the router, the program hears that too, with a status that lets it try
again. Other requests pass through unchanged, and so does every call while Guardrails are off.

## Keys

When a call starts a verification or makes one due, the questions go through that call's key.
OIV holds the key while those questions go out. It uses the key for nothing after them and
writes it nowhere. Verify now uses the key saved under Keys and no other.

## Receipts

Each call leaves one line in the `receipts` folder of the studio's data folder, in a file for
each day.

| Field | What it holds |
|---|---|
| `at`, `id` | when the call came, and a name for the receipt |
| `state` | `paid`, `held`, `passed` for a call that nobody verified, `allowed` for one you let through, `failed`, or `stopped` when the program hung up |
| `session` | the session the program named |
| `model`, `host`, `tag` | the model the call names, and the host OIV sent it to |
| `report` | the report that allowed the call |
| `generation`, `answered_by` | the router's id for the answer, and the host it names |
| `tokens_in`, `tokens_out`, `dollars` | what the router reported as used and as the cost of the call |
| `why` | why a call failed, why OIV held it back, or why it went on without a verification |

A receipt holds no prompt and no answer.

## OpenCode

Connect OpenCode on the page puts a small plugin into `plugins/oiv` in OpenCode's config
folder. `oiv connect opencode` does the same. The folder holds the two parts of the plugin,
`server.js` and `tui.js`. It also holds the file `oiv.json` with the studio's address and a
secret.

```json
{
  "address": "http://127.0.0.1:8740/v1",
  "secret": "made when you connect",
  "note": "Written by Open Inference Verifier. Run oiv disconnect opencode to take this folder away."
}
```

OpenCode loads the plugin within a few seconds and keeps using its own key. OIV does not read
or change your own config. Disconnect deletes the folder. So does `oiv disconnect opencode`,
also while the studio is off.

The plugin points each of OpenCode's calls to OpenRouter at the studio. Before a call goes,
the plugin asks the studio at `/live/standing` how Guardrails stand for the model of the last
call. The studio answers in one sentence. The terminal interface of OpenCode shows it as a
notice when it is new. The answer holds no prompt, no answer and no key.

The plugin lets a call go only to a studio that proves itself. Connecting puts a secret of 32
random bytes on both sides, in files only their owner can read. Neither side ever sends it.
With each question the plugin sends a number it made up. The studio answers with an
HMAC-SHA256 over that number and its port, keyed with the secret. This guards against a
program that takes the studio's port while the studio is off. Such a program would wait for
your calls and the key that comes with them. The guard does not cover the short time between
that answer and the call. A program that takes the port in that time gets that one call.

While OpenCode is connected and the studio is off, the plugin answers each call itself. It
answers with status 503, the header `x-should-retry: false` and these words. It does the same
when whatever answers at the address cannot prove itself. OIV sends nothing and you pay
nothing. The studio tells you so when you stop it.

```text
Open Inference Verifier is not running at http://127.0.0.1:8740, so this call was not sent. Start it with oiv studio, or run oiv disconnect opencode to have OpenCode call OpenRouter directly again.
```

Another program can send its calls through the studio too, if it lets you set the address of
an API like OpenAI's. Give it the address on the page and your OpenRouter key. Such a program
has no plugin, so it does not ask the studio to prove itself.

## Limits

- OIV judges a host on test questions and never on your own calls. A host can tell the two
  apart. The questions stay short, and the reference fixes the set they come from. A host that
  OIV asks often sees all of them in time. Such a host can answer the questions with the real
  model and your calls with another one. No verification shows that.
- A hold stops the next call. It refunds neither the calls before it nor the questions.
- A verification says how the host answered at that moment. The calls after it rely on it
  until the next one.
