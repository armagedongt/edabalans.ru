(function () {
  function basalValues(profile) {
    if (!profile || !['Мужчина', 'Женщина'].includes(profile.gender)) return null;
    const fields = ['weight', 'height', 'age', 'fat_percent'];
    if (fields.some(key => profile[key] === '' || profile[key] == null || !Number.isFinite(Number(profile[key])))) return null;
    const adjustment = Number(profile.basal_adjustment || 0);
    if (!Number.isFinite(adjustment)) return null;
    const bmrRaw = 10 * profile.weight + 6.25 * profile.height - 5 * profile.age + (profile.gender === 'Мужчина' ? 5 : -161);
    const fat = 1.05 - profile.fat_percent * 0.002;
    return { bmrRaw, fat, bmr: bmrRaw * fat + adjustment };
  }
  globalThis.MetabolismBasal = { basalValues };
})();
