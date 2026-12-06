(() => {
  const preferenceKey = 'western-permit-appearance-v1';
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  const manualChoices = ['light', 'dark'];
  let appearance = 'system';

  try {
    const saved = window.localStorage.getItem(preferenceKey);
    if (manualChoices.includes(saved)) appearance = saved;
  } catch {
    // The selector still works if storage is unavailable.
  }

  function applyAppearance() {
    document.documentElement.dataset.appearance = appearance === 'system'
      ? (system.matches ? 'dark' : 'light') : appearance;
  }

  applyAppearance();
  system.addEventListener('change', () => {
    if (appearance === 'system') applyAppearance();
  });

  function connectAppearanceControl() {
    const control = document.getElementById('appearance');
    if (!control) return;
    control.value = appearance;
    control.addEventListener('change', () => {
      appearance = manualChoices.includes(control.value) ? control.value : 'system';
      applyAppearance();
      try {
        window.localStorage.setItem(preferenceKey, appearance);
      } catch {
        // The current page and its permit details still use the choice.
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', connectAppearanceControl, {once: true});
  } else {
    connectAppearanceControl();
  }
})();
