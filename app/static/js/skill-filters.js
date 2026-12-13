// Shared by the browsing pages; each dropdown owns its search and open state.
document.querySelectorAll("form.skill-filter").forEach(function (form) {
  const filters = form.querySelectorAll("details[data-skill-filter]");

  function rememberFilterState() {
    filters.forEach(function (filter) {
      const openState = form.elements.namedItem(filter.dataset.openName);
      if (openState) openState.value = filter.open ? "1" : "0";
    });
  }

  form.addEventListener("submit", rememberFilterState);
  form.addEventListener("change", function (event) {
    if (event.target.matches("details[data-skill-filter] input[type=checkbox]")) {
      form.requestSubmit();
    }
  });

  filters.forEach(function (filter) {
    filter.addEventListener("toggle", function () {
      if (filter.open) {
        filters.forEach(function (other) {
          if (other !== filter) other.open = false;
        });
      }
      rememberFilterState();
    });

    const search = filter.querySelector(".skill-filter-search");
    if (search) {
      const groups = filter.querySelectorAll(".skill-search-group");
      const empty = filter.querySelector(".skill-search-empty");

      // Search never changes selections or submits the form.
      search.addEventListener("keydown", function (event) {
        if (event.key === "Enter") event.preventDefault();
      });
      search.addEventListener("input", function () {
        const query = search.value.trim().toLowerCase();
        let visibleCount = 0;

        groups.forEach(function (group) {
          let groupCount = 0;
          group.querySelectorAll("label").forEach(function (label) {
            const checkbox = label.querySelector("input[type=checkbox]");
            const matches = checkbox.value.toLowerCase().includes(query);
            label.hidden = !matches;
            label.style.display = matches ? "" : "none";
            if (matches) groupCount++;
          });
          group.hidden = groupCount === 0;
          group.style.display = groupCount ? "" : "none";
          visibleCount += groupCount;
        });

        empty.hidden = visibleCount !== 0;
      });
    }
  });

  // Clicking a selected-skill chip keeps the current dropdown state.
  document.addEventListener("click", function (event) {
    if (!form.contains(event.target)) {
      filters.forEach(function (filter) { filter.open = false; });
    }
  });
});
