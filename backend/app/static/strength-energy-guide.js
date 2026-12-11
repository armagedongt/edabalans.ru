(function () {
  const content = document.querySelector('#training-energy-rules');
  async function loadRules() {
    try {
      const response = await fetch('/api/apps/strength/energy-rules', { cache: 'no-store' });
      if (!response.ok) throw new Error();
      const { rules, version } = await response.json();
      content.replaceChildren(...StrengthEnergy.explanation(rules).map(text => {
        const paragraph = document.createElement('p');
        paragraph.textContent = text;
        return paragraph;
      }));
      content.dataset.rulesVersion = version;
    } catch {
      delete content.dataset.rulesVersion;
      content.textContent = 'Правила расчёта временно недоступны.';
    }
  }
  loadRules();
  window.addEventListener('pageshow', event => { if (event.persisted) loadRules(); });
})();
