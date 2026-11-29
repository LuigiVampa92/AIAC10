(() => {
  const form = document.querySelector('[data-async-task]');
  if (!form || !window.fetch) return;

  const buttons = Array.from(form.querySelectorAll('button[type="submit"]'));
  const progress = document.querySelector('[data-request-progress]');
  const status = document.querySelector('[data-request-status]');
  const result = document.getElementById('task-result');
  let pending = false;

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (pending) return;
    const button = event.submitter || buttons[0];
    const buttonLabel = button.textContent;
    const body = new FormData(form);
    if (button.name) body.append(button.name, button.value);
    const controls = [
      ...buttons,
      ...result.querySelectorAll('button:not(:disabled)'),
      ...document.querySelectorAll('button[data-reset]:not(:disabled)'),
    ];
    pending = true;
    controls.forEach(control => { control.disabled = true; });
    button.textContent = button.dataset.pending || 'Ожидание ответа…';
    progress.hidden = false;
    result.setAttribute('aria-busy', 'true');
    status.textContent = 'Запрос отправляется. Можно продолжать просматривать страницу.';

    try {
      const endpoint = button.getAttribute('formaction') || form.getAttribute('action');
      const response = await fetch(endpoint, {
        method: 'POST',
        body,
        headers: { Accept: 'text/html' },
        credentials: 'same-origin',
      });
      const html = await response.text();
      const page = new DOMParser().parseFromString(html, 'text/html');
      const updated = page.getElementById('task-result');
      if (!updated) {
        status.textContent = response.status === 422
          ? 'Проверьте заполнение формы и длину текста.'
          : 'Сервер не вернул результат. Повторная отправка автоматически не выполняется.';
        return;
      }
      const expanded = Array.from(result.querySelectorAll('details')).map(panel => panel.open);
      result.replaceChildren(...Array.from(updated.childNodes));
      form.querySelectorAll('input[data-task-sync]').forEach(input => {
        const next = page.getElementById(input.id);
        if (next) input.value = next.value;
      });
      result.querySelectorAll('details').forEach((panel, index) => {
        panel.open = expanded[index] || false;
      });
      status.textContent = response.ok
        ? button.dataset.success || 'Ответ получен.'
        : 'Запрос завершился с ошибкой. Подробности ниже.';
    } catch {
      status.textContent = 'Связь с сервером прервалась. Результат запроса неизвестен. Автоматического повтора не будет; проверьте соединение перед новой отправкой.';
    } finally {
      pending = false;
      controls.forEach(control => { control.disabled = false; });
      button.textContent = buttonLabel;
      progress.hidden = true;
      result.setAttribute('aria-busy', 'false');
    }
  });
})();
