// Clinic Wait Time: small progressive enhancements. Every page works without JavaScript;
// this adds live refresh, pop-up alerts, confirmations and the consult timer.
(function () {
  "use strict";

  // Pop-up alerts ------------------------------------------------------------------------
  function toast(text, kind) {
    var box = document.getElementById("toasts");
    if (!box) return;
    var el = document.createElement("div");
    el.className = "toast" + (kind ? " toast-" + kind : "");
    el.textContent = text;
    el.addEventListener("click", function () { el.remove(); });
    box.appendChild(el);
    setTimeout(function () { el.classList.add("fade"); }, 7000);
    setTimeout(function () { el.remove(); }, 7600);
  }

  // Live fragments: any element with data-refresh-url is re-fetched every N seconds -------
  document.querySelectorAll("[data-refresh-url]").forEach(function (el) {
    var every = (parseInt(el.dataset.refreshEvery, 10) || 15) * 1000;
    setInterval(function () {
      if (document.hidden) return;
      fetch(el.dataset.refreshUrl, { credentials: "same-origin" })
        .then(function (r) { if (!r.ok || r.redirected) throw new Error(r.status); return r.text(); })
        .then(function (html) { el.innerHTML = html; })
        .catch(function () { /* keep the last good view */ });
    }, every);
  });

  // New notifications become pop-ups and update the Alerts badge --------------------------
  var body = document.body;
  if (body.dataset.pollUrl) {
    var lastId = parseInt(body.dataset.lastNote, 10) || 0;
    var badge = document.querySelector("[data-unread]");
    setInterval(function () {
      if (document.hidden) return;
      fetch(body.dataset.pollUrl + "?after=" + lastId, { credentials: "same-origin" })
        .then(function (r) { if (!r.ok || r.redirected) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          data.items.forEach(function (n) {
            lastId = Math.max(lastId, n.id);
            toast(n.message, n.kind);
          });
          if (badge) {
            badge.textContent = data.unread;
            badge.classList.toggle("hidden", !data.unread);
          }
        })
        .catch(function () {});
    }, 8000);
  }

  // Ask before irreversible actions (works inside refreshed fragments too) ----------------
  document.addEventListener("submit", function (e) {
    var msg = e.target.dataset && e.target.dataset.confirm;
    if (msg && !window.confirm(msg)) e.preventDefault();
  });

  // Consult timer with checkpoints --------------------------------------------------------
  var timer = document.getElementById("consult-timer");
  if (timer) {
    var total = parseInt(timer.dataset.totalSeconds, 10);
    var closingAt = parseInt(timer.dataset.closingSeconds, 10);
    var elapsedAtLoad = parseInt(timer.dataset.elapsedSeconds, 10);
    var loadedAt = Date.now();
    var fill = timer.querySelector(".progress-fill");
    var clock = timer.querySelector("[data-clock]");
    var status = timer.querySelector("[data-status]");
    var phases = Array.prototype.slice.call(document.querySelectorAll("[data-phase-start]"));
    var announced = {};
    var first = true;

    var mmss = function (s) {
      s = Math.max(0, Math.round(s));
      return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2);
    };
    var announce = function (key, text, kind) {
      if (announced[key]) return;
      announced[key] = true;
      if (!first) toast(text, kind);  // no burst of pop-ups when the page is opened mid-consult
    };

    var tick = function () {
      var elapsed = elapsedAtLoad + Math.floor((Date.now() - loadedAt) / 1000);
      var left = total - elapsed;
      fill.style.width = Math.min(100, (elapsed / total) * 100) + "%";
      clock.textContent = mmss(elapsed) + " / " + mmss(total);

      phases.forEach(function (p, i) {
        var start = +p.dataset.phaseStart, end = +p.dataset.phaseEnd;
        var isLast = i === phases.length - 1;
        var current = elapsed >= start && (elapsed < end || (isLast && elapsed >= end));
        p.classList.toggle("current", current);
        p.classList.toggle("done", elapsed >= end && !current);
        if (current) announce("phase" + i, "Checkpoint: " + p.dataset.phaseName, "checkpoint");
      });

      timer.classList.remove("ok", "closing", "over");
      if (left < 0) {
        timer.classList.add("over");
        status.textContent = "Over time by " + mmss(-left) + ". Close the visit.";
        announce("over", "Time is up. Wrap up and finish the consult.", "no_show");
      } else if (elapsed >= closingAt) {
        timer.classList.add("closing");
        status.textContent = mmss(left) + " left. Time to close the visit.";
      } else {
        timer.classList.add("ok");
        status.textContent = "On track · " + mmss(left) + " left";
      }
      first = false;
    };
    tick();
    setInterval(tick, 1000);
  }
})();
