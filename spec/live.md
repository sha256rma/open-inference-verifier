# Guardrails

The studio can stand between a program on your machine and OpenRouter. The program sends its
calls to `http://127.0.0.1:8740/v1`, and the studio passes them on to
`https://openrouter.ai/api/v1`. With Guardrails on, a call goes to a host whose answers
matched the real model. A call that finds no such host gets refused before it leaves your
machine.

## The one rule

Guardrails have one switch and two settings. Verify again every 5, 10, 25 or 50 calls, and
spend at most a set amount an hour on verifying. Each setting saves when it changes, and a
change keeps what was verified.

1. The model of a chat call comes from the call itself. A call that names no model gets refused with these words.
   "This call names no model, so Guardrails cannot verify it."
2. When no mechanism that reads the answers targets the model, the call goes on as it came.
   Its receipt says "No verification for this model yet." When one targets the model and
   cannot run, the call gets refused with the reason.
3. Else the hosts of the model form a ladder, cheapest first. Cheapest means the lowest
   blended price, (3 x prompt + completion) / 4, and ties go by tag. Hosts that are down stay
   off. For a call with tools, so do the hosts that take none. The ladder comes from the
   router's public list. The studio reads it again only when a verification starts and the
   kept list is older than one hour. When that read fails, the kept list stays in use.
4. The call goes to the host in use when that host read Matches, its result is younger than
   one day, and fewer calls than the setting went to it since. `provider` names that one host
   and forbids others, and `usage` asks for the cost. The fields `models`, `route` and
   `preset` are taken out, so the router cannot send the call elsewhere.
5. Else a verification is due, and the call waits for it. The studio walks up the ladder from
   the cheapest host. It skips a host that read Differs in the past day, and a host that could
   not be verified while its wait runs. Matches makes a host the host in use, and the call goes
   to it. Anything else moves on to the next host. One waiting call has at most 3 hosts
   verified. Then it gets refused, and the next call goes on from there.
   A walk that starts while a host is in use tries at most 2 cheaper hosts, then the host in use,
   then the dearer ones.
6. When no host on the ladder passed, the call gets refused before it is sent.

A verification asks a host questions of the reference and judges its answers as any other
verification does ([results.md](results.md)). Every mechanism that is on and can ask takes
part. Token counts and first-token probabilities run beside a mechanism that reads the answers,
and alone they verify nothing. The asking stops as soon as the evidence is enough. Calls that
come at the same moment wait for the same verification. What was verified survives a restart
of the studio.

Let calls through on the page sends the calls of a held model on as they came, with receipts
that read Let through, until a host passes.

## What is paid

A hold stops the next call and nothing more. A call that is refused never reaches a host, so
nothing is paid for that call. The calls that went out before a verification failed were paid.
Between two verifications that is at most as many calls as you chose, which is 10 unless you
choose another number. Calls that are on their way at the same moment or go out while the host
is asked again come on top.

The questions of a verification are paid too, at the host's usual price, to the host that gets
verified. A host that does not pass was still paid for its answers.

You pay the router and the router pays the host, so no money goes from here to a host. The
dollars in a receipt and in a report are what the router reported for the call or for the
questions, and the studio has no second source for them.

## What verifying may cost

A host that could not be verified gets asked again after 1 minute, and after 2, 4 and 8
minutes when that happens again in a row, and from then on every 8 minutes. A call that comes
in between asks nobody. A verification that ends with a result starts the row anew. Verify now
on the page skips the waits.

You choose what verifying may cost in one hour, $0.25, $1, $5 or $25, and $1 unless you choose
another amount. The limit counts every host and every model together. Every run of questions
counts, however it ended. It counts as what the router reported, and a call whose bill never
came counts as the most it can have cost. A run that broke and left no figure counts as the
most it was planned to cost. So the count is never less than what was paid. Once the runs of
the last hour cost that much, no verification starts until enough of them are older than an
hour. The run that reaches the amount is asked in full, so an hour can cost more than you chose
by what one verification costs.

