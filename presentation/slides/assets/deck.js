/* Zooming-canvas deck engine (impress-style, zero dependencies, offline-safe).
   Steps carry data-x/data-y/data-rotate/data-scale; the camera applies the
   inverse transform on #world. Fragments (.frag) step before advancing.
   Keys: Space/→/PageDown/Wheel↓ next · ←/PageUp/Wheel↑ back · O overview ·
   S speaker notes · Home first · End last. Mouse clicks do not advance.
   Hash routing: #/<index>. */
(function () {
  "use strict";
  var world = document.getElementById("world");
  var steps = Array.prototype.slice.call(document.querySelectorAll(".step"));
  var hudPhase = document.getElementById("hud-phase");
  var hudCount = document.getElementById("hud-count");
  var progressBar = document.getElementById("progress-bar");
  var notes = document.getElementById("notes");
  var notesText = document.getElementById("notes-text");
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduced) document.body.classList.add("no-motion");

  var current = 0;

  function stepPos(el) {
    return {
      x: parseFloat(el.dataset.x || 0),
      y: parseFloat(el.dataset.y || 0),
      r: parseFloat(el.dataset.rotate || 0),
      s: parseFloat(el.dataset.scale || 1)
    };
  }

  steps.forEach(function (el, i) {
    var p = stepPos(el);
    el.style.left = p.x + "px";
    el.style.top = p.y + "px";
    el.style.transform =
      "translate(-50%,-50%) rotate(" + p.r + "deg) scale(" + p.s + ")";
    el.id = el.id || "step-" + (i + 1);
  });
  /* fix svg path offset: world origin is viewport center; stations use px coords */

  function fragsOf(el) {
    return Array.prototype.slice.call(el.querySelectorAll(".frag"));
  }

  function applyCamera(p) {
    var k = Math.min(window.innerWidth / 1280, window.innerHeight / 800);
    var s = (k / p.s).toFixed(5);
    world.style.transform =
      "scale(" + s + ") rotate(" + (-p.r) + "deg)" +
      " translate(" + (-p.x) + "px," + (-p.y) + "px)";
  }

  function phaseLabel(el) {
    var k = el.querySelector(".kicker");
    return k ? k.textContent.trim().replace(/\s+/g, " ") : "";
  }

  function show(i, fragCount) {
    current = Math.max(0, Math.min(i, steps.length - 1));
    steps.forEach(function (el, j) {
      el.classList.toggle("active", j === current);
      fragsOf(el).forEach(function (f, fi) {
        f.classList.toggle("shown", j < current || (j === current && fi < fragCount));
      });
    });
    applyCamera(stepPos(steps[current]));
    hudPhase.textContent = phaseLabel(steps[current]);
    hudCount.textContent = (current + 1) + " / " + steps.length;
    progressBar.style.width = ((current + 1) / steps.length * 100).toFixed(1) + "%";
    notesText.textContent = steps[current].dataset.notes || "";
    if (location.hash !== "#/" + (current + 1)) {
      history.replaceState(null, "", "#/" + (current + 1));
    }
  }

  function shownFrags() {
    return steps[current].querySelectorAll(".frag.shown").length;
  }

  function next() {
    var f = fragsOf(steps[current]);
    var shown = shownFrags();
    if (shown < f.length) {
      f[shown].classList.add("shown");
      return;
    }
    if (current < steps.length - 1) show(current + 1, 0);
  }

  function prev() {
    var shown = shownFrags();
    if (shown > 0) {
      fragsOf(steps[current])[shown - 1].classList.remove("shown");
      return;
    }
    if (current > 0) {
      var idx = current - 1;
      show(idx, fragsOf(steps[idx]).length);
    }
  }

  function overview() {
    var ov = steps.length - 1;
    show(ov, fragsOf(steps[ov]).length);
  }

  document.addEventListener("keydown", function (e) {
    if (e.key === " " || e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); next(); }
    else if (e.key === "ArrowLeft" || e.key === "PageUp" || e.key === "Backspace") { e.preventDefault(); prev(); }
    else if (e.key === "Home") show(0, 0);
    else if (e.key === "End") show(steps.length - 1, 0);
    else if (e.key === "o" || e.key === "O" || e.key === "Escape") overview();
    else if (e.key === "s" || e.key === "S") notes.hidden = !notes.hidden;
  });

  var lastWheelAt = 0;
  document.addEventListener("wheel", function (e) {
    if (!notes.hidden) return;
    var d = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
    if (e.deltaMode === 1) d = d * 16;
    if (Math.abs(d) < 24) return;
    var now = Date.now();
    if (now - lastWheelAt < 650) return;
    lastWheelAt = now;
    if (d > 0) next(); else prev();
    e.preventDefault();
  }, { passive: false });

  var touchX = null;
  document.addEventListener("touchstart", function (e) { touchX = e.changedTouches[0].clientX; }, { passive: true });
  document.addEventListener("touchend", function (e) {
    if (touchX === null) return;
    var dx = e.changedTouches[0].clientX - touchX;
    if (Math.abs(dx) > 48) (dx < 0 ? next : prev)();
    touchX = null;
  }, { passive: true });

  window.addEventListener("resize", function () { applyCamera(stepPos(steps[current])); });
  window.addEventListener("hashchange", function () {
    var m = location.hash.match(/^#\/(\d+)$/);
    if (m) show(parseInt(m[1], 10) - 1, 0);
  });

  var start = 0;
  var m = location.hash.match(/^#\/(\d+)$/);
  if (m) start = parseInt(m[1], 10) - 1;
  show(start, 0);
})();
