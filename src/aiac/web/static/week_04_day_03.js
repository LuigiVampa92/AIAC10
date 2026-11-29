(() => {
  const status = document.getElementById('task-result');
  const error = document.getElementById('day-18-refresh-error');

  async function refresh() {
    try {
      if (status.getAttribute('aria-busy') === 'true') return;
      const previous = status.firstElementChild;
      const response = await fetch(location.href, { cache: 'no-store' });
      if (!response.ok) throw new Error('Status request failed');
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const updated = page.getElementById(status.id);
      if (!updated) throw new Error('Status is missing');
      if (status.getAttribute('aria-busy') === 'true' || status.firstElementChild !== previous) {
        return;
      }
      status.replaceChildren(...updated.childNodes);
      error.hidden = true;
    } catch {
      error.hidden = false;
    } finally {
      setTimeout(refresh, 2000);
    }
  }

  setTimeout(refresh, 2000);
})();
