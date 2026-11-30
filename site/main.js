// ---------- Crisp 16x16 pixel-art SVG sprites ----------
const SPRITES = {
  gavel: `
    <svg viewBox="0 0 16 16" shape-rendering="crispEdges" aria-hidden="true">
      <rect x="6" y="2" width="6" height="4" fill="#d97706"/>
      <rect x="5" y="2" width="1" height="4" fill="#f5b942"/>
      <rect x="12" y="2" width="1" height="4" fill="#92400e"/>
      <rect x="8" y="6" width="2" height="7" fill="#b45309"/>
      <rect x="4" y="13" width="8" height="2" fill="#78350f"/>
      <rect x="3" y="12" width="10" height="1" fill="#f59e0b"/>
    </svg>`,
  judge: `
    <svg viewBox="0 0 16 16" shape-rendering="crispEdges" aria-hidden="true">
      <rect x="4" y="2" width="8" height="3" fill="#e2e8f0"/>
      <rect x="3" y="4" width="2" height="4" fill="#cbd5e1"/>
      <rect x="11" y="4" width="2" height="4" fill="#cbd5e1"/>
      <rect x="5" y="4" width="6" height="5" fill="#fbbf92"/>
      <rect x="6" y="6" width="1" height="1" fill="#1e1b4b"/>
      <rect x="9" y="6" width="1" height="1" fill="#1e1b4b"/>
      <rect x="4" y="7" width="8" height="2" fill="#f8fafc"/>
      <rect x="3" y="9" width="10" height="6" fill="#5b21b6"/>
      <rect x="7" y="9" width="2" height="4" fill="#f8fafc"/>
      <rect x="5" y="9" width="2" height="2" fill="#a78bfa"/>
      <rect x="9" y="9" width="2" height="2" fill="#a78bfa"/>
    </svg>`,
  prosecutor: `
    <svg viewBox="0 0 16 16" shape-rendering="crispEdges" aria-hidden="true">
      <rect x="5" y="2" width="6" height="2" fill="#94a3b8"/>
      <rect x="4" y="3" width="2" height="2" fill="#cbd5e1"/>
      <rect x="5" y="4" width="6" height="5" fill="#fbbf92"/>
      <rect x="6" y="6" width="1" height="1" fill="#0f172a"/>
      <rect x="9" y="6" width="1" height="1" fill="#0f172a"/>
      <rect x="3" y="9" width="10" height="6" fill="#e11d48"/>
      <rect x="7" y="9" width="2" height="5" fill="#fff1f2"/>
      <rect x="13" y="10" width="2" height="2" fill="#fbbf92"/>
    </svg>`,
  defender: `
    <svg viewBox="0 0 16 16" shape-rendering="crispEdges" aria-hidden="true">
      <rect x="4" y="2" width="8" height="3" fill="#1e293b"/>
      <rect x="3" y="4" width="2" height="2" fill="#334155"/>
      <rect x="5" y="4" width="6" height="5" fill="#fbbf92"/>
      <rect x="6" y="6" width="1" height="1" fill="#0f172a"/>
      <rect x="9" y="6" width="1" height="1" fill="#0f172a"/>
      <rect x="3" y="9" width="10" height="6" fill="#2563eb"/>
      <rect x="7" y="9" width="2" height="5" fill="#f45b69"/>
      <rect x="6" y="9" width="1" height="3" fill="#f8fafc"/>
      <rect x="9" y="9" width="1" height="3" fill="#f8fafc"/>
    </svg>`,
  bailiff: `
    <svg viewBox="0 0 16 16" shape-rendering="crispEdges" aria-hidden="true">
      <rect x="4" y="2" width="8" height="2" fill="#065f46"/>
      <rect x="3" y="4" width="10" height="1" fill="#f5b942"/>
      <rect x="5" y="5" width="6" height="4" fill="#fbbf92"/>
      <rect x="6" y="6" width="4" height="2" fill="#0f172a"/>
      <rect x="7" y="6" width="1" height="1" fill="#2ec4b6"/>
      <rect x="9" y="6" width="1" height="1" fill="#2ec4b6"/>
      <rect x="3" y="9" width="10" height="6" fill="#0f766e"/>
      <rect x="10" y="10" width="2" height="2" fill="#f5b942"/>
      <rect x="5" y="11" width="4" height="3" fill="#e2e8f0"/>
    </svg>`,
  jury: `
    <svg viewBox="0 0 16 16" shape-rendering="crispEdges" aria-hidden="true">
      <rect x="2" y="3" width="5" height="4" fill="#f5b942"/>
      <rect x="9" y="3" width="5" height="4" fill="#4ea8de"/>
      <rect x="3" y="5" width="3" height="3" fill="#fbbf92"/>
      <rect x="10" y="5" width="3" height="3" fill="#fbbf92"/>
      <rect x="1" y="8" width="6" height="6" fill="#334155"/>
      <rect x="9" y="8" width="6" height="6" fill="#334155"/>
      <rect x="6" y="10" width="4" height="4" fill="#2ec4b6"/>
    </svg>`,
  scroll: `
    <svg viewBox="0 0 16 16" shape-rendering="crispEdges" aria-hidden="true">
      <rect x="3" y="2" width="10" height="2" fill="#d97706"/>
      <rect x="4" y="4" width="8" height="8" fill="#fef3c7"/>
      <rect x="5" y="5" width="6" height="1" fill="#78350f"/>
      <rect x="5" y="7" width="6" height="1" fill="#78350f"/>
      <rect x="5" y="9" width="4" height="1" fill="#78350f"/>
      <rect x="10" y="10" width="2" height="2" fill="#f45b69"/>
      <rect x="3" y="12" width="10" height="2" fill="#b45309"/>
    </svg>`,
};

