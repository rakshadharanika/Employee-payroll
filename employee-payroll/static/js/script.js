document.addEventListener("DOMContentLoaded", function () {
  const working = document.getElementById("workingDays");
  const paid = document.getElementById("paidDays");
  const lop = document.getElementById("lopDays");
  if (working && paid && lop) {
    function syncDays() {
      const w = Number(working.value || 0);
      const l = Number(lop.value || 0);
      if (document.activeElement === lop) paid.value = Math.max(0, w - l);
      else if (document.activeElement === paid) lop.value = Math.max(0, w - Number(paid.value || 0));
      else { paid.value = Math.max(0, w - l); }
      paid.max = w; lop.max = w;
    }
    working.addEventListener("input", syncDays);
    paid.addEventListener("input", syncDays);
    lop.addEventListener("input", syncDays);
  }
});
