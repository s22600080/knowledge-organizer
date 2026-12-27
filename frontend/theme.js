"use strict";
// Theme preference is UI-only; storage denial must never prevent note work.
(() => {
  const root = document.documentElement;
  const button = document.getElementById("themeToggle");
  const meta = document.querySelector('meta[name="theme-color"]');
  let preferred;
  try { preferred = localStorage.getItem("ko-archive-theme"); } catch (_) { /* Private mode. */ }
  let dark = preferred === "dark" || (preferred !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  function apply() {
    root.dataset.theme = dark ? "dark" : "light";
    button.setAttribute("aria-pressed", String(dark));
    button.setAttribute("aria-label", dark ? "밝은 아카이브 모드" : "어두운 아카이브 모드");
    button.textContent = dark ? "라이트 모드" : "다크 모드";
    meta.content = dark ? "#1e1b18" : "#faf6ec";
  }
  button.addEventListener("click", () => {
    dark = !dark;
    try { localStorage.setItem("ko-archive-theme", dark ? "dark" : "light"); } catch (_) { /* Best effort. */ }
    apply();
  });
  apply();
})();
