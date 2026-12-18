/* Non-invasive Director bridge injected into experiments/body-lab/player.html by director_server.py.
 * Drives the unmodified upstream muscle-motion replay UI via its DOM controls & OrbitControls events.
 */

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const nextFrame = () => new Promise((resolve) => requestAnimationFrame(() => resolve()));

function waitFor(predicate, timeoutMs = 60000, intervalMs = 80) {
  const started = performance.now();
  return new Promise((resolve, reject) => {
    const check = () => {
      try {
        const value = predicate();
        if (value) return resolve(value);
      } catch {}
      if (performance.now() - started > timeoutMs) {
        return reject(new Error("Timed out waiting for muscle-motion player readiness"));
      }
      setTimeout(check, intervalMs);
    };
    check();
  });
}

function getCanvas() {
  return document.querySelector("#bodyView canvas");
}

function currentCaseId() {
  const active = document.querySelector('#verifiedMotionList button[aria-pressed="true"]');
  return active?.dataset?.motion || null;
}

function isSurfaceReady() {
  const loading = document.getElementById("viewLoading");
  const status = document.getElementById("publicSurfaceStatus");
  const timeline = document.getElementById("timeline");
  const display = document.getElementById("muscleDisplay")?.value || "anatomy";
  if (!getCanvas() || !timeline || timeline.disabled || Number(timeline.max) <= 0) return false;
  if (loading && !loading.hidden) return false;
  if (display === "anatomy" && status && !status.hidden) {
    const phase = status.dataset.phase || "";
    // Wait until refined anatomical surfaces are ready (or fall back only on explicit error)
    if (phase === "loading" || phase === "preview") return false;
  }
  return true;
}

async function applyMotionCamera(cameraSpec) {
  if (!cameraSpec) return;
  const nativeButtons = {
    front: "front",
    right: "right",
    left: "left",
    perspective: "perspective",
  };

  let azimuthDeg = 0;
  let elevationDeg = 0;
  let zoom = 1;
  let baseView = "front";

  if (typeof cameraSpec === "string") {
    const preset = cameraSpec.toLowerCase();
    if (nativeButtons[preset]) {
      baseView = nativeButtons[preset];
    } else if (preset === "back") {
      baseView = "front";
      azimuthDeg = 180;
    } else if (preset === "posterior_left") {
      baseView = "front";
      azimuthDeg = 135;
      elevationDeg = 14;
    } else if (preset === "posterior_right") {
      baseView = "front";
      azimuthDeg = -135;
      elevationDeg = 14;
    } else if (preset === "anterior_left") {
      baseView = "front";
      azimuthDeg = 42;
      elevationDeg = 14;
    } else if (preset === "anterior_right") {
      baseView = "front";
      azimuthDeg = -42;
      elevationDeg = 14;
    } else if (preset === "top") {
      baseView = "front";
      elevationDeg = 72;
    } else if (preset === "bottom") {
      baseView = "front";
      elevationDeg = -72;
    }
  } else if (typeof cameraSpec === "object") {
    if (cameraSpec.preset && nativeButtons[cameraSpec.preset]) {
      baseView = nativeButtons[cameraSpec.preset];
    }
    if (Number.isFinite(cameraSpec.azimuth)) azimuthDeg = Number(cameraSpec.azimuth);
    if (Number.isFinite(cameraSpec.elevation)) elevationDeg = Number(cameraSpec.elevation);
    if (Number.isFinite(cameraSpec.zoom) && cameraSpec.zoom > 0) zoom = Number(cameraSpec.zoom);
  }

  const btn = document.querySelector(`.view-buttons [data-view="${baseView}"]`);
  if (btn) btn.click();
  await nextFrame();
  await nextFrame();

  const canvas = getCanvas();
  if (!canvas) return;

  if (Math.abs(azimuthDeg) > 0.1 || Math.abs(elevationDeg) > 0.1) {
    const rect = canvas.getBoundingClientRect();
    const cx = rect.left + rect.width * 0.5;
    const cy = rect.top + rect.height * 0.5;
    const h = Math.max(1, canvas.clientHeight);
    // OrbitControls: _rotateLeft(2*pi*dx/h), _rotateUp(2*pi*dy/h)
    const dx = (-azimuthDeg / 360) * h;
    const dy = (elevationDeg / 360) * h;
    const steps = 6;
    canvas.dispatchEvent(
      new PointerEvent("pointerdown", {
        bubbles: true,
        cancelable: true,
        clientX: cx,
        clientY: cy,
        button: 0,
        buttons: 1,
        pointerId: 91,
        pointerType: "mouse",
      }),
    );
    for (let i = 1; i <= steps; i++) {
      const f = i / steps;
      canvas.dispatchEvent(
        new PointerEvent("pointermove", {
          bubbles: true,
          cancelable: true,
          clientX: cx + dx * f,
          clientY: cy + dy * f,
          button: 0,
          buttons: 1,
          pointerId: 91,
          pointerType: "mouse",
        }),
      );
    }
    canvas.dispatchEvent(
      new PointerEvent("pointerup", {
        bubbles: true,
        cancelable: true,
        clientX: cx + dx,
        clientY: cy + dy,
        button: 0,
        buttons: 0,
        pointerId: 91,
        pointerType: "mouse",
      }),
    );
    await nextFrame();
  }

  if (Math.abs(zoom - 1) > 0.02) {
    // Each wheel tick scales by ~0.95 (in) or ~1/0.95 (out)
    const ticks = Math.round(Math.log(zoom) / Math.log(1 / 0.95));
    const deltaY = ticks > 0 ? -120 : 120;
    const count = Math.min(25, Math.abs(ticks));
    for (let i = 0; i < count; i++) {
      canvas.dispatchEvent(new WheelEvent("wheel", { bubbles: true, cancelable: true, deltaY }));
    }
    await nextFrame();
  }
}

