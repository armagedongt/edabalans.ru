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
    let bodyIssue;
    try {
      const response = await fetch('/api/payments/robokassa/' + (fixedPage ? 'fixed-checkout' : 'manual-checkout'), {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }).catch(issue => { if (issue.name === 'TypeError') issue.noResponse = true; throw issue; });
      const result = await response.json().catch(issue => { bodyIssue = issue; if (issue.name === 'TypeError') issue.noResponse = true; return {}; });
      if (!response.ok) throw Object.assign(
        new Error(typeof result.detail === 'string' ? result.detail : 'Не удалось создать счёт. Проверьте данные и попробуйте ещё раз.'),
        {status: response.status},
      );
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
      let diagnostic = issue.status ? issue : (bodyIssue || issue);
      // The payment API also returns 422 for internal configuration failures.
      if (issue.status === 422 && [
        'Не заполнены реквизиты магазина Robokassa',
        'Не поддерживается алгоритм подписи Robokassa',
        'Не заполнена ставка налога для чека Robokassa',
        'Не настроен сертификат ResultUrl2',
        'Сертификат ResultUrl2 не содержит RSA-ключ',
        'Заказ Robokassa сформирован не полностью',
      ].includes(issue.message)) diagnostic = {status: 500};
      if (!(diagnostic.status >= 400 && diagnostic.status < 500 && ![404, 408].includes(diagnostic.status))) {
        window.EdabalansBrowserErrors?.report('checkout-start', diagnostic, {surface: 'checkout'});
      }
      error.textContent = issue.message;
      error.hidden = false;
      button.disabled = false;
      button.textContent = 'К оплате';
    }
  });
})();
