/* Open Inference Verifier studio. The pages are made on the server and work without this file.
   With it, a press changes only what is different, so nothing on the page jumps. */
(function () {
  "use strict";

  var POLL = 350;  // how often a page with work going on asks again, in milliseconds
  var main = document.getElementById("main");
  var asked = 0;    // counts what was asked for, so an answer that comes after a newer press is let go
  var last = 0;     // when the page last asked for itself

  function each(list, run) { Array.prototype.forEach.call(list, run); }

  // Changes the old piece of the page into the new one and leaves alone what is the same in both. So a list keeps its
  // place, an open question stays open, and what somebody is typing stays there.
  function change(old, fresh) {
    if (old.isEqualNode(fresh)) { return; }
    if (old.nodeType !== fresh.nodeType || old.nodeName !== fresh.nodeName || old.id !== fresh.id || old.getAttribute && old.getAttribute("data-key") !== fresh.getAttribute("data-key")) {
      old.replaceWith(fresh);
      return;
    }
    if (old.nodeType !== 1) { old.nodeValue = fresh.nodeValue; return; }
    each(Array.from(old.attributes), function (one) {
      if (!fresh.hasAttribute(one.name) && !kept(old, one.name)) { old.removeAttribute(one.name); }
    });
    each(Array.from(fresh.attributes), function (one) {
      if (old.getAttribute(one.name) !== one.value && !kept(old, one.name)) { old.setAttribute(one.name, one.value); }
    });
    if (old.nodeName === "INPUT" && old !== document.activeElement && !old.dataset.finds) {
      old.checked = fresh.hasAttribute("checked");
      if (old.type !== "checkbox" && old.type !== "radio") { old.value = fresh.getAttribute("value") || ""; }
    }
    if (old.nodeName === "OPTION") { old.selected = fresh.hasAttribute("selected"); }
    if (old.dataset.loaded) { return; }  // it was filled in after the page came, and the new page does not know of it
    var mine = Array.from(old.childNodes), theirs = Array.from(fresh.childNodes), keyed = {};
    each(mine, function (node) { if (node.dataset && node.dataset.key) { keyed[node.dataset.key] = node; } });
    var at = 0;
    each(theirs, function (node) {
      var here = mine[at], same = node.dataset && node.dataset.key ? keyed[node.dataset.key] : null;
      if (same && same !== here) { old.insertBefore(same, here || null); mine.splice(mine.indexOf(same), 1); mine.splice(at, 0, same); here = same; }
      if (!here) { old.appendChild(node); mine.push(node); } else if (!same && here.dataset && here.dataset.key) { old.insertBefore(node, here); mine.splice(at, 0, node); } else { change(here, node); }
      at += 1;
    });
    while (old.childNodes.length > theirs.length) { old.lastChild.remove(); }
  }

  // What a reader did to a piece of the page and the server does not know of.
  function kept(node, name) {
    return (node.nodeName === "DETAILS" && name === "open") || name === "data-loaded" || name === "aria-busy" || name === "aria-valuenow" || name === "aria-valuemax";
  }

  function version(page) { return page.querySelector('script[src^="/static/studio.js"]').getAttribute("src"); }

  function show(page, address, how) {
    var fresh = page.getElementById("main");
    if (!fresh || version(page) !== version(document)) { throw new Error("another studio answers now"); }
    var moved = address.split("#")[0] !== window.location.href.split("#")[0];
    if (how !== "back" && how !== "again" && (moved || how === "open")) {
      window.history.replaceState({ top: main.scrollTop }, "");
      window.history.pushState({}, "", address);
    }
    document.title = page.title;
    change(document.getElementById("side"), page.getElementById("side"));
    // Styles of a page this tab has not shown yet.
    each(page.querySelectorAll('link[rel="stylesheet"]'), function (link) {
      if (!document.querySelector('link[href="' + link.getAttribute("href") + '"]')) { document.head.appendChild(document.importNode(link, true)); }
    });
    each(document.querySelectorAll('link[rel="stylesheet"][data-page]'), function (link) {
      if (!page.querySelector('link[href="' + link.getAttribute("href") + '"]')) { link.remove(); }
    });
    // A page's own script. It is loaded once and hears of every later change through "oiv:shown".
    each(page.querySelectorAll("script[src]"), function (script) {
      if (document.querySelector('script[src="' + script.getAttribute("src") + '"]')) { return; }
      var made = document.createElement("script");
      made.src = script.getAttribute("src");
      document.head.appendChild(made);
    });
    var other = main.getAttribute("data-place") !== fresh.getAttribute("data-place");
    if (other) { main.replaceWith(fresh); main = fresh; } else { change(main, fresh); }
    if (how !== "again" && how !== "post") {
      main.scrollTop = how === "back" && window.history.state && window.history.state.top || 0;
      each(main.querySelectorAll("[data-top]"), function (part) { part.scrollTop = 0; });
      var heading = main.querySelector("[data-heading]") || main.querySelector("h1");
      if (heading && how === "open") { heading.tabIndex = -1; heading.focus({ preventScroll: true }); }
    }
    settle();
  }

  function go(address, how, form, button) {
    var number = asked += 1, options = { credentials: "same-origin", headers: { "Accept": "text/html" } };
    if (form) { options.method = "POST"; options.body = new URLSearchParams(sent(form, button)); }
    main.setAttribute("aria-busy", "true");
    return fetch(address, options).then(function (answer) {
      return answer.text().then(function (text) {
        if (number !== asked) { return; }
        show(new DOMParser().parseFromString(text, "text/html"), answer.url, form ? "post" : how);
      });
    }).catch(function () {
      if (number !== asked) { return; }
      if (form) { window.location.reload(); } else { window.location.assign(address); }
    }).then(function () { if (number === asked) { main.removeAttribute("aria-busy"); } });
  }

  function sent(form, button) {
    var data = new FormData(form);
    if (button && button.name) { data.append(button.name, button.value); }
    return data;
  }

  function own(link) {
    return link && !link.target && !link.hasAttribute("download") && link.origin === window.location.origin && !/^\/(static|v1)\//.test(link.pathname);
  }

  document.addEventListener("click", function (event) {
    var target = event.target.closest ? event.target : event.target.parentNode;
    var copy = target.closest("[data-copy]"), fold = target.closest("[data-fold]"), theme = target.closest("[data-theme-button]");
    each(document.querySelectorAll("details.menu[open]"), function (menu) { if (!menu.contains(target) || target.closest(".menu-items a, .menu-items button")) { menu.open = false; } });
    if (copy) {
      navigator.clipboard.writeText(copy.dataset.copy).then(function () {
        copy.setAttribute("data-copied", "");
        window.setTimeout(function () { copy.removeAttribute("data-copied"); }, 1400);
      });
      return;
    }
    if (fold) { folded(fold); return; }
    if (theme) { light(); return; }
    if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) { return; }
    var link = target.closest("a[href]");
    if (!own(link) || link.getAttribute("href").charAt(0) === "#") { return; }
    event.preventDefault();
    go(link.href, "open");
  });

  document.addEventListener("submit", function (event) {
    var form = event.target, button = event.submitter, to = button && button.hasAttribute("formaction") ? button.formAction : form.action;
    if (event.defaultPrevented) { return; }
    if (form.dataset.sure && !window.confirm(form.dataset.sure)) { event.preventDefault(); return; }
    event.preventDefault();
    if ((form.getAttribute("method") || "get").toLowerCase() === "post") {
      if (button) { button.disabled = true; }
      go(to, "post", form, button);
    } else {
      go(to.split("?")[0] + "?" + new URLSearchParams(sent(form, button)), "open");
    }
  });

  // A field that sends its form as soon as it changes.
  document.addEventListener("change", function (event) {
    if (event.target.matches("[data-sends]") && event.target.form) { event.target.form.requestSubmit(); }
  });

  window.addEventListener("popstate", function () { go(window.location.href, "back"); });

  // The sidebar and the panes fold, and the server learns of it from a cookie, so the next page comes folded.
  function cookie(name, value) { document.cookie = name + "=" + value + "; path=/; max-age=31536000; samesite=strict"; }

  function folded(button) {
    var name = button.dataset.fold, target = name === "side" ? document.body : button.closest("[data-panes]");
    var is = target.classList.toggle(name + "-folded");
    each(document.querySelectorAll('[data-fold="' + name + '"]'), function (one) { one.setAttribute("aria-expanded", String(!is)); });
    var now = (/(?:^|; )oiv-folded=([^;]*)/.exec(document.cookie) || [0, "side"])[1].split(".").filter(function (one) { return one && one !== name; });
    cookie("oiv-folded", (is ? now.concat(name) : now).join("."));
    widen();  // the room for the list is another now
  }

  function light() {
    var now = document.documentElement.dataset.theme || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = now === "light" ? "dark" : "light";
    cookie("oiv-theme", next);
    go(window.location.href, "again");
    document.documentElement.dataset.theme = next;
  }

  // The list of sessions is as wide as somebody dragged it. This browser keeps the width, and a variable on the page holds it.
  var root = document.documentElement, chosen = 0;  // the width in pixels, or 0 for the usual one
  try { chosen = Number(window.localStorage.getItem("oiv-list-width")) || 0; } catch (error) { /* this browser keeps nothing */ }

  // Gives the list a width, or the usual one for null. Called with nothing, it fits the chosen width to the window as it is now.
  function widen(to) {
    var edge = document.querySelector("[data-widens]");
    if (!edge) { return; }
    var panes = edge.closest("[data-panes]"), third = panes.querySelector(".check");
    // At most half of the window, and the open session keeps 360 pixels.
    var most = Math.round(Math.max(200, Math.min(window.innerWidth / 2, panes.clientWidth - (third ? third.offsetWidth : 0) - 360)));
    if (to !== undefined) {
      chosen = to === null ? 0 : Math.round(Math.max(200, Math.min(most, to)));
      try { window.localStorage.setItem("oiv-list-width", chosen); } catch (error) { /* the width then lasts as long as this page */ }
    }
    if (chosen) { root.style.setProperty("--list-width", Math.max(200, Math.min(most, chosen)) + "px"); } else { root.style.removeProperty("--list-width"); }
    edge.setAttribute("aria-valuemax", most);
    edge.setAttribute("aria-valuenow", edge.parentNode.offsetWidth);
  }

  function handle(event) { return event.target.matches && event.target.matches("[data-widens]") ? event.target : null; }

  document.addEventListener("pointerdown", function (event) {
    var edge = handle(event);
    if (!edge || event.button) { return; }
    event.preventDefault();  // so that no text is selected on the way
    edge.setPointerCapture(event.pointerId);
    root.classList.add("widening");
  });
  document.addEventListener("pointermove", function (event) {
    var edge = handle(event);
    if (edge && edge.hasPointerCapture(event.pointerId)) { widen(event.clientX - edge.parentNode.getBoundingClientRect().left); }
  });
  document.addEventListener("lostpointercapture", function () { root.classList.remove("widening"); });
  document.addEventListener("dblclick", function (event) { if (handle(event)) { widen(null); } });
  document.addEventListener("keydown", function (event) {
    var edge = handle(event), step = { ArrowLeft: -16, ArrowRight: 16, Home: -1e5, End: 1e5 }[event.key];  // the two last ones reach the ends
    if (!edge || !step) { return; }
    event.preventDefault();
    widen(edge.parentNode.offsetWidth + step);
  });
  window.addEventListener("resize", function () { widen(); });

  // The scale says where its pointer stood after the answer under the cursor.
  function read(event) {
    var scale = event.target.closest && event.target.closest("[data-scale]");
    each(document.querySelectorAll("[data-scale][data-reading]"), function (other) { if (other !== scale) { rest(other); } });
    if (!scale || !scale.dataset.trail) { return; }
    var trail = scale.dataset.trail.split(" "), box = scale.getBoundingClientRect(), wide = scale.viewBox.baseVal.width;
    var left = Number(scale.dataset.left), step = Number(scale.dataset.step);
    var count = Math.min(trail.length, Math.max(1, Math.round(((event.clientX - box.left) * wide / box.width - left) / step)));
    var at = left + count * step, value = Number(trail[count - 1]), cross = scale.querySelector(".scale-cross"), said = scale.querySelector(".scale-read");
    cross.setAttribute("x1", at); cross.setAttribute("x2", at); cross.setAttribute("visibility", "visible");
    said.textContent = "Response " + count + ", " + (value > 0 ? "+" : value < 0 ? "\u2212" : "") + Math.abs(value).toFixed(1);
    said.setAttribute("visibility", "visible");
    scale.querySelector(".scale-count").setAttribute("visibility", "hidden");
    if (scale.getAttribute("data-reading") !== String(count)) {
      scale.setAttribute("data-reading", count);
      scale.dispatchEvent(new CustomEvent("oiv:read", { bubbles: true, detail: count }));
    }
  }

  function rest(scale) {
    scale.querySelector(".scale-cross").setAttribute("visibility", "hidden");
    scale.querySelector(".scale-read").setAttribute("visibility", "hidden");
    scale.querySelector(".scale-count").setAttribute("visibility", "visible");
    scale.removeAttribute("data-reading");
  }

  document.addEventListener("pointermove", read);
  document.addEventListener("pointerdown", read);

  // A part that is filled in when it is opened for the first time.
  document.addEventListener("toggle", function (event) {
    var part = event.target;
    if (!part.matches || !part.matches("details[data-src]") || !part.open) { return; }
    fill(part);
  }, true);

  function fill(part) {
    var body = part.querySelector("[data-body]"), address = part.dataset.src;
    if (!body || body.dataset.loaded === address) { return; }
    body.dataset.loaded = address;
    fetch(address, { credentials: "same-origin" })
      .then(function (answer) { if (!answer.ok) { throw new Error("status " + answer.status); } return answer.text(); })
      .then(function (html) { body.innerHTML = html; })
      .catch(function () { delete body.dataset.loaded; body.textContent = "OIV could not load this. Close it and open it again."; });
  }

  // Finds cards by what is written on them.
  document.addEventListener("input", function (event) {
    var field = event.target;
    if (field.matches("[data-finds]")) { find(field); }
    if (field.matches("[data-shows]")) { each(document.querySelectorAll(field.dataset.shows), function (out) { out.textContent = field.value; }); }
  });

  function find(field) {
    var words = field.value.toLowerCase().split(/\s+/).filter(Boolean), scope = document.getElementById(field.dataset.finds);
    if (!scope) { return; }
    each(scope.querySelectorAll("[data-words]"), function (card) {
      card.hidden = !words.every(function (word) { return card.dataset.words.indexOf(word) >= 0; });
    });
    each(scope.querySelectorAll("[data-group]"), function (group) { group.hidden = !group.querySelector("[data-words]:not([hidden])"); });
  }

  // What has to be done again after a page changed.
  function settle() {
    each(document.querySelectorAll("[data-finds]"), function (field) { if (field.value) { find(field); } });
    each(document.querySelectorAll("details[data-src][open]"), fill);
    widen();
    document.dispatchEvent(new CustomEvent("oiv:shown"));
  }

  // While work goes on, the page asks for itself again and changes what is new. A page can ask less often by naming a number of milliseconds.
  window.setInterval(function () {
    var live = document.querySelector("[data-live]");
    if (!live || document.hidden || main.hasAttribute("aria-busy") || Date.now() - last < Number(live.dataset.live)) { return; }
    last = Date.now();
    go(window.location.href, "again");
  }, POLL);

  // The open card is brought into view when a page is opened by its address. Only the list moves and never the page around it.
  var open = document.querySelector(".cards [aria-current]"), list = open && open.closest(".pane-body");
  if (list) { list.scrollTop += open.getBoundingClientRect().top - list.getBoundingClientRect().top - (list.clientHeight - open.offsetHeight) / 2; }
  if (main) { settle(); }
})();
