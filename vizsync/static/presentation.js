const defaultPresentationConfig = {
  socketPath: '/ws/presentation',
  socketRequiresKey: true,
  allowNavigation: true,
  enableMetaBanners: true,
  requireAudienceAccess: false,
  enableInteractions: true,
  fullScreen: false,
};
const presentationConfig = Object.assign({}, defaultPresentationConfig, window.presentationConfig || {});
const search=new URLSearchParams(location.search);
const key=search.get('key')||'';
const session=search.get('session')||'';
const ACCESS_CODE_KEY = session ? `vizsync:aud_code:${session}` : 'vizsync:aud_code';
let audienceCode = (search.get('aud_code') || '').trim().toLowerCase();
try {
  if (!audienceCode) {
    audienceCode = (localStorage.getItem(ACCESS_CODE_KEY) || '').trim().toLowerCase();
  }
} catch (err) {
  audienceCode = audienceCode || '';
}
function persistAudienceCode(value){
  audienceCode = (value || '').trim().toLowerCase();
  try {
    if (audienceCode) {
      localStorage.setItem(ACCESS_CODE_KEY, audienceCode);
    } else {
      localStorage.removeItem(ACCESS_CODE_KEY);
    }
  } catch (err) { /* noop */ }
  const u = new URL(location.href);
  if (audienceCode) u.searchParams.set('aud_code', audienceCode);
  else u.searchParams.delete('aud_code');
  if ((u.pathname + u.search) !== (location.pathname + location.search)) {
    history.replaceState(null, '', u.pathname + u.search);
  }
}
function withSession(path){
  const u = new URL(path, location.origin);
  if (session) u.searchParams.set('session', session);
  if (audienceCode) u.searchParams.set('aud_code', audienceCode);
  return u.pathname + u.search;
}
function withKeyAndSession(path){
  const u = new URL(path, location.origin);
  if (session) u.searchParams.set('session', session);
  if (audienceCode) u.searchParams.set('aud_code', audienceCode);
  if (key) u.searchParams.set('key', key);
  return u.pathname + u.search;
}
function syncMetaBannerRow(){
  if (!metaBannerRow) return;
  const audienceVisible = audienceCodeBadge ? !audienceCodeBadge.hidden : false;
  const presenterVisible = presenterNameBadge ? !presenterNameBadge.hidden : false;
  const urlVisible = audienceUrlBadge ? !audienceUrlBadge.hidden : false;
  metaBannerRow.hidden = !(audienceVisible || presenterVisible || urlVisible);
}
async function refreshAudienceCodeBanner(){
  try {
    const res = await fetch(withKeyAndSession('/api/audience/access/config'));
    if (!res.ok) return;
    const j = await res.json();
    const enabled = !!j.enabled;
    const code = String(j.code || '');
    updateAudienceCodeBadge(enabled, code);
  } catch (err) { /* noop */ }
}
function updateAudienceCodeBadge(enabled, code){
  if (audienceCodeBadge) audienceCodeBadge.hidden = !(enabled && code);
  if (audienceCodeText) audienceCodeText.textContent = (code || '').toUpperCase();
  lastAudienceCode = enabled && code ? code : '';
  if (qrBannerPosition !== 'none') updateQrBadgeImage();
  syncMetaBannerRow();
}
async function refreshPresenterNameBanner(){
  try {
    const res = await fetch(withKeyAndSession('/api/presenter/banner'));
    if (!res.ok) return;
    const j = await res.json();
    const enabled = !!j.enabled;
    const name = String(j.presenter_name || '').trim();
    if (presenterNameBadge) presenterNameBadge.hidden = !(enabled && name);
    if (presenterNameText) presenterNameText.textContent = name;
    syncMetaBannerRow();
  } catch (err) { /* noop */ }
}
async function refreshAudienceUrlBanner(){
  try {
    const res = await fetch(withKeyAndSession('/api/presenter/join_banner'));
    if (!res.ok) return;
    const j = await res.json();
    const enabled = !!j.enabled;
    const joinUrl = location.host;
    if (audienceUrlBadge) audienceUrlBadge.hidden = !enabled;
    if (audienceUrlText) audienceUrlText.textContent = joinUrl;
    syncMetaBannerRow();
  } catch (err) { /* noop */ }
}
function buildAudienceJoinUrl(){
  const u = new URL('/audience', location.origin);
  if (session) u.searchParams.set('session', session);
  if (lastAudienceCode) u.searchParams.set('aud_code', lastAudienceCode);
  return u.toString();
}
function updateQrBadgeImage(){
  if (!audienceQrImage) return;
  const joinUrl = buildAudienceJoinUrl();
  const qrSrc = `https://api.qrserver.com/v1/create-qr-code/?size=160x160&data=${encodeURIComponent(joinUrl)}`;
  audienceQrImage.src = qrSrc;
}
function applyQrPositionClass(position){
  if (!qrBadgeWrapper) return;
  qrBadgeWrapper.classList.remove('qr-pos-top-left', 'qr-pos-top-right', 'qr-pos-bottom-left', 'qr-pos-bottom-right');
  document.body.classList.remove('qr-top-left-active', 'qr-top-right-active');
  if (position === 'top-left') {
    qrBadgeWrapper.classList.add('qr-pos-top-left');
    document.body.classList.add('qr-top-left-active');
  } else if (position === 'top-right') {
    qrBadgeWrapper.classList.add('qr-pos-top-right');
    document.body.classList.add('qr-top-right-active');
  } else if (position === 'bottom-left') {
    qrBadgeWrapper.classList.add('qr-pos-bottom-left');
  } else if (position === 'bottom-right') {
    qrBadgeWrapper.classList.add('qr-pos-bottom-right');
  }
}
async function refreshQrBanner(){
  try {
    const res = await fetch(withKeyAndSession('/api/presenter/qr_banner'));
    if (!res.ok) return;
    const j = await res.json();
    renderQrBannerState(String(j.position || 'none'));
  } catch (err) { /* noop */ }
}
function renderQrBannerState(position){
  if (!qrBadgeWrapper || !audienceQrBadge) return;
  const allowed = new Set(['top-left', 'top-right', 'bottom-left', 'bottom-right']);
  const safe = allowed.has(position) ? position : 'none';
  qrBannerPosition = safe;
  if (safe === 'none') {
    qrBadgeWrapper.hidden = true;
    document.body.classList.remove('qr-top-left-active', 'qr-top-right-active');
    audienceQrBadge.hidden = true;
    return;
  }
  applyQrPositionClass(safe);
  updateQrBadgeImage();
  audienceQrBadge.hidden = false;
  qrBadgeWrapper.hidden = false;
}
let ws=null;
function buildSocketUrl(){
  const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
  const path = presentationConfig.socketPath || '/ws/presentation';
  const url = new URL(`${protocol}://${location.host}${path}`);
  if (session) url.searchParams.set('session', session);
  if (audienceCode) url.searchParams.set('aud_code', audienceCode);
  if (presentationConfig.socketRequiresKey !== false && key) {
    url.searchParams.set('key', key);
  }
  return url.toString();
}
function connectPresentationSocket(){
  if (ws) {
    try { ws.close(); } catch (err) { /* noop */ }
  }
  ws = new WebSocket(buildSocketUrl());
  ws.onmessage = handleSocketMessage;
}
document.body.dataset.layout = 'full';
let currentSlide=null;
let currentIndex=0;
let plotlyGD=null;
let lastRelayout = null;
let lastSelectedByTrace = {};
let plotlyVisibility = [];
let annotationLayer = null;
let annotationCanvas = null;
let annotationCtx = null;
let annotationResizeObserver = null;
let currentAnnotations = { version: 1, strokes: [] };
let suppressUntil = 0;
let applyTimer = null;
let resizeListenerAttached = false;
let qrBannerPosition = 'none';
let lastAudienceCode = '';
const metaBannerRow = document.getElementById('metaBannerRow');
const audienceCodeBadge = document.getElementById('audienceCodeBadge');
const audienceCodeText = document.getElementById('audienceCodeText');
const presenterNameBadge = document.getElementById('presenterNameBadge');
const presenterNameText = document.getElementById('presenterNameText');
const audienceUrlBadge = document.getElementById('audienceUrlBadge');
const audienceUrlText = document.getElementById('audienceUrlText');
const qrBadgeWrapper = document.getElementById('qrBadgeWrapper');
const audienceQrBadge = document.getElementById('audienceQrBadge');
const audienceQrImage = document.getElementById('audienceQrImage');
function escapeHtml(text){
  if (text == null) return '';
  return text.replace(/[&<>"']/g, function(ch){
    return ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]) || ch;
  });
}
/* ---- Helpers ---- */
function normalizeIncomingRelayout(relayout){
  if(!relayout) return null;
  return relayout;
}
function sanitizeFigureLayout(layout){
  let cleaned = null;
  try {
    cleaned = JSON.parse(JSON.stringify(layout || {}));
  } catch (err) {
    cleaned = Object.assign({}, layout || {});
  }
  if (cleaned && typeof cleaned === 'object') {
    delete cleaned.width;
    delete cleaned.height;
    cleaned.autosize = true;
  }
  return cleaned;
}
function emptyAnnotations(){
  return { version: 1, strokes: [] };
}
function cloneAnnotations(source){
  if (!source || typeof source !== 'object' || !Array.isArray(source.strokes)) return emptyAnnotations();
  return {
    version: 1,
    strokes: source.strokes.map(function(st){
      const color = typeof st?.color === 'string' ? st.color : '#ef4444';
      const width = Number(st?.width) > 0 ? Number(st.width) : 3;
      const points = Array.isArray(st?.points) ? st.points.map(function(p){
        return [Number(p?.[0]) || 0, Number(p?.[1]) || 0];
      }).filter(function(p){ return p[0] >= 0 && p[0] <= 1 && p[1] >= 0 && p[1] <= 1; }) : [];
      return { color: color, width: width, points: points };
    }).filter(function(st){ return st.points.length > 0; })
  };
}
function ensureViewportResizeListener(){
  if (resizeListenerAttached || presentationConfig.fullScreen !== true) return;
  resizeListenerAttached = true;
  window.addEventListener('resize', function(){
    if (plotlyGD) {
      Plotly.Plots.resize(plotlyGD);
    }
  });
}
function applyAnnotationsFromState(statePayload){
  currentAnnotations = cloneAnnotations(statePayload?.annotations);
  renderAnnotations();
}
function ensureAnnotationLayer(){
  const chartEl = document.getElementById('chart');
  if (!chartEl) return;
  annotationLayer = chartEl.querySelector('.annotation-layer');
  annotationCanvas = annotationLayer ? annotationLayer.querySelector('canvas') : null;
  if (!annotationLayer) {
    annotationLayer = document.createElement('div');
    annotationLayer.className = 'annotation-layer';
    annotationCanvas = document.createElement('canvas');
    annotationLayer.appendChild(annotationCanvas);
    chartEl.appendChild(annotationLayer);
  }
  if (!annotationResizeObserver && window.ResizeObserver) {
    annotationResizeObserver = new ResizeObserver(function(){
      resizeAnnotationCanvas();
    });
    annotationResizeObserver.observe(chartEl);
  }
  resizeAnnotationCanvas();
}
function resizeAnnotationCanvas(){
  if (!annotationCanvas || !annotationLayer) return;
  const rect = annotationLayer.getBoundingClientRect();
  const width = Math.max(1, Math.floor(rect.width));
  const height = Math.max(1, Math.floor(rect.height));
  if (annotationCanvas.width !== width || annotationCanvas.height !== height) {
    annotationCanvas.width = width;
    annotationCanvas.height = height;
  }
  annotationCtx = annotationCanvas.getContext('2d');
  renderAnnotations();
}
function drawAnnotationStroke(stroke){
  if (!annotationCtx || !stroke || !Array.isArray(stroke.points) || !stroke.points.length) return;
  const width = annotationCanvas.width || 1;
  const height = annotationCanvas.height || 1;
  annotationCtx.save();
  annotationCtx.strokeStyle = stroke.color || '#ef4444';
  annotationCtx.lineWidth = Number(stroke.width) > 0 ? Number(stroke.width) : 3;
  annotationCtx.lineJoin = 'round';
  annotationCtx.lineCap = 'round';
  const p0 = stroke.points[0];
  annotationCtx.beginPath();
  annotationCtx.moveTo(p0[0] * width, p0[1] * height);
  for (let i = 1; i < stroke.points.length; i++) {
    const p = stroke.points[i];
    annotationCtx.lineTo(p[0] * width, p[1] * height);
  }
  if (stroke.points.length === 1) {
    annotationCtx.lineTo((p0[0] * width) + 0.1, (p0[1] * height) + 0.1);
  }
  annotationCtx.stroke();
  annotationCtx.restore();
}
function renderAnnotations(){
  if (!annotationCanvas || !annotationCtx) return;
  annotationCtx.clearRect(0, 0, annotationCanvas.width, annotationCanvas.height);
  const strokes = currentAnnotations?.strokes || [];
  strokes.forEach(drawAnnotationStroke);
}
function applyPlotlyControls(gd, controls){
  if (!gd || !controls) return;
  const relayout = {};
  if (Array.isArray(controls.updatemenus)) {
    controls.updatemenus.forEach(function(menu, idx){
      if (menu && typeof menu.active === 'number') {
        relayout[`updatemenus[${idx}].active`] = menu.active;
        triggerMenuButton(gd, idx, menu.active);
      }
    });
  }
  if (Array.isArray(controls.sliders)) {
    controls.sliders.forEach(function(slider, idx){
      if (slider && typeof slider.active === 'number') {
        relayout[`sliders[${idx}].active`] = slider.active;
        triggerSliderStep(gd, idx, slider.active);
      }
    });
  }
  if (Object.keys(relayout).length) {
    Plotly.relayout(gd, relayout);
  }
}
function runPlotlyCommand(gd, method, args){
  const cmd = (method || 'update').toLowerCase();
  const callArgs = Array.isArray(args) ? args : [];
  try {
    if (cmd === 'restyle') {
      Plotly.restyle(gd, callArgs[0] || {}, callArgs[1]);
    } else if (cmd === 'relayout') {
      Plotly.relayout(gd, callArgs[0] || {}, callArgs[1]);
    } else if (cmd === 'animate') {
      Plotly.animate(gd, callArgs[0] || null, callArgs[1] || {});
    } else {
      Plotly.update(gd, callArgs[0] || {}, callArgs[1] || {}, callArgs[2]);
    }
  } catch (err) { /* noop */ }
}
function triggerMenuButton(gd, menuIndex, activeIndex){
  const menu = (gd._fullLayout?.updatemenus || [])[menuIndex];
  const button = menu?.buttons?.[activeIndex];
  if (!button) return;
  runPlotlyCommand(gd, button.method, button.args);
  if (button.args2) runPlotlyCommand(gd, button.method, button.args2);
}
function triggerSliderStep(gd, sliderIndex, activeIndex){
  const slider = (gd._fullLayout?.sliders || [])[sliderIndex];
  const step = slider?.steps?.[activeIndex];
  if (!step) return;
  runPlotlyCommand(gd, step.method, step.args);
  if (step.args2) runPlotlyCommand(gd, step.method, step.args2);
}
function captureAxisRangesFromGD(gd){
  const layout = gd?.layout || {};
  const ranges = {};
  Object.keys(layout).forEach(function(key){
    if (!/^([xy]axis)([0-9]+)?$/i.test(key)) return;
    const axis = layout[key];
    if (axis && Array.isArray(axis.range)) {
      ranges[`${key}.range[0]`] = axis.range[0];
      ranges[`${key}.range[1]`] = axis.range[1];
    }
  });
  return ranges;
}
function normalizeVisibility(value){
  if (value === 'legendonly') return 'legendonly';
  if (value === false) return false;
  return true;
}
function suppressEventsFor(ms){
  suppressUntil = Date.now() + ms;
}
function eventsSuppressed(){
  return Date.now() < suppressUntil;
}
function capturePlotlyControls(gd){
  const layout = gd?.layout || {};
  const controls = {};
  if (Array.isArray(layout.updatemenus) && layout.updatemenus.length) {
    controls.updatemenus = layout.updatemenus.map(menu => ({
      active: typeof menu?.active === 'number' ? menu.active : null
    }));
  }
  if (Array.isArray(layout.sliders) && layout.sliders.length) {
    controls.sliders = layout.sliders.map(slider => ({
      active: typeof slider?.active === 'number' ? slider.active : null
    }));
  }
  if (controls.updatemenus || controls.sliders) return controls;
  return null;
}
function collectStateForCurrent(){
  if (!currentSlide || currentSlide.kind === 'title' || currentSlide.kind === 'section') {
    return {};
  }
  if (currentSlide.kind !== 'plotly' || !plotlyGD) {
    const out = {};
    if (currentAnnotations?.strokes?.length) out.annotations = cloneAnnotations(currentAnnotations);
    return out;
  }
  const state = {};
  const relayout = (lastRelayout && Object.keys(lastRelayout).length)
    ? Object.assign({}, lastRelayout)
    : captureAxisRangesFromGD(plotlyGD);
  if (Object.keys(relayout).length) state.relayout = relayout;
  const sel = {};
  Object.keys(lastSelectedByTrace).forEach(function(k){ sel[k] = lastSelectedByTrace[k]; });
  if (Object.keys(sel).length) state.selectedpoints = sel;
  if (Array.isArray(plotlyVisibility) && plotlyVisibility.length) {
    state.restyle = { visible: plotlyVisibility.slice() };
  }
  const controls = capturePlotlyControls(plotlyGD);
  if (controls) state.controls = controls;
  if (currentAnnotations?.strokes?.length) state.annotations = cloneAnnotations(currentAnnotations);
  return state;
}
function queuePresentationApply(){
  if (eventsSuppressed()) return;
  if (!currentSlide || !currentSlide.id) return;
  const slideId = currentSlide.id;
  const state = collectStateForCurrent();
  if (applyTimer) clearTimeout(applyTimer);
  applyTimer = window.setTimeout(async function(){
    applyTimer = null;
    if (!currentSlide || currentSlide.id !== slideId) return;
    try {
      await fetch(withKeyAndSession('/api/presenter/apply'), {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ slide_id: slideId, state: state })
      });
    } catch (err) { /* noop */ }
  }, 120);
}

