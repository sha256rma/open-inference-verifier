/* The Authenticate page. Pointing at a mechanism shows which samples it reads, and a press on a print opens it. */
(function () {
  "use strict";

  function each(list, run) { Array.prototype.forEach.call(list, run); }

  function point(way) {
    var prints = document.querySelector("[data-prints]");
    if (!prints) { return; }
    prints.classList.toggle("pointed", !!way);
    var reads = way ? way.dataset.reads.split(" ") : [];
    each(prints.children, function (print) {
      print.classList.toggle("read", print.dataset.fits.split(" ").some(function (kind) { return reads.indexOf(kind) >= 0; }));
    });
  }

  function way(event) { return event.target.closest && event.target.closest("[data-reads]"); }

  document.addEventListener("pointerover", function (event) { point(way(event) || (document.activeElement && document.activeElement.closest("[data-reads]"))); });
  document.addEventListener("focusin", function (event) { point(way(event)); });

  document.addEventListener("click", function (event) {
    var closer = document.querySelector(".desk [data-closer]");
    if (!closer || !event.target.closest) { return; }
    var look = event.target.closest("[data-look]");
    if (look) {
      fetch(look.dataset.look, { credentials: "same-origin" }).then(function (answer) { return answer.text(); }).then(function (text) {
        closer.textContent = "";
        each(Array.from(new DOMParser().parseFromString(text, "text/html").body.childNodes), function (node) { closer.appendChild(document.importNode(node, true)); });
        if (!closer.open) { closer.showModal(); }
      }).catch(function () { window.location.reload(); });
    } else if (event.target.closest("[data-close]") || event.target === closer) { closer.close(); }
  });
})();
