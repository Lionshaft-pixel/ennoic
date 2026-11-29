const assert = require('node:assert/strict');
const test = require('node:test');
const { create, matches, localDay } = require('../static/task-state.js');

const task = (id, due_date, status = 'open', extra = {}) => ({ id, due_date, status, title: id, created_at: '2026-11-29', ...extra });
test('all five views, undated tasks, search and counters share one snapshot', async () => {
  let calls = 0;
  const store = create({ now: () => new Date(2026, 10, 29, 12), fetchTasks: async () => {
    calls++;
    return [task('today', '2026-11-29'), task('later', '2026-12-02'), task('late', '2026-11-28'),
      task('undated', null, 'open', { project: 'Work' }), task('done', '2026-11-29', 'completed')];
  }});
  await store.refresh();
  assert.deepEqual(store.counts(), { today: 1, upcoming: 1, overdue: 1, open: 4, completed: 1 });
  for (let i = 0; i < 30; i++) for (const key of ['today','upcoming','overdue','open','completed']) store.select(key);
  await store.refresh();
  assert.equal(calls, 1);
  assert.equal(store.select('open', 'WORK')[0].id, 'undated');
  assert.equal(store.counts('WORK').open, 1);
});
test('local midnight reclassifies without a request, and expiry revalidates', async () => {
  let date = new Date(2026, 10, 29, 23, 59, 59), calls = 0;
  const store = create({ now: () => date, fetchTasks: async () => { calls++; return [task('old', '2026-11-29'), task('new', '2026-11-30')]; } });
  await store.refresh();
  date = new Date(2026, 10, 30, 0, 0, 1);
  assert.equal(localDay(date), '2026-11-30');
  assert.deepEqual(store.select('today').map(t => t.id), ['new']);
  assert.deepEqual(store.select('overdue').map(t => t.id), ['old']);
  assert.equal(calls, 1);
  date = new Date(2026, 10, 30, 0, 2);
  await store.refresh(); assert.equal(calls, 2);
  date = new Date(2026, 10, 29, 23, 0);
  await store.refresh(); assert.equal(calls, 3, 'a backward clock change invalidates freshness');
});
test('mutation invalidation rejects an older pending snapshot and coalesces refreshes', async () => {
  let resolveOld, calls = 0;
  const store = create({ fetchTasks: () => {
    calls++;
    return calls === 1 ? new Promise(resolve => resolveOld = resolve) : Promise.resolve([task('new', null)]);
  }});
  const initial = store.refresh(); await Promise.resolve();
  const first = store.refresh(true), second = store.refresh(true);
  resolveOld([task('stale', null)]);
  await Promise.all([initial, first, second]);
  assert.equal(calls, 2);
  assert.deepEqual(store.select('open').map(t => t.id), ['new']);
});
test('failed refresh retains usable data; retry can recover and remove deleted descendants', async () => {
  let result = [task('parent', null), task('child', null, 'open', { parent_task_id: 'parent' })];
  const store = create({ fetchTasks: async () => { if (result instanceof Error) throw result; return result; } });
  await store.refresh(); result = new Error('offline');
  await assert.rejects(store.refresh(true), /offline/);
  assert.equal(store.select('open').length, 2);
  result = []; await store.refresh(true); assert.equal(store.counts().open, 0);
});
test('deadline predicates match backend open/completed semantics at the same calendar day', () => {
  const day = '2026-11-29';
  assert.equal(matches(task('done', day, 'completed'), 'today', day), false);
  assert.equal(matches(task('none', null), 'overdue', day), false);
  assert.equal(matches(task('today', day), 'upcoming', day), false);
});
