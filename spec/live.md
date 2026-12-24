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

Connect OpenCode writes one setting into `opencode.json` in OpenCode's config folder, the
address its OpenRouter calls go to.

```json
{
  "$schema": "https://opencode.ai/config.json",
  "providers": {"openrouter": {"settings": {"baseURL": "http://127.0.0.1:8740/v1"}}}
}
```

OpenCode notices within a few seconds and keeps using its own key. A config file with comments
is left alone, and the page shows the lines to add by hand. Disconnect brings back what stood
there before, and so does `oiv disconnect` when the studio is not running.

While OpenCode is connected and the studio is off, its calls to OpenRouter fail and nothing is
paid. The studio says so when it is stopped.

Another program works in the same way when it lets you set the address of an API like
OpenAI's. Give it the address on the page and your OpenRouter key.

## Limits

- A host is judged on test questions and not on your own calls. A host that knows which
  questions are tests could answer those with the real model and yours with another. New
  questions, asked at times it does not know, make that harder and do not rule it out.
- A verification says how the host answered at that moment. The calls after it are paid on the
  strength of it until the next one.
