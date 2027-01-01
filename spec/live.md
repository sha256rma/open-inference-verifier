# Guardrails

The studio can stand between a program on your machine and OpenRouter. The program sends its
calls to `http://127.0.0.1:8740/v1`, and the studio passes them on to
`https://openrouter.ai/api/v1`. With Guardrails on, a call for a model you can verify goes only
to a host whose responses matched the real model. When no host passed, OIV refuses that call
before it leaves your machine. A call for a model without a verification goes on as it came.

## The one rule

Guardrails have one switch and two settings. Verify again every 5, 10, 25 or 50 calls, and
spend at most a set amount an hour on verifying. A change saves at once and keeps what OIV
verified so far.

1. The model comes from the chat call itself. OIV refuses a call that names no model, with
   these words. "This call names no model, so Guardrails cannot verify it." It also refuses a call
   that it cannot read, such as a compressed one. The endings `:nitro`, `:floor` and `:exacto` of a
   model's name only pick a host, so OIV leaves them out. Anything else after the name, such as
   `:free` or `@preset/mine`, can change how the router serves the model. OIV refuses such a call
   for a model that it can verify.
2. Without a mechanism that reads the responses and targets the model, the call goes on as it
   came. Its receipt says "No verification for this model yet." When such a mechanism exists
   and cannot run, OIV refuses the call and gives the reason. The router may also turn to another
   model in the call's list `models`. OIV refuses a call whose list names one that it can verify.
3. OIV can verify calls in one form, the chat form at `/chat/completions`. Other forms exist, such
   as `/messages` from Claude Code and `/responses` from Codex. OIV refuses such a call when its
   model has a verification. The refusal names the form, and the receipt reads held. Turn
   Guardrails off to send such calls without a verification.
4. Otherwise the hosts of the model form a ladder, cheapest first. Cheapest means the lowest
   blended price, (3 x prompt + completion) / 4. Ties go by tag. OIV leaves out a host that the
   list marks as down. For a call with tools, it also leaves out hosts that take no tools. The
   ladder comes from the router's public list. OIV reads it again only when a verification
   starts and its kept copy is older than one hour. If that read fails, the old copy stays in
   use.
5. The call goes to the host in use when three things hold. That host read Matches. Its result
   is younger than one day. Fewer calls than your setting went to it since. OIV sets `provider`
   to that one host and forbids others, and sets `usage` to ask for the cost. It removes the
   fields `models`, `route` and `preset`, so the router cannot send the call elsewhere.
6. Otherwise a verification falls due, and the call waits for it. OIV walks up the ladder from
   the cheapest host. It skips a host that read Differs in the past day. It also skips a host
   whose last verification ended with neither Matches nor Differs, until its wait ends. Matches
   makes a host the host in use, and the call goes to it. Any other result moves on to the next
   host. One waiting call has at most 3 hosts verified. Then OIV refuses it, and the next call
   goes on from there. A host may still be in use when a walk starts. Then the walk tries at
   most 2 cheaper hosts, then the host in use, then the dearer ones.
7. When no host on the ladder passes, OIV refuses the call before it leaves your machine.

A verification sends a host prompts of the reference and judges the responses as any other does
([results.md](results.md)). Every mechanism that is on and can ask takes part. Token counts and
first-token probabilities run beside a mechanism that reads the responses. Alone they verify
nothing. The asking stops once the evidence suffices. Calls at the same moment wait for the
same verification. What OIV verified survives a restart of the studio.

Let calls through on the page sends the calls of a held model on as they came, until a host
passes. Their receipts read Let through. Meanwhile calls in the chat form keep OIV walking up
the ladder.

## What is paid

A hold stops the next call and nothing more. A refused call never reaches a host, so you pay
nothing for it. You did pay for the calls that went out before a verification failed. Between
two verifications that makes at most as many calls as you chose, which is 10 unless you choose
another number. Calls on their way at the same moment come on top. So do calls that go out
while OIV asks the host again.

You also pay the host its usual price for the prompts of a verification, even when it fails.

You pay the router and the router pays the host, so no money goes from OIV to a host. The
dollars in a receipt and in a report show what the router reported for the call or for the
prompts. OIV has no second source for them.

## What verifying may cost

A verification can end with neither Matches nor Differs. That host's next try comes after 1
minute, and after 2, 4 and 8 minutes when that happens again in a row. Later tries come every 8
minutes. A call that comes during the wait does not ask that host. Matches or Differs starts
the count anew. Verify now on the page skips the waits.

