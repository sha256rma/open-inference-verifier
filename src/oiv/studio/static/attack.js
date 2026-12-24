/* Moves the mark on the Attack page and counts again at once. Without it the slider's form is sent and the server counts. */
(function () {
  "use strict";

  function each(list, run) { Array.prototype.forEach.call(list, run); }

  function moved(slider) {
    var stops = JSON.parse(slider.dataset.stops), at = Number(slider.value), mark = stops[at][0], allowed = Number(slider.dataset.allowed);
    var box = slider.closest("section"), all = { honest: 0, attacked: 0 }, wrong = { honest: 0, attacked: 0 }, bad = {};
    var x = Number(slider.dataset.left) + Number(slider.dataset.span) * at / Math.max(1, stops.length - 1) + "%";
    each(box.querySelectorAll(".mark-line"), function (line) { line.setAttribute("x1", x); line.setAttribute("x2", x); });
    each(box.querySelectorAll("[data-moves]"), function (word) { word.setAttribute("x", x); });
    each(box.querySelectorAll("circle[data-lane]"), function (dot) {
      var lane = dot.dataset.lane, value = Number(dot.dataset.value), is = lane === "honest" ? value > mark : value <= mark;
      all[lane] += 1;
      wrong[lane] += is ? 1 : 0;
      dot.toggleAttribute("data-wrong", is);
    });
    each(["honest", "attacked"], function (lane) {
      bad[lane] = 100 * wrong[lane] > allowed * all[lane];
      box.querySelector('[data-count="' + lane + '"]').textContent = wrong[lane];
      box.querySelector('[data-tile="' + lane + '"]').setAttribute("data-outcome", bad[lane] ? "differs" : "match");
    });
    var name = bad.honest && bad.attacked ? "both" : bad.honest ? "strict" : bad.attacked ? "loose" : "holds";
    each(box.querySelectorAll("[data-verdict]"), function (one) { one.hidden = one.dataset.verdict !== name; });
    box.querySelector("[data-mark-now]").textContent = stops[at][1];
    slider.setAttribute("aria-valuetext", stops[at][1]);
    var used = at === Number(slider.dataset.used);
    box.querySelector(".in-use").hidden = !used;
    each(box.querySelectorAll("[data-usual]"), function (word) { word.hidden = at === Number(word.dataset.usual); });
    box.querySelector('button[value="save"]').disabled = used;
  }

  document.addEventListener("input", function (event) { if (event.target.matches(".mark-slider")) { moved(event.target); } });

  // After the page changed, the slider stands where the server put it.
  document.addEventListener("oiv:shown", function () {
    var slider = document.querySelector(".mark-slider");
    if (slider) { slider.value = slider.getAttribute("value"); moved(slider); }
  });
})();
