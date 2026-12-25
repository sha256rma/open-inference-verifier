// Open Inference Verifier for OpenCode, the part that runs inside OpenCode's server.
//
// OpenCode's calls to OpenRouter go to the studio on this machine, which passes a call on to a
// host that passed. Before a call goes there, the studio has to prove that it is the studio. So
// another program that takes its port gets no call and no key, and when no studio answers,
// OpenCode says why at once where it would try for a long time otherwise. This file talks to
// 127.0.0.1 alone, reads no prompt, writes nothing and logs nothing.
import { createHmac, randomBytes, timingSafeEqual } from "node:crypto"
import { readFileSync } from "node:fs"
import { Plugin } from "@opencode/plugin"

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

// Asks the studio how Guardrails stand, with a number made up for this one question. The studio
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

const ONLY = { providerID: "openrouter" }
const BACK = "run oiv disconnect opencode to have OpenCode call OpenRouter directly again."
const APART = `With its current settings, OpenCode would send this call past Open Inference Verifier. The plugin did not send it. Run oiv connect opencode again, or ${BACK}`
const off = (kept) => `Open Inference Verifier is not running at ${kept.at.origin}, so this call was not sent. Start it with oiv studio, or ${BACK}`

// An answer in the studio's place. With this status and this header OpenCode shows the words and does not try again.
function refusal(words) {
  const headers = { "content-type": "application/json", "x-should-retry": "false" }
  return new Response(JSON.stringify({ error: { code: 503, message: words } }), { status: 503, headers })
}

export default Plugin.define({
  id: "oiv",
  async setup(ctx) {
    // OpenCode runs this more than once, so it reads the address and changes nothing else.
    await ctx.provider.transform((editor) => {
      const kept = settings()
      if (kept) editor.update("openrouter", (provider) => {
        provider.settings = { ...provider.settings, baseURL: kept.calls }
      })
    })
    // An address in the person's own config wins over the lines before these, so each call is given the studio's again.
    await ctx.session.hook("model.request", (event) => {
      const kept = settings()
      if (kept) event.baseURL = kept.calls
    }, ONLY)
    // A call leaves only for the studio, and only after the studio proved itself for this call.
    await ctx.session.hook("http.request", async (event) => {
      const kept = settings()
      if (!kept || !event.request.url.startsWith(`${kept.calls}/`)) event.response = refusal(APART)
      else if (!(await ask(kept))) event.response = refusal(off(kept))
    }, ONLY)
    // A call the studio held back comes with a sentence that names its Guardrails page. The address of that page is put behind it.
    await ctx.session.hook("http.response", async (event) => {
      const kept = settings()
      if (!kept || event.response.status !== 422) return
      const page = `${kept.at.origin}/live`
      const body = await event.response.clone().json().catch(() => null)
      const words = body?.error?.message
      if (typeof words !== "string" || !words.includes("Open Inference Verifier") || words.includes(page)) return
      const headers = new Headers(event.response.headers)
      headers.delete("content-length")
      event.response = new Response(JSON.stringify({ ...body, error: { ...body.error, message: `${words} Find that page at ${page}` } }), { status: 422, headers })
    }, ONLY)
  },
})