You choose the hourly limit for verifying from $0.25, $1, $5 and $25. It stays $1 unless you
choose another amount. The limit counts every host and every model together. Every run of
prompts counts, however it ended. A run counts as what the router reported. A call whose bill
never came counts as the most it can have cost. A run that broke and left no figure counts as
the most OIV planned it to cost. So the count never comes to less than what you paid.

Once the runs of the last hour reach the limit, no verification starts. It waits until enough
of those runs turn older than an hour. OIV asks the run that reaches the limit in full. So an
hour can cost more than you chose, by what one verification costs.

A host in use keeps its calls until its next verification falls due. When one falls due and the
limit blocks it, OIV refuses the call. The refusal names the time the next verification can
start and adds "You can raise the limit in Guardrails." Trust never stretches by itself.

## A refused call

OIV responds to a refused call with a body like this and the header `x-should-retry: false`. The
status is the one at which the program shows the words and does not try again by itself. That is
422 in the chat form, 403 at `/messages` and 400 at `/responses`. Claude Code sends a call again at
400 and 422. Codex does so at 403 and 422, by its source. One program goes its own way in the chat
form. By its source, goose sends a call again up to 3 times at 422.

```json
{"error": {"code": 422, "message": "No host of model-x passed. OIV held this call back, so you paid nothing for it. Open Guardrails in Open Inference Verifier, then write continue here."}}
```

When OIV cannot reach the router, the program hears that too, with a status that lets it try
again. Requests that are no calls pass through unchanged, such as one that counts the tokens of a
prompt. So does every call while Guardrails are off.

## Keys

When a call starts a verification or makes one due, the prompts go through that call's key.
OIV uses that key for those prompts alone and writes it nowhere. Verify now uses the key
saved under Keys and no other.

## Receipts

Each call leaves one line in the `receipts` folder of the studio's data folder, in a file for
each day.

| Field | What it holds |
|---|---|
| `at`, `id` | when the call came, and a name for the receipt |
| `state` | `paid`, `held` or `failed`. `passed` for a call that nobody verified. `allowed` for one you let through. `stopped` when the program hung up. |
| `session` | the session the program named in a header. OIV knows the headers of OpenCode, Claude Code, Codex, goose and pi |
| `model`, `host`, `tag` | the model the call names, and the host OIV sent it to |
| `report` | the report that allowed the call |
| `generation`, `answered_by` | the router's id for the response, and the host it names |
| `tokens_in`, `tokens_out`, `dollars` | what the router reported as used and as the cost of the call |
| `why` | why a call failed, why OIV held it back, or why it went on without a verification |

A receipt holds no prompt and no response.

## OpenCode

Connect OpenCode on the page, or `oiv connect opencode`, puts a small plugin into `plugins/oiv`
in OpenCode's config folder. The folder holds the plugin's two parts, `server.js` and `tui.js`,
and `oiv.json` with the studio's address and a secret.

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

The plugin points each of OpenCode's calls to OpenRouter at the studio. Before a call goes, the
plugin asks the studio at `/live/standing` how Guardrails stand for the model of the last call.
The studio responds in one sentence. The terminal interface of OpenCode shows it as a notice
when it is new. That sentence holds no prompt, no response and no key.

The plugin lets a call go only to a studio that proves itself. Connecting puts a secret of 32
random bytes on both sides, in files only their owner can read. Neither side ever sends it.
With each request the plugin sends a number it made up. The studio responds with an HMAC-SHA256
over that number and its port, keyed with the secret. This guards against a program that takes
the studio's port while the studio is off, to catch your calls and their key. The guard does
not cover the short time between that response and the call. A program that takes the port in
that time gets that one call.

While OpenCode is connected and the studio is off, the plugin responds to each call itself. It
responds with status 503, the header `x-should-retry: false` and these words. It does the same
when whatever responds at the address cannot prove itself. OIV sends nothing and you pay
nothing. The studio tells you so when you stop it.

```text
Open Inference Verifier is not running at http://127.0.0.1:8740, so this call was not sent. Start it with oiv studio, or run oiv disconnect opencode to have OpenCode call OpenRouter directly again.
```

Another program can send its calls through the studio too, if it uses OpenAI's chat form and lets
you set the address. Give it the address on the page and your OpenRouter key. Such a program has
no plugin, so it does not ask the studio to prove itself.

## Limits

- OIV judges a host on test prompts and never on your own calls. A host can tell the two
  apart. The reference fixes the set of prompts, and a host that OIV asks often sees them all
  in time. Such a host can respond to them with the real model and to your calls with another
  one. No verification shows that.
- A hold refunds neither the calls before it nor the prompts.
- A verification says how the host responded at that moment. The calls after it rely on it until
  the next one.