async function loadCurrent(){
  const j=await (await fetch(withKeyAndSession('/api/slide/current'))).json();
  currentIndex=j.index;
  currentSlide=j.slide;
  updateMeta(currentSlide);
  renderSlide(currentSlide, j.presentation_state);
}
async function loadSlide(idx){
  currentIndex=idx;
  const slide=await (await fetch(withKeyAndSession('/api/slide/'+idx))).json();
  currentSlide=slide;
  updateMeta(slide);
  renderSlide(slide);
}

function updateMeta(slide){
  const titleEl=document.getElementById('titleText');
  const subtitleEl=document.getElementById('subtitleText');
  const contextEl=document.getElementById('contextPanel');
  titleEl.textContent = slide ? `${currentIndex+1}. ${slide.title}` : '';
  if (slide?.subtitle) {
    subtitleEl.textContent = slide.subtitle;
    subtitleEl.style.display = '';
  } else {
    subtitleEl.textContent = '';
    subtitleEl.style.display = 'none';
  }
  if (slide?.context_html) {
    contextEl.innerHTML = slide.context_html;
    contextEl.style.display = '';
  } else {
    contextEl.innerHTML = '';
    contextEl.style.display = 'none';
  }
  const layout = slide?.layout || (slide?.context_html ? 'side-context' : 'full');
  document.body.dataset.layout = layout;
}
function isNarrativeSlide(slide){
  return !!(slide && (slide.kind === 'title' || slide.kind === 'section' || slide.layout === 'title-only' || slide.layout === 'section-only'));
}
function renderNarrativeSlide(slide){
  const el = document.getElementById('chart');
  const title = escapeHtml(slide?.title || 'Slide');
  const subtitle = escapeHtml(slide?.subtitle || '');
  const author = escapeHtml(slide?.payload?.author || '');
  const isSection = slide?.kind === 'section' || slide?.layout === 'section-only';
  const variantClass = isSection ? 'narrative-section' : 'narrative-title';
  el.innerHTML = `
    <div class="title-only ${variantClass}">
      <h2>${title}</h2>
      ${subtitle ? `<p>${subtitle}</p>` : ''}
      ${author ? `<p class="muted" style="margin-top:.6rem;">By ${author}</p>` : ''}
    </div>
  `;
}

