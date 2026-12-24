// Open Inference Verifier for OpenCode, the part that runs inside OpenCode's server.
//
// OpenCode's calls to OpenRouter go to the studio on this machine, which passes a call on once
// the host passed. When no studio answers, a call is not sent at all, and OpenCode says why at
// once where it would try for a long time otherwise. This file talks to 127.0.0.1 alone, reads
// no prompt and keeps nothing.
import { readFileSync } from "node:fs"
import { Plugin } from "@opencode/plugin"

const USUAL = "http://127.0.0.1:8740/v1" // where the studio answers when no file beside this one names another place
const WAIT = 2000 // milliseconds the studio has to say that it is there
const ONLY = { providerID: "openrouter" }

// The address is read for each call, since the studio may be on another port by now.
function address() {
  try {
    return JSON.parse(readFileSync(new URL("./oiv.json", import.meta.url), "utf8")).address || USUAL
  } catch {
    return USUAL
  }
}

// True when the studio answers there. Another program on that port is not taken for it.
async function answers(calls) {
  try {
    const answer = await fetch(new URL("/live/standing", calls), { signal: AbortSignal.timeout(WAIT) })
    return answer.ok && (await answer.json()).oiv === 1
  } catch {
    return false
  }
}

// An answer in the studio's place. OpenCode shows the words and does not try again.
function refusal(words) {
  const headers = { "content-type": "application/json", "x-should-retry": "false" }
  return new Response(JSON.stringify({ error: { code: 503, message: words } }), { status: 503, headers })
}

function off(calls) {
  return `Open Inference Verifier is not running at ${new URL(calls).origin}, so this call was not sent. ` +
    "Start it with oiv studio, or run oiv disconnect opencode to have OpenCode call OpenRouter directly again."
}

const ASIDE = "This call was about to go past Open Inference Verifier, so it was not sent. " +
  "Run oiv connect opencode again, or run oiv disconnect opencode to have OpenCode call OpenRouter directly."

export default Plugin.define({
  id: "oiv",
  async setup(ctx) {
    // OpenCode runs this more than once, so it reads the address and changes nothing else.
    await ctx.provider.transform((editor) => {
      editor.update("openrouter", (provider) => {
        provider.settings = { ...provider.settings, baseURL: address() }
      })
    })
    // An address in the person's own config would win over the line before this one, so each call is given it again.
    await ctx.session.hook("model.request", (event) => {
      event.baseURL = address()
    }, ONLY)
    await ctx.session.hook("http.request", async (event) => {
      const calls = address()
      if (!event.request.url.startsWith(`${calls}/`)) event.response = refusal(ASIDE)
      else if (!(await answers(calls))) event.response = refusal(off(calls))
    }, ONLY)
  },
})
