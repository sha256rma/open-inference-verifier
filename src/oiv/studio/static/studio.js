/* Open Inference Verifier studio. Everything here is an extra: the pages work without it. */
(function () {
  "use strict";

  var root = document.documentElement;
  var SIDE_KEY = "oiv-side";

  function saved() {
    try { return window.localStorage.getItem(SIDE_KEY); } catch (error) { return null; }
  }

  function save(value) {
    try { window.localStorage.setItem(SIDE_KEY, value); } catch (error) { /* private mode */ }
  }

  // This file is loaded in the head, so these two classes apply before the first paint.
  root.classList.add("js");
  if (saved() === "collapsed") { root.classList.add("side-collapsed"); }

  function ready(run) {
    if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", run); } else { run(); }
  }

  function each(list, run) { Array.prototype.forEach.call(list, run); }

  // The sidebar: a rail on wide screens, a drawer on narrow ones.
  function sidebar() {
    var toggle = document.querySelector("[data-side-toggle]");
    var opener = document.querySelector("[data-side-open]");
    var scrim = document.querySelector("[data-side-close]");
    var side = document.getElementById("side");
    var main = document.getElementById("main");
    var topbar = document.querySelector(".topbar");
    if (!side) { return; }
    var narrow = window.matchMedia("(max-width: 899.98px)");

    function isOpen() { return root.classList.contains("side-open"); }

    function sync() {
      var expanded = narrow.matches ? isOpen() : !root.classList.contains("side-collapsed");
      if (toggle) { toggle.setAttribute("aria-expanded", String(expanded)); }
      if (opener) { opener.setAttribute("aria-expanded", String(isOpen())); }
    }

    function open() {
      root.classList.add("side-open");
      if (scrim) { scrim.hidden = false; }
      if (main) { main.inert = true; }
      if (topbar) { topbar.inert = true; }
      sync();
      var first = side.querySelector("a, button");
      if (first) { first.focus(); }
    }

    function close(back) {
      root.classList.remove("side-open");
      if (scrim) { scrim.hidden = true; }
      if (main) { main.inert = false; }
      if (topbar) { topbar.inert = false; }
      sync();
      if (back && opener) { opener.focus(); }
    }

    if (toggle) {
      toggle.addEventListener("click", function () {
        if (narrow.matches) { close(true); return; }
        save(root.classList.toggle("side-collapsed") ? "collapsed" : "open");
        sync();
      });
    }
    if (opener) { opener.addEventListener("click", open); }
    if (scrim) { scrim.addEventListener("click", function () { close(true); }); }
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && isOpen()) { close(true); }
    });
    var widened = function () { if (!narrow.matches && isOpen()) { close(false); } sync(); };
    if (narrow.addEventListener) { narrow.addEventListener("change", widened); } else if (narrow.addListener) { narrow.addListener(widened); }
    sync();
  }

  // Sample prompts and answers in each row take turns, only for rows on screen.
  function samples() {
    var groups = [];
    each(document.querySelectorAll("[data-samples]"), function (group) {
      if (group.querySelectorAll(".sample").length > 1) { groups.push(group); }
    });
    if (!groups.length || !("IntersectionObserver" in window)) { return; }
    var still = window.matchMedia("(prefers-reduced-motion: reduce)");
    var seen = new Set();
    var watcher = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) { seen.add(entry.target); } else { seen.delete(entry.target); }
      });
    });
    groups.forEach(function (group) { watcher.observe(group); });

    function advance(group) {
      var row = group.closest(".row");
      if (row && (row.matches(":hover") || row.matches(":focus-within"))) { return; }
      var all = group.querySelectorAll(".sample");
      var at = 0;
      each(all, function (sample, index) { if (sample.classList.contains("on")) { at = index; } });
      all[at].classList.remove("on");
      all[(at + 1) % all.length].classList.add("on");
    }

    window.setInterval(function () {
      if (document.hidden || still.matches) { return; }
      var order = 0;
      groups.forEach(function (group) {
        if (!seen.has(group)) { return; }
        window.setTimeout(function () { advance(group); }, order * 70);
        order += 1;
      });
    }, 6500);
  }

  // A prompt in the list opens to everything saved for it, fetched the first time it opens.
  function turns() {
    document.addEventListener("toggle", function (event) {
      var turn = event.target;
      if (!turn.matches || !turn.matches("details.turn[data-src]") || !turn.open) { return; }
      if (turn.dataset.loaded) { return; }
      var body = turn.querySelector(".turn-body");
      if (!body) { return; }
      turn.dataset.loaded = "loading";
      body.setAttribute("aria-busy", "true");
      fetch(turn.dataset.src, { credentials: "same-origin", headers: { "Accept": "text/html" } })
        .then(function (response) {
          if (!response.ok) { throw new Error("status " + response.status); }
          return response.text();
        })
        .then(function (html) {
          body.innerHTML = html;
          body.removeAttribute("aria-busy");
          turn.dataset.loaded = "yes";
        })
        .catch(function () {
          body.removeAttribute("aria-busy");
          delete turn.dataset.loaded;
          if (!body.querySelector("[data-load-failed]")) {
            var note = document.createElement("p");
            note.className = "quiet";
            note.setAttribute("data-load-failed", "");
            note.textContent = "This prompt could not be loaded here. The link above opens it on its own page.";
            body.appendChild(note);
          }
        });
    }, true);
  }

  // While sessions are read or replayed, ask how far along the work is and reload when it moves on.
  function progress() {
    if (!document.querySelector("[data-progress]")) { return; }
    var done = document.querySelector("[data-progress-done]");
    var state = document.body.dataset.state;
    var asking = false;
    window.setInterval(function () {
      if (asking || document.hidden) { return; }
      asking = true;
      fetch("/progress", { cache: "no-store", credentials: "same-origin" })
        .then(function (response) { return response.ok ? response.json() : null; })
        .then(function (now) {
          asking = false;
          if (!now) { return; }
          if (done && typeof now.done === "number") { done.textContent = String(now.done); }
          if (now.state !== state) { window.location.reload(); }
        })
        .catch(function () { asking = false; });
    }, 1000);
  }

  ready(function () {
    sidebar();
    samples();
    turns();
    progress();
  });
})();
