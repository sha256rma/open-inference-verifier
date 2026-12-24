# Open Inference Verifier for OpenCode

A plugin that has OpenCode send its calls to OpenRouter through the studio of Open Inference
Verifier on your machine. The studio passes a call on once the host you guard passed. A call
that is held back is never sent, so nothing is paid for it.

## Putting it in and taking it out

```sh
oiv connect opencode
oiv disconnect opencode
```

The Connect OpenCode button on the Live calls page of the studio does what the first command
does. Connecting copies the two parts to `plugins/oiv` in OpenCode's config folder and writes
`oiv.json` beside them, with the studio's address and a secret. OpenCode loads the plugin
within a few seconds and needs no restart. Your own config is not touched. Disconnecting
deletes the folder.

Copying the parts by hand does not work, since the plugin needs the secret that connecting
makes.

## What you see in OpenCode

- While the first call waits, a notice says that the host is being asked. The next one says
  how it went.
- A call that is held back ends with a sentence that says why and gives the address of the
  Live calls page. There you can open the report, choose another host or let the host through.
- `/oiv` shows how the guarded host stands now.
- While the studio is off, a call ends at once with a sentence that says so, and nothing is
  sent.

The notices and `/oiv` belong to OpenCode's terminal interface.

## The two parts

| Part | Where it runs | What it does |
|---|---|---|
| `server.js` | OpenCode's server | gives each call to OpenRouter the studio's address, and lets it go once the studio proved that it is the studio |
| `tui.js` | the terminal interface | shows the notices and `/oiv` |

Both parts talk to 127.0.0.1 alone. They read no prompt and no answer, write nothing and log
nothing. Your key stays where OpenCode keeps it and goes out with a call as before, now by way
of the studio.

Before each call the plugin sends the studio a number it made up, and the studio answers with
a code that only the shared secret gives for that number. So another program that takes the
studio's port while the studio is off gets no call and no key. The page `spec/live.md` of the
repository says what this guards against and what stays open.
