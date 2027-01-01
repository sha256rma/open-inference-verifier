// Runs the tray of pick.js without a page and prints what stands where after each step, as JSON.
// Used by test_page_sessions.py. usage: node pick_driver.mjs <pick.js> '<the cases, as JSON>'
import { readFileSync } from "node:fs"
import { runInNewContext } from "node:vm"

const [script, given] = process.argv.slice(2)
const window = { matchMedia: () => ({ matches: true }) }
runInNewContext(readFileSync(script, "utf-8"), { window, document: { addEventListener: () => {}, querySelector: () => null } })
console.log(JSON.stringify(JSON.parse(given).map(({ frames, samples, most, steps }) => {
  const tray = new window.oivTray(frames, (id) => samples[id], most)
  return steps.map(([does, id, at]) => {
    const went = tray[does](id, at ?? undefined)
    return { went: went ?? null, filled: [...tray.filled], held: [...tray.held], left: [...tray.left()], ready: tray.ready() }
  })
})))
