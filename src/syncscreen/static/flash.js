'use strict';

// Synchronization test page: turns white as soon as the station receives a flash order.
(function () {
  const TEXT = {
    en: {
      title: 'SyncScreen synchronization test',
      hint: 'Synchronization test. Keep this page full screen (double-click) on the recorded monitor. The screen turns white for a moment at each flash.',
    },
    fr: {
      title: 'SyncScreen test de synchronisation',
      hint: 'Test de synchronisation. Garde cette page en plein écran (double-clic) sur l\'écran enregistré. L\'écran devient blanc un instant à chaque flash.',
    },
  };
  // Same language choice as the control room page (same storage).
  function pickLang() {
    const saved = localStorage.getItem('syncscreen.lang');
    if (saved === 'fr' || saved === 'en') return saved;
    return (navigator.language || 'en').toLowerCase().startsWith('fr') ? 'fr' : 'en';
  }
  function applyLanguage() {
    const lang = pickLang();
    document.documentElement.lang = lang;
    document.title = TEXT[lang].title;
    document.getElementById('hint').textContent = TEXT[lang].hint;
  }

  const body = document.body;
  let timer = null;
  const source = new EventSource('/api/flash-events');
  source.addEventListener('flash', (event) => {
    const seconds = Math.max(0.1, Number(event.data) || 0.25);
    body.classList.add('on');
    clearTimeout(timer);
    timer = setTimeout(() => body.classList.remove('on'), seconds * 1000);
  });
  window.addEventListener('storage', (event) => { if (event.key === 'syncscreen.lang') applyLanguage(); });
  document.addEventListener('dblclick', () => {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(() => {});
    else document.exitFullscreen();
  });
  applyLanguage();
}());
