// Open Inference Verifier for OpenCode, the part that runs in the terminal interface.
//
// It shows a short notice when the studio has something new to say about the guarded host,
// and the command /oiv shows how that host stands now. Every sentence about a host comes from
// the studio. This file talks to 127.0.0.1 alone, reads no prompt and keeps nothing.
import { readFileSync } from "node:fs"
import { Plugin } from "@opencode/plugin/tui"

const USUAL = "http://127.0.0.1:8740/v1" // where the studio answers when no file beside this one names another place
const TITLE = "Open Inference Verifier"
const WAIT = 2000 // milliseconds the studio has to answer
const PACE = 1000 // milliseconds between two looks while a call is on its way
const AFTER = 4000 // milliseconds of looking after the last sign of a call
const SIGNS = ["session.execution.", "session.step.", "session.retry."] // the events that say a call is on its way
const SHOWN = { info: 6000, success: 6000, warning: 9000, error: 12000 } // milliseconds a notice stays

function address() {
  try {
    return JSON.parse(readFileSync(new URL("./oiv.json", import.meta.url), "utf8")).address || USUAL
  } catch {
    return USUAL
  }
}

// What the studio says about the guarded host, or nothing when no studio answers.
async function standing() {
  try {
    const answer = await fetch(new URL("/live/standing", address()), { signal: AbortSignal.timeout(WAIT) })
    const said = answer.ok ? await answer.json() : null
    return said && said.oiv === 1 ? said : null
  } catch {
    return null
  }
}

function off() {
  return `The studio is not running at ${new URL(address()).origin}. Start it with oiv studio.`
}

export default Plugin.define({
  id: "oiv.tui",
  setup(context) {
    let told = null // the stamp of what was shown last
    let until = 0
    let looking = false
    let closed = false

    const show = (message, kind) => context.ui.toast.show({ title: TITLE, message, variant: kind, duration: SHOWN[kind] ?? SHOWN.info })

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
          const now = await standing()
          if (now) show(now.said, now.kind)
          else show(off(), "warning")
        },
      }],
    }))
    return () => {
      closed = true
      stop()
    }
  },
})
