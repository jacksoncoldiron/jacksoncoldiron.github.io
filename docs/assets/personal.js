// Personal page: tabs (linkable by #hash) and the camera roll.
(function () {
  const names = ["cool-places", "photography", "backpacking"];
  const tab = (n) => document.getElementById("tab-" + n), panel = (n) => document.getElementById("panel-" + n);

  function show(name, push) {
    names.forEach((n) => {
      const on = n === name;
      tab(n).setAttribute("aria-selected", on);
      tab(n).tabIndex = on ? 0 : -1;
      panel(n).hidden = !on;
    });
    if (push) { history.pushState(null, "", "#" + name); window.scrollTo(0, 0); }
    document.dispatchEvent(new CustomEvent("personal:tab", { detail: name }));
  }
  // a hash can name a tab, or something inside one (#film, #w-trek)
  function fromHash() {
    const id = decodeURIComponent(location.hash.slice(1));
    if (!id || names.includes(id)) return show(id || names[0]);
    const el = document.getElementById(id), p = el && el.closest("[role=tabpanel]");
    show(p ? p.id.replace("panel-", "") : names[0]);
    if (p) el.scrollIntoView({ behavior: "instant" });
  }
  names.forEach((n, i) => {
    tab(n).addEventListener("click", () => show(n, true));
    tab(n).addEventListener("keydown", (e) => {
      const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (!d) return;
      const next = names[(i + d + names.length) % names.length];
      show(next, true); tab(next).focus();
    });
  });
  window.addEventListener("popstate", fromHash);
  window.addEventListener("hashchange", fromHash);
  fromHash();

  // ---------- camera roll ----------
  const view = document.getElementById("roll-view"), img = view.querySelector("img");
  document.body.appendChild(view);
  let set = [], idx = 0, last = null;
  const go = (j) => {
    idx = (j + set.length) % set.length;
    img.src = set[idx].src;
    [1, -1].forEach((d) => (new Image().src = set[(idx + d + set.length) % set.length].src));
  };
  const close = () => { view.hidden = true; img.removeAttribute("src"); document.body.style.overflow = ""; last?.focus(); };

  fetch("data/photography.json").then((r) => r.json()).then((data) => {
    document.querySelectorAll("[data-roll]").forEach((box) => {
      const photos = data[box.dataset.roll] || [];
      photos.forEach((p, i) => {
        const b = document.createElement("button");
        b.setAttribute("aria-label", `Open photo ${i + 1} of ${photos.length}`);
        const t = new Image(); t.loading = "lazy"; t.alt = ""; t.src = p.thumb; t.width = 640; t.height = 640;
        b.appendChild(t);
        b.onclick = () => { set = photos; last = b; view.hidden = false; document.body.style.overflow = "hidden"; go(i); view.querySelector(".pm-close").focus(); };
        box.appendChild(b);
      });
    });
    if (location.hash === "#film") fromHash();   // the photos above Film now take up space
  }).catch((e) => console.error("Could not load photography.json", e));

  view.querySelector(".pm-close").onclick = close;
  view.querySelector(".pm-prev").onclick = () => go(idx - 1);
  view.querySelector(".pm-next").onclick = () => go(idx + 1);
  view.addEventListener("click", (e) => { if (e.target === view) close(); });
  document.addEventListener("keydown", (e) => {
    if (view.hidden) return;
    if (e.key === "Escape") close();
    if (e.key === "ArrowRight") go(idx + 1);
    if (e.key === "ArrowLeft") go(idx - 1);
  });
  window.addEventListener("popstate", () => { if (!view.hidden) close(); });
  let x0 = null;
  view.addEventListener("touchstart", (e) => (x0 = e.touches[0].clientX), { passive: true });
  view.addEventListener("touchend", (e) => {
    const dx = e.changedTouches[0].clientX - x0;
    if (Math.abs(dx) > 50) go(idx + (dx < 0 ? 1 : -1));
  });
})();
