(() => {
  const menu = document.querySelector("[data-menu]");
  const mobile = document.querySelector("[data-mobile-nav]");
  if (menu && mobile) {
    menu.addEventListener("click", () => mobile.classList.toggle("open"));
  }
  const filter = document.querySelector("[data-filter]");
  const table = document.querySelector("[data-filter-table]");
  if (filter && table) {
    filter.addEventListener("input", () => {
      const query = filter.value.trim().toLowerCase();
      table.querySelectorAll("[data-row]").forEach((row) => {
        row.hidden = query !== "" && !row.textContent.toLowerCase().includes(query);
      });
    });
  }
})();
