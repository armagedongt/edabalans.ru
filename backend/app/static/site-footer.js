(function () {
  'use strict';

  var componentOrigin = document.currentScript && document.currentScript.src
    ? new URL(document.currentScript.src, location.href).origin : location.origin;
  var publicOrigin = componentOrigin.replace('://admin.', '://');
  var publicRoot = publicOrigin === location.origin ? '' : publicOrigin;

  var STYLE_ID = 'edabalans-footer-style';
  var MOUNT_SELECTOR = '[data-edabalans-site-footer],[data-edabalans-footer]';
  var LINKS = {
    telegram: 'https://t.me/FitnessSergey',
    max: 'https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw',
    telegramChannel: 'https://t.me/Fitness_Talks',
    maxChannel: 'https://max.ru/id230409966750_biz',
    offer: publicRoot + '/legal/offer',
    privacy: publicRoot + '/legal/privacy',
    disclaimer: publicRoot + '/legal/disclaimer'
  };

  var PUBLIC_MOBILE = ['public-mobile-text', 'public-mobile-small', 'public-mobile-panel', 'public-mobile-legal-first', 'public-mobile-contacts-first', 'public-mobile-text-offer-last', 'public-mobile-panel-icons'];

  var CSS = [
    '.eb-footer{--eb-footer-gap:29px;box-sizing:border-box;width:100%;padding-block-start:var(--eb-footer-gap);background:transparent;color:inherit;font:var(--ed-text-weight,400) var(--type-body,var(--ed-text-size,16px))/var(--ed-text-leading,1.55) var(--ed-font-body,Manrope,Arial,sans-serif)}',
    'body:has(#article:not([hidden], [hidden] *)) .eb-footer{font-size:var(--ed-article-size,17px)}',
    '.eb-footer *{box-sizing:border-box}',
    '.eb-footer--private-compact{color:var(--ed-app-muted,#555c70);--eb-footer-gutter:20px}',
    '.eb-footer--private-compact .eb-footer__inner{padding-bottom:18px}',
    '.eb-footer__compact-row{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;font-size:min(14px,3.2cqi);line-height:1.55;white-space:nowrap;-webkit-text-size-adjust:none;text-size-adjust:none}',
    '.eb-footer__compact-row p{margin:0}',
    '.eb-footer__compact-owner{text-align:right}',
    '.eb-footer__contacts-trigger{appearance:none;display:inline;margin:0;font:inherit;font-weight:700;letter-spacing:inherit;color:inherit;cursor:pointer;background:none;border:0;padding:0;text-decoration:underline}',
    '.eb-footer__contacts{color:#202735;background:#fff;margin:auto;width:min(380px,calc(100% - 32px));border:1px solid #d5dce5;border-radius:12px;padding:20px;font:inherit}',
    '.eb-footer__contacts::backdrop{background:rgba(25,34,48,.4)}',
    '.eb-footer__contacts h2{margin:0 36px 14px 0;padding:0;font-size:18px;line-height:1.3}.eb-footer__contacts p{margin:0 0 10px}.eb-footer__contacts p:last-child{margin-bottom:0}',
    '.eb-footer__contacts-label,.eb-footer__contacts .eb-footer__contact-pair{display:block}',
    '.eb-footer__contacts-close{position:absolute;inset:10px 10px auto auto;display:grid;place-items:center;width:34px;height:34px;padding:0;border:1px solid #d5dce5;border-radius:6px;background:#fff;color:inherit;font:inherit;font-size:23px;cursor:pointer}',
    '.eb-footer__inner{container:eb-footer / inline-size;position:relative;width:min(var(--eb-footer-width,var(--content-frame,760px)),calc(100% - var(--eb-footer-gutter,40px)));margin:0 auto;padding:var(--eb-footer-gap) 0 24px}',
    '.eb-footer__inner:before{content:"";position:absolute;top:0;left:0;right:0;height:1px;background:linear-gradient(90deg,transparent,rgba(67,112,140,.25) 12%,rgba(67,112,140,.25) 88%,transparent);pointer-events:none}',
    '.eb-footer__inner:after{content:"";position:absolute;top:1px;left:0;right:0;height:14px;background:radial-gradient(ellipse at 50% 0,rgba(35,77,106,.09),transparent 72%);pointer-events:none}',
    '.eb-footer a{color:inherit;text-decoration:underline;text-underline-offset:4px;text-decoration-thickness:1px;border:0}',
    '.eb-footer a:hover{opacity:.72}',
    '.eb-footer a:focus-visible{outline:2px solid currentColor;outline-offset:3px}',
    '.eb-footer--private{color:var(--ed-app-muted,#7b8094);font-family:var(--ed-font-body, Manrope, Arial, sans-serif)}',
    '.eb-footer__row{display:grid;gap:3px;text-align:center;align-items:start}',
    '.eb-footer__row p{margin:0;font:inherit;color:inherit}',
    '.eb-footer__row .eb-footer__owner,.eb-footer__documents{font-size:var(--ed-label-size,14px)}',
    '.eb-footer__inn,.eb-footer__contact-pair{white-space:nowrap}',
    '.eb-footer__details,.eb-footer__rights-short{display:block}',
    '.eb-footer__rights{display:none}',
    '.eb-footer__row .eb-footer__read,.eb-footer__documents{margin-top:16px}',
    '.eb-footer__row :is(.eb-footer__read,.eb-footer__write){font-size:clamp(var(--ed-label-size,14px),5.5cqi,1em);white-space:nowrap}',
    '.eb-footer__documents{display:grid;gap:3px;text-wrap:balance}',
    '.eb-footer__document-pair{display:flex;flex-direction:column;align-items:center;gap:3px}',
    '.eb-footer__desktop{display:none}',
    '.eb-footer__private-short{display:none}',
    '@media(max-width:390px){.eb-footer--private{--eb-footer-gutter:20px}}',
    '@container eb-footer (max-width:659px){' +
      '.eb-footer--public .eb-footer__row .eb-footer__read,.eb-footer--public .eb-footer__documents{margin-top:11px}' +
      '.eb-footer--public .eb-footer__row :is(.eb-footer__read,.eb-footer__write){line-height:1.4}' +
      '.eb-footer--private .eb-footer__row{grid-template-columns:max-content minmax(0,1fr);grid-template-areas:"owner read" "owner write" "documents documents" "rights rights";column-gap:5px;row-gap:2px;font-size:min(12px,3.75cqi);line-height:1.45;text-align:left}' +
      '.eb-footer--private .eb-footer__owner{grid-area:owner;text-align:left;font-size:inherit;white-space:nowrap}' +
      '.eb-footer--private .eb-footer__details{display:block}.eb-footer--private .eb-footer__offer-inline{display:none}' +
      '.eb-footer--private :is(.eb-footer__year,.eb-footer__offer-separator,.eb-footer__rights-short,.eb-footer__contact-long){display:none}' +
      '.eb-footer--private .eb-footer__private-short{display:inline}' +
      '.eb-footer--private .eb-footer__contact-divider{display:none}.eb-footer--private .eb-footer__contact-divider+a{margin-left:4px}' +
      '.eb-footer--private .eb-footer__read{grid-area:read;margin:0}.eb-footer--private .eb-footer__write{grid-area:write}' +
      '.eb-footer--private .eb-footer__row :is(.eb-footer__read,.eb-footer__write){font-size:inherit;white-space:nowrap;text-align:right}' +
      '.eb-footer--private .eb-footer__documents{grid-area:documents;margin-top:8px;font-size:inherit;text-align:center}' +
      '.eb-footer--private .eb-footer__documents a .eb-footer__mobile{display:none}.eb-footer--private .eb-footer__documents a .eb-footer__desktop{display:inline}' +
      '.eb-footer--private .eb-footer__document-pair{flex-direction:row;justify-content:center;gap:.35em}.eb-footer--private .eb-footer__document-pair .eb-footer__desktop{display:inline}' +
      '.eb-footer--private .eb-footer__rights{grid-area:rights;display:block;margin-top:3px;text-align:center}' +
    '}',

    '@container eb-footer (min-width:660px){' +
      '.eb-footer__row{grid-template-columns:minmax(0,1fr) max-content;grid-template-areas:"owner read" "documents write" "documents rights";column-gap:12px;text-align:left;font-size:var(--ed-label-size,14px)}' +
      '.eb-footer__owner{grid-area:owner}.eb-footer__details{display:inline;font-size:inherit}.eb-footer__rights-short{display:none}' +
      '.eb-footer__read{grid-area:read}.eb-footer__write{grid-area:write}.eb-footer__rights{grid-area:rights;display:block}' +
      '.eb-footer__read,.eb-footer__write,.eb-footer__rights{text-align:right}' +
      '.eb-footer__row :is(.eb-footer__read,.eb-footer__write){font-size:inherit}' +
      '.eb-footer__row .eb-footer__read{margin-top:0}' +
      '.eb-footer__mobile{display:none}.eb-footer__desktop{display:inline}.eb-footer__document-pair .eb-footer__offer{display:contents}' +
      '.eb-footer__documents{grid-area:documents;margin-top:0}.eb-footer__document-pair{flex-direction:row;justify-content:flex-start;flex-wrap:wrap;gap:0 .35em}' +
    '}',
    '.eb-footer__mobile-preview{display:none}',
    '.eb-footer__legal-lines{font-size:min(14px,2.52cqi);line-height:1.55;white-space:nowrap;-webkit-text-size-adjust:none;text-size-adjust:none}',
    '.eb-footer__legal-lines p{margin:0}',
    '.eb-footer__mobile-preview :is(.eb-footer__legal-lines,.eb-footer__refined-contacts) a{text-decoration-skip-ink:none;text-underline-offset:.14em;text-decoration-color:rgba(23,92,173,.42);text-decoration-thickness:1px}',
    '.eb-footer__mobile-preview .eb-footer__legal-lines a{text-decoration-color:rgba(35,43,59,.36)}',
    '.eb-footer__refined-contacts a{font-weight:700}',
    '.eb-footer__refined-contacts--cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}',
    '.eb-footer__refined-contacts--cards .eb-footer__preview-card{display:grid;align-content:start;gap:4px;padding:7px 5px 6px;font-size:min(13px,4.2cqi);line-height:1.4}',
    '.eb-footer__preview-buttons,.eb-footer__preview-round-pair{display:flex;align-items:center;justify-content:center;gap:4px}',
    '.eb-footer__preview-buttons a{display:flex;min-width:0;flex:1;align-items:center;justify-content:center;gap:2px;min-height:31px;border:1px solid #c9daee;border-radius:4px;background:#fff;padding-inline:2px;box-sizing:border-box;font-size:min(12px,3.25cqi)}',
    '.eb-footer__preview-buttons .eb-footer__preview-icon{width:10px;height:10px}',
    '.eb-footer__preview-round-pair a{display:flex;align-items:center;gap:3px;min-height:29px}',
    '.eb-footer__preview-icon{width:12px;height:12px;flex:none;border-radius:50%;object-fit:contain;vertical-align:middle}',
    '.eb-footer__preview-icon--telegram{background:#229ed9;padding:2px;filter:none}',
    '.eb-footer__preview-icon--telegram img{display:block;width:100%;height:100%;filter:brightness(0) invert(1)}',
    '.eb-footer__preview-contacts p,.eb-footer__preview-legal p{margin:0}',
    '.eb-footer__preview-contacts a{color:#175cad}',
    '.eb-footer__preview-contacts{display:grid;gap:3px}',
    '.eb-footer__preview-legal{overflow-wrap:break-word}',
    '.eb-footer__preview-legal p + p{margin-top:3px}',
    '.eb-footer--public-mobile-small .eb-footer__preview-legal{font-size:.875em}',
    '.eb-footer__preview-card{padding:7px 4px;background:#edf3fa;border:1px solid #d5e0ee;border-radius:8px}',
    '@container eb-footer (max-width:659px){'+
      '.eb-footer--mobile-preview .eb-footer__row{display:none}' +
      '.eb-footer__mobile-preview{display:grid;gap:12px;text-align:center;font-size:var(--ed-label-size,14px);line-height:1.55}' +
    '}',
    '.eb-footer--private-compact a{text-underline-offset:auto;text-decoration-thickness:auto}',
    '@media(max-width:700px){.eb-footer--mobile-preview{--eb-footer-gutter:24px}}',
    '@container eb-footer (min-width:660px){.eb-footer--public a{text-underline-offset:auto;text-decoration-thickness:auto}.eb-footer--public .eb-footer__contact-pair a{color:#175cad}}'
  ].join('');

  function link(url, text) {
    return '<a href="' + url + '" target="_blank" rel="noopener">' + text + '</a>';
  }

  function contactPair(telegram, max) {
    return '<span class="eb-footer__contact-pair">' + link(telegram, 'Telegram') +
      '<span class="eb-footer__contact-divider"> / </span>' + link(max, 'MAX') + '</span>';
  }

  function mountDiscussionLinks(root) {
    root.innerHTML = '<span>Написать мне лично:</span> ' + contactPair(LINKS.telegram, LINKS.max) +
      ' <span class="day-discussion-privacy">' + link(LINKS.privacy, 'Политика обработки персональных данных') + '</span>';
  }

  function compactPrivateMarkup() {
    return '<footer class="eb-footer eb-footer--private-compact" aria-label="Подвал личного кабинета">' +
      '<div class="eb-footer__inner"><div class="eb-footer__compact-row">' +
      '<div><p>' + link(LINKS.offer, 'Оферта') + ' / ' + link(LINKS.disclaimer, 'Образовательный дисклеймер') + '</p>' +
      '<p>' + link(LINKS.privacy, 'Политика обработки перс. данных') + '</p>' +
      '<p>Копирование материалов запрещено</p></div>' +
      '<div class="eb-footer__compact-owner"><p><button type="button" class="eb-footer__contacts-trigger" aria-haspopup="dialog">Контакты для связи</button></p>' +
      '<p>ИП Воронцов Сергей</p><p class="eb-footer__inn">ИНН 230409966750</p></div></div></div>' +
      '<dialog class="eb-footer__contacts" aria-label="Контакты для связи">' +
      '<form method="dialog"><button class="eb-footer__contacts-close" type="submit" aria-label="Закрыть">×</button></form>' +
      '<h2>Контакты для связи</h2><p><span class="eb-footer__contacts-label">Читать мой канал:</span>' + contactPair(LINKS.telegramChannel, LINKS.maxChannel) + '</p>' +
      '<p><span class="eb-footer__contacts-label">Написать мне лично:</span>' + contactPair(LINKS.telegram, LINKS.max) + '</p></dialog></footer>';
  }

  function mobileLegalLines(offerLast) {
    var privacy = link(LINKS.privacy, 'Политика обработки перс. данных');
    var offer = link(LINKS.offer, 'Оферта');
    var disclaimer = link(LINKS.disclaimer, 'Образовательный дисклеймер');
    return '<div class="eb-footer__legal-lines"><p>© ' + new Date().getFullYear() +
      ' ИП Воронцов Сергей Сергеевич ИНН 230409966750</p><p>' + privacy + ' / ' +
      (offerLast ? '' : offer + ' / ') + disclaimer + '</p><p>' +
      (offerLast ? offer + '. ' : '') + 'Копирование материалов запрещено</p></div>';
  }

  function mobileIconPair(telegram, max, iconsAfter) {
    var paperPlane = '<span class="eb-footer__preview-icon eb-footer__preview-icon--telegram"><img alt="" src="' + publicRoot + '/intensive/assets/roadmap/telegram-plane.svg"></span>';
    var maxLogo = '<img class="eb-footer__preview-icon" alt="" src="' + publicRoot + '/assets/max-logo.png">';
    return '<span class="' + (iconsAfter ? 'eb-footer__preview-round-pair' : 'eb-footer__preview-buttons') + '">' +
      link(telegram, iconsAfter ? 'Telegram' + paperPlane : paperPlane + '<span>Telegram</span>') +
      link(max, iconsAfter ? 'MAX' + maxLogo : maxLogo + '<span>MAX</span>') + '</span>';
  }

  function revisedMobilePreview(mode) {
    var panels = mode === 'public-mobile-panel' || mode === 'public-mobile-panel-icons';
    var iconsAfter = mode === 'public-mobile-panel-icons';
    var group = panels ? ' eb-footer__refined-contacts--cards' : '';
    var card = panels ? ' class="eb-footer__preview-card"' : '';
    function row(label, telegram, max) {
      return '<p' + card + '>' + label + (panels ? mobileIconPair(telegram, max, iconsAfter) : ': ' + contactPair(telegram, max)) + '</p>';
    }
    return '<div class="eb-footer__mobile-preview"><div class="eb-footer__preview-contacts eb-footer__refined-contacts' + group + '">' +
      row('Читать мой канал', LINKS.telegramChannel, LINKS.maxChannel) +
      row('Написать мне лично', LINKS.telegram, LINKS.max) + '</div>' +
      mobileLegalLines(mode === 'public-mobile-text-offer-last') + '</div>';
  }

  function publicMobilePreview(mode) {
    if (mode.startsWith('public-mobile-text') || mode.startsWith('public-mobile-panel')) return revisedMobilePreview(mode);
    var contacts = '<div class="eb-footer__preview-contacts"><p>Читать мой канал: ' + contactPair(LINKS.telegramChannel, LINKS.maxChannel) + '</p>' +
      '<p>Написать мне лично: ' + contactPair(LINKS.telegram, LINKS.max) + '</p></div>';
    var owner = '© ' + new Date().getFullYear() + ' ИП Воронцов Сергей ИНН 230409966750 ' + link(LINKS.offer, 'Оферта');
    var documents = link(LINKS.privacy, 'Политика обработки персональных данных') + ' ' +
      link(LINKS.disclaimer, 'Образовательный дисклеймер');
    var rights = 'Копирование материалов запрещено';
    var grouped = mode === 'public-mobile-legal-first' || mode === 'public-mobile-contacts-first';
    var legal = '<div class="eb-footer__preview-legal">' + (grouped
      ? '<p>' + owner + '</p><p>' + documents + '</p><p>' + rights + '</p>'
      : '<p>' + owner + ' ' + documents + ' ' + rights + '</p>') + '</div>';
    return '<div class="eb-footer__mobile-preview">' +
      (mode === 'public-mobile-legal-first' ? legal + contacts : contacts + legal) + '</div>';
  }

  function footerMarkup(mode) {
    if (mode === 'private' || mode === 'private-compact') return compactPrivateMarkup();
    var mobileVariant = mode === 'public-adaptive' ? PUBLIC_MOBILE[0] : mode;
    var isPreview = PUBLIC_MOBILE.includes(mobileVariant);
    var variantClass = isPreview ? ' eb-footer--mobile-preview eb-footer--' + mobileVariant : '';
    if (isPreview) mode = 'public';
    if (mode === 'private-legacy') mode = 'private';
    return '<footer class="eb-footer eb-footer--' + mode + variantClass + '" aria-label="Подвал сайта">' +
      '<div class="eb-footer__inner"><div class="eb-footer__row">' +
        '<p class="eb-footer__owner"><span class="eb-footer__year">© ' + new Date().getFullYear() + ' </span>ИП Воронцов Сергей ' +
          '<span class="eb-footer__details"><span class="eb-footer__inn">ИНН 230409966750</span>' +
          '<span class="eb-footer__mobile eb-footer__offer-inline"><span class="eb-footer__offer-separator"> — </span>' + link(LINKS.offer, 'Оферта') + '</span>' +
          '<span class="eb-footer__rights-short">Копирование запрещено'+(mode==='private'?'!':'')+'</span></span></p>' +
        '<p class="eb-footer__read"><span class="eb-footer__contact-long">Читать мой канал:</span><span class="eb-footer__private-short">Канал:</span> ' + contactPair(LINKS.telegramChannel, LINKS.maxChannel) + '</p>' +
        '<p class="eb-footer__write"><span class="eb-footer__contact-long">Написать мне лично:</span><span class="eb-footer__private-short">Написать:</span> ' + contactPair(LINKS.telegram, LINKS.max) + '</p>' +
        '<div class="eb-footer__documents">' +
          link(LINKS.privacy, 'Политика обработки <span class="eb-footer__mobile">перс.</span><span class="eb-footer__desktop">персональных</span> данных') +
          '<div class="eb-footer__document-pair"><span class="eb-footer__desktop eb-footer__offer">' + link(LINKS.offer, 'Оферта') + '</span>' +
            '<span class="eb-footer__desktop" aria-hidden="true">/</span>' + link(LINKS.disclaimer, 'Образовательный дисклеймер') + '</div>' +
        '</div><p class="eb-footer__rights">'+(mode==='private'?'Копирование запрещено!':'Копирование материалов запрещено')+'</p>' +
      '</div>' + (isPreview ? publicMobilePreview(mobileVariant) : '') + '</div>' +
    '</footer>';
  }

  function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  function modeFor(root, requestedMode) {
    var variant = requestedMode || root.getAttribute('data-edabalans-footer');
    if (variant === 'private-compact' || variant === 'private-legacy' || variant === 'public-adaptive' || PUBLIC_MOBILE.includes(variant)) return variant;
    if (requestedMode === 'private') return 'private';
    if (requestedMode === 'public') return 'public';
    return root.getAttribute('data-edabalans-footer') === 'private' ? 'private' : 'public';
  }

  function mount(root, requestedMode) {
    if (!root) return;
    ensureStyle();
    var mode = modeFor(root, requestedMode);
    if (root.getAttribute('data-edabalans-footer-mounted') === mode) return;
    root.setAttribute('data-edabalans-footer-mounted', mode);
    root.innerHTML = footerMarkup(mode);
    if (mode === 'private' || mode === 'private-compact') {
      var dialog = root.querySelector('.eb-footer__contacts');
      var trigger = root.querySelector('.eb-footer__contacts-trigger');
      trigger.onclick = function () { dialog.showModal(); };
      dialog.addEventListener('click', function (event) { if (event.target === dialog) dialog.close(); });
      dialog.addEventListener('close', function () { trigger.focus(); });
    }
  }

  function prepareMedia(scope) {
    var root = scope && scope.querySelectorAll ? scope : document;
    var images = [];
    var frames = [];
    if (root.matches && root.matches('img')) images.push(root);
    if (root.matches && root.matches('iframe')) frames.push(root);
    images = images.concat(Array.prototype.slice.call(root.querySelectorAll('img')));
    frames = frames.concat(Array.prototype.slice.call(root.querySelectorAll('iframe')));
    images.forEach(function (image) {
      if (!image.hasAttribute('loading')) image.setAttribute('loading', 'lazy');
      if (!image.hasAttribute('decoding')) image.setAttribute('decoding', 'async');
    });
    frames.forEach(function (frame) {
      if (
        frame.hasAttribute('src') &&
        frame.getAttribute('src') !== 'about:blank' &&
        !frame.hasAttribute('loading')
      ) {
        frame.setAttribute('loading', 'lazy');
      }
    });
  }

  function boot(scope) {
    var root = scope && scope.querySelectorAll ? scope : document;
    prepareMedia(root);
    if (root.matches && root.matches(MOUNT_SELECTOR)) mount(root);
    Array.prototype.forEach.call(root.querySelectorAll(MOUNT_SELECTOR), function (item) {
      mount(item);
    });
  }

  function observe() {
    if (!document.documentElement || window.EdabalansFooterObserver) return;
    window.EdabalansFooterObserver = new MutationObserver(function (records) {
      records.forEach(function (record) {
        Array.prototype.forEach.call(record.addedNodes, function (node) {
          if (node.nodeType === 1) boot(node);
        });
      });
    });
    window.EdabalansFooterObserver.observe(document.documentElement, {childList: true, subtree: true});
  }

  window.EdabalansFooter = {boot: boot, mount: mount, prepareMedia: prepareMedia};
  window.EdabalansFooter.mountDiscussionLinks = mountDiscussionLinks;
  window.EdabalansSiteFooter = window.EdabalansFooter;
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { boot(); observe(); });
  } else {
    boot();
    observe();
  }
}());