function renderSlide(slide, appliedState){
  const el=document.getElementById('chart');
  el.innerHTML='';
  if (el) {
    el.classList.toggle('non-interactive', presentationConfig.enableInteractions === false);
  }
  plotlyGD=null;
  lastRelayout = null;
  lastSelectedByTrace = {};
  plotlyVisibility = [];
  currentAnnotations = emptyAnnotations();

  if(!slide) return;

  if (isNarrativeSlide(slide)) {
    renderNarrativeSlide(slide);
    return;
  }

  if(slide.kind==='plotly'){
    const fig=slide.payload.figure;
    const overrideFig = appliedState?.figure;
    const plotData = overrideFig?.data || appliedState?.data || fig.data;
    const plotLayout = sanitizeFigureLayout(overrideFig?.layout || fig.layout);
    if (presentationConfig.fullScreen) {
      plotLayout.width = window.innerWidth;
      plotLayout.height = window.innerHeight;
    }
    const plotConfig = Object.assign({responsive:true,displayModeBar:false}, overrideFig?.config || {});
    if (presentationConfig.enableInteractions === false) {
      plotConfig.staticPlot = true;
      plotConfig.scrollZoom = false;
      plotConfig.editable = false;
      plotConfig.doubleClick = false;
      plotConfig.displaylogo = false;
    }
    Plotly.newPlot(el, plotData, plotLayout, plotConfig).then(gd=>{
      if (overrideFig?.frames?.length) {
        Plotly.addFrames(gd, overrideFig.frames);
      }
      plotlyGD=gd;
      plotlyVisibility = (gd.data || []).map(function(tr){ return normalizeVisibility(tr.visible); });
      if (presentationConfig.fullScreen) {
        Plotly.Plots.resize(gd);
        ensureViewportResizeListener();
      }
      function refreshVisibilityFromGD(){
        plotlyVisibility = (gd.data || []).map(function(tr){ return normalizeVisibility(tr.visible); });
      }

      suppressEventsFor(300);
      if(appliedState && appliedState.relayout){
        const norm = normalizeIncomingRelayout(appliedState.relayout);
        if (norm) Plotly.relayout(gd, norm);
      }

      if (appliedState && appliedState.restyle && Array.isArray(appliedState.restyle.visible)) {
        const vis = appliedState.restyle.visible;
        for (let i=0; i<vis.length; i++) {
          Plotly.restyle(gd, {visible: vis[i]}, [i]);
        }
      }

      if (appliedState && appliedState.selectedpoints) {
        const sel = appliedState.selectedpoints;
        const traceCount = (gd.data || []).length;
        for (let i=0; i<traceCount; i++) {
          const arr = Object.prototype.hasOwnProperty.call(sel, i) ? sel[i] : null;
          Plotly.restyle(gd, {selectedpoints: [arr]}, [i]);
        }
      }
      if (appliedState && appliedState.controls) {
        applyPlotlyControls(gd, appliedState.controls);
      }
      applyAnnotationsFromState(appliedState);
      ensureAnnotationLayer();

      if (presentationConfig.enableInteractions !== false) {
        function buildSelectionFromPoints(points){
          const grouped = {};
          if (Array.isArray(points)) {
            points.forEach(function(p){
              const curve = p.curveNumber;
              if (!grouped[curve]) grouped[curve] = [];
              grouped[curve].push(p.pointIndex);
            });
          }
          return grouped;
        }
        gd.on('plotly_relayout', function(ev){
          lastRelayout = captureAxisRangesFromGD(gd);
          if (!eventsSuppressed() && ev && !Object.prototype.hasOwnProperty.call(ev, 'autosize')) queuePresentationApply();
        });
        gd.on('plotly_doubleclick', function(){
          lastRelayout = captureAxisRangesFromGD(gd);
          if (!eventsSuppressed()) queuePresentationApply();
        });
        gd.on('plotly_selected', function(ev){
          lastSelectedByTrace = buildSelectionFromPoints(ev?.points);
          if (!eventsSuppressed()) queuePresentationApply();
        });
        gd.on('plotly_deselect', function(){
          lastSelectedByTrace = {};
          if (!eventsSuppressed()) queuePresentationApply();
        });
        gd.on('plotly_restyle', function(){
          refreshVisibilityFromGD();
          if (!eventsSuppressed()) queuePresentationApply();
        });
      } else {
        gd.style.pointerEvents = 'none';
      }
      gd.on('plotly_sliderchange', function(){
        if (!eventsSuppressed()) queuePresentationApply();
      });
      gd.on('plotly_buttonclicked', function(){
        if (!eventsSuppressed()) queuePresentationApply();
      });
    });

  }else if(slide.kind==='d3'){
    const payload = slide.payload || {};
    const data = payload.data || [];
    const meta = payload.meta || {};
    const filterDefault = typeof meta.filter_default === 'number' ? meta.filter_default : 0;
    const width=el.clientWidth, height=el.clientHeight;
    const margin={top:50,right:40,bottom:50,left:60};
    const innerW=width-margin.left-margin.right;
    const innerH=height-margin.top-margin.bottom;
    const svg=d3.select(el).append('svg').attr('width',width).attr('height',height);
    const g=svg.append('g').attr('transform',`translate(${margin.left},${margin.top})`);

    const defaultX=d3.scaleLinear().domain(d3.extent(data,d=>d.x)).nice().range([0,innerW]);
    const defaultY=d3.scaleLinear().domain(d3.extent(data,d=>d.y)).nice().range([innerH,0]);
    const x=defaultX.copy(), y=defaultY.copy();

    if (appliedState && appliedState.d3 && appliedState.d3.x_domain && appliedState.d3.y_domain) {
      x.domain(appliedState.d3.x_domain);
      y.domain(appliedState.d3.y_domain);
    }

    g.append('g').attr('transform',`translate(0,${innerH})`).call(d3.axisBottom(x)).selectAll('text').attr('fill','#ddd');
    g.append('g').call(d3.axisLeft(y)).selectAll('text').attr('fill','#ddd');

    g.append('text').attr('x', innerW/2).attr('y', innerH+35).attr('fill','#ddd').attr('text-anchor','middle').text(meta.x_label || 'X');
    g.append('text').attr('transform','rotate(-90)').attr('x', -innerH/2).attr('y', -45).attr('fill','#ddd').attr('text-anchor','middle').text(meta.y_label || 'Y');

    const riskColors = meta.risk_colors || null;
    let riskDomain = riskColors ? Object.keys(riskColors) : Array.from(new Set(data.map(d=>d.risk))).filter(Boolean);
    if (!riskDomain.length) riskDomain = ['cohort'];
    const riskRange = riskColors ? riskDomain.map(k => riskColors[k]) : ['#5ad','#ff7f50','#fed766'];
    const colorScale = d3.scaleOrdinal().domain(riskDomain).range(riskRange);

    const pts=g.selectAll('circle').data(data).enter().append('circle')
      .attr('cx',d=>x(d.x)).attr('cy',d=>y(d.y)).attr('r',4).attr('fill',d=>colorScale(d.risk || riskDomain[0]));

    const threshold = appliedState && appliedState.filter ? (+appliedState.filter.xmin || filterDefault) : filterDefault;
    pts.attr('visibility', d=>d.x>=threshold?'visible':'hidden');

    const legend = svg.append('g').attr('transform',`translate(${width - margin.right - 120},${margin.top})`);
    riskDomain.forEach(function(label, idx){
      const row = legend.append('g').attr('transform',`translate(0,${idx*18})`);
      row.append('rect').attr('width',12).attr('height',12).attr('fill',colorScale(label)).attr('stroke','#000');
      row.append('text').attr('x',18).attr('y',10).attr('fill','#ddd').text(label);
    });
    applyAnnotationsFromState(appliedState);
    ensureAnnotationLayer();
  }
}

