// Open Inference Verifier for OpenCode, the part that runs in the terminal interface.
//
// It shows a short notice when the studio has something new to say about the guarded host,
// and the command /oiv shows how that host stands now. Every sentence about a host comes from
// the studio, and only from a studio that proved that it is the studio. This file talks to
// 127.0.0.1 alone, reads no prompt, writes nothing and logs nothing.
import { createHmac, randomBytes, timingSafeEqual } from "node:crypto"
import { readFileSync } from "node:fs"
import { Plugin } from "@opencode/plugin/tui"

// The lines from here to the next mark are the same in server.js and tui.js, and a test keeps them so.
const WAIT = 2000 // milliseconds the studio has to answer

// What connect wrote beside this file, read each time, since the studio may be on another port by now.
// Nothing comes back when the file is gone, names no place on this machine or holds no secret.
function settings() {
  try {
    const kept = JSON.parse(readFileSync(new URL("./oiv.json", import.meta.url), "utf8"))
    const at = new URL(kept.address)
    const usable = at.protocol === "http:" && at.hostname === "127.0.0.1" && /^[0-9a-f]{64}$/.test(kept.secret)
    return usable ? { calls: String(kept.address), at, secret: kept.secret } : null
  } catch {
    return null
  }
}

// Asks the studio how the guarded host stands, with a number made up for this one question. The studio
// answers with a code that only the shared secret gives for that number and its port. An answer without
// the right code is no answer, whoever sent it. The secret itself is never sent.
async function ask(kept) {
  const nonce = randomBytes(32).toString("hex")
  try {
    const answer = await fetch(new URL(`/live/standing?nonce=${nonce}`, kept.at), { signal: AbortSignal.timeout(WAIT) })
    const said = answer.ok ? await answer.json() : null
    const right = createHmac("sha256", Buffer.from(kept.secret, "hex")).update(`${nonce}:${kept.at.port || 80}`).digest()
    const given = Buffer.from(typeof said?.proof === "string" ? said.proof : "", "hex")
    return given.length === right.length && timingSafeEqual(given, right) ? said : null
  } catch {
    return null
  }
}
// The same lines end here.

const TITLE = "Open Inference Verifier"
const PACE = 1000 // milliseconds between two looks while a call is on its way
const AFTER = 4000 // milliseconds of looking after the last sign of a call
const SIGNS = ["session.execution.", "session.step.", "session.retry."] // the events that say a call is on its way
const SHOWN = { info: 6000, success: 6000, warning: 9000, error: 12000 } // milliseconds a notice stays
const APART = "OpenCode is not connected to the studio as it is set up now. Run oiv connect opencode again."
const off = (kept) => `The studio is not running at ${kept.at.origin}. Start it with oiv studio.`

// What a studio that proved itself says about the guarded host, or nothing.
async function standing() {
  const kept = settings()
  return kept ? ask(kept) : null
}

export default Plugin.define({
  id: "oiv.tui",
  setup(context) {
    let told = null // the stamp of what was shown last
    let until = 0
    let looking = false
    let closed = false

    const show = (message, kind) => context.ui.toast.show({ title: TITLE, message: String(message), variant: kind in SHOWN ? kind : "info", duration: SHOWN[kind] ?? SHOWN.info })

    // Looks once a second while a call is on its way and while the host is asked, and shows what is new.
    const look = async () => {
      until = Date.now() + AFTER
      if (looking) return
      looking = true
      try {
        while (!closed && Date.now() < until) {
          const now = await standing()
          if (now && now.stamp !== told) {
            told = now.stamp
            show(now.said, now.kind)
          }
          if (now && now.state === "verifying") until = Math.max(until, Date.now() + AFTER)
          await new Promise((done) => setTimeout(done, PACE))
        }
      } finally {
        looking = false
      }
    }

    // What was so before this window opened is no news.
    standing().then((now) => {
      if (told === null) told = now ? now.stamp : ""
    })
    const stop = context.data.listen(({ name }) => {
      if (SIGNS.some((sign) => String(name).startsWith(sign))) look()
    })
    context.keymap.layer(() => ({
      mode: "global",
      priority: 10,
      commands: [{
        id: "oiv.standing",
        title: "How the guarded host stands",
        group: TITLE,
        palette: true,
        slash: { name: "oiv" },
        run: async () => {
          const kept = settings()
          const now = kept ? await ask(kept) : null
          if (now) show(now.said, now.kind)
          else show(kept ? off(kept) : APART, "warning")
        },
      }],
    }))
    return () => {
      closed = true
      stop()
    }
  },
})
