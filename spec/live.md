# Live calls

The studio can stand between a program on your machine and OpenRouter. The program sends its
calls to `http://127.0.0.1:8740/v1`, and the studio passes them on to
`https://openrouter.ai/api/v1`. A call for the model you guard is refused before it leaves
your machine while its host does not pass.

## The guard

You choose one model, one host, the mechanisms, how many calls may pass between two
verifications (5, 10, 25 or 50), what verifying may cost in an hour and what happens when the
host does not pass. One of the mechanisms has to read the answers themselves. Token counts and
first-token probabilities are notes beside it, and a rule made of notes alone is not turned
on, since it could let no host through.

1. The first call waits while the host is asked questions of the reference, and its answers
   are judged as in any other verification ([results.md](results.md)). The asking stops as soon
   as the evidence is enough, so a verification can cost less than the price the page shows,
   which is the most it can cost.
2. When the result is Matches, the call goes out. So do the next ones, until as many as you
   chose were made. Then the host is verified again while calls go on.
3. When the result is Differs or Can't tell, the next call is refused and never leaves your
   machine, so nothing is paid for it.
4. You can let the host through until its next verification, choose another host or change the
   mechanisms. A host that could not be verified is asked again after a wait.

With Only tell me in place of Hold its calls back, every call goes out and the page says what
was found.

## What is paid

A hold stops the next call and nothing more. A call that is refused never reaches the host, so
nothing is paid for that call. The calls that went out before a verification failed were paid,
and a hold does not bring that money back. Between two verifications that is at most as many
calls as you chose, which is 10 unless you choose another number. Calls that are on their way
at the same moment or go out while the host is asked again come on top, since calls go on
during a verification that is not the first.

The questions of a verification are paid too, at the host's usual price, and they are paid to
the host that is being verified. A host that does not pass was still paid for its answers to
them.

You pay the router and the router pays the host, so no money goes from here to a host. The
dollars in a receipt and in a report are what the router reported for the call or for the
questions, and the studio has no second source for them.

## What verifying may cost

A host that could not be verified is not asked again with the next call. It is asked again
after 1 minute, and after 2, 4 and 8 minutes when that happens again in a row, and from then
on every 8 minutes. A call that comes in between is refused with words that name the time, and
it starts no verification. A verification that ends with a result starts the row anew. Let it
through and turning the guard off and on work at once, and Verify now does not wait either.

You also choose what the verifications of one host may cost in one hour, which is $0.25, $1,
$5 or $25, and $1 unless you choose another amount. Every run of questions counts, however it
ended. It counts as what the router reported, and a call whose bill never came counts as the
most it can have cost. A run that broke and left no figure counts as the most it was planned
to cost. So the count is never less than what was paid, and it can be more. Once the runs of
the last hour cost that much, no verification starts until enough of them are older than an
hour, and the page and the refusal say so in one sentence that names the time. The run that
reaches the amount is asked in full, so an hour can cost more than you chose by what one
verification costs.

While a verification is due and may not start, the calls to a guarded host are refused unless
you chose Only tell me, since nothing says any more that the host still passes.

## What changes in a call

A call for the guarded model gets two additions. `provider` names the one host and forbids
others, and `usage` asks for the cost. The rest of the call goes out as it came, and so does the
answer on its way back, piece by piece. A program that hangs up ends its call at the router
too.

Calls for other models and every other request pass through unchanged and get a receipt as
well, and nobody verifies them.

## A refused call

A refused call gets status 422 with this body and the header `x-should-retry: false`, so that
the program shows the words and does not try again by itself.

```json
{"error": {"code": 422, "message": "Example did not pass: this call was not sent and nothing was paid for it."}}
```

When the router cannot be reached the program hears that too, with a status that lets it try
again.

## Keys

The questions of a verification that a call starts or makes due go through the key that came
with that call. The key is held while those questions go out, is used for nothing after them
and is written nowhere. Verify now uses the key saved under Keys and no other. When none is
saved, the page says to add one.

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
| `tokens_in`, `tokens_out`, `dollars` | what the router reported as used and as the cost of the call |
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
sentence, which the terminal interface of OpenCode shows as a notice when it is new. It holds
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
  The questions are short, and the reference fixes the set they are drawn from, so a host that
  is asked often comes to see all of them. Such a host can answer the questions with the real
  model and your calls with another one, and no verification shows that. Which questions come
  next is not known to it, and that hides nothing once a question has arrived.
- A hold stops the next call. It brings back neither what the calls before it cost nor what
  the questions cost.
- A verification says how the host answered at that moment. The calls after it are paid on the
  strength of it until the next one.
