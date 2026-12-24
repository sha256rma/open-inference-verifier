// Runs one part of the plugin for OpenCode the way OpenCode would, and prints what it did as JSON.
// Used by test_opencode_plugin.py. usage: node plugin_driver.mjs server|tui <the plugin's folder> '<what to do, as JSON>'
import { pathToFileURL } from "node:url"

const [part, folder, given] = process.argv.slice(2)
const todo = JSON.parse(given || "{}")
const plugin = (await import(pathToFileURL(`${folder}/${part}.js`).href)).default
const pause = (ms) => new Promise((done) => setTimeout(done, ms))

async function server() {
  const hooks = {}
  const changes = []
  await plugin.setup({
    options: {},
    provider: { transform: async (change) => changes.push(change) },
    session: { hook: async (name, run, only) => { hooks[name] = { run, only } } },
  })
  // what OpenCode knows of the provider before the plugin changes it
  const provider = { settings: { baseURL: "https://router.example/api/v1", timeout: 9 } }
  for (const change of changes) change({ update: (id, edit) => { if (id === "openrouter") edit(provider) } })
  const calls = []
  for (let i = 0; i < (todo.calls ?? 1); i++) {
    const model = { baseURL: "https://router.example/api/v1", kind: "primary" }
    await hooks["model.request"].run(model)
    const request = new Request(todo.url ?? `${model.baseURL}/chat/completions`, { method: "POST", headers: { authorization: "Bearer made-up-key" }, body: "{}" })
    const event = { request, response: undefined, kind: "primary" }
    const started = Date.now()
    await hooks["http.request"].run(event)
    const answer = event.response
    calls.push({ base: model.baseURL, sent: answer === undefined, status: answer?.status ?? null, retry: answer?.headers.get("x-should-retry") ?? null,
      said: answer ? (await answer.json()).error.message : "", ms: Date.now() - started })
  }
  let held = null
  if (todo.held) {
    const response = new Response(JSON.stringify(todo.held.body), { status: todo.held.status, headers: { "content-type": "application/json", "x-should-retry": "false" } })
    const event = { request: new Request(`${todo.held.base}/chat/completions`, { method: "POST", body: "{}" }), response }
    await hooks["http.response"]?.run(event)
    held = { status: event.response.status, retry: event.response.headers.get("x-should-retry"), type: event.response.headers.get("content-type"), body: await event.response.json() }
  }
  return { id: plugin.id, only: Object.fromEntries(Object.entries(hooks).map(([name, hook]) => [name, hook.only])), provider, calls, held }
}

async function tui() {
  const toasts = []
  const commands = []
  let hear = () => {}
  let stopped = 0
  const close = await plugin.setup({
    ui: { toast: { show: (toast) => toasts.push(toast) } },
    data: { listen: (handler) => { hear = handler; return () => { stopped += 1 } } },
    keymap: { layer: (make) => commands.push(...make().commands) },
  })
  await pause(todo.settle ?? 300) // the first look, which only notes how things stand
  for (const name of todo.events ?? []) hear({ name, details: {} })
  if (todo.slash) await commands.find((command) => command.slash?.name === todo.slash).run()
  const end = Date.now() + (todo.most ?? 6000)
  while (toasts.length < (todo.toasts ?? 0) && Date.now() < end) await pause(50)
  if (todo.quiet) await pause(todo.quiet) // time in which nothing more may be shown
  close?.()
  return { id: plugin.id, toasts, commands: commands.map(({ id, title, palette, slash }) => ({ id, title, palette, slash })), stopped }
}

console.log(JSON.stringify(await (part === "server" ? server() : tui())))
process.exit(0) // a look that still waits is not waited for
