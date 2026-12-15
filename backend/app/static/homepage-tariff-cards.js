(() => {
  "use strict";

  const tariffDetails = new WeakMap();
  const formatPrice = amount => new Intl.NumberFormat("ru-RU", {maximumFractionDigits: 0}).format(Number(amount) || 0) + " ₽";

  function setup(plan, openPlaces) {
    if (tariffDetails.has(plan)) return;
    const heading = plan.querySelector('h3');
    const header = document.createElement('div');
    header.className = 'tariff-title-row';
    const help = document.createElement('button');
    help.type = 'button';
    help.className = 'tariff-help';
    help.disabled = true;
    help.textContent = '?';
    heading.before(header);
    header.append(heading, help);
    const button = plan.querySelector('.edb-pricing-button');
    const note = document.createElement('div');
    note.className = 'tariff-footnote';
    button.after(note);
    const ribbon = plan.querySelector('.edb-pricing-ribbon');
    tariffDetails.set(plan, { header, button, note, ribbon, list: plan.querySelector('ul'), openPlaces });
  }

  function groupDateLabel(day) {
    return new Intl.DateTimeFormat('ru-RU', {day:'numeric', month:'long', timeZone:'UTC'})
      .format(new Date(day + 'T00:00:00Z'));
  }

  function renderTariffDetails(plan, tariff) {
    const { header, button, note, ribbon, list, openPlaces } = tariffDetails.get(plan);
    const group = tariff.group_start_date;
    button.disabled = Boolean(tariff.sales_closed);
    button.textContent = group
      ? (tariff.sales_closed ? 'Набор завершён' : 'Старт с ' + groupDateLabel(group) + ' — Забронировать!')
      : (tariff.sales_closed ? 'Пока нет свободных мест' : 'Начать прямо сейчас!');
    button.classList.toggle('pricing-group-cta', Boolean(group));
    note.replaceChildren();
    if (ribbon) {
      ribbon.textContent = group ? 'В группе' : 'Выбирают чаще';
      if (group) header.append(ribbon); else header.before(ribbon);
      note.textContent = group ? 'Места ограничены' : 'Самый выгодный тариф';
    } else if (tariff.code === 'site.masterclass.basic') {
      note.textContent = 'Самостоятельно, в своём темпе';
    } else if (Number.isInteger(tariff.available_places)) {
      const count = tariff.available_places;
      const plural = new Intl.PluralRules('ru').select(count);
      const ending = { one: 'место', few: 'места', many: 'мест', other: 'места' }[plural];
      const numeral = document.createElement('strong');
      numeral.textContent = count;
      note.className = 'tariff-capacity';
      const question = document.createElement('button');
      question.type = 'button';
      question.className = 'tariff-help';
      question.textContent = '?';
      question.setAttribute('aria-label', 'Почему количество мест ограничено');
      question.addEventListener('click', openPlaces);
      const availability = document.createElement('span');
      if (count > 0) availability.append('Сейчас доступно ещё ', numeral, ' ' + ending);
      else availability.textContent = 'Пока нет свободных мест';
      note.append(availability, question);
    }
    list.replaceChildren(...(tariff.benefits || []).map((benefit) => {
      const item = document.createElement('li');
      const emphasized = tariff.code === 'site.masterclass.consult'
        && ['clipboard', 'gift'].includes(benefit.icon);
      if (emphasized) item.className = 'edb-pricing-premium-item';
      const check = document.createElement('span');
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
      check.className = 'edb-pricing-check';
      svg.setAttribute('aria-hidden', 'true');
      use.setAttribute('href', '#edb-icon-' + benefit.icon);
      svg.append(use);
      check.append(svg);
      const text = document.createElement('span');
      if (emphasized) {
        const strong = document.createElement('strong');
        strong.textContent = benefit.text;
        text.append(strong);
      } else {
        text.textContent = benefit.text;
      }
      item.append(check, text);
      return item;
    }));
    note.hidden = !note.textContent;
  }

  function render(plan, tariff) {
    renderTariffDetails(plan, tariff);
    const heading = plan.querySelector('[data-price-field="name"]');
    heading.textContent = tariff.name;
    heading.nextElementSibling.setAttribute('aria-label', 'Подробнее о тарифе «' + tariff.name + '»');
    const price = plan.querySelector('[data-price-field="sale"]');
    const currency = document.createElement('span');
    currency.className = 'tariff-currency';
    currency.textContent = '₽';
    price.replaceChildren(formatPrice(tariff.sale_amount).replace(/\s*₽$/, ''), ' ', currency);
    const personalSale = Number(tariff.personal_sale_amount);
    const personalPrice = plan.querySelector('[data-price-field="personal-sale"]');
    const hasPersonalPrice = Number.isFinite(personalSale) && personalSale >= 0 && personalSale < Number(tariff.sale_amount || 0);
    personalPrice.textContent = hasPersonalPrice ? `Для вас ещё дешевле: ${formatPrice(personalSale)}` : '';
    personalPrice.classList.toggle('is-visible', hasPersonalPrice);
    const compare = Number(tariff.compare_at_amount || 0);
    const sale = Number(tariff.sale_amount || 0);
    const oldPrice = plan.querySelector('[data-price-field="compare"]');
    const ticket = plan.querySelector('[data-price-field="discount"]');
    const priceRow = oldPrice.closest('.edb-pricing-price-row');
    const saving = plan.querySelector('[data-price-field="saving"]');
    const hasDiscount = compare > sale && sale >= 0;
    priceRow.hidden = !hasDiscount;
    oldPrice.textContent = hasDiscount ? formatPrice(compare) : '';
    ticket.classList.toggle('is-visible', hasDiscount);
    const usesMoneyBadge = tariff.code === 'site.masterclass.basic';
    ticket.classList.toggle('is-money', hasDiscount && usesMoneyBadge);
    ticket.querySelector('strong').textContent = !hasDiscount
      ? ''
      : usesMoneyBadge
        ? `−${formatPrice(compare - sale)}`
        : `−${Math.round((1 - sale / compare) * 100)}%`;
    saving.textContent = hasDiscount ? `экономия ${formatPrice(compare - sale)}` : '';
  }

  const placesInfo = '<p>Часть моего времени занята работой с клиентами, которых я уже сопровождаю.</p>'
    + '<p>Поэтому на первые консультации я могу взять ограниченное число новых клиентов. Здесь указано, сколько человек я могу принять в ближайшее время.</p>';
  window.EdabalansTariffCards = {setup, render, groupDateLabel, placesInfo};
})();