A host in use whose next verification is not due yet keeps its calls. When a verification is
due and the limit blocks it, the call gets refused with a sentence that names the time the hour
ends and adds "You can raise the limit in Guardrails." Trust never stretches by itself.

## A refused call

A refused call gets status 422 with a body like this and the header `x-should-retry: false`,
so the program shows the words and does not try again by itself.

```json
{"error": {"code": 422, "message": "No host of model-x passed. This call was not sent, so you paid nothing for it. Open Guardrails in Open Inference Verifier, then write continue here."}}
```

When the router cannot be reached the program hears that too, with a status that lets it try
again. Other requests, and every call while Guardrails are off, pass through unchanged.

## Keys

The questions of a verification that a call starts or makes due go through the key that came
with that call. The key is held while those questions go out, is used for nothing after them
and is written nowhere. Verify now uses the key saved under Keys and no other.

## Receipts

Each call leaves one line in the `receipts` folder of the studio's data folder, in a file for
each day.

| Field | What it holds |
|---|---|
| `at`, `id` | when the call came, and a name for the receipt |
| `state` | `paid`, `held`, `passed` for a call that nobody verified, `allowed` for one you let through, `failed`, or `stopped` when the program hung up |
| `session` | the session the program named |
| `model`, `host`, `tag` | what was asked for and who answered |
| `report` | the report that allowed the call |
| `generation`, `answered_by` | the router's id for the answer, and the host it names |
| `tokens_in`, `tokens_out`, `dollars` | what the router reported as used and as the cost of the call |
| `why` | why a call failed, was held back or went on without a verification |

A receipt holds no prompt and no answer.

## OpenCode

Connect OpenCode puts a small plugin into `plugins/oiv` in OpenCode's config folder, and so
does `oiv connect opencode`. The folder holds the two parts of the plugin, `server.js` and
`tui.js`, and the file `oiv.json` with the studio's address and a secret.

```json
{
  "address": "http://127.0.0.1:8740/v1",
  "secret": "made when you connect",
  "note": "Written by Open Inference Verifier. Run oiv disconnect opencode to take this folder away."
}
```

OpenCode loads the plugin within a few seconds and keeps using its own key. Your own config is
not read and not changed. Disconnect deletes the folder, and so does `oiv disconnect opencode`
when the studio is not running.

The plugin gives each of OpenCode's calls to OpenRouter the studio's address. Before a call
goes, it asks the studio at `/live/standing` how Guardrails stand for the model whose call came
last. The answer is one sentence, which the terminal interface of OpenCode shows as a notice when it is new. It holds
no prompt, no answer and no key.

The plugin lets a call go only to a studio that proved itself. The secret is 32 random bytes
that connecting puts on both sides, in files only their owner can read, and it is never sent.
With each question the plugin sends a number it made up, and the studio answers with an
HMAC-SHA256 over that number and its port under the secret. This guards against a program that
takes the studio's port while the studio is off and waits for your calls and the key that
comes with them. It does not cover the short time between that answer and the call, in which a
program that takes the port gets that one call.

While OpenCode is connected and the studio is off, the plugin answers each call in the
studio's place with status 503, the header `x-should-retry: false` and these words. It does
the same when what answers there cannot prove itself. Nothing is sent and nothing is paid, and
the studio says so when it is stopped.

```text
Open Inference Verifier is not running at http://127.0.0.1:8740, so this call was not sent. Start it with oiv studio, or run oiv disconnect opencode to have OpenCode call OpenRouter directly again.
```

Another program can send its calls through the studio too when it lets you set the address of
an API like OpenAI's. Give it the address on the page and your OpenRouter key. Such a program
has no plugin, so it does not ask the studio to prove itself.

## Limits

- A host is judged on test questions and not on your own calls, and it can tell the two apart.
  The questions are short, and the reference fixes the set they come from, so a host that gets
  asked often comes to see all of them. Such a host can answer the questions with the real
  model and your calls with another one, and no verification shows that.
- A hold stops the next call. It brings back neither what the calls before it cost nor what
  the questions cost.
- A verification says how the host answered at that moment. The calls after it go on the
  strength of it until the next one.
