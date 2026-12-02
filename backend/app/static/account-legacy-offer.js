(function () {
  'use strict';
  function esc(value) { return String(value || '').replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function money(value) { return Number(value).toLocaleString('ru-RU') + ' ₽'; }
  window.EdabalansLegacyOffer = function (root, data, host) {
    if (data.state !== 'ready' || !data.legacy_portal || !data.legacy_portal.available) return;
    var pendingConsent = Boolean(data.legal && data.legal.required);
    if (pendingConsent && !data.legacy_portal.confirmed_upgrade) return;
    var holder = root.querySelector('[data-legacy-offer]');
    if (!holder) return;
    var timer;
    function request(path, body) {
      return fetch(host + path, {method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(body || {})}).then(function (response) {
        return response.json().then(function (payload) { if (!response.ok) throw Error(typeof payload.detail === 'string' ? payload.detail : 'Не удалось обновить предложение'); return payload; });
      });
    }
    function load() {
      if (!holder.isConnected) return;
      return request('/api/account/legacy-offer/show').then(render).catch(function () { holder.hidden = true; });
    }
    function bindPayment(button, status, selected) {
      button.onclick = function () {
        if (button.disabled) return;
        var card = selected();
        button.disabled = true; status.textContent = 'Готовлю оплату…';
        request('/api/payments/robokassa/account-offers/checkout', {offer_code:card.code,expected_price:card.price}).then(function (result) {
          if (Number(result.amount) !== Number(card.price)) { status.textContent = 'Цена изменилась. Проверьте новое предложение.'; load(); return; }
          var form = document.createElement('form'); form.method = result.payment_form.method || 'POST'; form.action = result.payment_form.action;
          Object.keys(result.payment_form.fields).forEach(function (name) { var input = document.createElement('input'); input.type='hidden'; input.name=name; input.value=String(result.payment_form.fields[name]); form.appendChild(input); });
          document.body.appendChild(form); form.submit();
        }).catch(function (error) { status.textContent = error.message; button.disabled = false; if (error.message.indexOf('Цена изменилась') >= 0) load(); });
      };
    }
    function renderConfirmed(payload) {
      var offers = new Map(payload.offers.map(function (card) { return [card.code, card]; }));
      var cards = payload.offers.filter(function (card) { return !card.discussion_variant; });
      var hasAddon = cards.some(function (card) { return offers.has(card.code + ':discussion'); });
      holder.hidden = false;
      holder.className = 'legacy-upgrade account-card';
      holder.innerHTML = '<h2>Дополнения к вашему Мастер-классу</h2>' +
        (pendingConsent ? '<p>Чтобы перейти к оплате, подтвердите документы выше.</p>' : '') +
        (hasAddon ? '<label class="legacy-upgrade-consent"><input type="checkbox" data-discussion-addon>Добавить «Вопросы и ответы» на 30 дней за ' + money(payload.discussion_addon) + '</label>' : '') +
        '<div class="legacy-upgrade-options">' + cards.map(function (card, index) {
          return '<article class="account-card"><h3>' + esc(card.title) + '</h3><ul>' +
            card.details.map(function (item) { return '<li>' + esc(item.name) + '</li>'; }).join('') +
            '</ul><button class="account-open purchase" data-confirmed-buy="' + index + '"' + (pendingConsent ? ' disabled' : '') + '></button></article>';
        }).join('') + '</div><p>Оплата подтверждает принятие <a href="/legal/offer" target="_blank" rel="noopener">публичной оферты</a>.</p><p data-legacy-status role="status"></p>';
      var addon = holder.querySelector('[data-discussion-addon]');
      var status = holder.querySelector('[data-legacy-status]');
      var buttons = Array.from(holder.querySelectorAll('[data-confirmed-buy]'));
      function selected(card) {
        return (addon && addon.checked && offers.get(card.code + ':discussion')) || card;
      }
      function updatePrices() {
        buttons.forEach(function (button, index) {
          button.textContent = 'Купить за ' + money(selected(cards[index]).price);
        });
      }
      if (addon) addon.onchange = updatePrices;
      buttons.forEach(function (button, index) {
        bindPayment(button, status, function () { return selected(cards[index]); });
      });
      updatePrices();
    }
    function render(payload) {
      if (!holder.isConnected) return;
      clearInterval(timer);
      if (!payload.available) { holder.hidden = true; return; }
      if (payload.confirmed_upgrade) { renderConfirmed(payload); return; }
      var card = payload.offers[0], discount = payload.stage !== 'standard', offset = Date.parse(payload.server_now) - Date.now();
      holder.hidden = false;
      holder.className = 'legacy-upgrade account-card' + (payload.stage === 'first' ? ' legacy-upgrade-first' : '');
      holder.innerHTML = '<h2>Получите полный обновляемый пакет</h2><div class="legacy-upgrade-columns"><div><h3>У вас сейчас</h3><ul>' + payload.current.map(function (item) { return '<li>✓ <strong class="legacy-upgrade-product">' + esc(item.name) + '</strong>' + (item.edition === 'non_updating' ? ' — необновляемый доступ' : ' — обновляемый доступ') + '</li>'; }).join('') + '</ul></div><div><h3>После перехода</h3><ul>' + card.details.map(function (item) { return '<li>✓ <strong class="legacy-upgrade-product">' + esc(item.name) + '</strong>' + ' — обновляемый доступ</li>'; }).join('') + '<li>✓ Приложения внутри программ (DQS, калькулятор метаболизма и калькулятор рецептов)</li><li>✓ Новые материалы и дальнейшие обновления</li></ul></div></div><p class="legacy-upgrade-price">' + '<strong>Всего за ' + money(card.price) + '</strong>' + (discount ? ' <span>(обычная цена — <s>' + money(card.regular_price) + '</s>)</span>' : '') + '</p>' + (payload.stage === 'first' ? '<p><strong>Самая низкая цена — первые 10 минут.</strong><br>Предложение за ' + money(card.price) + ' действительно 10 минут.</p>' : '') + '<p data-legacy-countdown></p><p>Приложения открываются по мере прохождения соответствующих материалов. Доступные вам материалы можно продолжать изучать.</p><p>Оплата подтверждает принятие <a href="/legal/offer" target="_blank" rel="noopener">публичной оферты</a>.</p><button class="account-open purchase" data-legacy-buy>Получить полный пакет за ' + money(card.price) + '</button><p data-legacy-status role="status"></p>';
      var button = holder.querySelector('[data-legacy-buy]'), status = holder.querySelector('[data-legacy-status]');
      bindPayment(button, status, function () { return card; });
      function tick() {
        if (!holder.isConnected) { clearInterval(timer); return; }
        if (!payload.expires_at) return;
        var seconds = Math.max(0, Math.ceil((Date.parse(payload.expires_at) - Date.now() - offset) / 1000));
        holder.querySelector('[data-legacy-countdown]').textContent = 'До изменения цены: ' + Math.floor(seconds / 3600) + ' ч ' + Math.floor(seconds % 3600 / 60) + ' мин ' + seconds % 60 + ' сек';
        if (!seconds) { clearInterval(timer); button.disabled=true; load(); }
      }
      tick(); if (payload.expires_at) timer = setInterval(tick, 1000);
    }
    load();
  };
}());
