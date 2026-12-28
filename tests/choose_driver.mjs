// Runs the script of the choose page on a stand-in for its page and prints what the page shows after each step, as JSON.
// Used by test_page_choose.py. usage: node choose_driver.mjs <choose.js> '<the page and the steps, as JSON>'
import { readFileSync } from "node:fs"
import { runInNewContext } from "node:vm"

const [script, given] = process.argv.slice(2)
const { action, limits, drawn, rows, steps } = JSON.parse(given)
const heard = {}
const page = { boxes: [], field: null, panes: true, focused: 0, number: { value: "", focus: () => { page.focused += 1 } } }
let changed = () => {}

const box = (places, row) => {
  const said = { textContent: "" }
  const one = { row, said, dataset: { places }, checked: false, indeterminate: false, parentNode: { hidden: true },
    matches: (selector) => selector === "[data-places]", closest: () => ({ querySelector: () => (row ? said : null) }) }
  return one
}

// What the server sends. A box and a line start hidden, and no box is on.
const comes = (pick) => {
  const button = { textContent: "", disabled: false }
  const lines = ["few", "many", "all", "drawn", "hand"].map((says) => ({ dataset: { says }, hidden: true }))
  page.field = pick === null ? null : { value: pick, dataset: limits,
    form: { action, elements: { drawn: { value: pick } }, querySelector: () => button, querySelectorAll: () => lines, button, lines } }
  page.panes = true
  page.boxes = pick === null ? [] : [...rows.map((places) => box(places, true)), ...page.boxes.filter((one) => !one.row)]
  heard["oiv:shown"]?.()
}

const document = {
  body: {},
  addEventListener: (name, run) => { heard[name] = run },
  querySelector: (selector) => selector === 'input[name="picked"]' ? page.field : selector === "[data-panes]" ? (page.panes ? {} : null) : selector === ".pickbox[hidden]" ? page.boxes.find((one) => one.parentNode.hidden) ?? null : page.field && page.number,
  querySelectorAll: () => page.boxes,
}
class MutationObserver {
  constructor(run) { changed = run }
  observe() {}
}

const does = {
  comes,
  press: (places) => {  // what a browser does to a box that somebody presses
    const one = page.boxes.find((other) => other.dataset.places === places)
    one.indeterminate = false
    one.checked = !one.checked
    heard.change({ target: one })
  },
  fills: (places) => { page.boxes.push(...places.map((place) => box(place, false))); changed() },
  leaves: () => { Object.assign(page, { boxes: [], field: null, panes: false }); heard["oiv:shown"]() },  // for a page that shows no session
  asks: () => heard.submit({ target: { matches: (selector) => selector === ".number" } }),
}
comes(drawn)
runInNewContext(readFileSync(script, "utf-8"), { document, MutationObserver })
const shows = () => page.field && {
  picked: page.field.value, number: String(page.number.value), focused: page.focused, button: page.field.form.button.textContent, rests: page.field.form.button.disabled,
  says: page.field.form.lines.filter((line) => !line.hidden).map((line) => line.dataset.says),
  boxes: page.boxes.map((one) => [one.dataset.places, one.parentNode.hidden ? "hidden" : one.indeterminate ? "mixed" : one.checked ? "on" : "off", one.said.textContent]),
}
const seen = [shows()]
for (const [name, what] of steps) {
  does[name](what)
  seen.push(shows())
}
console.log(JSON.stringify(seen))
