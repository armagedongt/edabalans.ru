(function () {
  const labels = { light: 'Лёгкое', medium: 'Среднее', heavy: 'Тяжёлое' };
  const units = { reps: 'Повторы всего', per_side: 'Повторы на сторону', seconds: 'Секунды' };
  const positive = value => Number.isFinite(Number(value)) && Number(value) > 0;
  const fmt = value => new Intl.NumberFormat('ru', { maximumFractionDigits: 2 }).format(value);

  function estimate(workout, itemById, rules, basal, includePlannedCalories = false) {
    const fact = workout.exercises.some(exercise => exercise.sets.some(set => positive(set.factReps)));
    const key = fact ? 'factReps' : 'planReps';
    const groups = workout.exercises.map(exercise => ({
      item: itemById(exercise.id), exercise,
      sets: exercise.sets.filter(set => positive(set[key])),
    })).filter(group => group.sets.length);
    if (!groups.length) return null;
    const missing = groups.filter(({ item }) => !rules.categories[item?.energy_category] || !Object.hasOwn(units, item?.energy_unit));
    if (missing.length) return { fact, missing };

    let seconds = rules.preparation + rules.finish + (groups.length - 1) * rules.transition;
    let weight = 0;
    let points = 0;
    for (const { item, sets } of groups) {
      const { seconds: tempo, rest, met_points } = rules.categories[item.energy_category];
      sets.forEach((set, index) => {
        const rpe = fact ? Number(set.rpe) : 0;
        const warmup = set.role === 'warmup' && rpe < rules.warmup_work_rpe;
        const setWeight = warmup ? rules.warmup_weight : 1;
        weight += setWeight;
        points += met_points * setWeight;
        const count = Number(set[key]);
        const slowdown = rules.slowdown['rpe' + rpe];
        const repetitions = count * (item.energy_unit === 'per_side' ? 2 : 1);
        const movement = item.energy_unit === 'seconds' ? count :
          repetitions * tempo + (slowdown ? Math.min(repetitions, slowdown.reps) * slowdown.seconds : 0);
        seconds += movement + rules.setup;
        if (index < sets.length - 1) seconds += warmup ? rules.warmup_rest : rest;
      });
    }

    const met = rules.met_base + points / weight;
    const result = { fact, seconds, met };
    if ((fact || includePlannedCalories) && positive(basal)) {
      const active = (met - 1) * basal * seconds / 86400;
      const recovery = active * rules.recovery_percent / 100;
      const round = value => Math.ceil(value / rules.rounding_kcal) * rules.rounding_kcal;
      result.kcal = { active: round(active), recovery: round(recovery), total: round(active + recovery) };
    }
    return result;
  }

  function explanation(rules) {
    const categories = Object.keys(labels).map(key => {
      const category = rules.categories[key];
      return labels[key] + ' — ' + fmt(category.seconds) + ' с на повтор, отдых ' + fmt(category.rest) + ' с';
    });
    const slowdown = Object.entries(rules.slowdown).map(([key, { reps, seconds }]) =>
      'RPE ' + key.slice(3) + ' — +' + fmt(seconds) + ' с на повтор, последних повторов: ' + fmt(reps));
    const points = Object.values(rules.categories).map(category => category.met_points);
    return [
      categories.join('. ') + '.',
      'Подготовка подхода — ' + fmt(rules.setup) + ' с. Между упражнениями — ' + fmt(rules.transition) +
        ' с. До первого и после последнего — ' + fmt(rules.preparation) + ' и ' + fmt(rules.finish) + ' с.',
      'После разминки — ' + fmt(rules.warmup_rest) + ' с. От RPE ' + rules.warmup_work_rpe + ' она учитывается как рабочий подход.',
      slowdown.join('. ') + '.',
      'Шкала MET — ' + fmt(rules.met_base + Math.min(...points)) + '–' + fmt(rules.met_base + Math.max(...points)) +
        ' в зависимости от состава тренировки. Доля обычной разминки — ' + fmt(rules.warmup_weight * 100) + '% от веса рабочего подхода.',
      'Оценка расхода на восстановление — ' + fmt(rules.recovery_percent) + '% от активных калорий занятия.',
    ];
  }

  globalThis.StrengthEnergy = { labels, units, fmt, estimate, explanation };
})();
