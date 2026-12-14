const assert = require('node:assert/strict');
const { test } = require('node:test');
require('../app/static/strength-energy.js');

const rules = {
  categories: {
    light: { seconds: 2.5, rest: 120, met_points: 0 },
    medium: { seconds: 3, rest: 120, met_points: 1 },
    heavy: { seconds: 3.5, rest: 150, met_points: 2 },
  },
  setup: 5, transition: 120, preparation: 60, finish: 60,
  warmup_rest: 60, warmup_weight: 0.5, warmup_work_rpe: 8,
  slowdown: { rpe8: { reps: 3, seconds: 0.5 }, rpe9: { reps: 3, seconds: 0.75 }, rpe10: { reps: 4, seconds: 1 } },
  met_base: 5, recovery_percent: 10, rounding_kcal: 5,
};
const catalog = {
  light: { energy_category: 'light', energy_unit: 'reps' },
  medium: { energy_category: 'medium', energy_unit: 'reps' },
  heavy: { energy_category: 'heavy', energy_unit: 'reps' },
  hold: { energy_category: 'light', energy_unit: 'seconds' },
  sides: { energy_category: 'heavy', energy_unit: 'per_side' },
};
const estimate = (exercises, basal, revision = rules) =>
  StrengthEnergy.estimate({ exercises }, id => catalog[id], revision, basal);

test('switches from plan to performed sets, with no silent category for legacy exercises', () => {
  assert.equal(estimate([]), null);
  const plan = { id: 'heavy', sets: [{ planReps: 8 }, { planReps: 0 }] };
  assert.deepEqual(estimate([plan], 1800), { fact: false, seconds: 153, met: 7 });
  const done = { id: 'light', sets: [{ factReps: 4 }, { planReps: 20 }] };
  assert.equal(estimate([plan, done], 1800).seconds, 135);
  assert.equal(estimate([plan, done], 1800).kcal.total, 15);
  const legacy = { id: 'legacy', sets: [{ factReps: 10 }] };
  assert.equal(estimate([done, legacy], 1800).missing[0].exercise.id, 'legacy');
});

test('uses recorded seconds, both sides, and rest following each performed nonfinal set', () => {
  const hold = { id: 'hold', sets: [{ factReps: 30, role: 'warmup', rpe: 7 }, { factReps: 20 }] };
  const sides = { id: 'sides', sets: [{ factReps: 6, role: 'warmup', rpe: 8 }, { factReps: 4 }, { planReps: 12 }] };
  const result = estimate([hold, sides], 1800);
  assert.equal(result.seconds, 591.5);
  assert.equal(result.met, 5 + 4 / 3.5);
});

test('rounds the raw sum separately from the active and recovery components', () => {
  const exercises = ['light', 'medium', 'heavy'].map((id, i) => ({ id, sets: [{ factReps: 10, rpe: 8 + i }] }));
  const result = estimate(exercises, 1650);
  assert.equal(result.seconds, 472.75);
  assert.deepEqual(result.kcal, { active: 50, recovery: 5, total: 50 });
  assert.equal(estimate(exercises, 1800).kcal.total, 55);
  assert.equal(estimate(exercises, 1800, { ...rules, recovery_percent: 15 }).kcal.total, 60);
});

test('guided workout can show calories with a plan and a basal profile', () => {
  const workout = { exercises: [{ id: 'heavy', sets: [{ planReps: 8 }] }] };
  const lookup = id => catalog[id];
  assert.equal(StrengthEnergy.estimate(workout, lookup, rules, 1800).kcal, undefined);
  assert.equal(StrengthEnergy.estimate(workout, lookup, rules, null, true).kcal, undefined);
  assert.equal(StrengthEnergy.estimate(workout, lookup, rules, 1800, true).kcal.total, 25);
});
