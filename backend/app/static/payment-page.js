(() => {
  'use strict';
  const form = document.getElementById('payment-form');
  const error = document.getElementById('payment-error');
  const button = form.querySelector('button[type="submit"]');
  const email = form.elements.email;
  const fixedPage = form.dataset.paymentPage;

  fetch('/api/account-auth/session', { credentials: 'same-origin' })
    .then(response => response.ok ? response.json() : null)
    .then(session => {
      if (session?.authenticated && session.email && !email.value) email.value = session.email;
    })
    .catch(() => {});

  form.addEventListener('submit', async event => {
    event.preventDefault();
    error.hidden = true;
    if (!form.checkValidity()) { form.reportValidity(); return; }
    const body = {
      payer_name: form.elements.payer_name.value,
      email: email.value,
      comment: form.elements.comment.value,
      accept_offer: form.elements.accept_offer.checked,
      data_consent: form.elements.data_consent.checked,
    };
    if (fixedPage) {
      body.payment_page = fixedPage;
    } else {
      body.amount = Number(form.elements.amount.value.replace(/\s/g, '').replace(',', '.'));
      if (!Number.isFinite(body.amount) || body.amount < 1 || body.amount > 10000000) {
        error.textContent = 'Укажите сумму от 1 до 10 000 000 рублей.';
        error.hidden = false;
        form.elements.amount.focus();
        return;
      }
    }
    button.disabled = true;
    button.textContent = 'Создаю счёт…';
    try {
      const response = await fetch('/api/payments/robokassa/' + (fixedPage ? 'fixed-checkout' : 'manual-checkout'), {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Не удалось создать счёт. Проверьте данные и попробуйте ещё раз.');
      const target = document.createElement('form');
      target.method = result.payment_form.method || 'POST';
      target.action = result.payment_form.action;
      Object.entries(result.payment_form.fields || {}).forEach(([name, value]) => {
        const input = document.createElement('input');
        input.type = 'hidden'; input.name = name; input.value = String(value); target.append(input);
      });
      document.body.append(target);
      target.submit();
    } catch (issue) {
      error.textContent = issue.message;
      error.hidden = false;
      button.disabled = false;
      button.textContent = 'Перейти к оплате';
    }
  });
})();
