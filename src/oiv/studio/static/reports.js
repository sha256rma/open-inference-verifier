/* The print button of a report, and the responses behind its result. Without this file the button stays hidden, since it
   could do nothing, and links open the responses one page at a time. */
(function () {
  "use strict";

  function each(selector, run) { Array.prototype.forEach.call(document.querySelectorAll(selector), run); }

  function ready() {
    each("[data-print]", function (button) { button.hidden = false; });
    each("[data-opens]", function (box) {
      var shown = box.querySelector("[data-count]");
      if (box.dataset.loaded) { mark(box, Number(box.dataset.loaded)); } else if (!shown) { open(box, Number(box.dataset.opens)); }
    });
  }

  document.addEventListener("click", function (event) {
    if (event.target.closest && event.target.closest("[data-print]")) { window.print(); }
  });

  // Paper cannot be unfolded, so the folded part is printed open.
  window.addEventListener("beforeprint", function () {
    each("details[data-prints]:not([open])", function (part) { part.open = true; part.dataset.prints = "folded"; });
  });
  window.addEventListener("afterprint", function () {
    each('details[data-prints="folded"]', function (part) { part.open = false; part.dataset.prints = ""; });
  });

  function boxOf(part) { return part.closest(".evidence") && part.closest(".evidence").querySelector("[data-opens]"); }

  // Puts the ring on the step of the pointer that a response made.
  function mark(box, count) {
    var scale = box.closest(".evidence").querySelector("[data-scale]"), ring = scale && scale.querySelector(".scale-mark");
    if (!ring) { return; }
    var trail = scale.dataset.trail.split(" ").map(Number), reach = Number(scale.dataset.reach), top = Number(scale.dataset.top), bottom = Number(scale.dataset.bottom);
    var now = trail[count - 1], before = count > 1 ? trail[count - 2] : 0;
    ring.setAttribute("cx", Number(scale.dataset.left) + count * Number(scale.dataset.step));
    ring.setAttribute("cy", top + (reach - Math.max(-reach, Math.min(reach, now))) / (2 * reach) * (bottom - top));
    ring.setAttribute("data-side", now > before ? "up" : now < before ? "down" : "none");
  }

  // Opens a response beside the scale. One is loaded at a time, and after it the newest one that was asked for.
  function open(box, count, pressed) {
    box.wanted = count;
    mark(box, count);
    if (box.busy || box.dataset.loaded === String(count)) { return; }
    box.busy = true;
    fetch(box.dataset.src.replace(/\/responses\/\d+/, "/responses/" + count), { credentials: "same-origin" }).then(function (answer) {
      if (!answer.ok) { throw new Error("status " + answer.status); }
      return answer.text();
    }).then(function (piece) {
      box.innerHTML = piece;
      box.dataset.loaded = count;
      var link = pressed && (box.querySelector('[data-step="' + pressed + '"]') || box.querySelector("[data-step]"));
      if (link) { link.focus({ preventScroll: true }); }
    }).catch(function () {
      delete box.dataset.loaded;
      box.textContent = "OIV could not open this response. Reload the page.";
    }).then(function () {
      box.busy = false;
      if (box.wanted !== count) { open(box, box.wanted); }
    });
  }

  document.addEventListener("oiv:read", function (event) {
    var box = boxOf(event.target);
    if (box) { open(box, event.detail); }
  });

  // It listens before the rest of the page does, which would open the link as a page of its own.
  document.addEventListener("click", function (event) {
    var link = event.target.closest && event.target.closest("[data-response]"), box = link && boxOf(link);
    if (!box || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) { return; }
    event.preventDefault();
    open(box, Number(link.dataset.response), link.dataset.step);
    if (!link.dataset.step) { box.closest(".evidence").scrollIntoView({ block: "start", behavior: "smooth" }); }  // it was pressed in the table further down
  }, true);

  document.addEventListener("oiv:shown", ready);
  ready();
})();