/* ---- WebSocket ---- */
async function handleSocketMessage(ev){
  const msg=JSON.parse(ev.data);
  if(msg.type==='slide_change'){
    await loadSlide(msg.index);
  }else if(msg.type==='audience_access_update'){
    updateAudienceCodeBadge(!!msg.enabled, String(msg.code || ''));
  }else if(msg.type==='presenter_banner_update'){
    const enabled = msg.enabled !== false;
    const name = String(msg.presenter_name || '').trim();
    if (presenterNameBadge) presenterNameBadge.hidden = !(enabled && name);
    if (presenterNameText) presenterNameText.textContent = name;
    syncMetaBannerRow();
  }else if(msg.type==='audience_url_banner_update'){
    const enabled = msg.enabled !== false;
    if (audienceUrlBadge) audienceUrlBadge.hidden = !enabled;
    if (audienceUrlText) {
      audienceUrlText.textContent = location.host;
    }
    syncMetaBannerRow();
  }else if(msg.type==='qr_banner_update'){
    renderQrBannerState(String(msg.position || 'none'));
  }else if(msg.type==='presentation_terminated'){
    location.href = '/';
  }else if(msg.type==='state_update'){
    if(!currentSlide || currentSlide.id!==msg.slide_id){
      await loadCurrent();
    }

    // Reset to default if requested (Base5 behavior)
    if (msg.reset || msg.state == null) {
      const j = await (await fetch(withKeyAndSession('/api/slide/current'))).json();
      currentIndex = j.index;
      currentSlide = j.slide;
      updateMeta(currentSlide);
      renderSlide(currentSlide); // default
      return;
    }

    if (msg.state && (msg.state.figure || msg.state.data)) {
      suppressEventsFor(250);
      renderSlide(currentSlide, msg.state);
      return;
    }

    // Apply accepted Plotly states beyond zoom
    if(currentSlide.kind==='plotly' && plotlyGD){
      suppressEventsFor(250);
      if (msg.state.relayout) {
        const norm = normalizeIncomingRelayout(msg.state.relayout);
        if (norm) Plotly.relayout(plotlyGD, norm);
      }
      if (msg.state.restyle && Array.isArray(msg.state.restyle.visible)) {
        const vis = msg.state.restyle.visible;
        for (let i=0; i<vis.length; i++) Plotly.restyle(plotlyGD, {visible: vis[i]}, [i]);
      }
      if (msg.state.selectedpoints) {
        const sel = msg.state.selectedpoints;
        const traceCount = (plotlyGD.data || []).length;
        for (let i=0; i<traceCount; i++) {
          const arr = Object.prototype.hasOwnProperty.call(sel, i) ? sel[i] : null;
          Plotly.restyle(plotlyGD, {selectedpoints: [arr]}, [i]);
        }
      }
      if (msg.state.controls) {
        applyPlotlyControls(plotlyGD, msg.state.controls);
      }
      applyAnnotationsFromState(msg.state);

    } else {
      // default handling for Altair/D3
      renderSlide(currentSlide, msg.state);
    }
  }
}

