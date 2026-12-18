import './director.css';

const DEFAULT_ROLE_COLORS = {
  primary: '#d9483b',
  synergist: '#e08a2e',
  stabilizer: '#2b8cbe',
  nerve: '#eab308',
  bone_ref: '#d8d0c0',
};

const DEFAULT_ROLE_LABELS = {
  zh: {
    primary: '主动肌 / 目标结构',
    synergist: '协同肌',
    stabilizer: '稳定肌',
    nerve: '神经通路',
    bone_ref: '骨性参照',
  },
  en: {
    primary: 'Primary Target',
    synergist: 'Synergist',
    stabilizer: 'Stabilizer',
    nerve: 'Nerve Pathway',
    bone_ref: 'Bony Reference',
  },
  ja: {
    primary: '主動筋 / 対象構造',
    synergist: '協働筋',
    stabilizer: '安定筋',
    nerve: '神経経路',
    bone_ref: '骨指標',
  },
};

const CAMERA_PRESETS = {
  front: [0, -1, 0],
  back: [0, 1, 0],
  left: [1, 0, 0],
  right: [-1, 0, 0],
  posterior_left: [0.76, 0.76, 0.24],
  posterior_right: [-0.76, 0.76, 0.24],
  anterior_left: [0.76, -0.76, 0.24],
  anterior_right: [-0.76, -0.76, 0.24],
  top: [0, -0.05, 1],
  bottom: [0, -0.05, -1],
  perspective: [-0.62, -0.78, 0.28],
};

function decodeBase64UrlJson(encoded) {
  let b64 = String(encoded).replace(/-/g, '+').replace(/_/g, '/');
  while (b64.length % 4) b64 += '=';
  const binary = atob(b64);
  const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
  return JSON.parse(new TextDecoder('utf-8').decode(bytes));
}

function normalizeLang(lang) {
  if (!lang) return null;
  const low = String(lang).toLowerCase();
  if (low === 'zh' || low === 'zh-cn') return 'zh-CN';
  if (low === 'en') return 'en';
  if (low === 'ja') return 'ja';
  return null;
}

function shortLang(lang) {
  const n = normalizeLang(lang);
  if (n === 'en') return 'en';
  if (n === 'ja') return 'ja';
  return 'zh';
}

function waitFor(predicate, timeoutMs = 90000, intervalMs = 60) {
  const started = performance.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      try {
        const result = predicate();
        if (result) return resolve(result);
      } catch {}
      if (performance.now() - started > timeoutMs) {
        return reject(new Error('Director timed out waiting for scene readiness'));
      }
      setTimeout(tick, intervalMs);
    };
    tick();
  });
}

