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
  var dqsInAccount = '#account-app>#dqs-app.account-course[data-edabalans-app="dqs"]';

  var CSS = [
    '.eb-footer{--eb-footer-gap:29px;box-sizing:border-box;width:100%;padding-block-start:var(--eb-footer-gap);background:transparent;color:inherit;font:var(--ed-text-weight,400) var(--type-body,var(--ed-text-size,16px))/var(--ed-text-leading,1.55) var(--ed-font-body,Manrope,Arial,sans-serif)}',
    'body:has(#article:not([hidden], [hidden] *)) .eb-footer{font-size:var(--ed-article-size,17px)}',
    '.eb-footer *{box-sizing:border-box}',
    '.eb-app-legal{container-type:inline-size;padding:2px 6px 3px;color:var(--ed-app-text,#17172b)}',
    '.eb-app-legal__row{display:flex;flex-wrap:nowrap;justify-content:center;align-items:center;gap:.45em;white-space:nowrap;font:400 min(11px,2.52cqi)/1.55 var(--ed-font-body,Manrope,Arial,sans-serif);-webkit-text-size-adjust:none;text-size-adjust:none}',
    '.eb-app-legal__row button{appearance:none;display:inline;margin:0;padding:0;border:0;background:none;color:inherit;font:inherit;cursor:pointer;text-decoration:underline;text-underline-offset:.12em}',
    '.eb-app-legal__row .eb-footer__contacts-trigger{color:var(--ed-work-action,#0879b3);font-weight:inherit}',
    'body>main[data-edabalans-app="metabolism"]:has(>[data-edabalans-footer-mounted="private-app-inline"]){display:flex;flex-direction:column;min-height:100vh;min-height:100dvh}',
    'body>main#metabolism-app[data-edabalans-app="metabolism"]:has(>[data-edabalans-footer-mounted="private-app-inline"])>.workspace{margin-block:0}',
    'body>main[data-edabalans-app="metabolism"]>[data-edabalans-footer-mounted="private-app-inline"]{box-sizing:border-box;width:min(1120px,100%);margin: auto auto 0;padding-inline:clamp(12px,2.4vw,24px)}',
    'body>main[data-edabalans-app="metabolism"] .eb-app-legal{padding-inline:0;padding-block-end:max(3px,env(safe-area-inset-bottom))}',
    'body>main[data-edabalans-app="metabolism"] .eb-app-legal__row{font-family:var(--ed-font-body,Manrope,Arial,sans-serif);font-weight:400}',
    'body>main[data-edabalans-app="metabolism"] .eb-app-legal__row button{font:inherit;text-decoration:underline}',
    'body>main[data-edabalans-app="metabolism"] .eb-app-legal .eb-footer__contacts-trigger{color:var(--ed-work-action,#0879b3)}',
    '.eb-app-legal .eb-footer__contacts{position:fixed;inset:0;box-sizing:border-box;max-height:calc(100dvh - 24px);overflow:auto;overscroll-behavior:contain}',
    'body>main:is([data-edabalans-app="dqs"],[data-edabalans-app="strength"],[data-edabalans-app="recipes"]):has([data-edabalans-footer-mounted="private-app-inline"]){box-sizing:border-box;display:flex;flex-direction:column;min-height:100vh;min-height:100dvh}',
    '#account-app:has(>#dqs-app.account-course[data-edabalans-app="dqs"]>.dqs-shell){min-height:100dvh}',
    dqsInAccount + ':has(>.dqs-shell){display:flex;flex-direction:column;min-height:100vh;min-height:100dvh}',
    'body>main[data-edabalans-app="recipes"]>.recipe-shell{flex:1 0 auto;display:flex;flex-direction:column}',
    'body>main[data-edabalans-app="recipes"]>[data-edabalans-footer-mounted="private-app-inline"],body>main[data-edabalans-app="strength"]>[data-edabalans-footer-mounted="private-app-inline"]{margin-block-start:auto}',
    dqsInAccount + ' .eb-app-legal{padding-block-end:max(3px,env(safe-area-inset-bottom))}',
    'body>main:is([data-edabalans-app="dqs"],[data-edabalans-app="strength"],[data-edabalans-app="recipes"]) .eb-app-legal{padding-block-end:max(3px,env(safe-area-inset-bottom))}',
    '@media(min-width:701px){body>main#strength-app:has(>.st-history-bottom-bar)>[data-edabalans-footer-mounted="private-app-inline"]{padding-block-end:17px}}',
    '.eb-app-documents{box-sizing:border-box;width:min(820px,calc(100% - 32px));height:min(740px,calc(100dvh - 32px));margin:auto;padding:0;border:1px solid var(--ed-work-border,#b9dff3);border-radius:12px;background:#fff;color:var(--ed-app-text,#17172b);font:500 14px/1.35 var(--ed-font-body,Manrope,Arial,sans-serif);overflow:hidden}',
    '.eb-app-documents[open]{display:flex;flex-direction:column}',
    '.eb-app-documents::backdrop{background:rgba(25,34,48,.4)}',
    '.eb-app-documents__header{display:flex;align-items:center;justify-content:space-between;gap:6px;padding:8px 11px}',
    '.eb-app-documents__heading{display:flex;align-items:center;flex-wrap:wrap;gap:4px 9px;min-width:0}',
    '.eb-app-documents__brand{display:inline-flex;align-items:center;gap:5px;color:var(--ed-color-action-hover,#118ed8);font:800 clamp(9px,2vw,13px)/1.2 var(--ed-font-brand,Unbounded,sans-serif);letter-spacing:-.055em;text-transform:uppercase}',
    '.eb-app-documents__brand img{width:20px;height:20px;object-fit:contain;flex:none}',
    '.eb-app-documents__header h2{margin:0;font:800 16px/1.2 var(--ed-font-body,Manrope,Arial,sans-serif)}',
    '.eb-app-documents__close{width:34px;height:34px;border:1px solid var(--ed-work-border,#b9dff3);border-radius:8px;background:#fff;color:var(--ed-work-action,#0879b3);font:inherit;font-size:22px;cursor:pointer}',
    '.eb-app-documents__actions{display:flex;align-items:center;gap:8px}',
    '.eb-app-documents__back{border:0;background:transparent;color:var(--ed-work-action,#0879b3);font:inherit;min-height:34px;padding:3px 6px;cursor:pointer}',
    '.eb-app-documents__panel{flex:1;min-height:0;border-top:1px solid var(--ed-work-border,#b9dff3)}',
    '.eb-app-documents__panel iframe{display:block;width:100%;height:100%;border:0}',
    '@media(max-width:600px){.eb-app-documents{position:fixed;inset:0;width:100%;height:100dvh;max-width:none;max-height:none;margin:0;border:0;border-radius:0}}',
    // Full account pages keep their footer in normal flow while filling short viewports.
    ':where(body > #portal [data-edabalans-app],body > #portal .course-shell > .main,body > [data-edabalans-app],body > .course-shell > .main):has(>[data-edabalans-footer-mounted="private-two-line"]){display:flex;flex-direction:column;min-height:100vh;min-height:100dvh}',
    ':where([data-edabalans-app],.course-shell>.main)>[data-edabalans-footer-mounted="private-two-line"]{margin-block-start:auto}',
    '#account-app:has(>[data-edabalans-footer-mounted="private-two-line"])>.account-shell{margin-block:0}',
    '.eb-footer--private-two-line{--eb-footer-gap:8px;color:var(--account-theme-muted,#596574)}',
    '.eb-footer--private-two-line .eb-footer__inner{padding-bottom:12px}',
    '.eb-footer--private-two-line .eb-footer__inner:after{display:none}',
    '.eb-private-footer__links,.eb-private-footer__owner{display:flex;align-items:center;justify-content:center;flex-wrap:nowrap;white-space:nowrap;gap:.45em;margin:0;font:400 min(13px,3.6cqi)/1.4 var(--ed-font-body,Manrope,Arial,sans-serif);-webkit-text-size-adjust:none;text-size-adjust:none}',
    '.eb-private-footer__owner{margin-top:5px}',
    '.eb-private-footer__links button{appearance:none;display:inline;margin:0;padding:0;border:0;background:none;color:inherit;font:inherit;cursor:pointer;text-decoration:underline;text-underline-offset:2px}',
    '.eb-private-footer__links .eb-footer__contacts-trigger{color:var(--account-theme-blue,var(--ed-work-action,#0879b3))}',
    '@media(max-width:340px){.eb-footer--private-two-line .eb-footer__inner{width:calc(100% - 6px)}}',

    '.eb-footer--private-compact{color:var(--ed-app-muted,#555c70);--eb-footer-gutter:20px}',
    '.eb-footer--private-compact .eb-footer__inner{padding-bottom:18px}',
    '.eb-footer__compact-row{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;font-size:min(14px,3.2cqi);line-height:1.55;white-space:nowrap;-webkit-text-size-adjust:none;text-size-adjust:none}',
    '.eb-footer__compact-row p{margin:0}',
    '.eb-footer__compact-owner{text-align:right}',
    '.eb-footer__contacts-trigger{appearance:none;display:inline;margin:0;font:inherit;letter-spacing:inherit;color:var(--ed-work-action,#0879b3);cursor:pointer;background:none;border:0;padding:0;text-decoration:underline}',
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
    '.eb-footer.eb-footer--advertising{--eb-footer-gap:12px;color:#596574;font:400 11px/1.45 var(--ed-font-body,Manrope,Arial,sans-serif)}',
    '.eb-footer--advertising .eb-footer__inner{padding:0 0 12px;text-align:center}',
    '.eb-footer--advertising .eb-footer__inner:before,.eb-footer--advertising .eb-footer__inner:after{display:none}',
    '.eb-footer--advertising p{margin:0}',
    '.eb-footer--advertising a{text-underline-offset:2px}',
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
    '.eb-footer__legal-lines{font-size:min(15px,2.72cqi);line-height:1.55;white-space:nowrap;-webkit-text-size-adjust:none;text-size-adjust:none}',
    '.eb-footer__legal-lines--offer-last{font-size:min(17px,3.10cqi)}',
    '.eb-footer__legal-lines p{margin:0}',
    '.eb-footer__mobile-preview :is(.eb-footer__legal-lines,.eb-footer__refined-contacts) a{text-decoration-skip-ink:none;text-underline-offset:.14em;text-decoration-color:currentColor;text-decoration-thickness:1px}',
    '.eb-footer__preview-contacts.eb-footer__refined-contacts{row-gap:1px}',
    '.eb-footer__refined-contacts a{font-weight:400}',
    '.eb-footer__refined-contacts--cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}',
    '.eb-footer__refined-contacts--cards .eb-footer__preview-card{display:grid;align-content:start;gap:2px;padding:6px 5px;font-size:min(14px,4.2cqi);line-height:1.45}',
    '.eb-footer__refined-contacts--cards a,.eb-footer__refined-contacts--cards .eb-footer__contact-divider{font-weight:400}',
    '.eb-footer__preview-contacts p,.eb-footer__preview-legal p{margin:0}',
    '.eb-footer .eb-footer__contact-pair a,.eb-app-legal .eb-footer__contact-pair a{color:var(--ed-work-action,#0879b3);font-weight:inherit;text-decoration:underline}',
    '.eb-footer__preview-contacts{display:grid;gap:3px}',
    '.eb-footer__preview-legal{overflow-wrap:break-word}',
    '.eb-footer__preview-legal p + p{margin-top:3px}',
    '.eb-footer--public-mobile-small .eb-footer__preview-legal{font-size:.875em}',
    '.eb-footer__preview-card{padding:7px 4px;background:#edf3fa;border:1px solid #d5e0ee;border-radius:8px}',
    '@container eb-footer (max-width:659px){'+
      '.eb-footer--mobile-preview .eb-footer__row{display:none}' +
      '.eb-footer__mobile-preview{display:grid;grid-template-columns:minmax(0,1fr);gap:10px;text-align:center;font-size:var(--ed-label-size,14px);line-height:1.55}' +
    '}',
    '.eb-footer--private-compact a{text-underline-offset:auto;text-decoration-thickness:auto}',
    // One type scale and text color for every footer; only contact actions use the accent.
    '.eb-footer,.eb-app-legal{--eb-footer-text:#596574;--eb-footer-contact:#0879b3;color:var(--eb-footer-text);font:400 13px/1.55 var(--ed-font-body,Manrope,Arial,sans-serif)}',
    '.eb-app-legal{background:transparent;padding:6px 6px max(6px,env(safe-area-inset-bottom))}',
    '.eb-footer__row,.eb-footer__mobile-preview,.eb-private-footer__links,.eb-private-footer__owner,.eb-app-legal__row{font:400 min(13px,2.52cqi)/1.55 var(--ed-font-body,Manrope,Arial,sans-serif)}',
    '.eb-footer .eb-footer__row :is(p,span,a,div),.eb-footer .eb-footer__mobile-preview :is(p,span,a,div),.eb-private-footer__links :is(button,span),.eb-private-footer__owner span{font-size:inherit;font-weight:inherit;color:inherit}',
    '.eb-app-legal__row :is(button,span){font:inherit;color:inherit}',
    '.eb-footer__contacts-trigger,.eb-private-footer__links .eb-footer__contacts-trigger,.eb-app-legal__row .eb-footer__contacts-trigger,.eb-footer .eb-footer__contact-pair a,.eb-app-legal .eb-footer__contact-pair a{color:var(--eb-footer-contact,#0879b3);font-weight:400}',
    '.eb-footer a,.eb-footer button,.eb-app-legal__row button{text-decoration-color:currentColor;text-decoration-thickness:1px;text-underline-offset:.14em}',
    '@media(max-width:700px){.eb-footer--mobile-preview{--eb-footer-gutter:16px}}',
    '@container eb-footer (min-width:660px){.eb-footer--public a{text-underline-offset:auto;text-decoration-thickness:auto}}',
    '.eb-footer.eb-footer--reading{--eb-footer-gap:clamp(12px,3vw,16px);color:#596574}',
    '.eb-footer--reading .eb-footer__inner{padding-bottom:var(--eb-footer-gap)}',
    '.eb-reading{display:flex;flex-wrap:wrap;justify-content:center;align-items:baseline;text-align:center;gap:3px .3em;font:400 min(13px,4.1cqi)/1.55 var(--ed-font-body,Manrope,Arial,sans-serif)}',
    '.eb-reading__contacts{display:grid;grid-template-columns:auto auto;justify-content:center;align-items:baseline;column-gap:.45em;width:100%;font-size:min(14px,4.6cqi);line-height:1.75}',
    '.eb-reading__contacts>span:nth-child(odd){text-align:right}',
    '.eb-reading__owner,.eb-reading__docs{width:100%}',
    '.eb-reading__full{display:none}',
    '.eb-reading__offer{order:1}',
    '.eb-reading__offer::after{content:"."}',
    '.eb-reading__rights{order:2}',
    '@container eb-footer (min-width:540px){',
    '.eb-reading__contacts{grid-template-columns:repeat(4,auto)}',
    '.eb-reading__contacts>span:nth-child(3){margin-left:1.1em}',
    '.eb-reading__owner{width:auto}',
    '.eb-reading__full{display:inline}',
    '.eb-reading__short{display:none}',
    '.eb-reading__offer{order:0;margin-left:.5em}',
    '.eb-reading__offer::after{content:none}',
    '}'
  ].join('');

  function link(url, text) {
    return '<a href="' + url + '" target="_blank" rel="noopener">' + text + '</a>';
  }

  function contactPair(telegram, max) {
    return '<span class="eb-footer__contact-pair">' + link(telegram, 'Telegram') +
      '<span class="eb-footer__contact-divider"> / </span>' + link(max, 'MAX') + '</span>';
  }

  function mountDiscussionLinks(root, includePrivacy = true) {
    const label = includePrivacy ? 'Написать мне лично:' : 'Напишите мне в личные сообщения.';
    root.innerHTML = '<span>' + label + '</span> ' + contactPair(LINKS.telegram, LINKS.max);
    if (includePrivacy) {
      root.insertAdjacentHTML('beforeend', ' <span class="day-discussion-privacy">' +
        link(LINKS.privacy, 'Политика обработки персональных данных') + '</span>');
    }
  }

  function compactPrivateMarkup() {
    return '<footer class="eb-footer eb-footer--private-compact" aria-label="Подвал личного кабинета">' +
      '<div class="eb-footer__inner"><div class="eb-footer__compact-row">' +
      '<div><p>' + link(LINKS.offer, 'Оферта') + ' / ' + link(LINKS.disclaimer, 'Образовательный дисклеймер') + '</p>' +
      '<p>' + link(LINKS.privacy, 'Политика обработки перс. данных') + '</p>' +
      '<p>Копирование материалов запрещено</p></div>' +
      '<div class="eb-footer__compact-owner"><p><button type="button" class="eb-footer__contacts-trigger" aria-haspopup="dialog">Контакты для связи</button></p>' +
      '<p>ИП Воронцов Сергей</p><p class="eb-footer__inn">ИНН 230409966750</p></div></div></div>' +
      contactsDialogMarkup() + '</footer>';
  }

  function contactsDialogMarkup(title) {
    title = title || 'Контакты для связи';
    return '<dialog class="eb-footer__contacts" aria-label="' + title + '">' +
      '<form method="dialog"><button class="eb-footer__contacts-close" type="submit" aria-label="Закрыть">×</button></form>' +
      '<h2>' + title + '</h2><p><span class="eb-footer__contacts-label">Читать мой канал:</span>' + contactPair(LINKS.telegramChannel, LINKS.maxChannel) + '</p>' +
      '<p><span class="eb-footer__contacts-label">Написать мне лично:</span>' + contactPair(LINKS.telegram, LINKS.max) + '</p></dialog>';
  }

  function appInlineMarkup() {
    return '<footer class="eb-app-legal" aria-label="Документы и контакты"><div class="eb-app-legal__row">' +
      '<span>© ' + new Date().getFullYear() + ' ИП Воронцов Сергей</span><span aria-hidden="true">·</span><span>Копирование запрещено</span>' +
      '<span aria-hidden="true">·</span><button type="button" class="eb-app-legal__documents-trigger" aria-haspopup="dialog">Документы</button>' +
      '<span aria-hidden="true">·</span><button type="button" class="eb-footer__contacts-trigger" aria-haspopup="dialog">Контакты</button></div>' +
      contactsDialogMarkup("Контакты") + appDocumentsMarkup() + '</footer>';
  }

  function privateTwoLineMarkup() {
    return '<footer class="eb-footer eb-footer--private-two-line" aria-label="Документы и контакты"><div class="eb-footer__inner">' +
      '<div class="eb-private-footer__links"><button type="button" class="eb-app-legal__documents-trigger" data-app-legal-disclaimer aria-haspopup="dialog">Образовательный дисклеймер</button>' +
      '<span aria-hidden="true">·</span><button type="button" class="eb-app-legal__documents-trigger" aria-haspopup="dialog">Документы</button>' +
      '<span aria-hidden="true">·</span><button type="button" class="eb-footer__contacts-trigger" aria-haspopup="dialog">Контакты</button></div>' +
      '<p class="eb-private-footer__owner"><span>© ' + new Date().getFullYear() + ' ИП Воронцов Сергей</span>' +
      '<span aria-hidden="true">·</span><span>Копирование запрещено</span></p></div>' +
      contactsDialogMarkup() + appDocumentsMarkup() + '</footer>';
  }

  function appDocumentsMarkup() {
    return '<dialog class="eb-app-documents" aria-label="Документы">' +
      '<header class="eb-app-documents__header"><div class="eb-app-documents__heading">' +
      '<span class="eb-app-documents__brand"><img src="' + componentOrigin + '/assets/brain-logo.png" alt="">Похудение — это есть.рф</span><h2>Документы</h2></div>' +
      '<div class="eb-app-documents__actions">' +
      '<button class="eb-app-documents__back" type="button" hidden>К списку</button>' +
      '<form method="dialog"><button class="eb-app-documents__close" type="submit" aria-label="Закрыть">×</button></form></div></header>' +
      '<div class="eb-app-documents__panel"><iframe title="Документы" sandbox="allow-same-origin" referrerpolicy="no-referrer"></iframe></div></dialog>';
  }

  function bindAppDocuments(root) {
    var opener;
    var dialog = root.querySelector('.eb-app-documents');
    var frame = dialog.querySelector('iframe');
    var back = dialog.querySelector('.eb-app-documents__back');
    var indexHref = componentOrigin + '/legal';
    function showIndex() {
      back.hidden = true;
      frame.title = 'Документы';
      frame.src = indexHref;
      dialog.querySelector('.eb-app-documents__close').focus();
    }
    root.querySelectorAll('.eb-app-legal__documents-trigger').forEach(function (trigger) {
      trigger.onclick = function () {
        opener = trigger;
        dialog.showModal();
        if (trigger.hasAttribute('data-app-legal-disclaimer')) {
          back.hidden = false;
          frame.title = 'Образовательный дисклеймер';
          frame.src = indexHref + '/disclaimer';
        } else showIndex();
      };
    });
    back.onclick = showIndex;
    frame.addEventListener('load', function () {
      if (!dialog.open) return;
      var content = frame.contentDocument;
      var path = content ? new URL(content.URL).pathname : '';
      back.hidden = /^\/legal\/?$/.test(path) || path === 'blank';
      var title = content?.querySelector('main h1')?.textContent;
      frame.title = title || 'Документы';
      if (!content) return;
      var brand = content.querySelector('.legal-directory-header, main > .legal-brand');
      if (brand) brand.hidden = true;
      content.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && dialog.open) {
          event.preventDefault();
          dialog.close();
        }
      });
    });
    dialog.addEventListener('click', function (event) { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener('close', function () {
      frame.removeAttribute('src');
      opener?.focus();
    });
  }

  function mobileLegalLines(offerLast, fullPrivacy) {
    var privacy = link(LINKS.privacy, fullPrivacy ? 'Политика обработки персональных данных' : 'Политика обработки перс. данных');
    var offer = link(LINKS.offer, 'Оферта');
    var disclaimer = link(LINKS.disclaimer, 'Образовательный дисклеймер');
    return '<div class="eb-footer__legal-lines' + (offerLast ? ' eb-footer__legal-lines--offer-last' : '') + '"><p>© ' + new Date().getFullYear() +
      ' ИП Воронцов Сергей Сергеевич ИНН 230409966750</p><p>' + privacy + ' / ' +
      (offerLast ? '' : offer + ' / ') + disclaimer + '</p><p>' +
      (offerLast ? offer + '. ' : '') + 'Копирование материалов запрещено</p></div>';
  }

  function revisedMobilePreview(mode, fullPrivacy) {
    var panels = mode === 'public-mobile-panel' || mode === 'public-mobile-panel-icons';
    var group = panels ? ' eb-footer__refined-contacts--cards' : '';
    function row(label, telegram, max) {
      return (panels ? '<p class="eb-footer__preview-card"><span>' + label + '</span>' : '<p>' + label + ': ') +
        contactPair(telegram, max) + '</p>';
    }
    return '<div class="eb-footer__mobile-preview"><div class="eb-footer__preview-contacts eb-footer__refined-contacts' + group + '">' +
      row('Читать мой канал', LINKS.telegramChannel, LINKS.maxChannel) +
      row('Написать мне лично', LINKS.telegram, LINKS.max) + '</div>' +
      mobileLegalLines(mode !== 'public-mobile-text', fullPrivacy) + '</div>';
  }

  function publicMobilePreview(mode, fullPrivacy) {
    if (mode.startsWith('public-mobile-text') || mode.startsWith('public-mobile-panel')) return revisedMobilePreview(mode, fullPrivacy);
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

  function readingFooter() {
    var privacy = 'Политика обработки <span class="eb-reading__full">персональных </span>данных';
    var disclaimer = '<span class="eb-reading__full">Образовательный дисклеймер</span><span class="eb-reading__short">Дисклеймер</span>';
    return '<footer class="eb-footer eb-footer--reading" aria-label="Подвал сайта"><div class="eb-footer__inner"><div class="eb-reading">' +
      '<div class="eb-reading__contacts"><span>Читать мой канал:</span>' + contactPair(LINKS.telegramChannel, LINKS.maxChannel) +
      '<span>Написать мне лично:</span>' + contactPair(LINKS.telegram, LINKS.max) + '</div>' +
      '<span class="eb-reading__owner">© ' + new Date().getFullYear() + ' ИП Воронцов Сергей<span class="eb-reading__full"> Сергеевич</span> ИНН 230409966750</span>' +
      '<span class="eb-reading__offer">' + link(LINKS.offer, 'Оферта') + '</span>' +
      '<span class="eb-reading__docs">' + link(LINKS.privacy, privacy) + ' / ' + link(LINKS.disclaimer, disclaimer) + '</span>' +
      '<span class="eb-reading__rights">Копирование материалов запрещено</span></div></div></footer>';
  }

  function footerMarkup(mode, fullPrivacy) {
    if (mode === 'public-adaptive' || (mode === 'public' && fullPrivacy)) return readingFooter();
    if (mode === 'advertising') return '<footer class="eb-footer eb-footer--advertising" aria-label="Подвал сайта"><div class="eb-footer__inner">' +
      '<p>ИП Воронцов · ИНН 230409966750</p><p>Не является медицинской услугой.</p><p>' +
      link(LINKS.privacy, 'Политика обработки персональных данных') + '</p></div></footer>';
    if (mode === 'private-app-inline') return appInlineMarkup();
    if (mode === 'private-two-line') return privateTwoLineMarkup();
    if (mode === 'private') return privateTwoLineMarkup();
    if (mode === 'private-compact') return compactPrivateMarkup();
    var mobileVariant = mode === 'public' || mode === 'public-adaptive' ? 'public-mobile-text-offer-last' : mode;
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
      '</div>' + (isPreview ? publicMobilePreview(mobileVariant, fullPrivacy) : '') + '</div>' +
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
    if (variant === 'advertising' || variant === 'private-app-inline' || variant === 'private-two-line' || variant === 'private-compact' || variant === 'private-legacy' || variant === 'public-adaptive' || PUBLIC_MOBILE.includes(variant)) return variant;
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
    root.innerHTML = footerMarkup(mode, root.getAttribute('data-homepage-block') === 'footer');
    if (mode === 'private' || mode === 'private-app-inline' || mode === 'private-two-line') bindAppDocuments(root);
    if (mode === 'private' || mode === 'private-compact' || mode === 'private-app-inline' || mode === 'private-two-line') {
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
