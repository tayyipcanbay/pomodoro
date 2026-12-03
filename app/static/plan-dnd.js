// Drag a planned session onto another day on the Plan page to move it (and reorder within a day).
// One atomic call per drop: POST /api/sessions/reorder with the target day and its new id order.
"use strict";
(() => {
  const CSRF = document.querySelector('meta[name="csrf-token"]')?.content;
  const board = document.querySelector(".days");
  if (!CSRF || !board) return;
  let dragging = null;

  document.addEventListener("dragstart", (e) => {
    const li = e.target.closest('li[draggable="true"]');
    if (!li) return;
    dragging = li;
    li.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    try { e.dataTransfer.setData("text/plain", li.dataset.sid || ""); } catch { /* ignore */ }
  });
  document.addEventListener("dragend", () => {
    if (dragging) dragging.classList.remove("dragging");
    document.querySelectorAll(".day.drop").forEach((d) => d.classList.remove("drop"));
    dragging = null;
  });

  // The card's session list, created if the day was empty ("Free.").
  function listOf(card) {
    let ul = card.querySelector(".plan-list");
    if (!ul) {
      const empty = card.querySelector(".empty");
      if (empty) empty.remove();
      ul = document.createElement("ul");
      ul.className = "plan-list";
      card.appendChild(ul);
    }
    return ul;
  }
  // Which row the dragged one should sit before, from the cursor's vertical position.
  function before(ul, y) {
    const els = [...ul.querySelectorAll('li[draggable="true"]:not(.dragging)')];
    return els.find((el) => { const r = el.getBoundingClientRect(); return y < r.top + r.height / 2; }) || null;
  }
  // After a move, show "Free." on any day the drag emptied.
  function tidy() {
    document.querySelectorAll(".days .day[data-date]").forEach((card) => {
      const ul = card.querySelector(".plan-list");
      if (ul && !ul.querySelector("li")) {
        ul.remove();
        const p = document.createElement("p");
        p.className = "empty"; p.textContent = "Free.";
        card.appendChild(p);
      }
    });
  }

  board.querySelectorAll(".day[data-date]").forEach((card) => {
    card.addEventListener("dragover", (e) => {
      if (!dragging) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      card.classList.add("drop");
      const ul = listOf(card), ref = before(ul, e.clientY);
      if (ref) ul.insertBefore(dragging, ref); else ul.appendChild(dragging);
    });
    card.addEventListener("dragleave", (e) => {
      if (!card.contains(e.relatedTarget)) card.classList.remove("drop");
    });
    card.addEventListener("drop", (e) => {
      if (!dragging) return;
      e.preventDefault();
      card.classList.remove("drop");
      const date = card.dataset.date;
      const ids = [...listOf(card).querySelectorAll("li[data-sid]")].map((li) => li.dataset.sid);
      tidy();
      save(date, ids);
    });
  });

  async function save(date, ids) {
    try {
      const res = await fetch("/api/sessions/reorder", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF },
        body: JSON.stringify({ planned_on: date, ids }),
      });
      if (!res.ok) throw new Error(res.status);
    } catch {
      location.reload();   // on any failure, fall back to a clean server render
    }
  }
})();