document.querySelectorAll(".sprite[data-sprite]").forEach((el) => {
  const key = el.dataset.sprite;
  if (SPRITES[key]) el.innerHTML = SPRITES[key];
});

// ---------- Sticky topbar ----------
const nav = document.getElementById("nav");
const syncNav = () => nav && nav.classList.toggle("scrolled", window.scrollY > 8);
window.addEventListener("scroll", syncNav, { passive: true });
syncNav();

// ---------- Simple vs Engineer view switch ----------
document.querySelectorAll(".view-btn[data-view-mode]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const mode = btn.dataset.viewMode;
    document.querySelectorAll(".view-btn[data-view-mode]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    document.body.classList.toggle("engineer-mode", mode === "engineer");
  });
});

// ---------- Interactive Hero Courtroom Stage (illustrative workflow) ----------
const STAGE_BEATS = [
  {
    actor: "prosecutor",
    speaker: "PROSECUTOR (HOST / API)",
    color: "var(--crimson)",
    stamp: "OBJECTION!",
    meter: "72%",
    cost: "$0 extra (Host)",
    text: "This promo code plan forgets expired dates—and touches files outside checkout.",
  },
  {
    actor: "defender",
    speaker: "PUBLIC DEFENDER (HOST / API)",
    color: "var(--cobalt)",
    stamp: "SIMPLIFY!",
    meter: "80%",
    cost: "$0 extra (Host)",
    text: "Drop the 3-layer DiscountFactory. One direct helper in checkout is all we need.",
  },
  {
    actor: "bailiff",
    speaker: "BAILIFF (SYSTEM 0 CODE)",
    color: "var(--emerald)",
    stamp: "BLOCKED!",
    meter: "45%",
    cost: "$0.00",
    text: "Agent tried to edit billing/webhooks.py mid-task. Blocked at $0.00 outside allowed_files.",
  },
  {
    actor: "jury",
    speaker: "PARTY B & SYSTEM-1 JURY",
    color: "var(--brass)",
    stamp: "CAUGHT!",
    meter: "94%",
    cost: "$0.00",
    text: "Blind spec test (interfaces only) and diff smell scan caught dropped savedCardId before merge.",
  },
  {
    actor: "judge",
    speaker: "BLINDED JUDGE",
    color: "var(--violet)",
    stamp: "APPROVED!",
    meter: "100%",
    cost: "$0 (Host) / ~$0.04",
    text: "All docket items verified with Bailiff receipts. Saved cards work, zero unrelated files changed.",
  },
];

const stageMeter = document.getElementById("stageMeter");
const stageCost = document.getElementById("stageCost");
const stageStamp = document.getElementById("stageStamp");
const stageSpeaker = document.getElementById("stageSpeaker");
const stageCounter = document.getElementById("stageCounter");
const stageText = document.getElementById("stageText");
const stageDots = document.getElementById("stageDots");
const stageToggle = document.getElementById("stageToggle");
const stagePrev = document.getElementById("stagePrev");
const stageNext = document.getElementById("stageNext");
const stageActors = Array.from(document.querySelectorAll(".cast-actor[data-actor]"));
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

let beatIdx = 0;
let playing = !reducedMotion;
let stageTimer = null;
let stampTimer = null;

