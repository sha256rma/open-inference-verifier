# Samples

A person who wants to know if a session came from the model it names picks samples of it. A
sample is one thing the model did, such as a tool call, a piece of code or a response. The
Authenticate page then shows the samples as pictures, beside the mechanisms that can read them.

All of this happens on your computer. No page here opens a connection, and no mechanism on the
Authenticate page runs yet.

## The ten frames

An authentication takes 10 samples or more. Each of the first 10 fills a frame that says which
kind it needs. You can add others, up to 40 in all.

| Frame | How many | What fits |
|---|---|---|
| Tool call | 2 | any call of a tool |
| Code | 2 | a file the model wrote or changed, a script of 5 lines or more, or a response that is mostly code |
| After an edit | 1 | the next thing the model did after it changed a file |
| After an error | 1 | the next thing it did after a tool failed or a command ended with an error |
| Long response | 2 | 150 words or more |
| Short response | 1 | fewer words than that |
| Thinking | 1 | what the model wrote to itself before it acted |

Thinking between an edit and the next step is passed over, because the step is what tells. A new
prompt starts over.

One sample can fit more than one frame. OIV moves samples between frames so that as many frames
as possible are full. When a session holds nothing for a frame, that frame takes any sample.

All samples of an authentication come from one model and one provider. A session with more than
one shows each of them on its own.

## Why these kinds

A coding session shows more than text. It shows what the model decides to do.

- **Tool calls.** AgentProv tells models apart by the tool they pick when several would do. It
  caught all 630 swapped pairs it was tried on. A prompt that the provider had added misled it in
  7% of cases. The same kind of prompt misled two tests that read text in 53% and 67%
  ([Wang et al.](https://arxiv.org/abs/2609.00052)).
- **After an edit and after an error.** LIDAR names the model behind a coding agent such as
  OpenCode. It looks at how the agent tests its changes, recovers from a failure and settles a
  conflict. Among 24 known models it was right in 91% to 99% of cases, with tasks made for the
  purpose ([Wang et al.](https://arxiv.org/abs/2609.28559)).
- **Code.** A classifier told the C programs of five models apart in 95% of cases
  ([Bisztray et al.](https://arxiv.org/abs/2506.17323)). Another did so for the JavaScript of five
  models in 96% of cases. It still worked once the comments were gone
  ([Tihanyi et al.](https://arxiv.org/abs/2510.10493)).
- **Long and short responses.** Another test compares responses with those of the real weights. It
  found a difference at 11 of 31 endpoints ([Gao et al.](https://arxiv.org/abs/2410.20247)). Each
  word adds a little evidence, so a long response says more. A short one costs less to ask for
  again.
- **Thinking.** It is long text that the model writes freely. A host can also cut it short to
  save money.

These studies used prompts of their own. Nobody has shown yet how well ten samples of an ordinary
session do. The numbers 10, 40 and 150 are a first choice and not a result.

## Coding sessions

The list shows coding sessions. Untick Coding to see the others.

A session from OpenCode counts as coding when the model changed a file or ran a command. It also
counts when the model looked into a project at least twice, or wrote code in at least two
responses. A file of test prompts never counts.

You can authenticate any other session too. Its page and its authentication then say that it is
experimental.

## What a pick can do wrong

Pick everyday work. Somebody who picks only the odd moments can make an honest host look bad. So
samples picked by hand can never carry the promise that a pick at random has
([evidence.md](evidence.md)).

## What OIV keeps

Authenticate writes one file under `samples` in the data folder, which only its owner can read. It
holds exact copies, with any secret that stands in them. The pages mask secrets. Delete on the
Authenticate page removes the file, and the session stays as it was.

| Field | What it holds |
|---|---|
| `id`, `at` | its name and the time it was made |
| `session`, `title` | the session it came from and what that was called |
| `model`, `provider` | what the session says about where its responses came from |
| `coding` | false for a session that is experimental |
| `samples` | each with its `id`, its `kind`, what it came `after`, its `prompt`, the `part` itself and the one `before` it |

OpenCode does not save the system prompt or the list of tools that the model saw. A mechanism that
asks the model's maker for the same thing will need them.

## The pictures

A picture shows the shape of a sample and none of its words. Each word is a bar as long as the
word. A command is a dark screen, code keeps its indents, and thinking is a string of dots. A band
on top marks a sample that came after an edit or an error.

## The mechanisms on the list

The Authenticate page lists them under who can run them.

| Who | Mechanisms |
|---|---|
| On this computer | Tool habits, Writing habits, Broken calls, Token recount |
| With your key | Ask again, Same tool, Word by word, Prompt count |
| Needs an expert | GPU replay, Line-up, Second opinion, Proof |

The ones with your key will ask the model's own maker. The ones in red need the real weights on a
GPU, and somebody who knows how to read the result.
