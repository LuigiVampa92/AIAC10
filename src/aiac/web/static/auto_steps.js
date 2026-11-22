(() => {
  const panels = [...document.querySelectorAll('[data-auto-series]')];
  let running = false;

  for (const panel of panels) {
    const start = panel.querySelector('[data-auto-start]');
    const stop = panel.querySelector('[data-auto-stop]');
    const progress = panel.querySelector('[data-auto-progress]');
    const meter = progress.querySelector('progress');
    const status = panel.querySelector('[data-auto-status]');
    const result = panel.querySelector('[data-auto-result]');
    const total = Number(panel.dataset.total);
    const snapshot = () => result.querySelector('[data-auto-table]').dataset;
    const completed = () => Number(snapshot().completed);
    let stopping = false;

    stop.addEventListener('click', () => {
      stopping = true;
      stop.disabled = true;
      status.textContent = 'Остановка после текущего шага.';
    });

    start.addEventListener('click', async () => {
      if (running || completed() >= total) return;
      running = true;
      stopping = false;
      start.disabled = true;
      stop.hidden = false;
      stop.disabled = false;
      progress.hidden = false;
      let needsReload = false;
      const resetButtons = [...document.querySelectorAll('button[data-reset]:not(:disabled)')];
      resetButtons.forEach(button => { button.disabled = true; });
      const lockGrades = disabled => {
        result.querySelectorAll('button[type="submit"]').forEach(button => {
          button.disabled = disabled;
        });
      };
      lockGrades(true);
      try {
        while (!stopping && completed() < total) {
          const expected = completed();
          status.textContent = `Выполняется шаг ${expected + 1} из ${total}…`;
          const response = await fetch(panel.dataset.autoSeries, {
            method: 'POST',
            body: new URLSearchParams({ expected, run_id: snapshot().runId }),
            credentials: 'same-origin',
          });
          if (!response.ok) {
            const { error } = await response.json();
            status.textContent = error || 'Шаг завершился с ошибкой.';
            return;
          }
          const page = new DOMParser().parseFromString(await response.text(), 'text/html');
          const table = page.querySelector('[data-auto-table]');
          if (!table || Number(table.dataset.completed) !== expected + 1) {
            status.textContent = 'Не удалось обновить таблицу. Обновите страницу перед продолжением.';
            needsReload = true;
            return;
          }
          const expanded = [...result.querySelectorAll('details')].map(details => details.open);
          result.replaceChildren(table);
          result.querySelectorAll('details').forEach((details, index) => {
            details.open = expanded[index] || false;
          });
          lockGrades(true);
          meter.value = completed();
        }
        status.textContent = completed() === total ? 'Автопрогон завершён.' : 'Автопрогон остановлен.';
      } catch {
        needsReload = true;
        status.textContent = 'Связь прервалась. Сохранённые результаты можно проверить после обновления страницы.';
      } finally {
        running = false;
        stop.hidden = true;
        progress.hidden = true;
        lockGrades(false);
        resetButtons.forEach(button => { button.disabled = false; });
        start.disabled = needsReload || completed() >= total;
        if (completed() === total) start.textContent = 'Автопрогон завершён';
        else if (completed() > 0) start.textContent = 'Продолжить автопрогон';
      }
    });
  }
})();