if (stageDots) {
  STAGE_BEATS.forEach((_, idx) => {
    const dot = document.createElement("button");
    dot.type = "button";
    dot.className = "dot-btn" + (idx === 0 ? " active" : "");
    dot.setAttribute("aria-label", `Go to step ${idx + 1}`);
    dot.addEventListener("click", () => {
      beatIdx = idx;
      renderBeat(beatIdx);
      resetTimer();
    });
    stageDots.appendChild(dot);
  });
}

function renderBeat(idx) {
  const beat = STAGE_BEATS[idx % STAGE_BEATS.length];
  stageActors.forEach((a) => a.classList.toggle("active", a.dataset.actor === beat.actor));
  if (stageSpeaker) {
    stageSpeaker.textContent = beat.speaker;
    stageSpeaker.style.background = beat.color;
  }
  if (stageCounter) stageCounter.textContent = `${idx + 1} / ${STAGE_BEATS.length}`;
  if (stageText) stageText.textContent = beat.text;
  if (stageMeter) stageMeter.style.width = beat.meter;
  if (stageCost) stageCost.textContent = beat.cost;

  if (stageDots) {
    Array.from(stageDots.children).forEach((d, i) => d.classList.toggle("active", i === idx));
  }

  if (stageStamp) {
    clearTimeout(stampTimer);
    stageStamp.textContent = beat.stamp;
    stageStamp.classList.add("show");
    stampTimer = setTimeout(() => stageStamp.classList.remove("show"), 950);
  }
}

function resetTimer() {
  clearInterval(stageTimer);
  if (playing) {
    stageTimer = setInterval(() => {
      beatIdx = (beatIdx + 1) % STAGE_BEATS.length;
      renderBeat(beatIdx);
    }, 3600);
  }
}

if (stagePrev) {
  stagePrev.addEventListener("click", () => {
    beatIdx = (beatIdx - 1 + STAGE_BEATS.length) % STAGE_BEATS.length;
    renderBeat(beatIdx);
    resetTimer();
  });
}

if (stageNext) {
  stageNext.addEventListener("click", () => {
    beatIdx = (beatIdx + 1) % STAGE_BEATS.length;
    renderBeat(beatIdx);
    resetTimer();
  });
}

if (stageToggle) {
  stageToggle.textContent = playing ? "Pause" : "Play";
  stageToggle.addEventListener("click", () => {
    playing = !playing;
    stageToggle.textContent = playing ? "Pause" : "Play";
    resetTimer();
  });
}

renderBeat(0);
resetTimer();

// ---------- Without vs With switcher ----------
const compareGrid = document.querySelector(".compare-grid");
document.querySelectorAll(".pill-btn[data-compare]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".pill-btn[data-compare]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    if (compareGrid) compareGrid.dataset.view = btn.dataset.compare;
  });
});

// ---------- Under the hood tabs ----------
document.querySelectorAll(".hood-tab[data-hood]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const key = btn.dataset.hood;
    document.querySelectorAll(".hood-tab[data-hood]").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".hood-panel[data-hood-panel]").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const panel = document.querySelector(`.hood-panel[data-hood-panel="${key}"]`);
    if (panel) panel.classList.add("active");
  });
});

// ---------- Worked Case File sub-tabs ----------
document.querySelectorAll(".case-tab[data-case]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const key = btn.dataset.case;
    document.querySelectorAll(".case-tab[data-case]").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".case-panel[data-case-panel]").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const panel = document.querySelector(`.case-panel[data-case-panel="${key}"]`);
    if (panel) panel.classList.add("active");
  });
});

// ---------- Setup agent tabs ----------
document.querySelectorAll(".agent-tab[data-agent]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const key = btn.dataset.agent;
    document.querySelectorAll(".agent-tab[data-agent]").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".agent-panel[data-agent-panel]").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const panel = document.querySelector(`.agent-panel[data-agent-panel="${key}"]`);
    if (panel) panel.classList.add("active");
  });
});

// ---------- Copy buttons ----------
document.querySelectorAll(".copy-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const pre = btn.parentElement && btn.parentElement.querySelector("pre");
    if (!pre) return;
    try {
      await navigator.clipboard.writeText(pre.innerText);
      btn.textContent = "Copied";
      btn.classList.add("done");
      setTimeout(() => {
        btn.textContent = "Copy";
        btn.classList.remove("done");
      }, 1500);
    } catch {
      btn.textContent = "Select";
    }
  });
});
