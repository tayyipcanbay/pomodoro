// Chain form: show only the fields that make sense for the chosen kind.
(() => {
  const kind = document.getElementById("c-kind"), unit = document.getElementById("c-unit"), period = document.getElementById("c-period");
  if (!kind) return;
  const sync = () => {
    const focus = kind.value === "focus_minutes", days = kind.value === "active_days";
    unit.closest("label").hidden = !focus;
    if (days) period.value = "week";
    period.disabled = days;
  };
  kind.addEventListener("change", sync);
  period.form.addEventListener("submit", () => { period.disabled = false; });
  sync();
})();
