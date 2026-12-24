# Threats

A buyer of inference gets text back and a model's name on the invoice. This page lists who
could mislead whom on the way, what this tool does in each case and what it leaves open. The
tool gathers evidence and accuses nobody, and no result says why something differs.

| Who could mislead whom | How | What this tool does | What stays open |
|---|---|---|---|
| a host, its buyer | It serves another model, a smaller one, a copy at lower precision or other software under the name the buyer pays for. | It reads the host's answers to a reference's questions on one scale and stops at Matches or Differs ([evidence.md](evidence.md)). | A change that makes fewer than 3 answers in 10 unusual, or that shows only where no question looks, can read Matches. An honest host can read Differs, in at most 1 reading in 100 at the usual line. |
| a host, its buyer | It answers what it takes for test questions with the model it names, and other calls with something else. | A guarded host is asked again after a number of calls that you choose, in an order that is drawn anew each time, and with another pick of questions where the reference holds more than a run asks. A mechanism of your own can ask questions the model wrote new, which no host has seen before they are first asked. | The tool reads answers to test questions and never the buyer's own calls. A host that tells the two apart can pass, and a host that is asked often has seen every question of a reference after a while ([live.md](live.md)). Such a host can also give an answer of the real model that it saved again and again, which the scale reads as Matches since it takes every answer by itself. |
| whoever made a reference, everybody who uses it | The reference's answers come from another source than it says, or the source has changed since. | References come from one trusted source at a time. A fetched file is held to the size and hash the service states, and every report names its reference by kind, source and the hash of its answers. | The tool cannot tell a wrong reference from a right one. A result says how close a host is to that source and no more ([reference.md](reference.md)). |
| a router, the buyer and the host | It passes a call to another host than the one named, or names another host than the one that answered. | Each question and each guarded call names one host and forbids others, and a receipt keeps the host the router names for the answer. | Every host is seen through the router. A result is about the route that was read, and what the router does behind its address stays unseen. |
| a buyer or another program on the buyer's machine, anybody who is shown a report | A report, a reference or a line is changed after the fact. | The studio listens on this machine only and its files can be read by their owner alone. A report carries a seal, its rule, its seed and the way the pointer took ([results.md](results.md)). | The seal is no signature. Whoever changes a report can work out a new seal, so a report is what its holder says was found. |
| a host, its buyer, with a proof | It sends a proof that holds and is about other weights than the model's. | The verifier you named is called on your machine, and a proof counts for a model only when it holds against the fingerprints your config names as trusted ([proofs.md](proofs.md)). A proof of a toy never counts. | A proof does not say which model its weights are. The fingerprints have to come from the model's maker or from somebody else you trust, and never from the host. |

The tool reads what comes back and holds it against what a trusted source gave, so every row
ends at the same two edges. A result is only as good as its reference, and it speaks about
the answers that were read and not about the calls between two readings. Only a proof speaks
about one answer of the buyer's own, and it says which weights gave that answer and not which
model those weights are.

A reading that differs is a reason to look closer and to ask the host again. It is not a
finding about the host, which may run another version, another setup or another model.

## What stays out of scope

- Why answers differ, and anything about a host's honesty.
- The buyer's own calls, which no mechanism but a proof reads.
- What a host does with the prompts it is sent.
- A model for which no trusted source has a reference.
- A machine of the buyer's that somebody else controls.
- A report that others can rely on without trusting its holder, since reports are not signed.