function rafSettled(frames = 2) {
  return new Promise((resolve) => {
    let remaining = frames;
    const step = () => {
      if (--remaining <= 0) resolve();
      else requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}

function createCaptionNode() {
  let node = document.getElementById('director-caption');
  if (!node) {
    node = document.createElement('aside');
    node.id = 'director-caption';
    node.hidden = true;
    node.setAttribute('data-i18n-skip', '');
    node.setAttribute('aria-live', 'polite');
    document.body.append(node);
  }
  return node;
}

export function installDirector(ctx) {
  const {
    THREE,
    scene,
    camera,
    controls,
    renderer,
    partMap,
    systems,
    entries,
    getState: getAtlasState,
    setState: setAtlasState,
    ensure,
    loadDetail,
    applyVisibility,
    updateSection,
    frameBox,
    boxFor,
    resize,
    teardownMotion,
    exitMicro,
    closeOverlays,
    closeDental,
    setTool,
    setLanguage,
    getLanguage,
    renderLabels,
    blankLayers,
    initialLayers,
    applyMuscleLocation,
  } = ctx;

  const captionEl = createCaptionNode();

  let currentSpec = null;
  let currentMode = document.body.hasAttribute('data-muscle-workspace') ? 'motion' : 'anatomy';
  let applying = false;
  let readyFlag = false;
  let lastError = null;
  let roleOverrides = new Map(); // partId -> { color: THREE.Color, role: string }
  let activeContextMode = 'full';
  let activeFocusSet = new Set();

  function clearRoleOverrides() {
    for (const [id] of roleOverrides) {
      const entry = entries.get(id);
      if (!entry) continue;
      for (const m of entry.meshes) {
        m.material.color.copy(entry.color);
        m.material.emissive.setHex(0);
        m.material.emissiveIntensity = 0;
      }
    }
    roleOverrides.clear();
  }

  function applyRoleAndContextMaterials() {
    if (!roleOverrides.size && activeContextMode === 'full') return;
    const state = getAtlasState();
    for (const [id, entry] of entries.entries()) {
      if (!entry.group.visible) continue;
      const override = roleOverrides.get(id);
      const isFocused = activeFocusSet.has(id) || Boolean(override);
      const isBone = entry.part.systems.includes('skeletal');

      for (const m of entry.meshes) {
        if (override) {
          m.material.color.copy(override.color);
          m.material.emissive.copy(override.color);
          m.material.emissiveIntensity = override.role === 'nerve' ? 0.24 : 0.14;
          m.material.opacity = override.role === 'bone_ref' ? 0.92 : 1.0;
          m.material.transparent = m.material.opacity < 1.0;
          m.material.depthWrite = m.material.opacity >= 0.9;
          m.material.needsUpdate = true;
        } else if (isFocused) {
          m.material.color.copy(entry.color);
          m.material.emissive.setHex(0x137c92);
          m.material.emissiveIntensity = 0.22;
          m.material.opacity = 1.0;
          m.material.transparent = false;
          m.material.depthWrite = true;
          m.material.needsUpdate = true;
        } else if (activeContextMode === 'skeleton_translucent' && isBone) {
          m.material.color.copy(entry.color);
          m.material.emissive.setHex(0);
          m.material.emissiveIntensity = 0;
          m.material.opacity = 0.26;
          m.material.transparent = true;
          m.material.depthWrite = false;
          m.material.needsUpdate = true;
        } else if (activeContextMode === 'translucent_others') {
          m.material.color.copy(entry.color);
          m.material.emissive.setHex(0);
          m.material.emissiveIntensity = 0;
          const targetOp = Math.min(m.material.opacity, 0.14);
          m.material.opacity = targetOp;
          m.material.transparent = true;
          m.material.depthWrite = false;
          m.material.needsUpdate = true;
        }
      }
      // Keep stencil caps synced with role color if clipping is active
      if (override && entry.caps?.length) {
        for (const cap of entry.caps) {
          cap.cap.material.color.copy(override.color);
        }
      }
      // Keep selection tray clean when director is driving
      if (state.selected.includes(id) && override) {
        for (const m of entry.meshes) {
          m.material.emissive.copy(override.color);
        }
      }
    }
  }

  function renderCaption(spec, parsedRoles) {
    const cap = spec?.caption;
    if (!cap) {
      captionEl.hidden = true;
      captionEl.replaceChildren();
      return;
    }

    const langKey = shortLang(spec.lang || getLanguage());
    const title = typeof cap === 'string' ? cap : cap.title || '';
    const subtitle = typeof cap === 'object' ? cap.subtitle || '' : '';
    let legend = typeof cap === 'object' && Array.isArray(cap.legend) ? cap.legend : null;

    if (!legend && parsedRoles.length > 0) {
      legend = parsedRoles.map((r) => ({
        color: r.hex,
        label: r.label || DEFAULT_ROLE_LABELS[langKey]?.[r.role] || r.role,
      }));
    }

    if (!title && !subtitle && (!legend || !legend.length)) {
      captionEl.hidden = true;
      captionEl.replaceChildren();
      return;
    }

    captionEl.replaceChildren();
    if (title) {
      const h = document.createElement('p');
      h.className = 'director-caption-title';
      h.textContent = title;
      captionEl.append(h);
    }
    if (subtitle) {
      const p = document.createElement('p');
      p.className = 'director-caption-subtitle';
      p.textContent = subtitle;
      captionEl.append(p);
    }
    if (legend && legend.length) {
      const ul = document.createElement('ul');
      ul.className = 'director-caption-legend';
      for (const item of legend) {
        const li = document.createElement('li');
        li.className = 'director-legend-item';
        const dot = document.createElement('span');
        dot.className = 'director-legend-dot';
        dot.style.background = item.color || '#137c92';
        const text = document.createElement('span');
        text.textContent = item.label || '';
        li.append(dot, text);
        ul.append(li);
      }
      captionEl.append(ul);
    }
    captionEl.hidden = false;
  }

  function parseRoleColors(roleColorsSpec) {
    const parsed = [];
    if (!roleColorsSpec || typeof roleColorsSpec !== 'object') return parsed;
    for (const [role, value] of Object.entries(roleColorsSpec)) {
      let ids = [];
      let hex = DEFAULT_ROLE_COLORS[role] || '#137c92';
      let label = null;
      if (Array.isArray(value)) {
        ids = value;
      } else if (value && typeof value === 'object') {
        ids = Array.isArray(value.ids) ? value.ids : [];
        if (typeof value.color === 'string' && value.color.trim()) hex = value.color.trim();
        if (typeof value.label === 'string' && value.label.trim()) label = value.label.trim();
      }
      const validIds = ids.filter((id) => partMap.has(id));
      if (validIds.length) {
        parsed.push({ role, ids: validIds, hex, label });
      }
    }
    return parsed;
  }

  function resolveCameraVector(cameraSpec) {
    let dir = new THREE.Vector3(...CAMERA_PRESETS.front);
    let zoom = 1.0;

    if (typeof cameraSpec === 'string') {
      const preset = CAMERA_PRESETS[cameraSpec.toLowerCase()];
      if (preset) dir.set(...preset);
    } else if (cameraSpec && typeof cameraSpec === 'object') {
      if (typeof cameraSpec.preset === 'string' && CAMERA_PRESETS[cameraSpec.preset.toLowerCase()]) {
        dir.set(...CAMERA_PRESETS[cameraSpec.preset.toLowerCase()]);
      } else if (Number.isFinite(cameraSpec.azimuth) || Number.isFinite(cameraSpec.elevation)) {
        // Azimuth 0 = front (0, -1, 0), +90 = left (+1, 0, 0), 180 = back (0, +1, 0), -90 = right (-1, 0, 0)
        const az = THREE.MathUtils.degToRad(Number(cameraSpec.azimuth || 0));
        const el = THREE.MathUtils.degToRad(THREE.MathUtils.clamp(Number(cameraSpec.elevation || 0), -85, 85));
        const cosEl = Math.cos(el);
        dir.set(Math.sin(az) * cosEl, -Math.cos(az) * cosEl, Math.sin(el));
      }
      if (Number.isFinite(cameraSpec.zoom) && cameraSpec.zoom > 0.05) {
        zoom = Number(cameraSpec.zoom);
      }
    }
    if (dir.lengthSq() < 1e-6) dir.set(0, -1, 0);
    return { direction: dir.normalize(), zoom };
  }

  function applyAnatomyCamera(cameraSpec, targetIds) {
    const box = boxFor(targetIds && targetIds.length ? targetIds : undefined);
    if (box.isEmpty()) return;
    const { direction, zoom } = resolveCameraVector(cameraSpec || 'front');
    frameBox(box, direction);
    if (Math.abs(zoom - 1.0) > 0.01) {
      const offset = camera.position.clone().sub(controls.target).divideScalar(zoom);
      camera.position.copy(controls.target).add(offset);
      controls.update();
      camera.resetZoomReference();
    }
  }

  async function switchWorkspace(targetMode, caseId = null) {
    const url = new URL(location.href);
    const currentlyMotion = document.body.hasAttribute('data-muscle-workspace');

    if (targetMode === 'motion') {
      url.searchParams.set('workspace', 'muscle-motion');
      if (caseId) url.searchParams.set('case', caseId);
      else url.searchParams.delete('case');
      history.replaceState(history.state, '', url);
      applyMuscleLocation();
      currentMode = 'motion';
      return;
    }

    if (currentlyMotion) {
      url.searchParams.delete('workspace');
      url.searchParams.delete('case');
      url.searchParams.delete('demo');
      history.replaceState(history.state, '', url);
      applyMuscleLocation();
    }
    currentMode = 'anatomy';
  }

  async function applyAnatomySpec(spec) {
    await switchWorkspace('anatomy');

    const lang = normalizeLang(spec.lang);
    if (lang && lang !== getLanguage()) setLanguage(lang);

    const cleanUi = Boolean(spec.clean_ui);
    document.body.classList.toggle('director-clean-ui', cleanUi);
    if (!cleanUi) {
      document.body.classList.add('sidebar-collapsed');
    }

    closeDental();
    closeOverlays();
    teardownMotion();
    exitMicro();
    setTool('', false);
    const inspector = document.getElementById('inspector');
    if (inspector) inspector.hidden = true;
    const sliceBar = document.getElementById('slice-bar');
    if (sliceBar) sliceBar.hidden = true;
    document.body.classList.remove('slicing');

    clearRoleOverrides();

    const parsedRoles = parseRoleColors(spec.role_colors);
    const focusIds = (Array.isArray(spec.focus_ids) ? spec.focus_ids : []).filter((id) => partMap.has(id));
    const roleIds = parsedRoles.flatMap((r) => r.ids);
    const allTargetIds = [...new Set([...focusIds, ...roleIds])];
    const hideIds = new Set((Array.isArray(spec.hide_ids) ? spec.hide_ids : []).filter((id) => partMap.has(id)));
    const contextMode = spec.context_mode || (allTargetIds.length ? 'skeleton_translucent' : 'full');

    activeContextMode = contextMode;
    activeFocusSet = new Set(allTargetIds);

    for (const r of parsedRoles) {
      const color = new THREE.Color(r.hex);
      for (const id of r.ids) {
        roleOverrides.set(id, { color, role: r.role });
      }
    }

    // Determine system layers
    const layers = blankLayers();
    if (contextMode === 'skeleton_translucent') {
      layers.skeletal = 2;
    } else if (contextMode === 'full' || contextMode === 'translucent_others') {
      layers.skeletal = 3;
    }

    // Apply show_systems
    if (Array.isArray(spec.show_systems)) {
      for (const s of spec.show_systems) {
        if (systems.has(s)) layers[s] = 3;
      }
    } else if (spec.show_systems && typeof spec.show_systems === 'object') {
      for (const [s, lvl] of Object.entries(spec.show_systems)) {
        if (systems.has(s)) layers[s] = Math.max(0, Math.min(3, Number(lvl)));
      }
    }

    // Apply hide_systems
    if (Array.isArray(spec.hide_systems)) {
      for (const s of spec.hide_systems) {
        if (systems.has(s)) layers[s] = 0;
      }
    }

    // Ensure every needed system is loaded (visible layers + systems of target structures)
    const systemsToLoad = new Set();
    for (const [k, v] of Object.entries(layers)) {
      if (v > 0) systemsToLoad.add(k);
    }
    for (const id of allTargetIds) {
      const part = partMap.get(id);
      if (part?.systems?.[0]) systemsToLoad.add(part.systems[0]);
    }
    if (systemsToLoad.size === 0) systemsToLoad.add('skeletal');

    await ensure([...systemsToLoad]);

    // Load high-resolution detail meshes for target structures
    await Promise.all(allTargetIds.map((id) => loadDetail(id).catch(() => {})));

    // Clipping plane setup
    let axis = 'z';
    let section = 0;
    if (spec.clipping && typeof spec.clipping === 'object') {
      const axisMap = { sagittal: 'x', coronal: 'y', transverse: 'z', x: 'x', y: 'y', z: 'z' };
      axis = axisMap[String(spec.clipping.axis || 'z').toLowerCase()] || 'z';
      const pos = Number(spec.clipping.position);
      if (Number.isFinite(pos)) {
        section = Math.max(0, Math.min(100, Math.round(((pos + 1) / 2) * 100)));
      }
    }
    const axisEl = document.getElementById('axis');
    const sectionEl = document.getElementById('section');
    const explodeEl = document.getElementById('explode');
    if (axisEl) axisEl.value = axis;
    if (sectionEl) sectionEl.value = String(section);
    if (explodeEl) explodeEl.value = '0';

    const nextState = {
      ...getAtlasState(),
      layers,
      joints: contextMode === 'skeleton_translucent' ? 1 : (layers.skeletal || 0),
      hidden: [...hideIds],
      added: allTargetIds.filter((id) => !hideIds.has(id)),
      selected: [],
      faded: [],
      isolate: contextMode === 'isolate' && allTargetIds.length ? allTargetIds.filter((id) => !hideIds.has(id)) : null,
      region: 'all',
      axis,
      section,
      explode: 0,
      focusSelection: false,
      micro: null,
    };
    setAtlasState(nextState);

    resize();
    applyVisibility();
    applyRoleAndContextMaterials();
    updateSection();
    applyRoleAndContextMaterials();

    const frameIds = focusIds.length ? focusIds : allTargetIds;
    applyAnatomyCamera(spec.camera || 'front', frameIds);
    renderCaption(spec, parsedRoles);
    renderLabels();
    renderer.render(scene, camera);
    await rafSettled(2);
    renderer.render(scene, camera);
  }

  async function applyMotionModeSpec(spec) {
    const lang = normalizeLang(spec.lang);
    if (lang && lang !== getLanguage()) setLanguage(lang);

    const cleanUi = Boolean(spec.clean_ui);
    document.body.classList.toggle('director-clean-ui', cleanUi);

    const motionCfg = spec.motion || {};
    const caseId = motionCfg.case_id || null;
    await switchWorkspace('motion', caseId);

    // Wait for iframe + injected __BODYVISTA_MOTION_DIRECTOR__ bridge
    const bridge = await waitFor(() => {
      const iframe = document.querySelector('#muscle-panel > iframe');
      return iframe?.contentWindow?.__BODYVISTA_MOTION_DIRECTOR__ || null;
    }, 60000, 60);

    const motionResult = await bridge.applySpec(spec);
    renderCaption(spec, []);
    await rafSettled(2);
    return motionResult;
  }

  async function applySpec(rawSpec) {
    if (!rawSpec || typeof rawSpec !== 'object') {
      throw new Error('SceneSpec must be a JSON object');
    }
    applying = true;
    readyFlag = false;
    lastError = null;
    currentSpec = rawSpec;

    try {
      const mode = rawSpec.mode === 'motion' ? 'motion' : 'anatomy';
      if (mode === 'motion') {
        const motionState = await applyMotionModeSpec(rawSpec);
        readyFlag = Boolean(motionState?.ready);
      } else {
        await applyAnatomySpec(rawSpec);
        readyFlag = true;
      }
      applying = false;
      return getState();
    } catch (error) {
      lastError = error?.message || String(error);
      readyFlag = false;
      applying = false;
      throw error;
    }
  }

  function isReady() {
    if (applying) return false;
    if (currentMode === 'motion') {
      const iframe = document.querySelector('#muscle-panel > iframe');
      const bridge = iframe?.contentWindow?.__BODYVISTA_MOTION_DIRECTOR__;
      return Boolean(bridge && bridge.isReady());
    }
    if (currentSpec) {
      return readyFlag && entries.size > 0;
    }
    return document.body.dataset.ready === 'true' && entries.size > 0;
  }

  function getState() {
    const state = getAtlasState();
    const visibleCount = [...entries.values()].filter((e) => e.group.visible).length;
    const iframe = document.querySelector('#muscle-panel > iframe');
    const motionState = currentMode === 'motion'
      ? iframe?.contentWindow?.__BODYVISTA_MOTION_DIRECTOR__?.getState?.() || null
      : null;

    return {
      mode: currentMode,
      ready: isReady(),
      applying,
      error: lastError,
      lang: getLanguage(),
      clean_ui: document.body.classList.contains('director-clean-ui'),
      loaded_count: entries.size,
      visible_count: visibleCount,
      focus_ids: [...activeFocusSet],
      context_mode: activeContextMode,
      camera: {
        position: camera.position.toArray(),
        target: controls.target.toArray(),
      },
      motion_case: motionState?.case_id || null,
      motion_phase: motionState?.phase ?? null,
      motion_state: motionState,
      spec: currentSpec,
    };
  }

  function resetDirector() {
    clearRoleOverrides();
    activeContextMode = 'full';
    activeFocusSet.clear();
    currentSpec = null;
    captionEl.hidden = true;
    document.body.classList.remove('director-clean-ui');
    resize();
  }

  const directorApi = {
    applySpec,
    getState,
    isReady,
    reset: resetDirector,
    reapplyMaterials: applyRoleAndContextMaterials,
  };

  window.__ANATOMY_DIRECTOR__ = directorApi;

  // Apply URL parameters (?clean_ui=1 and/or ?director=<base64url-json>) once initial boot settles
  const initialParams = new URLSearchParams(location.search);
  if (initialParams.get('clean_ui') === '1') {
    document.body.classList.add('director-clean-ui');
    resize();
  }
  const encodedSpec = initialParams.get('director');
  if (encodedSpec) {
    try {
      const parsed = decodeBase64UrlJson(encodedSpec);
      queueMicrotask(() => {
        applySpec(parsed).catch((err) => console.error('[Director] Failed to apply URL spec:', err));
      });
    } catch (err) {
      console.error('[Director] Invalid ?director parameter:', err);
    }
  }

  // Subscribe to local Director Bridge live stream (WebSocket primary, SSE fallback)
  let ws = null;
  let sse = null;
  let reconnectTimer = null;
  let wsFailedCount = 0;

  function handleIncomingSpec(msg) {
    if (!msg || typeof msg !== 'object') return;
    const spec = msg.type === 'direct' ? msg.spec : msg.mode ? msg : null;
    if (!spec) return;
    applySpec(spec)
      .then((state) => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: 'state', state }));
        }
      })
      .catch((err) => console.error('[Director] Live applySpec failed:', err));
  }

  function connectSSE() {
    if (sse || typeof EventSource === 'undefined') return;
    try {
      sse = new EventSource('/api/events');
      sse.onmessage = (event) => {
        try {
          handleIncomingSpec(JSON.parse(event.data));
        } catch {}
      };
      sse.onerror = () => {
        sse?.close();
        sse = null;
      };
    } catch {}
  }

  function connectLiveBridge() {
    // Only connect when served over http(s) from localhost/127.0.0.1
    if (!['127.0.0.1', 'localhost'].includes(location.hostname)) return;
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    try {
      ws = new WebSocket(`${proto}//${location.host}/ws`);
      ws.addEventListener('open', () => {
        wsFailedCount = 0;
        if (sse) {
          sse.close();
          sse = null;
        }
        ws.send(JSON.stringify({ type: 'hello', state: getState() }));
      });
      ws.addEventListener('message', (event) => {
        try {
          handleIncomingSpec(JSON.parse(event.data));
        } catch {}
      });
      ws.addEventListener('close', () => {
        ws = null;
        wsFailedCount += 1;
        if (wsFailedCount >= 2) {
          connectSSE();
        }
        clearTimeout(reconnectTimer);
        reconnectTimer = setTimeout(connectLiveBridge, Math.min(8000, 1000 * wsFailedCount));
      });
      ws.addEventListener('error', () => {
        ws?.close();
      });
    } catch {
      connectSSE();
    }
  }

  // Defer live bridge connection slightly so initial headless render isn't slowed down
  setTimeout(connectLiveBridge, 250);

  return directorApi;
}
