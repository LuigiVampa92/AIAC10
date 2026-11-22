const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('src/aiac/web/static/auto_steps.js', 'utf8');

test('autorun stops after the pending answer and resumes from the saved row', async () => {
  function control() {
    return { addEventListener(_, handler) { this.click = handler; } };
  }

  const start = control();
  const stop = control();
  const meter = { value: 0 };
  const progress = { hidden: true, querySelector: () => meter };
  const status = {};
  const result = {
    table: { dataset: { completed: '0', runId: 'current-run' } },
    querySelector() { return this.table; },
    querySelectorAll() { return []; },
    replaceChildren(table) { this.table = table; },
  };
  const panel = {
    dataset: { autoSeries: '/step', total: '2' },
    querySelector: selector => ({
      '[data-auto-start]': start,
      '[data-auto-stop]': stop,
      '[data-auto-progress]': progress,
      '[data-auto-status]': status,
      '[data-auto-result]': result,
    })[selector],
  };
  const requests = [];
  let finish;
  vm.runInNewContext(source, {
    document: { querySelectorAll: selector => selector === '[data-auto-series]' ? [panel] : [] },
    fetch: (_, { body }) => new Promise(resolve => {
      assert.equal(body.get('run_id'), 'current-run');
      requests.push(body.get('expected'));
      finish = completed => resolve({ ok: true, text: async () => completed });
    }),
    URLSearchParams,
    DOMParser: class {
      parseFromString(completed) {
        return { querySelector: () => ({ dataset: { completed, runId: 'current-run' } }) };
      }
    },
  });

  const first = start.click();
  assert.equal(progress.hidden, false);
  stop.click();
  finish('1');
  await first;
  assert.deepEqual(requests, ['0']);
  assert.equal(meter.value, 1);
  assert.equal(status.textContent, 'Автопрогон остановлен.');

  const second = start.click();
  finish('2');
  await second;
  assert.deepEqual(requests, ['0', '1']);
  assert.equal(meter.value, 2);
  assert.equal(status.textContent, 'Автопрогон завершён.');
  assert.equal(start.disabled, true);
});
