(() => {
  "use strict";

  const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

  function prefersReducedMotion() {
    return reducedMotionQuery.matches;
  }

  /* FLIP Smooth Morph for Composer (Empty Center -> Chat Bottom Dock) */
  function flipElementY(el, mutateFn) {
    if (!el || prefersReducedMotion() || typeof el.animate !== "function") {
      mutateFn();
      return;
    }
    const beforeTop = el.getBoundingClientRect().top;
    mutateFn();
    const afterTop = el.getBoundingClientRect().top;
    const deltaY = beforeTop - afterTop;
    if (Math.abs(deltaY) < 4) return;
    el.animate(
      [
        { transform: `translateY(${deltaY.toFixed(1)}px)` },
        { transform: "translateY(0px)" },
      ],
      {
        duration: 280,
        easing: "cubic-bezier(0.23, 1, 0.32, 1)",
      }
    );
  }

  /* Sonner-Style Floating Toast Stack (Interruptible Transitions) */
  const TOAST_ICONS = {
    ok: `<svg class="toast-icon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`,
    err: `<svg class="toast-icon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
    info: `<svg class="toast-icon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/></svg>`,
  };

  function showToast(message, kind = "ok", durationMs = 2600) {
    const stack = document.getElementById("toastStack");
    if (!stack || !message) return;

    while (stack.children.length >= 3) {
      stack.firstElementChild.remove();
    }

    const item = document.createElement("div");
    const safeKind = kind === "err" || kind === "info" ? kind : "ok";
    item.className = `toast-item is-${safeKind}`;
    item.innerHTML = `${TOAST_ICONS[safeKind]}<span></span>`;
    item.querySelector("span").textContent = String(message);
    stack.appendChild(item);

    requestAnimationFrame(() => {
      item.classList.add("is-visible");
    });

    let remaining = durationMs;
    let startedAt = performance.now();
    let timerId = null;

    const dismiss = () => {
      if (timerId) clearTimeout(timerId);
      item.classList.remove("is-visible");
      item.classList.add("is-leaving");
      setTimeout(() => item.remove(), 300);
    };

    const arm = () => {
      startedAt = performance.now();
      timerId = setTimeout(dismiss, remaining);
    };

    item.addEventListener("pointerenter", () => {
      if (timerId) {
        clearTimeout(timerId);
        timerId = null;
        remaining = Math.max(400, remaining - (performance.now() - startedAt));
      }
    });
    item.addEventListener("pointerleave", () => {
      if (!timerId && !document.hidden) arm();
    });
    item.addEventListener("click", dismiss);

    arm();
  }

  /* Spring Shake Helper (e.g., Auth 401 feedback) */
  function triggerShake(el) {
    if (!el || prefersReducedMotion()) return;
    el.classList.remove("is-shake");
    void el.offsetWidth;
    el.classList.add("is-shake");
    setTimeout(() => el.classList.remove("is-shake"), 440);
  }

  function resolveTheme(explicitTheme) {
    if (explicitTheme === "dark" || explicitTheme === "light") {
      return explicitTheme;
    }
    const attr = document.documentElement.getAttribute("data-theme");
    if (attr === "light") return "light";
    if (attr === "dark") return "dark";
    try {
      const cs = window.getComputedStyle(document.documentElement).colorScheme || "";
      if (cs.includes("light") && !cs.includes("dark")) return "light";
    } catch {
      // ignore
    }
    return "dark";
  }

  function resolveDensityMode(explicitMode) {
    if (explicitMode === "hero" || explicitMode === "ambient" || explicitMode === "lock") {
      return explicitMode;
    }
    const authOverlay = document.getElementById("authOverlay");
    if (authOverlay && !authOverlay.hidden) {
      return "lock";
    }
    const workspace = document.getElementById("workspace");
    if (workspace && !workspace.classList.contains("is-empty")) {
      return "ambient";
    }
    return "hero";
  }

  function init() {
    const canvas = document.getElementById("vantageCanvas");
    const lidar = window.LuuVanLidar;
    if (canvas && lidar && typeof lidar.init === "function") {
      lidar.init(canvas, {
        theme: resolveTheme(),
        densityMode: resolveDensityMode(),
      });
    }
  }

  function setAuroraMode(mode) {
    const lidar = window.LuuVanLidar;
    if (!lidar || typeof lidar.setDensityMode !== "function") return;
    lidar.setDensityMode(resolveDensityMode(mode));
  }

  function refreshTheme(theme) {
    const lidar = window.LuuVanLidar;
    if (!lidar || typeof lidar.setTheme !== "function") return;
    lidar.setTheme(resolveTheme(theme));
  }

  window.LuuVanMotion = {
    init,
    setAuroraMode,
    refreshTheme,
    flipElementY,
    toast: showToast,
    triggerShake,
  };
})();
