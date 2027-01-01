// Curator app: time-logging heartbeat (design §11.3) and keyboard shortcuts (§11.2).
(function () {
  "use strict";
  const typing = (el) => el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" ||
                                el.tagName === "SELECT" || el.isContentEditable);

  // Heartbeat: once a minute, only if the curator used keyboard or mouse in that minute.
  const timer = document.getElementById("timer-id");
  if (timer && timer.value) {
    let active = true;
    ["keydown", "mousemove", "mousedown", "scroll", "input"].forEach((ev) =>
      window.addEventListener(ev, () => { active = true; }, { passive: true }));
    setInterval(() => {
      if (!active) return;
      active = false;
      fetch("/timers/" + timer.value + "/beat", { method: "POST", credentials: "same-origin" });
    }, 60000);
  }

  // Shortcuts: a/e/r/u choose an action (w a new person on a name link), n skips to the next
  // item, / focuses search.
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || typing(document.activeElement)) return;
    if (e.key === "/") {
      const box = document.getElementById("search-box");
      if (box) { e.preventDefault(); box.focus(); }
      return;
    }
    const radio = document.querySelector('input[name=action][data-key="' + e.key + '"], ' +
                                         'input[name=choice][data-key="' + e.key + '"]');
    if (radio) {
      radio.checked = true;
      radio.dispatchEvent(new Event("change", { bubbles: true }));
      if (e.key === "e" || e.key === "w") {
        const first = document.querySelector("fieldset.value input, fieldset.value textarea, " +
                                              "input.new-name");
        if (first) { e.preventDefault(); first.focus(); }
      }
      return;
    }
    const link = document.querySelector('a[data-key="' + e.key + '"]');
    if (link) { window.location = link.href; }
  });

  // "Use this citation" (person check): copy a citation the curator gave before into the
  // evidence fields. The curator still chooses and saves.
  document.querySelectorAll("button.use-citation").forEach((b) => b.addEventListener("click", () => {
    const f = b.closest("form");
    const kind = b.dataset.kind === "assertion" ? "assertion" : "citation";
    f.querySelector('input[name=evidence_kind][value="' + kind + '"]').checked = true;
    f.querySelector("input[name=citation]").value = b.dataset.citation || "";
    f.querySelector("input[name=citation_url]").value = b.dataset.url || "";
    f.querySelector("textarea[name=justification]").value = b.dataset.justification || "";
  }));

  // Song review: typing a value in a row with no answer yet chooses Correct.
  const songForm = document.getElementById("song-form");
  if (songForm) {
    songForm.addEventListener("input", (e) => {
      const cell = e.target.closest("td.entry");
      if (!cell || e.target.classList.contains("own-citation")) return;
      const row = cell.closest("tr");
      if (row.querySelector("input[type=radio][name^=action_]:checked")) return;
      const correct = row.querySelector("input[type=radio][name^=action_][value=correct]");
      if (correct) correct.checked = true;
    });
  }

  // Show the value fields only for "enter" (or a new person or album on a name link).
  const form = document.getElementById("decide-form");
  if (form) {
    const valueBox = form.querySelector("fieldset.value");
    const sync = () => {
      const chosen = form.querySelector("input[name=action]:checked, input[name=choice]:checked");
      if (valueBox) valueBox.hidden = !(chosen && (chosen.value === "enter" || chosen.value === "new"));
    };
    form.addEventListener("change", sync);
    sync();
  }
})();