async function ensureAudienceAccessIfNeeded(){
  if (!presentationConfig.requireAudienceAccess) return true;
  let attempts = 0;
  while (attempts < 3) {
    attempts += 1;
    try {
      const res = await fetch(withSession('/api/audience/access/status'));
      if (res.ok) {
        const status = await res.json();
        if (!status.enabled || status.authorized) return true;
      }
    } catch (err) { /* noop */ }
    const entered = window.prompt('Enter the 5-letter entry code to join this presentation:', '');
    if (!entered) return false;
    persistAudienceCode(entered.replace(/[^a-z]/gi, '').slice(0, 5).toLowerCase());
  }
  return false;
}

function showAudienceAccessError(){
  const stage = document.getElementById('stage');
  if (stage) {
    stage.innerHTML = '<div style="text-align:center; padding:2rem;"><p style=\"font-size:1.1rem;\">Audience access is required to view this presentation.</p></div>';
  }
}

async function initializePresentationView(){
  const allowed = await ensureAudienceAccessIfNeeded();
  if (!allowed) {
    showAudienceAccessError();
    return;
  }
  connectPresentationSocket();
  await loadCurrent();
  if (presentationConfig.enableMetaBanners !== false) {
    refreshAudienceCodeBanner();
    refreshPresenterNameBanner();
    refreshAudienceUrlBanner();
  } else if (metaBannerRow) {
    metaBannerRow.hidden = true;
  }
  refreshQrBanner();
}

initializePresentationView();

function navKeyTargetIsInput(node){
  if (!node) return false;
  if (node.isContentEditable) return true;
  const tag = (node.tagName || '').toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
}
async function stepPresentation(delta){
  if (!delta) return;
  const endpoint = delta > 0 ? '/api/slide/current/next' : '/api/slide/current/prev';
  try {
    await fetch(withKeyAndSession(endpoint), { method: 'POST' });
  } catch (err) { /* noop */ }
}
const NEXT_NAV_KEYS = new Set(['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'Spacebar']);
const PREV_NAV_KEYS = new Set(['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace']);
if (presentationConfig.allowNavigation !== false) {
  document.addEventListener('keydown', function(ev){
    if (navKeyTargetIsInput(ev.target)) return;
    const key = ev.key;
    if (NEXT_NAV_KEYS.has(key)) {
      ev.preventDefault();
      stepPresentation(1);
    } else if (PREV_NAV_KEYS.has(key)) {
      ev.preventDefault();
      stepPresentation(-1);
    }
  });
}
