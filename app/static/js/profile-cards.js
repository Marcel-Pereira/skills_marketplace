// Shared by dashboard.html and matches.html to keep bio behavior in one place.
document.querySelectorAll(".person-bio").forEach(function (bio) {
  const text = bio.querySelector(".bio-text");
  const label = bio.querySelector(".bio-toggle-label");

  function checkOverflow() {
    const expanded = bio.classList.contains("expanded");
    // Temporarily collapse the bio to measure its clamped height.
    bio.classList.remove("expanded");
    label.hidden = text.scrollHeight <= text.clientHeight;
    bio.disabled = label.hidden;
    bio.classList.toggle("expanded", expanded);
  }

  checkOverflow();
  window.addEventListener("resize", checkOverflow);
  bio.addEventListener("click", function () {
    const expanded = bio.classList.toggle("expanded");
    label.textContent = expanded ? "Show less" : "Read more";
  });
});
