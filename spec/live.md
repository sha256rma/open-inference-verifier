# Live calls

The studio can stand between a program on your machine and OpenRouter. The program sends its
calls to `http://127.0.0.1:8740/v1`, and the studio passes them on to
`https://openrouter.ai/api/v1`. A call for the model you guard goes out only while its host
passes.

## The guard

You choose one model, one host, the mechanisms, how many calls may pass between two
verifications (5, 10, 25 or 50) and what happens when the host does not pass.

1. The first call waits. The host is asked questions of the reference, and its answers are
   judged as in any other verification ([results.md](results.md)).
2. When the result is Matches, the call goes out. So do the next ones, until as many as you
   chose were made. Then the host is verified again while calls go on.
3. When the result is Differs or Can't tell, the next call is refused and never leaves your
   machine, so nothing is paid for it.
4. You can let the host through until its next verification, choose another host or change the
   mechanisms. A host that could not be asked is asked again with the next call.

With Only tell me in place of Hold its calls back, every call goes out and the page says what
was found.

## What changes in a call

A call for the guarded model gets two additions. `provider` names the one host and forbids
others, and `usage` asks for the cost. The rest of the call goes out as it came, and so does the
answer on its way back, piece by piece. A program that hangs up ends its call at the router
too.

Calls for other models and every other request pass through unchanged, and nobody verifies
them. They get a receipt as well.

## A refused call

A refused call gets status 422 with this body and the header `x-should-retry: false`, so that
the program shows the words and does not try again by itself.

```json
{"error": {"code": 422, "message": "Example did not pass: this call was not sent and nothing was paid for it."}}
```

When the router cannot be reached the program hears that too, with a status that lets it try
again.

## Keys

The questions for a verification go through the key that came with the call. That key is held
in memory while the studio runs and is written nowhere. Verify now uses the key saved under
Keys, or the one of the newest call when there is none.

## Receipts

Each call leaves one line in the `receipts` folder of the studio's data folder, in a file for
each day.

| Field | What it holds |
|---|---|
| `at`, `id` | when the call came, and a name for the receipt |
| `state` | `paid`, `held`, `passed` for a call nobody guards, `failed`, or `stopped` when the program hung up |
| `session` | the session the program named |
| `model`, `host`, `tag` | what was asked for and who answered |
| `report` | the report that allowed the call or held it back |
| `generation`, `answered_by` | the router's id for the answer, and the host it names |
| `tokens_in`, `tokens_out`, `dollars` | what the router says was used and paid |
| `why` | what went wrong with a call that failed |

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
goes, it asks the studio at `/live/standing` how the guarded host stands. The answer is one
sentence, which OpenCode shows as a notice when it is new. It holds no prompt, no answer and
no key.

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

- A host is judged on test questions and not on your own calls. A host that knows which
  questions are tests could answer those with the real model and yours with another. New
  questions, asked at times it does not know, make that harder and do not rule it out.
- A verification says how the host answered at that moment. The calls after it are paid on the
  strength of it until the next one.