let busy = false;

async function applyMotionSpec(spec = {}) {
  busy = true;
  try {
    const cleanUi = Boolean(spec.clean_ui);
    document.body.classList.toggle("director-clean-ui", cleanUi);
    window.dispatchEvent(new Event("resize"));

    const motionCfg = spec.motion || {};
    const targetCase = motionCfg.case_id || null;

    // Wait for verified motion list to populate
    await waitFor(
      () => document.querySelectorAll("#verifiedMotionList button[data-motion]").length > 0,
      60000,
    );

    if (targetCase && currentCaseId() !== targetCase) {
      const btn = document.querySelector(`#verifiedMotionList button[data-motion="${CSS.escape(targetCase)}"]`);
      if (!btn) {
        throw new Error(`Motion case not found in library: ${targetCase}`);
      }
      btn.click();
      await waitFor(() => currentCaseId() === targetCase, 60000);
    }

    // Optional muscle display mode: "anatomy" | "paths"
    const displaySelect = document.getElementById("muscleDisplay");
    if (displaySelect && motionCfg.display && ["anatomy", "paths"].includes(motionCfg.display)) {
      if (displaySelect.value !== motionCfg.display) {
        displaySelect.value = motionCfg.display;
        displaySelect.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }

    // Wait for detailed surfaces + first frame to finish rendering
    await waitFor(() => isSurfaceReady(), 90000, 100);

    // Pause first if currently playing
    const playBtn = document.getElementById("play");
    if (playBtn && playBtn.getAttribute("aria-pressed") === "true") {
      playBtn.click();
      await nextFrame();
    }

    // Seek timeline to phase (0..1)
    const timeline = document.getElementById("timeline");
    if (timeline && Number.isFinite(motionCfg.phase)) {
      const phase = Math.max(0, Math.min(1, Number(motionCfg.phase)));
      const maxFrame = Number(timeline.max) || 0;
      const targetIndex = Math.round(phase * maxFrame);
      timeline.value = String(targetIndex);
      timeline.dispatchEvent(new Event("input", { bubbles: true }));
      timeline.dispatchEvent(new Event("change", { bubbles: true }));
      await sleep(160);
      await waitFor(() => isSurfaceReady(), 30000, 60);
    }

    // Select first observe_muscles entry if provided
    if (Array.isArray(motionCfg.observe_muscles) && motionCfg.observe_muscles.length > 0) {
      const wanted = String(motionCfg.observe_muscles[0]).toLowerCase();
      const options = [...document.querySelectorAll("#muscleOptions [role='option'], #muscleOptions li")];
      const match = options.find((opt) => {
        const val = (opt.dataset?.value || opt.textContent || "").toLowerCase();
        return val === wanted || val.includes(wanted);
      });
      if (match) {
        match.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
        match.click();
      }
    }

    // Orient camera after frame & layout are settled
    window.dispatchEvent(new Event("resize"));
    await nextFrame();
    if (spec.camera) {
      await applyMotionCamera(spec.camera);
    }

    // Optional playback
    if (motionCfg.playing === true && playBtn && playBtn.getAttribute("aria-pressed") !== "true") {
      playBtn.click();
    }

    await nextFrame();
    await nextFrame();
    return getState();
  } finally {
    busy = false;
  }
}

function getState() {
  const timeline = document.getElementById("timeline");
  const max = Number(timeline?.max || 0);
  const val = Number(timeline?.value || 0);
  return {
    case_id: currentCaseId(),
    frame_index: val,
    max_frame: max,
    phase: max > 0 ? Number((val / max).toFixed(4)) : 0,
    ready: !busy && isSurfaceReady(),
    surface_phase: document.getElementById("publicSurfaceStatus")?.dataset?.phase || "",
    clean_ui: document.body.classList.contains("director-clean-ui"),
    clock: document.getElementById("clock")?.textContent || "",
  };
}

window.__BODYVISTA_MOTION_DIRECTOR__ = {
  applySpec: applyMotionSpec,
  getState,
  isReady: () => !busy && isSurfaceReady(),
};

window.parent?.postMessage({ type: "bodyvista:motion-director-ready" }, location.origin);
