/* Light/dark theme: presentation only. Runs in <head> (before first paint, so no flash), follows the
 * system setting until the person picks one, then remembers the pick on this device. Storage may be
 * blocked (private windows): every access is wrapped and the page works without it. */
(() => {
  const KEY = "sahyog-theme";
  const root = document.documentElement;
  const media = matchMedia("(prefers-color-scheme: dark)");
  const read = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
  const write = (v) => { try { localStorage.setItem(KEY, v); } catch { /* not remembered */ } };
  let choice = read(); // kept in memory too, so the toggle still works when storage is blocked
  const isDark = () => (choice ? choice === "dark" : media.matches);
  const apply = () => root.classList.toggle("dark", isDark());
  apply();
  media.addEventListener("change", apply); // only matters while no choice is stored

  const SUN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
  const MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';

  document.addEventListener("DOMContentLoaded", () => {
    const nav = document.querySelector("header.site nav");
    if (!nav) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "theme-toggle";
    btn.className = "theme-toggle";
    const sync = () => {
      const dark = root.classList.contains("dark");
      btn.innerHTML = dark ? SUN : MOON; // constant markup, no user data
      btn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
      btn.setAttribute("aria-pressed", String(dark));
    };
    btn.addEventListener("click", () => {
      choice = root.classList.contains("dark") ? "light" : "dark";
      write(choice);
      apply();
      sync();
    });
    nav.append(btn);
    sync();
  });
})();
