/* Picking samples by drag and drop. Without this file each sample still has a box to tick and the form still works.

   The first ten samples fill the frames. A sample moves over to another frame that fits it when a
   new one needs its place, and whatever is left over stands under the frames. */
(function () {
  "use strict";

  var SCARCE = ["after-error", "after-edit", "thinking", "long", "short", "code", "tool", "any"];  // the order in which the frames are filled
  var page = null, carried = null, still = window.matchMedia("(prefers-reduced-motion: reduce)");

  function each(list, run) { Array.prototype.forEach.call(list, run); }

  // What stands where. `frames` names the kind each frame needs, and `fits` tells the kinds a sample can fill. It knows nothing of the page.
  function Tray(frames, fits, most) {
    this.frames = frames; this.fits = fits; this.most = most; this.held = [];
    this.filled = frames.map(function () { return null; });
  }

  Tray.prototype.takes = function (id, at) { return this.frames[at] === "any" || this.fits(id).indexOf(this.frames[at]) >= 0; };
  Tray.prototype.left = function () { var filled = this.filled; return this.held.filter(function (id) { return filled.indexOf(id) < 0; }); };
  Tray.prototype.ready = function () { return this.filled.indexOf(null) < 0 && this.held.length <= this.most; };

  // Finds a frame for a sample, the hardest to fill first. Where each that fits is taken, a sample in one of them moves over.
  Tray.prototype.seat = function (id, tried) {
    var self = this, mine = this.frames.map(function (_, at) { return at; }).filter(function (at) { return self.takes(id, at) && tried.indexOf(at) < 0; });
    mine.sort(function (a, b) { return SCARCE.indexOf(self.frames[a]) - SCARCE.indexOf(self.frames[b]) || a - b; });
    var free = mine.filter(function (at) { return self.filled[at] === null; });
    if (free.length) { this.filled[free[0]] = id; return true; }
    return mine.some(function (at) {
      if (tried.indexOf(at) >= 0) { return false; }
      tried.push(at);
      if (!self.seat(self.filled[at], tried)) { return false; }
      self.filled[at] = id;
      return true;
    });
  };

  // Takes a sample in, at a frame somebody dropped it on or wherever it fits. False when the tray holds the most it can.
  Tray.prototype.add = function (id, at) {
    if (this.held.indexOf(id) < 0) {
      if (this.held.length >= this.most) { return false; }
      this.held.push(id);
    }
    if (at === undefined || !this.takes(id, at) || this.filled[at] !== null) {
      // the one that stood in a full frame goes under the frames when nothing else can be done
      if (this.filled.indexOf(id) < 0 && !this.seat(id, []) && at !== undefined && this.takes(id, at)) { this.filled[at] = id; }
    } else {
      if (this.filled.indexOf(id) >= 0) { this.filled[this.filled.indexOf(id)] = null; }
      this.filled[at] = id;
      this.settle();
    }
    return true;
  };

  Tray.prototype.remove = function (id) {
    var at = this.filled.indexOf(id);
    this.held = this.held.filter(function (one) { return one !== id; });
    if (at >= 0) { this.filled[at] = null; }
    this.settle();
  };

  // A sample from under the frames takes a place that came free.
  Tray.prototype.settle = function () { var self = this; each(this.left(), function (id) { self.seat(id, []); }); };

  function Page(board) {
    var tray = board.querySelector("[data-tray]");
    this.board = board; this.tray = tray; this.roll = board.querySelector("[data-roll]"); this.closer = board.querySelector("[data-closer]");
    this.frames = Array.from(tray.querySelectorAll("[data-frame]")); this.least = +tray.dataset.least; this.most = +tray.dataset.most;
    this.key = "oiv-samples:" + tray.dataset.session;
    this.shots = {};
    var self = this, kept = {};
    each(board.querySelectorAll(".shot"), function (shot) { self.shots[shot.dataset.id] = shot; });
    this.set = new Tray(this.frames.map(function (frame) { return frame.dataset.frame; }), function (id) { return self.shots[id].dataset.fits.split(" "); }, this.most);
    try { kept = JSON.parse(window.sessionStorage.getItem(this.key) || "{}"); } catch (error) { /* nothing was kept */ }
    each(kept.filled || [], function (id, at) { if (self.shots[id] && at < self.frames.length) { self.set.add(id, at); } });
    each(kept.held || [], function (id) { if (self.shots[id]) { self.set.add(id); } });
    each(board.querySelectorAll("[data-onlys]"), function (one) { one.hidden = false; });
    this.draw();
  }

  Page.prototype.draw = function () {
    var self = this, held = this.set.held, filled = this.set.filled, left = this.set.left();
    var full = filled.filter(Boolean).length, ready = this.set.ready(), missing = this.frames.length - full;
    this.frames.forEach(function (frame, at) {
      var id = filled[at], old = frame.querySelector(".frame-held");
      if (old && old.dataset.id === id) { return; }
      if (old) { old.remove(); }
      frame.classList.toggle("full", !!id);
      frame.draggable = !!id;
      if (id) { frame.appendChild(self.print(id, frame.dataset.frame === "any" ? self.shots[id].dataset.name : frame.querySelector(".frame-name").textContent)); }
    });
    var extras = this.tray.querySelector("[data-extras]"), list = extras.querySelector("ul");
    extras.hidden = !ready && !left.length;
    extras.querySelector(".extras-name").textContent = left.length ? "More samples, " + left.length : "Add up to " + (this.most - this.least) + " more. It costs the same.";
    list.textContent = "";
    left.forEach(function (id) { var one = document.createElement("li"); one.draggable = true; one.dataset.id = id; one.appendChild(self.print(id, "")); list.appendChild(one); });
    Object.keys(this.shots).forEach(function (id) {
      var is = held.indexOf(id) >= 0;
      self.shots[id].classList.toggle("in-tray", is);
      self.shots[id].querySelector(".shot-pick input").checked = is;
    });
    each(this.tray.querySelectorAll("[data-ticks] i"), function (tick, at) { tick.classList.toggle("on", at < full); });
    this.tray.querySelector("[data-count]").textContent = held.length > this.least && ready ? held.length + " of up to " + this.most : full + " of " + this.least;
    this.tray.querySelector("[data-go]").disabled = !ready;
    var said = this.tray.querySelector("[data-said]");
    if (said) { said.textContent = ready ? "Ready. Every frame has its sample." : full ? missing + (missing === 1 ? " frame" : " frames") + " to go." : "Drag samples into the frames, or press their plus."; }
    try { window.sessionStorage.setItem(this.key, JSON.stringify({ held: held, filled: filled })); } catch (error) { /* the picks last as long as the page then */ }
  };

  // A small picture of a sample with its name and a way to take it out again.
  Page.prototype.print = function (id, called) {
    var tile = this.shots[id], held = document.createElement("div"), look = document.createElement("button"), out = document.createElement("button");
    held.className = "frame-held"; held.dataset.id = id;
    look.type = "button"; look.dataset.look = tile.querySelector("[data-look]").dataset.look; look.setAttribute("aria-label", "Look closer. " + tile.dataset.name);
    var picture = tile.querySelector(".picture").cloneNode(true);
    picture.setAttribute("preserveAspectRatio", "xMinYMin slice");  // a frame is wider than a picture, so the picture fills it and loses its foot
    look.appendChild(picture);
    out.type = "button"; out.className = "icon-button small frame-out"; out.dataset.out = id; out.setAttribute("aria-label", "Take out " + tile.dataset.name);
    out.appendChild(document.importNode(this.cross(), true));
    held.appendChild(look);
    if (called) { var name = document.createElement("p"); name.textContent = called; held.appendChild(name); }
    held.appendChild(out);
    return held;
  };

  Page.prototype.cross = function () {
    var made = new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg" class="icon" viewBox="0 0 24 24" width="13" height="13" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17"/></svg>', "image/svg+xml");
    return made.documentElement;
  };

  Page.prototype.has = function (id) { return this.set.held.indexOf(id) >= 0; };

  Page.prototype.add = function (id, frame) {
    if (!this.shots[id]) { return; }
    var already = this.has(id), from = this.shots[id].getBoundingClientRect();
    if (!this.set.add(id, frame)) {
      this.tray.querySelector("[data-said]").textContent = this.most + " samples is the most.";
      this.shots[id].querySelector(".shot-pick input").checked = false;
      return;
    }
    this.draw();
    if (!already) { this.fly(id, from); }
  };

  Page.prototype.remove = function (id) { this.set.remove(id); this.draw(); };

  // The picture travels from the roll to its frame, so the eye sees where it went.
  Page.prototype.fly = function (id, from) {
    var held = this.tray.querySelector('.frame-held[data-id="' + CSS.escape(id) + '"]');
    if (!held || still.matches || !held.animate || !from.width) { return; }
    var to = held.getBoundingClientRect(), moving = document.createElement("div");
    moving.className = "flying";
    moving.appendChild(this.shots[id].querySelector(".picture").cloneNode(true));
    moving.style.width = to.width + "px"; moving.style.left = to.left + "px"; moving.style.top = to.top + "px";
    document.body.appendChild(moving);
    held.style.visibility = "hidden";
    moving.animate([{ transform: "translate(" + (from.left - to.left) + "px," + (from.top - to.top) + "px) scale(1.15)", opacity: .7 }, { transform: "none", opacity: 1 }],
                   { duration: 320, easing: "cubic-bezier(.2,.8,.2,1)" }).onfinish = function () { moving.remove(); held.style.visibility = ""; };
  };

  Page.prototype.only = function (kind) {
    this.roll.dataset.only = kind;
    each(this.board.querySelectorAll("[data-onlys] [data-only]"), function (chip) { chip.setAttribute("aria-pressed", String(chip.dataset.only === kind)); });
    each(this.roll.querySelectorAll(".shot"), function (tile) { tile.classList.toggle("off", !!kind && tile.dataset.fits.split(" ").indexOf(kind) < 0); });
    this.roll.scrollTop = 0;
  };

  Page.prototype.look = function (address) {
    var self = this, closer = this.closer;
    fetch(address, { credentials: "same-origin" }).then(function (answer) { return answer.text().then(function (text) {
      closer.textContent = "";
      if (answer.ok) { each(Array.from(new DOMParser().parseFromString(text, "text/html").body.childNodes), function (node) { closer.appendChild(document.importNode(node, true)); }); }
      else { closer.textContent = text; }
      var pick = closer.querySelector("[data-pick]");
      if (pick && self.has(pick.dataset.pick)) { pick.textContent = "Take it out"; }
      if (!closer.open) { closer.showModal(); }
    }); }).catch(function () { window.location.reload(); });
  };

  // what a hand does ---------------------------------------------------------------------------------
  function carry(id) {
    carried = id;
    page.board.classList.toggle("carrying", !!id);
    page.frames.forEach(function (frame, at) { frame.classList.toggle("takes", !!id && page.set.takes(id, at)); frame.classList.remove("over"); });
  }

  document.addEventListener("dragstart", function (event) {
    var from = event.target.closest && event.target.closest(".shot, .frame.full, .extras li"), ghost;
    if (!page || !from) { return; }
    var id = from.dataset.id || (from.querySelector(".frame-held") || { dataset: {} }).dataset.id;
    if (!page.shots[id]) { return; }
    event.dataTransfer.setData("text/plain", id);
    event.dataTransfer.effectAllowed = "copyMove";
    ghost = document.createElement("div"); ghost.className = "in-hand";
    ghost.appendChild(page.shots[id].querySelector(".picture").cloneNode(true));
    document.body.appendChild(ghost);
    event.dataTransfer.setDragImage(ghost, 75, 47);
    window.setTimeout(function () { ghost.remove(); carry(id); page.shots[id].classList.add("lifted"); }, 0);
  });

  document.addEventListener("dragover", function (event) {
    if (!carried) { return; }
    var tray = event.target.closest && event.target.closest("[data-tray]"), roll = event.target.closest && event.target.closest("[data-roll]");
    if (!tray && !(roll && page.has(carried))) { return; }
    event.preventDefault();
    var over = event.target.closest("[data-frame]");
    page.frames.forEach(function (frame, at) { frame.classList.toggle("over", frame === over && page.set.takes(carried, at)); });
  });

  document.addEventListener("drop", function (event) {
    if (!carried) { return; }
    event.preventDefault();
    var id = carried, over = event.target.closest("[data-frame]"), at = page.frames.indexOf(over);
    carry(null);
    if (event.target.closest("[data-tray]")) { page.add(id, at >= 0 && page.set.takes(id, at) ? at : undefined); } else { page.remove(id); }
  });

  document.addEventListener("dragend", function () {
    if (!page) { return; }
    each(page.board.querySelectorAll(".lifted"), function (tile) { tile.classList.remove("lifted"); });
    carry(null);
  });

  document.addEventListener("change", function (event) {
    if (!page || !event.target.matches(".shot-pick input")) { return; }
    if (event.target.checked) { page.add(event.target.value); } else { page.remove(event.target.value); }
  });

  document.addEventListener("click", function (event) {
    if (!page || !event.target.closest) { return; }
    var out = event.target.closest("[data-out]"), look = event.target.closest("[data-look]"), only = event.target.closest("[data-only]"), pick = event.target.closest("[data-pick]");
    if (out) { page.remove(out.dataset.out); }
    else if (pick) { if (page.has(pick.dataset.pick)) { page.remove(pick.dataset.pick); } else { page.add(pick.dataset.pick); } page.closer.close(); }
    else if (look) { page.look(look.dataset.look); }
    else if (only && only.nodeName === "BUTTON") { page.only(only.dataset.only); }
    else if (event.target.closest("[data-close]") || event.target === page.closer) { page.closer.close(); }
  });

  document.addEventListener("submit", function (event) {
    if (!page || event.target.id !== "picks") { return; }
    try { window.sessionStorage.removeItem(page.key); } catch (error) { /* nothing was kept */ }
  }, true);

  function start() {
    var board = document.querySelector(".board");
    page = board && board.querySelector("[data-tray]") ? new Page(board) : null;
  }
  document.addEventListener("oiv:shown", start);
  window.oivTray = Tray;  // for its tests
  start();
})();
