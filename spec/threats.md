# Threats

A buyer of inference gets text back, and an invoice that names a model. This page lists who
could mislead whom on the way. For each case it says what OIV does and what stays open. OIV
gathers evidence and accuses nobody. No result says why responses differ.

| Who could mislead whom | How | What OIV does | What stays open |
|---|---|---|---|
| a host, its buyer | The host serves another model under the name the buyer pays for. It could serve a smaller model, a copy at lower precision or other software. | OIV sends the host a reference's prompts and reads the responses on one scale. The reading stops at Matches or Differs ([evidence.md](evidence.md)). | A change can read Matches when it makes fewer than 3 responses in 10 unusual. So can a change that shows only where no prompt looks. An honest host can read Differs, in at most 1 reading in 100 at the usual line. |
| a host, its buyer | The host spots test prompts and responds to them with the model it names. It responds to other calls with something else. | OIV asks a guarded host again after a number of calls that you choose. Each time it draws a new order. Where the reference holds more prompts than a run sends, it draws another pick. A mechanism of your own can send prompts that the model wrote new, so no host saw them before. | OIV reads responses to test prompts and never the buyer's own calls. A host that tells the two apart can pass. A host that gets asked often sees every prompt of a reference after a while ([live.md](live.md)). Such a host can also save one response of the real model and give it again and again. The scale takes every response by itself, so it reads Matches. |
| whoever made a reference, everybody who uses it | The responses of a reference come from another source than it says. Or the source changed since. | OIV takes references from one source at a time. It holds a fetched file to the size and hash that the service states. Every report names its reference by kind, source and the hash of its responses. | OIV cannot tell a wrong reference from a right one. A result says how close a host comes to that source and no more ([reference.md](reference.md)). |
| a router, the buyer and the host | The router passes a call to another host than the one named. Or it names another host than the one that responded. | Each prompt and each guarded call names one host and forbids others. A receipt keeps the host that the router names for the response. | OIV sees every host through the router. A result speaks about the route that OIV read. What the router does behind its address stays unseen. |
| a buyer or another program on the buyer's machine, anybody who sees a report | Somebody changes a report, a reference or a line after the fact. | The studio listens on this machine only, and only their owner can read its files. A report carries a seal, its rule, its seed and the path the pointer took ([results.md](results.md)). | The seal is no signature. Whoever changes a report can work out a new seal. So a report holds what its holder says OIV found. |
| a host, its buyer, with a proof | The host sends a proof that holds, about other weights than the model's. | OIV calls the verifier you named on your machine. A proof counts for a model only when it holds against the fingerprints that your config trusts ([proofs.md](proofs.md)). A proof of a toy never counts. | A proof does not say which model its weights belong to. Take the fingerprints from the model's maker or from somebody else you trust, never from the host. |

OIV reads what comes back and holds it against what a trusted source gave. So every row ends
at the same two edges. A result can only be as good as its reference. It speaks about the
responses that OIV read, never about the calls between two readings. Only a proof speaks about
one response of the buyer's own. It says which weights gave that response. It does not say which
model those weights belong to.

Take a reading that differs as a reason to look closer and to ask the host again. It settles
nothing about the host, which may run another version, another setup or another model.

## What stays out of scope

- Why responses differ, and anything about a host's honesty.
- The buyer's own calls. Only a proof reads those.
- What a host does with the prompts it receives.
- A model for which no trusted source has a reference.
- A machine of the buyer's that somebody else controls.
- A report that others can rely on without trusting its holder. OIV does not sign reports.
