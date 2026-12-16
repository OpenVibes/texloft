(() => {
  "use strict";

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // =========================================================================
  // 1. Sticky floating pill -> solid bar on scroll
  // =========================================================================
  const header = document.getElementById("site-header");
  if (header) {
    const syncHeader = () => header.classList.toggle("is-scrolled", window.scrollY > 24);
    syncHeader();
    window.addEventListener("scroll", syncHeader, { passive: true });
  }

  // =========================================================================
  // 2. Hero Proof Desk: draggable paper heap -> squared stack + fan + canvas
  // =========================================================================
  const desk = document.getElementById("proof-desk");
  const deskCanvas = document.getElementById("desk-canvas");
  const deskSurface = document.getElementById("desk-surface");
  const sheetPile = document.getElementById("sheet-pile");
  const deskStatus = document.getElementById("desk-status");
  const deskHint = document.getElementById("desk-hint");
  const tidyBtn = document.getElementById("tidy-btn");
  const scatterBtn = document.getElementById("scatter-btn");
  const sheets = Array.from(document.querySelectorAll(".draft-sheet"));
  const tlRows = Array.from(document.querySelectorAll(".tl-row"));

  if (desk && deskCanvas && sheetPile && sheets.length) {
    const FILE_NAMES = [
      "tides(1).tex",
      "tides_draft6_old.tex",
      "tides_final.tex",
      "tides_final2.tex",
    ];

    const isNarrow = () => window.innerWidth <= 760;

    // Natural loose-heap poses (dx, dy, rot deg)
    const SCATTERED_DESKTOP = [
      { x: -124, y: -32, r: -11 },
      { x: 108, y: -24, r: 9.5 },
      { x: -84, y: 36, r: 5.5 },
      { x: 64, y: 26, r: -4.2 },
    ];
    const SCATTERED_MOBILE = [
      { x: -46, y: -14, r: -10 },
      { x: 48, y: -10, r: 8.5 },
      { x: -32, y: 16, r: 5 },
      { x: 26, y: 12, r: -3.5 },
    ];

    let deskState = "scattered"; // "scattered" | "stacked"
    let isFanned = false;
    let activeSheetIdx = 3;
    let dragInfo = null;
    let pointerInDesk = { active: false, x: 0, y: 0 };
    let deskVisible = true;
    let rafId = null;

    const currentPos = sheets.map((_, i) => ({ ...SCATTERED_DESKTOP[i] }));

    function getScatteredPose(i) {
      return isNarrow() ? SCATTERED_MOBILE[i] : SCATTERED_DESKTOP[i];
    }

    function getStackedPose(i, fanned, spotlightIdx) {
      const baseX = isNarrow() ? 0 : -112;
      const depth = 3 - i; // 0 for top (idx 3), 3 for bottom (idx 0)
      if (!fanned) {
        return {
          x: baseX + depth * 6,
          y: -depth * 5,
          r: 0,
        };
      }
      // Gentle tactile fan on hover
      const fanSpreadX = isNarrow() ? 15 : 22;
      const fanRot = isNarrow() ? 3.2 : 4.6;
      const extraLift = spotlightIdx === i ? -12 : 0;
      return {
        x: baseX + (i - 1.5) * fanSpreadX,
        y: -depth * 4 + extraLift,
        r: (i - 2.2) * fanRot,
      };
    }

    function applySheetTransforms() {
      sheets.forEach((el, i) => {
        if (dragInfo && dragInfo.idx === i) return;
        const p = deskState === "stacked"
          ? getStackedPose(i, isFanned, activeSheetIdx)
          : currentPos[i];
        el.style.zIndex = String(i + 1 + (deskState === "stacked" && isFanned && activeSheetIdx === i ? 6 : 0));
        el.style.transform = `translate3d(${p.x.toFixed(1)}px, ${p.y.toFixed(1)}px, 0) rotate(${p.r.toFixed(2)}deg)`;
        el.classList.toggle("is-highlighted", deskState === "stacked" && isFanned && activeSheetIdx === i);
      });
    }

    function setDeskState(next) {
      deskState = next;
      desk.dataset.state = next;
      if (next === "stacked") {
        isFanned = false;
        activeSheetIdx = 3;
        tidyBtn.hidden = true;
        scatterBtn.hidden = false;
        deskStatus.textContent = "1 project · 4 versions squared · newest on top";
        deskHint.textContent = "Hover the stack or timeline to fan the sheets.";
      } else {
        isFanned = false;
        sheets.forEach((_, i) => {
          const base = getScatteredPose(i);
          currentPos[i] = { ...base };
        });
        tidyBtn.hidden = false;
        scatterBtn.hidden = true;
        deskStatus.textContent = "4 loose drafts · drag a sheet or tidy up";
        deskHint.textContent = "Drag any sheet — release to square the stack.";
      }
      updateTimelineHighlight(activeSheetIdx);
      applySheetTransforms();
    }

    function updateTimelineHighlight(idx) {
      tlRows.forEach((row) => {
        row.classList.toggle("is-active", Number(row.dataset.idx) === idx);
      });
    }

    // Initialize poses
    sheets.forEach((_, i) => {
      currentPos[i] = { ...getScatteredPose(i) };
    });
    applySheetTransforms();

    tidyBtn.addEventListener("click", () => setDeskState("stacked"));
    scatterBtn.addEventListener("click", () => setDeskState("scattered"));

    // Hovering stacked pile fans the sheets
    sheetPile.addEventListener("mouseenter", () => {
      if (deskState === "stacked" && !dragInfo) {
        isFanned = true;
        applySheetTransforms();
      }
    });
    sheetPile.addEventListener("mouseleave", () => {
      if (deskState === "stacked" && !dragInfo) {
        isFanned = false;
        activeSheetIdx = 3;
        updateTimelineHighlight(3);
        applySheetTransforms();
      }
    });

    // Hovering timeline rows highlights and fans that sheet
    tlRows.forEach((row) => {
      const idx = Number(row.dataset.idx);
      row.addEventListener("mouseenter", () => {
        if (deskState !== "stacked") return;
        isFanned = true;
        activeSheetIdx = idx;
        updateTimelineHighlight(idx);
        applySheetTransforms();
      });
      row.addEventListener("click", () => {
        if (deskState !== "stacked") return;
        isFanned = true;
        activeSheetIdx = idx;
        updateTimelineHighlight(idx);
        applySheetTransforms();
      });
    });

    const tlEl = document.getElementById("stack-timeline");
    if (tlEl) {
      tlEl.addEventListener("mouseleave", () => {
        if (deskState !== "stacked") return;
        isFanned = false;
        activeSheetIdx = 3;
        updateTimelineHighlight(3);
        applySheetTransforms();
      });
    }

    // Drag any sheet with pointer events; releasing squares the stack!
    sheets.forEach((el, i) => {
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          setDeskState(deskState === "scattered" ? "stacked" : "scattered");
        }
      });

      el.addEventListener("pointerdown", (e) => {
        if (e.button !== 0 && e.pointerType === "mouse") return;
        e.preventDefault();
        el.setPointerCapture(e.pointerId);

        const startPose = deskState === "stacked"
          ? getStackedPose(i, isFanned, activeSheetIdx)
          : currentPos[i];

        dragInfo = {
          idx: i,
          el,
          pointerId: e.pointerId,
          startX: e.clientX,
          startY: e.clientY,
          originX: startPose.x,
          originY: startPose.y,
          originR: startPose.r,
          lastX: e.clientX,
          vx: 0,
          moved: false,
        };
        el.classList.add("is-dragging");
        deskStatus.textContent = `Holding ${FILE_NAMES[i]} — let go to square into one stack`;
      });

      el.addEventListener("pointermove", (e) => {
        if (!dragInfo || dragInfo.idx !== i || dragInfo.pointerId !== e.pointerId) return;
        const dx = e.clientX - dragInfo.startX;
        const dy = e.clientY - dragInfo.startY;
        if (Math.hypot(dx, dy) > 5) dragInfo.moved = true;

        const maxX = Math.max(130, deskSurface.clientWidth * 0.42);
        const maxY = Math.max(85, deskSurface.clientHeight * 0.36);
        const nx = Math.max(-maxX, Math.min(maxX, dragInfo.originX + dx));
        const ny = Math.max(-maxY, Math.min(maxY, dragInfo.originY + dy));

        dragInfo.vx = (e.clientX - dragInfo.lastX) * 0.45 + dragInfo.vx * 0.55;
        dragInfo.lastX = e.clientX;
        const tilt = Math.max(-14, Math.min(14, dragInfo.originR * 0.35 + dragInfo.vx * 0.55));

        currentPos[i] = { x: nx, y: ny, r: tilt };
        el.style.transform = `translate3d(${nx.toFixed(1)}px, ${ny.toFixed(1)}px, 0) rotate(${tilt.toFixed(2)}deg) scale(1.03)`;
      });

      const endDrag = (e) => {
        if (!dragInfo || dragInfo.idx !== i || dragInfo.pointerId !== e.pointerId) return;
        const wasMoved = dragInfo.moved;
        el.classList.remove("is-dragging");
        try { el.releasePointerCapture(e.pointerId); } catch (_) {}
        dragInfo = null;

        // Release -> square smoothly into one stack (or toggle if clicked cleanly while stacked)
        if (wasMoved || deskState === "scattered") {
          setDeskState("stacked");
        } else {
          applySheetTransforms();
        }
      };

      el.addEventListener("pointerup", endDrag);
      el.addEventListener("pointercancel", endDrag);
    });

    window.addEventListener("resize", () => {
      if (deskState === "scattered") {
        sheets.forEach((_, i) => {
          currentPos[i] = { ...getScatteredPose(i) };
        });
      }
      applySheetTransforms();
      drawMat();
    });

    // Pointer-reactive drafting-mat canvas (crop marks, subtle grid ticks, snap guides)
    const ctx = deskCanvas.getContext("2d");
    let smoothPtr = { x: 0, y: 0 };

    function resizeCanvas() {
      const rect = desk.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      deskCanvas.width = Math.max(1, Math.round(rect.width * dpr));
      deskCanvas.height = Math.max(1, Math.round(rect.height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return rect;
    }

    function drawMat() {
      if (!ctx) return;
      const rect = resizeCanvas();
      const w = rect.width;
      const h = rect.height;
      ctx.clearRect(0, 0, w, h);

      // Subtle architectural proof-desk dot/cross ticks (28px grid)
      const step = 28;
      for (let gx = step; gx < w; gx += step) {
        for (let gy = step; gy < h; gy += step) {
          let alpha = 0.22;
          let color = "175, 168, 154";
          if (pointerInDesk.active && !reducedMotion) {
            const dist = Math.hypot(gx - smoothPtr.x, gy - smoothPtr.y);
            if (dist < 130) {
              const t = 1 - dist / 130;
              color = "47, 127, 153";
              alpha = 0.22 + t * 0.48;
            }
          }
          ctx.fillStyle = `rgba(${color}, ${alpha.toFixed(3)})`;
          ctx.fillRect(gx - 0.75, gy - 0.75, 1.5, 1.5);
        }
      }

      // Corner printer crop marks inside the mat
      const pad = 18;
      const arm = 10;
      ctx.strokeStyle = "rgba(47, 127, 153, 0.38)";
      ctx.lineWidth = 1;
      const corners = [
        [pad, 52, 1, 1],
        [w - pad, 52, -1, 1],
        [pad, h - 42, 1, -1],
        [w - pad, h - 42, -1, -1],
      ];
      ctx.beginPath();
      for (const [cx, cy, sx, sy] of corners) {
        ctx.moveTo(cx, cy + sy * arm);
        ctx.lineTo(cx, cy);
        ctx.lineTo(cx + sx * arm, cy);
      }
      ctx.stroke();

      // Pointer / drag non-photo blue alignment hairlines
      if (pointerInDesk.active && !reducedMotion) {
        ctx.save();
        ctx.strokeStyle = dragInfo ? "rgba(47, 127, 153, 0.34)" : "rgba(47, 127, 153, 0.16)";
        ctx.setLineDash([4, 4]);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(smoothPtr.x, 42);
        ctx.lineTo(smoothPtr.x, h - 34);
        ctx.moveTo(10, smoothPtr.y);
        ctx.lineTo(w - 10, smoothPtr.y);
        ctx.stroke();
        ctx.restore();
      }
    }

    function tickCanvas() {
      rafId = null;
      if (!deskVisible || document.hidden || reducedMotion) return;
      smoothPtr.x += (pointerInDesk.x - smoothPtr.x) * 0.22;
      smoothPtr.y += (pointerInDesk.y - smoothPtr.y) * 0.22;
      drawMat();
      if (pointerInDesk.active && (Math.hypot(pointerInDesk.x - smoothPtr.x, pointerInDesk.y - smoothPtr.y) > 0.4 || dragInfo)) {
        rafId = requestAnimationFrame(tickCanvas);
      }
    }

    function kickCanvas() {
      if (reducedMotion || !deskVisible || document.hidden) return;
      if (!rafId) rafId = requestAnimationFrame(tickCanvas);
    }

    desk.addEventListener("pointermove", (e) => {
      const rect = desk.getBoundingClientRect();
      pointerInDesk.active = true;
      pointerInDesk.x = e.clientX - rect.left;
      pointerInDesk.y = e.clientY - rect.top;
      if (smoothPtr.x === 0 && smoothPtr.y === 0) {
        smoothPtr.x = pointerInDesk.x;
        smoothPtr.y = pointerInDesk.y;
      }
      kickCanvas();
    });

    desk.addEventListener("pointerleave", () => {
      pointerInDesk.active = false;
      drawMat();
    });

    drawMat();

    if ("IntersectionObserver" in window) {
      const io = new IntersectionObserver((entries) => {
        deskVisible = entries[0].isIntersecting;
        if (deskVisible) drawMat();
      }, { threshold: 0.05 });
      io.observe(desk);
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden && rafId) {
        cancelAnimationFrame(rafId);
        rafId = null;
      } else if (!document.hidden && deskVisible) {
        drawMat();
      }
    });
  }

  // =========================================================================
  // 3. Pause marquee & architecture wire when off-screen or hidden
  // =========================================================================
  const pauseTargets = document.querySelectorAll(".marquee-viewport, .arch-diagram");
  if ("IntersectionObserver" in window && pauseTargets.length) {
    const pio = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        entry.target.classList.toggle("is-paused", !entry.isIntersecting);
      });
    }, { threshold: 0.05 });
    pauseTargets.forEach((el) => pio.observe(el));
  }

  // =========================================================================
  // 4. Stats count-up on scroll
  // =========================================================================
  const countEls = document.querySelectorAll(".count-num[data-target]");
  if (countEls.length && !reducedMotion && "IntersectionObserver" in window) {
    const cio = new IntersectionObserver((entries, obs) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const el = entry.target;
        const target = Number(el.dataset.target || 0);
        const suffix = el.dataset.suffix || "";
        obs.unobserve(el);
        if (target === 0) {
          el.textContent = "0" + suffix;
          return;
        }
        const start = performance.now();
        const dur = 520;
        const step = (now) => {
          const t = Math.min(1, (now - start) / dur);
          const eased = 1 - Math.pow(1 - t, 3);
          el.textContent = Math.round(target * eased) + suffix;
          if (t < 1) requestAnimationFrame(step);
        };
        requestAnimationFrame(step);
      });
    }, { threshold: 0.4 });
    countEls.forEach((el) => cio.observe(el));
  }

  // =========================================================================
  // 5. Dark "Try it" band: Build, Compare, Check
  // =========================================================================
  const tryTabs = Array.from(document.querySelectorAll(".try-tab"));
  const tryPanels = {
    build: document.getElementById("panel-build"),
    compare: document.getElementById("panel-compare"),
    check: document.getElementById("panel-check"),
  };

  let activeTryMode = "build";
  let buildTimers = [];
  let checkTimers = [];

  function clearTimers(list) {
    list.forEach((id) => clearTimeout(id));
    list.length = 0;
  }

  // --- BUILD DATA ---
  const BUILD_SAMPLES = {
    tides: {
      cmd: "latexmk -pdf -outdir=~/.cache/texloft/b17 tides.tex",
      state: "ok · 1.4 s",
      stateClass: "is-ok",
      previewTitle: "tides.pdf · 4 pages",
      leftovers: "0 leftovers",
      lines: [
        { cls: "log-accent", text: "[press] sandbox: bwrap (no network, sources read-only)" },
        { cls: "", text: "[latexmk] Running 'pdflatex -no-shell-escape -synctex=1 -outdir=… tides.tex'" },
        { cls: "", text: "[bibtex] Reading refs.bib (14 entries cited)" },
        { cls: "", text: "[latexmk] Running pass 2/2 (resolving cross-references)" },
        { cls: "log-ok", text: "[press] Output written on tides.pdf (4 pages, 318 KB)" },
        { cls: "log-ok", text: "[press] Copied tides.pdf beside tides.tex · 0 leftovers in project folder" },
      ],
      problems: [
        { tag: "ok", label: "clean", msg: "0 errors · 1 minor overfull box (3.5 pt at tides.tex:194)" },
      ],
      pageHtml: `
        <div class="rp-kicker">IEEEtran · pdfLaTeX · 4 pp</div>
        <div class="rp-title">Reading the Tides of Small Harbours: Compact Harmonic Models</div>
        <div class="rp-authors">Mira Solberg, Tomas Arden, and Ines Okafor</div>
        <div class="rp-cols">
          <div>
            <div class="rp-sec">I. Introduction</div>
            <p>Small working harbours rarely appear in national tide-gauge networks, yet their narrow stone entrances alter both amplitude and phase.</p>
            <p>Combining a lumped Helmholtz balance with regularized regression cuts error from 4.8 cm to 1.3 cm.</p>
          </div>
          <div>
            <div class="rp-sec">II. Study Sites</div>
            <p>Six sheltered basins spanning 27 m to 85 m entrance width were instrumented between October and May.</p>
            <p>Fig. 1 shows inner gauge P1, mid-channel P2, and outer reference P3.</p>
          </div>
        </div>
        <div class="rp-foot"><span>SyncTeX ready</span><span>Page 1 / 4</span></div>
      `,
    },
    thesis: {
      cmd: "latexmk -xelatex -outdir=~/.cache/texloft/b24 thesis.tex",
      state: "ok · 2.1 s",
      stateClass: "is-ok",
      previewTitle: "thesis.pdf · 16 pages",
      leftovers: "0 leftovers",
      lines: [
        { cls: "log-accent", text: "[press] engine auto-detected: XeLaTeX (fontspec loaded)" },
        { cls: "log-accent", text: "[press] sandbox: bwrap (no network, sources read-only)" },
        { cls: "", text: "[latexmk] Running 'xelatex -no-shell-escape -synctex=1 thesis.tex'" },
        { cls: "", text: "[biber] Processing chapter_01..04.tex (41 citations)" },
        { cls: "log-ok", text: "[press] Output written on thesis.pdf (16 pages, 1.1 MB)" },
        { cls: "log-ok", text: "[press] 0 .aux / .xdv / .bcf files written beside thesis.tex" },
      ],
      problems: [
        { tag: "ok", label: "clean", msg: "0 errors · 0 warnings · All 11 fonts embedded" },
      ],
      pageHtml: `
        <div class="rp-kicker">Book · XeLaTeX · 16 pp</div>
        <div class="rp-title" style="margin-top:18px;font-size:16px">Tidal Dynamics and Compact Instrumentation for Small Sheltered Harbours</div>
        <div class="rp-authors" style="margin-top:12px">A dissertation submitted for the degree of Doctor of Philosophy<br>Mira Solberg · Nordic Maritime University</div>
        <div class="rp-cols" style="grid-template-columns:1fr;text-align:center;margin-top:16px">
          <p>Chapters 1–4 · Appendix A calibration tables · 41 references compiled with Biber.</p>
        </div>
        <div class="rp-foot" style="margin-top:26px"><span>XeLaTeX · SyncTeX</span><span>Page 1 / 16</span></div>
      `,
    },
    broken: {
      cmd: "latexmk -pdf -outdir=~/.cache/texloft/b31 scratchpad.tex",
      state: "failed · 0.6 s",
      stateClass: "is-err",
      previewTitle: "scratchpad.tex · build stopped",
      leftovers: "0 leftovers",
      lines: [
        { cls: "log-accent", text: "[press] sandbox: bwrap (no network, sources read-only)" },
        { cls: "", text: "[latexmk] Running 'pdflatex -no-shell-escape scratchpad.tex'" },
        { cls: "log-err", text: "scratchpad.tex:28: LaTeX Error: File `figures/gauge_drift.png' not found." },
        { cls: "log-warn", text: "[press] Previous PDF left untouched · 0 leftovers in project folder" },
      ],
      problems: [
        { tag: "err", label: "error", msg: "scratchpad.tex:28 — File `figures/gauge_drift.png' not found. Found matching file in ~/Archive/calibration/." },
      ],
      pageHtml: `
        <div class="rp-error-state">
          <h4>Build stopped at line 28</h4>
          <p><code>figures/gauge_drift.png</code> is missing from this folder, so Texloft kept your last good PDF untouched.</p>
          <p><strong>Found nearby:</strong> <code>~/Archive/calibration/gauge_drift.png</code> — click Adopt in Texloft to copy it in, or ask optional Ollama to explain the error.</p>
        </div>
      `,
    },
  };

  let currentBuildKey = "tides";
  const buildCmdEl = document.getElementById("build-cmd");
  const buildStateEl = document.getElementById("build-state");
  const buildLogEl = document.getElementById("build-log");
  const buildProbEl = document.getElementById("build-problems");
  const previewTitleEl = document.getElementById("preview-title");
  const leftoverPillEl = document.getElementById("leftover-pill");
  const renderedPageEl = document.getElementById("rendered-page");

  function runBuildSample(key, instant = false) {
    currentBuildKey = key;
    clearTimers(buildTimers);
    const s = BUILD_SAMPLES[key];
    if (!s || !buildLogEl) return;

    document.querySelectorAll("[data-build-sample]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.buildSample === key);
    });

    buildCmdEl.textContent = s.cmd;
    previewTitleEl.textContent = s.previewTitle;
    leftoverPillEl.textContent = s.leftovers;
    buildLogEl.innerHTML = "";
    buildProbEl.innerHTML = "";

    const renderFinal = () => {
      buildStateEl.textContent = s.state;
      buildStateEl.className = "pane-badge " + s.stateClass;
      renderedPageEl.innerHTML = s.pageHtml;
      renderedPageEl.classList.remove("is-building");
      buildProbEl.innerHTML = s.problems.map((p) => (
        `<div class="prob-row"><span class="prob-tag ${p.tag}">${p.label}</span><span>${p.msg}</span></div>`
      )).join("");
    };

    if (instant || reducedMotion) {
      buildLogEl.innerHTML = s.lines.map((l) => `<span class="${l.cls}">${l.text}</span>`).join("\n");
      renderFinal();
      return;
    }

    buildStateEl.textContent = "building…";
    buildStateEl.className = "pane-badge";
    renderedPageEl.classList.add("is-building");

    s.lines.forEach((line, idx) => {
      const tid = setTimeout(() => {
        const span = document.createElement("span");
        if (line.cls) span.className = line.cls;
        span.textContent = (idx > 0 ? "\n" : "") + line.text;
        buildLogEl.appendChild(span);
        if (idx === s.lines.length - 1) renderFinal();
      }, 110 + idx * 140);
      buildTimers.push(tid);
    });
  }

  document.querySelectorAll("[data-build-sample]").forEach((btn) => {
    btn.addEventListener("click", () => runBuildSample(btn.dataset.buildSample, false));
  });
  const rerunBuildBtn = document.getElementById("rerun-build");
  if (rerunBuildBtn) {
    rerunBuildBtn.addEventListener("click", () => runBuildSample(currentBuildKey, false));
  }

  // --- COMPARE DATA (real prose from Reading the Tides of Small Harbours) ---
  const DIFF_SAMPLES = {
    "d5-cur": {
      path: "~/Papers/tides/tides.tex  (Draft 5 → Current)",
      summary: "+966 / −54 words · 1 changed file",
      rows: [
        { a: "152", b: "152", cls: "", html: "\\end{equation}" },
        { a: "155", b: "155", cls: "is-mod", html: "\\section{<span class=\"w-del\">Preliminary</span><span class=\"w-add\">Experimental</span> Results}" },
        { a: "156", b: "156", cls: "is-mod", html: "<span class=\"w-del\">Figure~\\ref{fig:waveform} shows raw hydrostatic pressure over 36 hours.</span><span class=\"w-add\">\\subsection{Compensation and Time-Series Fit}</span>" },
        { a: "", b: "157", cls: "is-add", html: "<span class=\"w-add\">Figure~\\ref{fig:waveform} illustrates raw hydrostatic elevation against barometrically compensated water levels and model residuals during a 36-hour spring tide window at Kaldvik (station P1).</span>" },
        { a: "194", b: "195", cls: "is-mod", html: "  \\caption{Out-of-sample 48-hour forecast versus observed inner-basin elevation at Brekk Harbour<span class=\"w-add\"> during a February spring tide</span>.}" },
        { a: "198", b: "199", cls: "is-add", html: "<span class=\"w-add\">The linear scaling predicted by~\\eqref{eq:helmholtz} tracks measured delays with $R^2 = 0.98$, predicting phase lag within 4.2 minutes at uninstrumented basins.</span>" },
      ],
    },
    "d6-cur": {
      path: "~/Papers/tides/tides.tex  (Draft 6 → Current)",
      summary: "+5 / −7 words · Discussion and Conclusion",
      rows: [
        { a: "307", b: "307", cls: "", html: "\\section{Discussion and Conclusion}" },
        { a: "308", b: "308", cls: "", html: "Our field measurements confirm that small stone-walled harbours exhibit predictable, geometry-controlled phase lags." },
        { a: "310", b: "310", cls: "is-mod", html: "Three practical <span class=\"w-del\">engineering</span> lessons <span class=\"w-del\">emerge directly from the six-harbour campaign</span><span class=\"w-add\">stand out for coastal operators</span>. First, co-locating a digital barometer on the pier removes the dominant source of seasonal error." },
      ],
    },
    "v3-d5": {
      path: "~/Papers/tides/v3backup/tides.tex → tides_draft5.tex",
      summary: "+244 / −38 words · Abstract & Methods",
      rows: [
        { a: "41", b: "41", cls: "is-mod", html: "We present a <span class=\"w-del\">four-month pilot</span><span class=\"w-add\">eight-month field campaign</span> across <span class=\"w-del\">three</span><span class=\"w-add\">six</span> sheltered harbours along the northern fjord coast." },
        { a: "42", b: "42", cls: "is-mod", html: "Regularized harmonic regression reduces water-level prediction error from 4.8\\,cm to <span class=\"w-del\">2.1\\,cm</span><span class=\"w-add\">1.3\\,cm</span> even when trained on a single 15-day spring–neap cycle." },
        { a: "43", b: "43", cls: "is-add", html: "<span class=\"w-add\">Seasonal siltation slowly modifies entrance area $A_e$ over multi-month intervals~\\cite{korsgaard2025siltation}.</span>" },
      ],
    },
  };

  const diffPathEl = document.getElementById("diff-path");
  const diffSummaryEl = document.getElementById("diff-summary");
  const diffRowsEl = document.getElementById("diff-rows");

  function renderDiffSample(key) {
    const s = DIFF_SAMPLES[key];
    if (!s || !diffRowsEl) return;
    document.querySelectorAll("[data-diff-sample]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.diffSample === key);
    });
    diffPathEl.textContent = s.path;
    diffSummaryEl.textContent = s.summary;
    diffRowsEl.innerHTML = s.rows.map((r) => (
      `<div class="diff-line ${r.cls}"><span class="diff-ln">${r.a}</span><span class="diff-ln">${r.b}</span><span class="diff-code">${r.html}</span></div>`
    )).join("");
  }

  document.querySelectorAll("[data-diff-sample]").forEach((btn) => {
    btn.addEventListener("click", () => renderDiffSample(btn.dataset.diffSample));
  });

  // --- CHECK DATA ("Ready to send?") ---
  const CHECK_SAMPLES = {
    tides: {
      verdict: "Nearly ready — 0 errors, 2 warnings worth a look.",
      sub: "11 passed · 2 warnings · 1 info · 3 of 12 pages",
      defaultInspect: 0,
      items: [
        {
          level: "warn",
          title: "2 preprints in the bibliography",
          detail: "Check for published versions: solberg2026preprint, okafor2026corr",
          loc: "refs.bib:104",
          file: "refs.bib · line 104",
          badge: "Flagged preprint",
          code: `@misc{solberg2026preprint,\n  author  = {M. Solberg and T. Arden},\n  title   = {Regularized Tidal Harmonic Estimation},\n<span class="bib-hi">  eprint  = {2602.04192}, archivePrefix = {arXiv},</span>  year    = {2026}\n}`,
          note: "Texloft flags arXiv, bioRxiv, SSRN, TechRxiv and CoRR entries without a journal venue or publisher DOI so you can swap in the published citation before submission.",
        },
        {
          level: "warn",
          title: "1 duplicate bibliography entry",
          detail: "solberg2024entrance_dup matches solberg2024entrance",
          loc: "refs.bib:12",
          file: "refs.bib · line 12",
          badge: "Duplicate key",
          code: `@article{solberg2024entrance_dup,\n<span class="bib-hi">  title   = {Entrance Losses in Small Sheltered Harbours},</span>  author  = {M. Solberg},\n  journal = {Nordic Coastal Notes},\n  year    = {2024}\n}`,
          note: "Two keys in refs.bib share the same normalized title and year. Merging them avoids numbered duplicate citations in the reference list.",
        },
        { level: "info", title: "2 bibliography entries are never cited", detail: "bjerke2021mooring, holm2020datum", loc: "refs.bib:121" },
        { level: "ok", title: "All figures and inputs found", detail: "harbour_bathymetry.png, sensor_waveform.png, refs.bib" },
        { level: "ok", title: "All cross-references and citations resolve", detail: "14 cited keys, 6 figure and equation labels" },
        { level: "ok", title: "All 17 fonts embedded · No overfull boxes over 5 pt", detail: "Checked directly against the built PDF" },
        { level: "ok", title: "3 of 12 pages · No TODO or FIXME markers", detail: "Within venue limit (Journal of Coastal Fluid Mechanics)" },
      ],
    },
    blind: {
      verdict: "Hold on — 1 double-blind leak found.",
      sub: "10 passed · 1 error · 0 warnings · 7 of 8 pages",
      defaultInspect: 0,
      items: [
        {
          level: "err",
          title: "Double-blind check flagged author & self-reference",
          detail: "Author block visible on line 8; 'our previous work' on line 114",
          loc: "proposal.tex:114",
          file: "proposal.tex · line 114",
          badge: "Double-blind leak",
          code: `\\section{Prior Deployment}\n<span class="bib-hi">In our previous work~\\cite{solberg2024entrance}, we showed</span>that low-cost piezoresistive loggers survive winter icing\nacross Kaldvik Harbour without drift.`,
          note: "When Double-blind mode is turned on for a project, Texloft checks author names, acknowledgements, 'our previous work' phrasing, and PDF author metadata.",
        },
        { level: "ok", title: "All figures and inputs found", detail: "4 figures resolved inside ~/Papers/proposal/" },
        { level: "ok", title: "No preprints in the bibliography", detail: "All 9 cited entries list a published venue or DOI" },
        { level: "ok", title: "7 of 8 pages · All 12 fonts embedded", detail: "Matches North Sea Research Council limit" },
      ],
    },
  };

  let currentCheckKey = "tides";
  const checkVerdictEl = document.getElementById("check-verdict");
  const checkSubEl = document.getElementById("check-sub");
  const checkListEl = document.getElementById("check-list");
  const inspectorFileEl = document.getElementById("inspector-file");
  const inspectorCodeEl = document.getElementById("inspector-code");
  const inspectorNoteEl = document.getElementById("inspector-note");

  function showInspector(item) {
    if (!item || !item.code) return;
    inspectorFileEl.textContent = item.file;
    const badge = inspectorFileEl.nextElementSibling;
    if (badge) badge.textContent = item.badge || "Inspect";
    inspectorCodeEl.innerHTML = item.code;
    inspectorNoteEl.textContent = item.note;
  }

  function runCheckSample(key, instant = false) {
    currentCheckKey = key;
    clearTimers(checkTimers);
    const s = CHECK_SAMPLES[key];
    if (!s || !checkListEl) return;

    document.querySelectorAll("[data-check-sample]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.checkSample === key);
    });

    checkVerdictEl.textContent = s.verdict;
    checkSubEl.textContent = s.sub;
    checkListEl.innerHTML = "";

    const rowEls = s.items.map((it, idx) => {
      const li = document.createElement("li");
      li.className = "check-item" + (it.code ? " is-clickable" : "");
      li.innerHTML = `
        <div class="chk-left">
          <span class="chk-dot ${it.level}" aria-hidden="true"></span>
          <div>
            <div class="chk-title">${it.title}</div>
            <div class="chk-detail">${it.detail}</div>
          </div>
        </div>
        ${it.loc ? `<span class="chk-loc">${it.loc}</span>` : ""}
      `;
      if (it.code) {
        li.addEventListener("click", () => {
          rowEls.forEach((r) => r.classList.remove("is-selected"));
          li.classList.add("is-selected");
          showInspector(it);
        });
      }
      checkListEl.appendChild(li);
      return li;
    });

    const firstInspect = s.items[s.defaultInspect];
    if (firstInspect) {
      rowEls[s.defaultInspect]?.classList.add("is-selected");
      showInspector(firstInspect);
    }

    if (instant || reducedMotion) {
      rowEls.forEach((li) => li.classList.add("is-done"));
      return;
    }

    rowEls.forEach((li, idx) => {
      const tid = setTimeout(() => li.classList.add("is-done"), 70 + idx * 110);
      checkTimers.push(tid);
    });
  }

  document.querySelectorAll("[data-check-sample]").forEach((btn) => {
    btn.addEventListener("click", () => runCheckSample(btn.dataset.checkSample, false));
  });
  const rerunCheckBtn = document.getElementById("rerun-check");
  if (rerunCheckBtn) {
    rerunCheckBtn.addEventListener("click", () => runCheckSample(currentCheckKey, false));
  }

  function switchTryMode(mode) {
    activeTryMode = mode;
    tryTabs.forEach((tab) => {
      const on = tab.dataset.mode === mode;
      tab.classList.toggle("is-active", on);
      tab.setAttribute("aria-selected", String(on));
    });
    Object.entries(tryPanels).forEach(([k, panel]) => {
      if (panel) panel.hidden = k !== mode;
    });
    if (mode === "build") runBuildSample(currentBuildKey, false);
    if (mode === "compare") renderDiffSample("d5-cur");
    if (mode === "check") runCheckSample(currentCheckKey, false);
  }

  tryTabs.forEach((tab) => {
    tab.addEventListener("click", () => switchTryMode(tab.dataset.mode));
  });

  // Initialize Try-it panels cleanly
  runBuildSample("tides", true);
  renderDiffSample("d5-cur");
  runCheckSample("tides", true);

  // =========================================================================
  // 6. Screens gallery switcher (Web Dark/Paper + Android Paper/Dark)
  // =========================================================================
  const SHOTS = {
    "library-paper": {
      src: "assets/shots/library-paper.webp",
      url: "http://my-server:8950/app/#/",
      alt: "Texloft web library in paper theme showing LaTeX projects grouped as stacked first pages with shelves and deadlines",
      cap: "Library in paper theme — stacked first pages, version counts, shelves, deadlines, and attention strip from demo data.",
    },
    "library-dark": {
      src: "assets/shots/library-dark.webp",
      url: "http://my-server:8950/app/#/",
      alt: "Texloft web library in dark proof-desk theme with paper-white document covers",
      cap: "Library in dark theme — calm dark proof desk where paper pages are the only bright surface on screen.",
    },
    "write-dark": {
      src: "assets/shots/write-dark.webp",
      url: "http://my-server:8950/app/#/p/9?tab=write",
      alt: "Texloft side-by-side LaTeX source editor, parsed warnings, and live compiled PDF in dark theme",
      cap: "Side-by-side Write (dark) — source editor, live PDF with two-way SyncTeX, and clickable warnings at the bottom.",
    },
    "write-paper": {
      src: "assets/shots/write-paper.webp",
      url: "http://my-server:8950/app/#/p/9?tab=write",
      alt: "Texloft side-by-side LaTeX source editor and live compiled PDF in paper theme",
      cap: "Side-by-side Write (paper) — warm daylight paper theme with full LaTeX syntax highlighting and compiled PDF.",
    },
    "compare-dark": {
      src: "assets/shots/compare-dark.webp",
      url: "http://my-server:8950/app/#/p/9?tab=versions",
      alt: "Texloft timeline of 8 versions beside a word-level side-by-side LaTeX diff",
      cap: "Timeline & Compare — disk drafts, folded copies, saved states and git commits with LaTeX-aware word diffs and latexdiff PDFs.",
    },
    "check-dark": {
      src: "assets/shots/check-dark.webp",
      url: "http://my-server:8950/app/#/p/9?tab=check",
      alt: "Texloft Ready to send pre-submission checklist showing 11 passing checks and 2 bibliography warnings",
      cap: "Ready to send? — checks figures, refs, fonts, page limits, duplicates and arXiv preprints before you submit.",
    },
    "clean-dark": {
      src: "assets/shots/clean-dark.webp",
      url: "http://my-server:8950/app/#/clean",
      alt: "Texloft Clean-up page listing 42 leftover TeX build files grouped by extension with 30-day trash",
      cap: "Clean-up — inspects ambiguous extensions before moving build leftovers to 30-day undoable trash.",
    },
  };

  const PHONE_THEMES = {
    paper: [
      { src: "assets/shots/phone/library-paper.webp", alt: "Texloft Android library in paper theme showing stacked covers", cap: "Library (Paper theme)" },
      { src: "assets/shots/phone/read-paper.webp", alt: "Texloft Android PDF reader in paper theme", cap: "PDF reader & quick build" },
      { src: "assets/shots/phone/check.webp", alt: "Texloft Android Ready to send check screen", cap: "Ready to send? checks" },
    ],
    dark: [
      { src: "assets/shots/phone/library.webp", alt: "Texloft Android library in dark theme showing stacked covers", cap: "Library (Dark theme)" },
      { src: "assets/shots/phone/editor.webp", alt: "Texloft Android LaTeX source editor in dark theme", cap: "Quick source edits" },
      { src: "assets/shots/phone/compare.webp", alt: "Texloft Android word-level draft diff in dark theme", cap: "Draft compare on phone" },
    ],
  };

  const desktopStage = document.getElementById("desktop-shot-stage");
  const androidStage = document.getElementById("android-shot-stage");
  const shotImg = document.getElementById("shot-img");
  const shotUrl = document.getElementById("shot-url");
  const shotCaption = document.getElementById("shot-caption");

  document.querySelectorAll(".screen-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const key = tab.dataset.shot;
      document.querySelectorAll(".screen-tab").forEach((t) => {
        const on = t === tab;
        t.classList.toggle("is-active", on);
        t.setAttribute("aria-selected", String(on));
      });

      if (key === "android") {
        desktopStage.hidden = true;
        androidStage.hidden = false;
        return;
      }

      const info = SHOTS[key];
      if (!info) return;
      androidStage.hidden = true;
      desktopStage.hidden = false;
      shotImg.src = info.src;
      shotImg.alt = info.alt;
      shotUrl.textContent = info.url;
      shotCaption.textContent = info.cap;
    });
  });

  document.querySelectorAll("[data-phone-theme]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const theme = btn.dataset.phoneTheme;
      const set = PHONE_THEMES[theme];
      if (!set) return;
      document.querySelectorAll("[data-phone-theme]").forEach((b) => {
        b.classList.toggle("is-active", b === btn);
      });
      set.forEach((item, idx) => {
        const img = document.getElementById(`phone-img-${idx + 1}`);
        const cap = document.getElementById(`phone-cap-${idx + 1}`);
        if (img) { img.src = item.src; img.alt = item.alt; }
        if (cap) { cap.textContent = item.cap; }
      });
    });
  });

  // =========================================================================
  // 7. Store gallery thumbnail switcher
  // =========================================================================
  const storeHeroImg = document.getElementById("store-hero-img");
  document.querySelectorAll(".store-thumb").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".store-thumb").forEach((b) => b.classList.toggle("is-active", b === btn));
      if (storeHeroImg) {
        storeHeroImg.src = btn.dataset.storeSrc;
        storeHeroImg.alt = btn.dataset.storeAlt;
      }
    });
  });

  // =========================================================================
  // 8. Copy buttons (Clipboard API + textarea fallback for plain HTTP)
  // =========================================================================
  function fallbackCopy(text) {
    return new Promise((resolve, reject) => {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try {
        const ok = document.execCommand("copy");
        document.body.removeChild(ta);
        ok ? resolve() : reject(new Error("Copy failed"));
      } catch (err) {
        document.body.removeChild(ta);
        reject(err);
      }
    });
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
    }
    return fallbackCopy(text);
  }

  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const text = btn.dataset.copy || "";
      copyText(text).then(() => {
        const prev = btn.textContent;
        btn.textContent = "Copied";
        btn.classList.add("is-copied");
        setTimeout(() => {
          btn.textContent = prev;
          btn.classList.remove("is-copied");
        }, 1600);
      }).catch(() => {
        btn.textContent = "Select & copy";
      });
    });
  });
})();
