// Macrorivai release metadata (mirrors latest v1.2.12 build info)
const RELEASE = {
  version: "1.2.12",
  releasedAt: "2026-11-25",
  installerFile: "Macrorivai-Update-v1.2.12.exe",
  zipFile: "Macrorivai-v1.2.12.zip",
  sizeBytes: 97925519,
  sizeHuman: "93.4 MB",
  sha256: "3064745B5667A9BD9107AC99EBE1F7AD45B82150589044D06E3C1290EAC11965",
  // Set your public hosted EXE URL once uploaded (e.g., Dropbox dl=1 or GitHub Release asset)
  directDownloadUrl: "",
  manifestUrl: "https://raw.githubusercontent.com/s2023102048-ux/macroribai/main/latest.json",
  repoUrl: "https://github.com/s2023102048-ux/macroribai"
};

const ACRONYM_DETAILS = {
  M: "Macro — Precision PC automation engine engineered specifically for Clash of Clans on LDPlayer 9.",
  A: "Automation — Hands-free loot farming, chest/star-bonus claiming, and automatic wall upgrades.",
  C: "Control — Background ADB input lets LDPlayer run minimized without touching your mouse, across multiple instances.",
  R: "Recovery — Detects freezes, crashes, or 'Unable to attack Village' errors and automatically restarts the game or emulator.",
  O: "Overnight — Smart auto-stop triggers (time, clock target, full storages, no walls left) with optional PC shutdown.",
  R2: "Real-time — Floating controller pill, live loot status HUD, and instant screen scanning at a glance.",
  I: "Intelligence — Adaptive minimum loot scaling during 2x-4x boosts, Any/All filtering, and Keep-Fighting thresholds.",
  V: "Vision — OpenCV template matching and custom digit OCR for 7-digit Gold, Elixir, and Dark Elixir readings.",
  A2: "Auto-Deploy — 4-sides Smart Surround deploys Troops, Siege, Heroes, and Core Spells with red-line avoidance.",
  I2: "Insights — Per-run History log, stop reasons, and rolling 5-minute error video recordings for diagnostics."
};

const HUD_STATES = {
  play: {
    status: "FARMING · SMART AUTO-DEPLOY",
    rows: [
      ["Attack Mode", "Smart Auto-Deploy (4-Sides)"],
      ["Input Channel", "ADB Background · 1920×1080"],
      ["Wall Upgrades", "Enabled · Any target met"]
    ]
  },
  pause: {
    status: "PAUSED · WAITING FOR USER",
    rows: [
      ["Attack Mode", "Smart Auto-Deploy (4-Sides)"],
      ["Current State", "Safe pause between raids"],
      ["Hotkey", "Shift+Esc to force stop"]
    ]
  },
  scan: {
    status: "SCANNING · HOME VILLAGE OK",
    rows: [
      ["Detected Screen", "Home Village (1920×1080 · 280 dpi)"],
      ["Loot OCR", "Ready · 7-digit boost aware"],
      ["Pop-up Guard", "LDPlayer / 360 blocker active"]
    ]
  },
  settings: {
    status: "SETTINGS · MULTI-LDPLAYER READY",
    rows: [
      ["License Status", "3-Day Free Trial (Auto-started)"],
      ["Auto-Stop", "Until storages full or 06:00 AM"],
      ["Safety Buffer", "Last 5m video saved on error"]
    ]
  }
};

function initNav() {
  const toggle = document.getElementById("navToggle");
  const links = document.getElementById("navLinks");
  if (!toggle || !links) return;
  toggle.addEventListener("click", () => {
    const isOpen = links.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(isOpen));
  });
  links.querySelectorAll("a").forEach((a) => {
    a.addEventListener("click", () => {
      links.classList.remove("open");
      toggle.setAttribute("aria-expanded", "false");
    });
  });
}

function initHudPreview() {
  const btns = document.querySelectorAll(".hud-btn");
  const statusEl = document.getElementById("hudStatus");
  const rowsEl = document.getElementById("previewRows");
  if (!btns.length || !statusEl || !rowsEl) return;

  btns.forEach((btn) => {
    btn.addEventListener("click", () => {
      btns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const mode = HUD_STATES[btn.dataset.mode] || HUD_STATES.play;
      statusEl.textContent = mode.status;
      rowsEl.innerHTML = mode.rows
        .map(([k, v]) => `<div class="preview-row"><span>${k}</span><strong>${v}</strong></div>`)
        .join("");
    });
  });
}

function initAcronym() {
  const cards = document.querySelectorAll(".letter-card");
  const spotlight = document.getElementById("acronymSpotlight");
  if (!cards.length || !spotlight) return;

  cards.forEach((card) => {
    card.addEventListener("click", () => {
      cards.forEach((c) => c.classList.remove("is-active"));
      card.classList.add("is-active");
      const key = card.dataset.key;
      const text = ACRONYM_DETAILS[key] || "";
      const [lead, rest] = text.split(" — ");
      spotlight.innerHTML = `<div><strong>[${lead}]</strong> ${rest || text}</div>`;
    });
  });
}

function initTabs() {
  const btns = document.querySelectorAll(".tab-btn");
  const panels = document.querySelectorAll(".tab-panel");
  if (!btns.length) return;

  btns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      btns.forEach((b) => b.classList.remove("is-active"));
      panels.forEach((p) => p.classList.remove("is-active"));
      btn.classList.add("is-active");
      const activePanel = document.getElementById(target);
      if (activePanel) activePanel.classList.add("is-active");
    });
  });
}

function initFaq() {
  document.querySelectorAll(".faq-q").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = btn.closest(".faq-item");
      if (!item) return;
      const isOpen = item.classList.toggle("open");
      const icon = btn.querySelector(".plus");
      if (icon) icon.textContent = isOpen ? "−" : "+";
    });
  });
}

function initDownloadModal() {
  const modal = document.getElementById("downloadModal");
  const closeBtn = document.getElementById("closeDownloadModal");
  const copyHashBtn = document.getElementById("copyHashBtn");
  const hashEl = document.getElementById("modalSha256");
  const directBtn = document.getElementById("directDownloadBtn");
  const pendingNote = document.getElementById("pendingMirrorNote");

  if (!modal) return;
  if (hashEl) hashEl.textContent = RELEASE.sha256;

  function openModal() {
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
  }
  function closeModal() {
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
  }

  document.querySelectorAll("[data-open-download]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.preventDefault();
      openModal();
    });
  });

  if (closeBtn) closeBtn.addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && modal.classList.contains("open")) closeModal();
  });

  if (directBtn) {
    if (RELEASE.directDownloadUrl) {
      directBtn.href = RELEASE.directDownloadUrl;
      directBtn.setAttribute("download", RELEASE.installerFile);
      if (pendingNote) pendingNote.style.display = "none";
    } else {
      directBtn.href = RELEASE.repoUrl;
      directBtn.target = "_blank";
      directBtn.rel = "noopener noreferrer";
      directBtn.textContent = "Open GitHub Repository";
      if (pendingNote) pendingNote.style.display = "block";
    }
  }

  if (copyHashBtn) {
    copyHashBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(RELEASE.sha256);
        copyHashBtn.textContent = "Copied!";
        setTimeout(() => {
          copyHashBtn.textContent = "Copy";
        }, 1400);
      } catch {
        copyHashBtn.textContent = "Select & Copy";
      }
    });
  }
}

document.addEventListener("DOMContentLoaded", () => {
  initNav();
  initHudPreview();
  initAcronym();
  initTabs();
  initFaq();
  initDownloadModal();
});
