const DARK_KEY = "aq_theme_dark";
const CHRISTMAS_KEY = "aq_theme_christmas";

export function readTheme() {
  try {
    return {
      darkMode: localStorage.getItem(DARK_KEY) === "true",
      christmasMode: localStorage.getItem(CHRISTMAS_KEY) === "true",
    };
  } catch {
    return { darkMode: false, christmasMode: false };
  }
}

export function applyTheme({ darkMode, christmasMode }) {
  const root = document.documentElement;
  root.dataset.theme = darkMode ? "dark" : "light";
  root.dataset.christmas = christmasMode ? "true" : "false";
}

export function saveTheme(next) {
  try {
    localStorage.setItem(DARK_KEY, String(Boolean(next.darkMode)));
    localStorage.setItem(CHRISTMAS_KEY, String(Boolean(next.christmasMode)));
  } catch {
    // Ignore storage errors in restricted browsers.
  }
  applyTheme(next);
}

export function initTheme() {
  const current = readTheme();
  applyTheme(current);
  return current;
}
