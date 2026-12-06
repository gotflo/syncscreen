'use strict';

// Full-screen live program: the screen currently shown in the video.
// One image stream and one event stream: no more, the browser shares six
// connections per address between all the tabs of the control room.
(function () {
  const TEXT = {
    en: { title: 'SyncScreen live program', alt: 'Live program output', screen: 'Screen' },
    fr: { title: 'SyncScreen programme en direct', alt: 'Programme en direct', screen: 'Écran' },
  };
  const img = document.getElementById('program');
  const who = document.getElementById('who');
  const rec = document.getElementById('rec');
  const clockEl = document.getElementById('clock');
  let state = null;

  // Same language choice as the control room page (same storage).
  function pickLang() {
    const saved = localStorage.getItem('syncscreen.lang');
    if (saved === 'fr' || saved === 'en') return saved;
    return (navigator.language || 'en').toLowerCase().startsWith('fr') ? 'fr' : 'en';
  }
  let lang = pickLang();

  function applyLanguage() {
    document.documentElement.lang = lang;
    document.title = TEXT[lang].title;
    img.alt = TEXT[lang].alt;
    render();
  }

  function label(src) {
    const station = state.stations.find((s) => s.id === src.station);
    if (!station) return src.label || '';
    return station.monitors.length > 1 ? `${station.name} · ${TEXT[lang].screen} ${src.monitor}` : station.name;
  }

  function render() {
    if (!state) return;
    const src = (state.sources || []).find((s) => s.id === state.shown);
    who.textContent = src ? label(src) : '';
    const recording = Boolean(state.session && state.session.state === 'recording');
    rec.classList.toggle('hidden', !recording);
    if (recording) {
      const s = Math.floor(state.session.duration);
      clockEl.textContent = [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60].map((v) => String(v).padStart(2, '0')).join(':');
    } else {
      clockEl.textContent = '';
    }
  }

  img.addEventListener('error', () => setTimeout(() => { img.src = `/api/control/program?width=1920&fps=15&t=${Date.now()}`; }, 1500));
  const source = new EventSource('/api/events');
  source.addEventListener('state', (event) => {
    try { state = JSON.parse(event.data); } catch (err) { return; }
    render();
  });
  window.addEventListener('storage', (event) => {
    if (event.key === 'syncscreen.lang') { lang = pickLang(); applyLanguage(); }
  });
  document.addEventListener('dblclick', () => {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
    else document.exitFullscreen();
  });
  applyLanguage();
}());
