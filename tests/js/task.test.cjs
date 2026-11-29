const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('src/aiac/web/static/task.js', 'utf8');

test('shared async form submits the selected action and updates results after progress', async () => {
  const ask = {
    dataset: {}, textContent: 'Задать вопрос',
    getAttribute: () => '/weeks/3/days/1/memory?dialog_action=ask',
  };
  const remember = {
    textContent: 'Запомнить в диалоге',
    getAttribute: () => '/weeks/3/days/1/memory?dialog_action=remember',
    dataset: { pending: 'Сохранение…', success: 'Текст сохранён.' },
  };
  const clear = { disabled: false };
  const progress = { hidden: true };
  const status = {};
  const revision = { id: 'lifecycle-revision', value: '1' };
  const form = {
    action: '/weeks/3/days/1/memory',
    querySelectorAll: selector => selector === 'button[type="submit"]' ? [ask, remember] : [revision],
    addEventListener: (_, callback) => { form.submit = callback; },
  };
  const result = {
    querySelectorAll: selector => selector === 'details' ? [] : [clear],
    setAttribute: (name, value) => { result[name] = value; },
    replaceChildren: (...children) => { result.children = children; },
  };
  const document = {
    querySelectorAll: () => [],
    querySelector: selector => ({
      '[data-async-task]': form,
      '[data-request-progress]': progress,
      '[data-request-status]': status,
    })[selector],
    getElementById: () => result,
  };
  const requests = [];
  const fetch = (url, options) => new Promise(resolve => {
    requests.push({ url, ...options });
    fetch.resolve = resolve;
  });
  vm.runInNewContext(source, {
    document, window: { fetch }, fetch,
    FormData: class extends FormData { constructor() { super(); } },
    DOMParser: class {
      parseFromString(html) {
        return {
          getElementById: id => id === revision.id ? { value: '2' } : { childNodes: [html] },
        };
      }
    },
  });

  const event = { submitter: remember, preventDefault() {} };
  const pending = form.submit(event);
  await form.submit(event);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/weeks/3/days/1/memory?dialog_action=remember');
  assert.equal(progress.hidden, false);
  assert.equal(result['aria-busy'], 'true');
  assert.ok(ask.disabled && remember.disabled && clear.disabled);
  assert.equal(remember.textContent, 'Сохранение…');

  fetch.resolve({ ok: true, text: async () => 'обновлённая память' });
  await pending;
  assert.deepEqual(result.children, ['обновлённая память']);
  assert.equal(revision.value, '2');
  assert.equal(status.textContent, 'Текст сохранён.');
  assert.equal(progress.hidden, true);
  assert.equal(result['aria-busy'], 'false');
  assert.ok(!ask.disabled && !remember.disabled && !clear.disabled);

  const question = form.submit({ ...event, submitter: ask });
  assert.equal(requests[1].url, '/weeks/3/days/1/memory?dialog_action=ask');
  fetch.resolve({ ok: true, text: async () => 'ответ модели' });
  await question;
  assert.deepEqual(result.children, ['ответ модели']);
});

test('order form reads the URL from the action attribute when submit buttons shadow it', async () => {
  const endpoint = '/weeks/4/days/2/lookup';
  const buttons = ['direct', 'agent'].map(value => ({
    name: 'action', value, dataset: {}, textContent: value, getAttribute: () => null,
  }));
  const form = {
    action: buttons,
    getAttribute: name => name === 'action' ? endpoint : null,
    querySelectorAll: selector => selector === 'button[type="submit"]' ? buttons : [],
    addEventListener: (_, callback) => { form.submit = callback; },
  };
  const result = {
    querySelectorAll: () => [], setAttribute() {},
    replaceChildren: (...children) => { result.children = children; },
  };
  const progress = { hidden: true };
  const status = {};
  const document = {
    querySelectorAll: () => [],
    querySelector: selector => ({
      '[data-async-task]': form,
      '[data-request-progress]': progress,
      '[data-request-status]': status,
    })[selector],
    getElementById: () => result,
  };
  const requests = [];
  const fetch = async (url, { body }) => {
    requests.push([url, ...body.entries()]);
    return { ok: true, text: async () => 'Итого 37.40 USD' };
  };
  vm.runInNewContext(source, {
    document, window: { fetch }, fetch,
    FormData: class extends FormData {
      constructor() {
        super();
        this.append('order_id', '1648');
      }
    },
    DOMParser: class {
      parseFromString(html) {
        return { getElementById: () => ({ childNodes: [html] }) };
      }
    },
  });

  for (const submitter of buttons) {
    await form.submit({ submitter, preventDefault() {} });
  }
  assert.deepEqual(requests, [
    [endpoint, ['order_id', '1648'], ['action', 'direct']],
    [endpoint, ['order_id', '1648'], ['action', 'agent']],
  ]);
  assert.deepEqual(result.children, ['Итого 37.40 USD']);
});
