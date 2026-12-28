/* The boxes of a session while somebody chooses responses for an authentication. The server fills the field `picked`, so
   without this file the boxes stay hidden and one press still sends what OIV picked. */
(function () {
  "use strict";

  var mine = null;    // the places somebody chose by hand, or nothing while the pick of the server stands
  var from = "";      // the pick they started from
  var asked = false;  // true while another number waits for its pick

  function each(list, run) { Array.prototype.forEach.call(list, run); }
  function picked() { return document.querySelector('input[name="picked"]'); }
  function counted() { return document.querySelector('input[type="number"][name="choose"]'); }

  // Ranges such as 3,17,20-25 as the places behind them, and back. The server writes them the same way.
  function read(ranged) {
    var places = new Set();
    each(ranged ? ranged.split(",") : [], function (part) {
      var ends = part.split("-").map(Number);
      for (var place = ends[0]; place <= ends[ends.length - 1]; place += 1) { places.add(place); }
    });
    return places;
  }

  function write(places) {
    var runs = [];
    each(Array.from(places).sort(function (one, other) { return one - other; }), function (place) {
      var last = runs[runs.length - 1];
      if (last && place === last[1] + 1) { last[1] = place; } else { runs.push([place, place]); }
    });
    return runs.map(function (run) { return run[0] === run[1] ? run[0] : run.join("-"); }).join(",");
  }

  function show(field, chosen) {
    var count = chosen.size, button = field.form.querySelector("button"), number = function (value) { return value.toLocaleString("en-US"); };
    field.value = write(chosen);
    var says = count < Number(field.dataset.least) ? "few" : count > Number(field.dataset.most) ? "many" : count === Number(field.dataset.all) ? "all" :
      field.value === field.form.elements.drawn.value ? "drawn" : "hand";
    each(field.form.querySelectorAll("[data-says]"), function (line) { line.hidden = line.dataset.says !== says; });
    button.textContent = "Send " + number(count) + (count === 1 ? " response" : " responses");
    button.disabled = asked || says === "few" || says === "many";
    counted().value = count;
    each(document.querySelectorAll("[data-places]"), function (box) {
      var places = Array.from(read(box.dataset.places)), on = places.filter(function (place) { return chosen.has(place); }).length;
      var said = box.closest("li").querySelector("[data-chosen]");
      box.checked = on === places.length;
      box.indeterminate = on > 0 && on < places.length;
      box.parentNode.hidden = false;
      if (said) { said.textContent = number(on) + " of " + number(places.length); }
    });
  }

  // Puts the choice back on a page that came again. Another session or another pick starts anew. A page that shows no session,
  // such as the details of a response, leaves the choice alone until somebody goes back.
  function ready() {
    var field = picked(), drawn = field ? field.form.elements.drawn.value : "", pick = field ? field.form.action + " " + drawn : "";
    if (!field && !document.querySelector("[data-panes]")) { return; }
    if (pick !== from) { mine = null; from = pick; }
    if (field) { show(field, mine || read(drawn)); }
  }

  document.addEventListener("change", function (event) {
    var box = event.target, field = picked();
    if (!field || !box.matches("[data-places]")) { return; }
    mine = mine || read(field.form.elements.drawn.value);
    read(box.dataset.places).forEach(function (place) { if (box.checked) { mine.add(place); } else { mine.delete(place); } });
    show(field, mine);
  });

  // A number asks for a pick at random, also when it is the number the page has already. Until that comes, the old pick cannot go out.
  document.addEventListener("submit", function (event) {
    if (!event.target.matches(".number")) { return; }
    mine = null;
    asked = picked().form.querySelector("button").disabled = true;
  });
  document.addEventListener("oiv:shown", function () {
    var came = asked;
    asked = false;
    ready();
    if (came && counted()) { counted().focus({ preventScroll: true }); }  // the page took the keyboard away when it came
  });

  // A row is filled in when somebody opens it, and nothing else tells when that is done.
  new MutationObserver(function () { if (document.querySelector(".pickbox[hidden]")) { ready(); } }).observe(document.body, { childList: true, subtree: true });

  ready();
})();
