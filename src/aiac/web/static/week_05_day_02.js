(() => {
  const input = document.getElementById('question');
  const result = document.getElementById('task-result');
  document.querySelectorAll('[data-example-question]').forEach(button => {
    button.addEventListener('click', () => {
      if (!input || result?.getAttribute('aria-busy') === 'true') return;
      input.value = button.dataset.exampleQuestion;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.focus();
    });
  });
})();
