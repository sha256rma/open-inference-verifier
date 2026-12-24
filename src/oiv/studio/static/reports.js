/* The print button of a report. It stays hidden without this file, since it could do nothing. */
(function () {
  "use strict";

  function each(selector, run) { Array.prototype.forEach.call(document.querySelectorAll(selector), run); }

  function ready() { each("[data-print]", function (button) { button.hidden = false; }); }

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

  document.addEventListener("oiv:shown", ready);
  ready();
})();
