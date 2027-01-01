/* Picking samples by drag and drop. Without this file each sample still has a box to tick and the form still works.

   The first ten samples fill the frames. A sample moves over to another frame that fits it when a
   new one needs its place, and whatever is left over stands under the frames. */
(function () {
  "use strict";

  var SCARCE = ["after-error", "after-edit", "thinking", "long", "short", "code", "tool", "any"];  // the order in which the frames are filled
  var page = null, carried = null, still = window.matchMedia("(prefers-reduced-motion: reduce)");

  function each(list, run) { Array.prototype.forEach.call(list, run); }

  function Page(board) {
    var tray = board.querySelector("[data-tray]");
    this.board = board; this.tray = tray; this.roll = board.querySelector("[data-roll]"); this.closer = board.querySelector("[data-closer]");
    this.frames = Array.from(tray.querySelectorAll("[data-frame]")); this.least = +tray.dataset.least; this.most = +tray.dataset.most;
    this.key = "oiv-samples:" + tray.dataset.session;
    this.shots = {}; this.held = []; this.filled = this.frames.map(function () { return null; });
    var self = this, kept = {};
    each(board.querySelectorAll(".shot"), function (tile) { self.shots[tile.dataset.id] = tile; });
    try { kept = JSON.parse(window.sessionStorage.getItem(this.key) || "{}"); } catch (error) { /* nothing was kept */ }
    each(kept.filled || [], function (id, at) { if (self.shots[id] && self.frames[at] && self.fits(id, at)) { self.filled[at] = id; self.held.push(id); } });
    each(kept.held || [], function (id) { if (self.shots[id] && self.held.indexOf(id) < 0) { self.held.push(id); self.seat(id, []); } });
    each(board.querySelectorAll("[data-onlys]"), function (one) { one.hidden = false; });
    this.draw();
  }

  Page.prototype.fits = function (id, frame) {
    var kind = this.frames[frame].dataset.frame;
    return kind === "any" || this.shots[id].dataset.fits.split(" ").indexOf(kind) >= 0;
  };

  // Finds a frame for a sample, the hardest to fill first. Where each that fits is taken, a sample in one of them moves over.
  Page.prototype.seat = function (id, tried) {
    var self = this, mine = this.frames.map(function (_, at) { return at; }).filter(function (at) { return self.fits(id, at) && tried.indexOf(at) < 0; });
    mine.sort(function (a, b) { return SCARCE.indexOf(self.frames[a].dataset.frame) - SCARCE.indexOf(self.frames[b].dataset.frame) || a - b; });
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

  Page.prototype.draw = function () {
    var self = this, filled = this.filled, left = this.held.filter(function (id) { return filled.indexOf(id) < 0; });
    var full = filled.filter(Boolean).length, ready = full === this.frames.length && this.held.length <= this.most, missing = this.frames.length - full;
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
      var is = self.held.indexOf(id) >= 0;
      self.shots[id].classList.toggle("in-tray", is);
      self.shots[id].querySelector(".shot-pick input").checked = is;
    });
    each(this.tray.querySelectorAll("[data-ticks] i"), function (tick, at) { tick.classList.toggle("on", at < full); });
    this.tray.querySelector("[data-count]").textContent = this.held.length > this.least && ready ? this.held.length + " of up to " + this.most : full + " of " + this.least;
    this.tray.querySelector("[data-go]").disabled = !ready;
    var said = this.tray.querySelector("[data-said]");
    if (said) { said.textContent = ready ? "Ready. Every frame has its sample." : full ? missing + (missing === 1 ? " frame" : " frames") + " to go." : "Drag samples into the frames, or press their plus."; }
    try { window.sessionStorage.setItem(this.key, JSON.stringify({ held: this.held, filled: this.filled })); } catch (error) { /* the picks last as long as the page then */ }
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

  Page.prototype.add = function (id, frame) {
    if (!this.shots[id]) { return; }
    var already = this.held.indexOf(id) >= 0;
    if (!already && this.held.length >= this.most) {
      this.tray.querySelector("[data-said]").textContent = this.most + " samples is the most.";
      this.shots[id].querySelector(".shot-pick input").checked = false;
      return;
    }
    var from = this.shots[id].getBoundingClientRect();
    if (!already) { this.held.push(id); }
    if (frame === undefined || this.filled[frame] !== null) {
      if (this.filled.indexOf(id) < 0 && !this.seat(id, []) && frame !== undefined) { this.filled[frame] = id; }  // the one that stood there goes under the frames
    } else {
      if (this.filled.indexOf(id) >= 0) { this.filled[this.filled.indexOf(id)] = null; }
      this.filled[frame] = id;
    }
    this.draw();
    if (!already) { this.fly(id, from); }
  };

  Page.prototype.remove = function (id) {
    var self = this, at = this.filled.indexOf(id);
    this.held = this.held.filter(function (one) { return one !== id; });
    if (at >= 0) { this.filled[at] = null; }
    each(this.held, function (one) { if (self.filled.indexOf(one) < 0) { self.seat(one, []); } });  // one from under the frames can take the place
    this.draw();
  };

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
      if (pick && self.held.indexOf(pick.dataset.pick) >= 0) { pick.textContent = "Take it out"; }
      if (!closer.open) { closer.showModal(); }
    }); }).catch(function () { window.location.reload(); });
  };

  // what a hand does ---------------------------------------------------------------------------------
  function carry(id) {
    carried = id;
    page.board.classList.toggle("carrying", !!id);
    page.frames.forEach(function (frame, at) { frame.classList.toggle("takes", !!id && page.fits(id, at)); frame.classList.remove("over"); });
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
    if (!tray && !(roll && page.held.indexOf(carried) >= 0)) { return; }
    event.preventDefault();
    var over = event.target.closest("[data-frame]");
    page.frames.forEach(function (frame, at) { frame.classList.toggle("over", frame === over && page.fits(carried, at)); });
  });

  document.addEventListener("drop", function (event) {
    if (!carried) { return; }
    event.preventDefault();
    var id = carried, over = event.target.closest("[data-frame]"), at = page.frames.indexOf(over);
    carry(null);
    if (event.target.closest("[data-tray]")) { page.add(id, at >= 0 && page.fits(id, at) ? at : undefined); } else { page.remove(id); }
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
    else if (pick) { if (page.held.indexOf(pick.dataset.pick) >= 0) { page.remove(pick.dataset.pick); } else { page.add(pick.dataset.pick); } page.closer.close(); }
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
  start();
})();
