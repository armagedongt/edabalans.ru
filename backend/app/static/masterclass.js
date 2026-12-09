(function(){
  'use strict';
  var ctx=window.EdabalansAppContext||{}, identity=window.EdabalansIdentity||{}, email=identity.email||'', sessionToken=identity.sessionToken||'', purchasePoll=null, activeProductClose=null;
  var API=window.EdabalansAppHost||location.origin;
  if(!document.getElementById('edabalans-masterclass-css')){var css=document.createElement('link');css.id='edabalans-masterclass-css';css.rel='stylesheet';css.href=API+'/assets/masterclass.css';document.head.appendChild(css);}
  function root(){return document.getElementById(ctx.app+'-app');}
  function esc(v){return String(v||'').replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  async function api(path,options){options=options||{};options.headers=options.headers||{};if(sessionToken)options.headers.Authorization='Bearer '+sessionToken;var r=await fetch(API+path,options);var j=await r.json();if(r.status===401&&sessionToken){try{localStorage.removeItem('edabalans_identity_v1');}catch(e){}throw new Error('Сессия входа закончилась. Обновите страницу и подтвердите email ещё раз.');}if(!r.ok){var error=new Error(j.detail||j.error||'Ошибка сервера');error.status=r.status;throw error;}return j;}
  function layout(title,lead,body){root().innerHTML='<main class="mc"><h1>'+esc(title)+'</h1><p class="lead">'+esc(lead)+'</p>'+body+'</main>';}
  function fail(e){layout('Не удалось открыть приложение',String(e.message||e),'<section class="mc-card mc-error">Если ошибка повторится, напишите мне: <b>@FitnessSergey</b></section>');}
  function questionnaire(kind){api('/api/masterclass/questionnaires/'+kind+'?email='+encodeURIComponent(email)).then(function(data){
    var copy=data.copy||{},help={};(copy.questions||[]).forEach(function(q){help[q.code]=q.promptHtml||''});var title=kind==='onboarding'?'Небольшая анкета перед началом':'Саморевью по итогам мастер-класса';
    var lead=kind==='onboarding'?'Отвечайте в свободной форме. Каждый ответ сохраняется отдельно и автоматически.':'Эта анкета нужна не только перед консультацией. Она поможет собрать выводы по мастер-классу, увидеть изменения и понять, что делать дальше.';
    var closingNote=kind==='closing-review'?'<section class="mc-card"><p>После заполнения бот пришлёт вам копию всех ответов. Можете сохранить её для себя или переслать мне в личные сообщения, если захотите обсудить ответы или получить консультацию.</p><p>После отправки откроется следующий материал — «Как проходит консультация».</p></section>':'<section class="mc-card"><p>После заполнения нажмите «Отправить в мессенджер». Анкета и основная информация о вас отправятся в мессенджер, который вы подключили к личному кабинету.</p></section>';
    if(typeof copy.noteHtml==='string')closingNote='<section class="mc-card">'+copy.noteHtml+'</section>';layout(copy.title||title,lead,'<div class="mc-questionnaire">'+data.questions.map(function(q,i){return '<section class="mc-question"><h2><span>'+(i+1)+'.</span> '+esc(q.title)+'</h2>'+(help[q.code]||'<p>'+esc(q.prompt)+'</p>')+'<textarea data-code="'+esc(q.code)+'">'+esc(q.answer)+'</textarea></section>';}).join('')+'</div>'+closingNote+'<div class="mc-actions"><button id="mc-submit">'+esc(copy.button||(kind==='onboarding'?'Отправить в мессенджер':'Получить саморевью в Telegram'))+'</button></div><p class="save" id="mc-status">Ответы сохраняются автоматически</p>');
    if(typeof copy.leadHtml==='string')root().querySelector('.lead').outerHTML='<div class="lead"'+(!copy.leadHtml?' hidden':'')+'>'+copy.leadHtml+'</div>';if(kind==='onboarding')window.EdabalansQuestionnairePerson.render(root().querySelector('.mc-questionnaire'),data);Array.prototype.forEach.call(root().querySelectorAll('textarea,[data-person-field]'),function(field){var timer;field.addEventListener('input',function(){var status=root().querySelector('#mc-status');status.textContent='Сохраняю…';clearTimeout(timer);timer=setTimeout(async function(){try{await api('/api/masterclass/questionnaires/'+kind+'/answer',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email,question_code:field.dataset.code,answer_text:field.value})});status.textContent='Ответы сохранены';}catch(e){status.textContent='Не удалось сохранить: '+e.message;}},500);});});
    async function saveAll(){var fields=root().querySelectorAll('textarea,[data-person-field]');await Promise.all(Array.prototype.map.call(fields,function(field){return api('/api/masterclass/questionnaires/'+kind+'/answer',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email,question_code:field.dataset.code,answer_text:field.value})});}));}
    root().querySelector('#mc-submit').onclick=async function(){try{await saveAll();var result=await api('/api/masterclass/questionnaires/'+kind+'/submit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email})});if(kind==='onboarding'){if(result.messenger_link_status!=='queued')throw new Error('Не найден мессенджер, подключённый к личному кабинету. Напишите мне: @FitnessSergey');layout('Анкета отправлена','Анкета и основная информация о вас отправлены в мессенджер, который вы подключили к личному кабинету.','');window.dispatchEvent(new CustomEvent('edabalans:app-completed',{detail:{app:'onboarding-questionnaire'}}));}else{layout('Саморевью сохранено','Копия придёт вам в Telegram.','<section class="mc-card"><p>Можете оставить её себе или переслать мне в личные сообщения, если захотите обсудить ответы или получить консультацию.</p><p><a href="'+esc(data.consultation_description_url||'#')+'">Как проходит консультация</a></p></section>');window.dispatchEvent(new CustomEvent('edabalans:app-completed',{detail:{app:'closing-review'}}));}}catch(e){fail(e);}};
  }).catch(fail);}
  function countdown(value,node,onExpire){if(!value||!node)return;var end=new Date(value),timerId=null,disposed=false,productTimer=node.classList.contains('mc-product-countdown'),exact=end.toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});function cleanup(){disposed=true;if(timerId)clearInterval(timerId);window.removeEventListener('edabalans:app-dispose',dispose)}function dispose(){cleanup()}function tick(){if(disposed)return;var left=end-new Date();if(left<=0){cleanup();var appRoot=root();if(!appRoot)return;node.innerHTML='<span>Срок предложения завершён</span><button type="button" class="mc-refresh-offers">Обновить цены</button>';Array.prototype.forEach.call(appRoot.querySelectorAll('[data-offer]'),function(button){button.disabled=true;});if(onExpire)node.querySelector('.mc-refresh-offers').onclick=onExpire;return;}var total=Math.floor(left/6e4),days=Math.floor(total/1440),hours=Math.floor(total%1440/60),minutes=total%60;node.innerHTML=productTimer?'<span>Цена до '+esc(exact)+'</span>':'<span>Цена действует до '+esc(exact)+' по вашему времени</span><strong>Осталось: '+(days?days+' дн. ':'')+hours+' ч '+minutes+' мин</strong>';}window.addEventListener('edabalans:app-dispose',dispose);tick();if(end>new Date())timerId=setInterval(tick,60000);return cleanup;}
  function money(value){return Number(value||0).toLocaleString('ru-RU')+' ₽';}
  function ownedItems(data){return (data.owned_products || []).map(function(product){return product.name;});}
  function offerPageTitle(heading){return heading||'Можно добавить к мастер-классу';}
  function offerPageHeaderMarkup(){return '<h1>'+esc(offerPageTitle())+'</h1>';}
  function openTildaCart(command){var match=/^#order:([^=]+)=(\d+(?:\.\d+)?)$/.exec(String(command||''));if(match&&typeof window.tcart__addProduct==='function'&&typeof window.tcart__openCart==='function'){window.tcart__addProduct({name:match[1],price:Number(match[2]),quantity:1});window.tcart__openCart();return;}location.hash=command;}
  function submitPaymentForm(paymentForm){var form=document.createElement('form');form.method=paymentForm.method||'POST';form.action=paymentForm.action;Object.keys(paymentForm.fields||{}).forEach(function(name){var input=document.createElement('input');input.type='hidden';input.name=name;input.value=String(paymentForm.fields[name]);form.appendChild(input);});document.body.appendChild(form);form.submit();}
  function nativeCheckout(endpoint,body,title,amount){
    return new Promise(function(resolve,reject){
      var overlay=document.createElement('div');
      overlay.className='mc-native-checkout';
      overlay.innerHTML='<div class="mc-native-checkout__backdrop"></div><section class="mc-native-checkout__dialog" role="dialog" aria-modal="true" aria-label="Переход к оплате"><button type="button" class="mc-native-checkout__close" aria-label="Закрыть">×</button><h2>Переход к оплате</h2><p>'+esc(title)+'</p><p class="mc-native-checkout__amount">'+esc(amount)+'</p>'+
        '<label><input type="checkbox" name="accept_offer"> Я принимаю <a href="/legal/offer" target="_blank" rel="noopener">публичную оферту</a>.</label>'+
        '<label><input type="checkbox" name="data_consent"> Я даю <a href="/legal/consent" target="_blank" rel="noopener">согласие на обработку персональных данных</a>.</label>'+
        '<p class="mc-native-checkout__error" aria-live="polite"></p><button type="button" class="mc-native-checkout__submit">Перейти к оплате</button></section>';
      document.body.appendChild(overlay);
      var closeButton=overlay.querySelector('.mc-native-checkout__close');
      var offer=overlay.querySelector('[name="accept_offer"]'), consent=overlay.querySelector('[name="data_consent"]');
      var error=overlay.querySelector('.mc-native-checkout__error'), submit=overlay.querySelector('.mc-native-checkout__submit');
      closeButton.focus();
      function close(){overlay.remove();resolve(null)}
      closeButton.onclick=close;
      overlay.querySelector('.mc-native-checkout__backdrop').onclick=close;
      submit.onclick=function(){
        if(!offer.checked||!consent.checked){error.textContent='Примите оферту и подтвердите согласие на обработку данных.';return;}
        submit.disabled=true;
        submit.textContent='Создаю счёт…';
        var confirmed=Object.assign({},body,{accept_offer:offer.checked,data_consent:consent.checked});
        api(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(confirmed)}).then(function(result){
          if(body.expected_price!=null&&Number(result.amount)!==Number(body.expected_price))throw Error('Цена изменилась. Обновите предложение.');
          submitPaymentForm(result.payment_form);
        }).catch(function(cause){
          error.textContent=String(cause.message||cause);
          submit.disabled=false;
          submit.textContent='Перейти к оплате';
          reject(cause);
        });
      };
    });
  }
  function watchPurchase(code,refresh,peek,account,offerContext){var purchaseContext=offerContext||ctx;if(purchasePoll)clearInterval(purchasePoll);var attempts=0;function stop(){clearInterval(purchasePoll);purchasePoll=null;}function check(){attempts+=1;Promise.resolve(peek()).then(function(data){var offerData=data&&data.offer||data,still=offerData&&offerData.offers&&offerData.offers.some(function(item){return item.code===code;});if(!still){stop();if(account&&(purchaseContext.purchaseReturnUrl||purchaseContext.accountUrl))location.assign(purchaseContext.purchaseReturnUrl||purchaseContext.accountUrl);else refresh();}else if(attempts>=120){stop();}}).catch(function(error){if(account&&error&&error.status===409){purchaseContext.focusProductCode='';stop();if(purchaseContext.purchaseReturnUrl||purchaseContext.accountUrl)location.assign(purchaseContext.purchaseReturnUrl||purchaseContext.accountUrl);else refresh();}else if(attempts>=120){stop();}});}purchasePoll=setInterval(check,5000);}
  window.addEventListener('edabalans:app-dispose',function(){if(purchasePoll){clearInterval(purchasePoll);purchasePoll=null;}});
  function offerMarkup(data) {
    var owned = ownedItems(data);
    var ownedSection = owned.length ? '<section class="mc-owned"><span class="mc-owned-title">Уже доступно</span><ul>' +
      owned.map(function (name) { return '<li><span aria-hidden="true">✓</span>' + esc(name) + '</li>'; }).join('') +
      '</ul></section>' : '';
    var timer = data.expires_at ? '<div class="mc-countdown" id="mc-timer" role="timer"></div>' : '';
    function renderCard(offer) {
      var bundle = offer.composition === 'bundle';
      var featured = offer.code === 'single:consultation' ? ' is-featured' : '';
      var product = !bundle && offer.items && offer.items[0];
      var hasPresentation = product && (data.product_presentations || {})[product];
      var info = hasPresentation ? '<button type="button" class="mc-offer-info" data-product-info="' + esc(product) +
        '" aria-label="Подробнее: ' + esc(offer.title) + '" aria-haspopup="dialog"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3M12 17h.01"/></svg></button>' : '';
      var old = offer.saving > 0 ? '<span class="offer-old">' + money(offer.standard_price) + '</span>' : '';
      var saving = offer.saving > 0 ? '<span class="offer-saving">Выгода ' + offer.saving_percent + '% · ' + money(offer.saving) + '</span>' : '';
      var description = offer.description ? '<p>' + esc(offer.description) + '</p>' : '';
      var longText = offer.long_description && !hasPresentation ? '<p>' + esc(offer.long_description) + '</p>' : '';
      var contents = bundle && offer.details && offer.details.length ? '<ul>' +
        offer.details.map(function (item) { return '<li>' + esc(item.name) + '</li>'; }).join('') + '</ul>' : '';
      return '<article class="mc-offer-card mc-offer-card--compact' + featured + '"><div class="mc-offer-name"><h2>' + esc(offer.title) + '</h2>' + info + '</div>' +
        '<div class="mc-offer-price"><strong class="offer-price">' + money(offer.price) + '</strong></div>' +
        '<button type="button" class="mc-offer-buy" data-offer="' + esc(offer.code) + '" data-offer-title="' + esc(offer.title) +
        '" data-offer-amount="' + esc(offer.price) + '" data-staged="' + String(Boolean(data.staged_upsells)) +
        '" data-offer-price="' + esc(money(offer.price)) + '">Хочу</button>' +
        '<div class="mc-offer-details">' + ((old || saving) ? '<div class="mc-offer-discount">' + old + saving + '</div>' : '') +
        description + longText + contents + '</div></article>';
    }
    function offerGroup(title, offers) {
      if (!offers.length) return '';
      return '<section class="mc-offer-group"><h2>' + title + '</h2><div class="offer-grid">' + offers.map(renderCard).join('') + '</div></section>';
    }
    var singles = data.offers.filter(function (offer) { return offer.composition !== 'bundle'; });
    var bundles = data.offers.filter(function (offer) { return offer.composition === 'bundle'; });
    var cards = offerGroup('Отдельно', singles) + offerGroup('Комплекты', bundles);
    var ownedCodes = new Set((data.owned_products || []).map(function (product) { return product.code; }));
    var accessNotes = [
      ['app:strength', 'Дневник силовых тренировок открывается с курсом тренировок.'],
      ['app:metabolism', 'Калькулятор метаболизма открывается после статьи о расходе энергии в Калорийном курсе.'],
    ].filter(function (item) { return !ownedCodes.has(item[0]); });
    var note = cards && data.owned_resources && accessNotes.length
      ? '<p class="mc-offer-access-note">* ' + accessNotes.map(function (item) { return item[1]; }).join(' ') + '</p>'
      : '';
    return '<section class="mc-offers"><div class="mc-offer-summary' + (timer ? ' has-timer' : '') + '">' + ownedSection + timer + '</div>' +
      (cards || '<section class="mc-card mc-offer-empty"><h2>Подходящих предложений сейчас нет</h2></section>') + note + '</section>';
  }
  function productPresentationMarkup(data,productCode){var product=(data.product_presentations||{})[productCode],actions=(data.product_offer_actions||{})[productCode]||[];if(!product)return '';var features=(product.features||[]).map(function(item){return '<li><strong>'+esc(item.name)+'</strong><span>'+esc(item.description)+'</span></li>';}).join('');var program=(product.program||[]).map(function(item){return '<li><strong>'+esc(item.title)+'</strong><span>'+esc(item.description)+'</span></li>';}).join('');var canonical=product.canonical_html?'<div class="mc-product-section edb-program-card" data-program-card="'+esc(productCode)+'">'+product.canonical_html+'</div>':'<p class="mc-product-intro">'+esc(product.intro)+'</p><section class="mc-product-section"><h2>Что вы получите</h2><ul class="mc-product-features">'+features+'</ul></section><section class="mc-product-section"><h2>Программа</h2><ul class="mc-product-program">'+program+'</ul></section>';var buttons=actions.map(function(action){var note=action.composition==='single'?'Отдельно':'В составе «'+esc(action.title)+'»';var saving=action.saving>0?' <small>вместо '+money(action.standard_price)+' · выгода '+action.saving_percent+'%</small>':'';return '<div class="mc-product-action"><p>'+note+saving+'</p><button type="button" class="mc-product-buy '+(action.composition==='single'?'':'secondary')+'" data-product-buy="'+esc(action.offer_code)+'" data-offer-title="'+esc(action.title)+'" data-offer-amount="'+esc(action.price)+'" data-staged="'+String(Boolean(data.staged_upsells))+'" data-offer-price="'+esc(money(action.price))+'">Хочу · '+money(action.price)+'</button></div>';}).join('');var timer=data.expires_at?'<div class="mc-countdown mc-product-countdown" role="timer"></div>':'';return '<section class="mc-product-sheet '+(product.canonical_html?'has-canonical-program-card':'')+'"><span class="mc-offer-kind">Дополнение к мастер-классу</span><h1>'+esc(product.name)+'</h1>'+(product.canonical_html?'':'<p class="lead">'+esc(product.description)+'</p>')+canonical+timer+'<section class="mc-product-actions">'+buttons+'</section></section>';}
  window.EdabalansMasterclassOfferView={markup:offerMarkup,productPresentationMarkup:productPresentationMarkup,headerMarkup:offerPageHeaderMarkup,showAccountProduct:showAccountProduct,openProduct:openOfferProduct,checkout:nativeCheckout};
  function checkoutOffer(code,refresh,peek,button,offerContext){var checkoutContext=offerContext||ctx,account=Boolean(checkoutContext.accountOffer),path=account?'/api/masterclass/account-offers/checkout':'/api/masterclass/checkout',body=account?{email:email,offer_code:code,focus_product_code:checkoutContext.focusProductCode}:{email:email,placement:checkoutContext.placement||'offers-hub',placement_token:checkoutContext.placementToken||'',offer_code:code};if(identity.source==='native'){var endpoint=account?'/api/payments/robokassa/account-offers/checkout':'/api/payments/robokassa/course-offers/checkout',nativeBody=account?{offer_code:code,focus_product_code:checkoutContext.focusProductCode||null}:{offer_code:code,placement:body.placement,placement_token:body.placement_token};if(button&&button.dataset.offerAmount&&(button.dataset.staged==='true'||(account&&code.startsWith('upgrade:'))))nativeBody.expected_price=Number(button.dataset.offerAmount);return nativeCheckout(endpoint,nativeBody,button&&button.dataset.offerTitle||'Дополнение к программе',button&&button.dataset.offerPrice||'').then(function(result){if(result!==null)watchPurchase(code,refresh,peek,account,checkoutContext);});}return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(result){openTildaCart(result.cart_command);watchPurchase(code,refresh,peek,account,checkoutContext);});}
  function openOfferProduct(data,productCode,opener,options){
    options=options||{};
    if(activeProductClose)activeProductClose();
    var markup=productPresentationMarkup(data,productCode);
    if(!markup)return;
    var overlay=document.createElement('div');
    overlay.className='mc-product-overlay';
    overlay.innerHTML='<button type="button" class="mc-product-overlay__backdrop" tabindex="-1" aria-label="Закрыть описание"></button><section class="mc-product-overlay__dialog" role="dialog" aria-modal="true" aria-label="'+esc(data.product_presentations[productCode].name)+'"><button type="button" class="mc-product-overlay__close" aria-label="Закрыть описание">×</button>'+markup+'</section>';
    (options.container||root().querySelector('.mc')).appendChild(overlay);
    document.documentElement.classList.add('mc-product-overlay-open');
    var stopTimer=countdown(data.expires_at,overlay.querySelector('.mc-product-countdown'),options.refresh);
    function close(){
      if(stopTimer)stopTimer();
      overlay.remove();
      document.documentElement.classList.remove('mc-product-overlay-open');
      document.removeEventListener('keydown',onKeydown);
      window.removeEventListener('edabalans:app-dispose',close);
      activeProductClose=null;
      if(options.onClose)options.onClose();
      if(opener&&opener.isConnected)opener.focus();
    }
    function onKeydown(event){
      if(event.key==='Escape'){event.preventDefault();close();}
      if(event.key==='Tab'){
        var items=Array.prototype.filter.call(overlay.querySelectorAll('.mc-product-overlay__dialog button:not([hidden]), .mc-product-overlay__dialog a[href]'),function(item){return item.getClientRects().length;});
        if(!items.length)return;
        if(event.shiftKey&&document.activeElement===items[0]){event.preventDefault();items[items.length-1].focus();}
        else if(!event.shiftKey&&document.activeElement===items[items.length-1]){event.preventDefault();items[0].focus();}
      }
    }
    activeProductClose=close;
    document.addEventListener('keydown',onKeydown);
    window.addEventListener('edabalans:app-dispose',close);
    overlay.querySelector('.mc-product-overlay__close').onclick=close;
    overlay.querySelector('.mc-product-overlay__backdrop').onclick=close;
    overlay.querySelector('.mc-product-overlay__close').focus();
    var canonical=overlay.querySelector('.edb-program-card');
    if(canonical&&window.EdabalansProgramCard)window.EdabalansProgramCard.enhance(canonical,productCode);
    Array.prototype.forEach.call(overlay.querySelectorAll('[data-product-buy]'),function(button){button.onclick=function(){var offerCode=button.dataset.productBuy;close();options.buy(offerCode,button).catch(function(){});};});
  }

  function showAccountProduct(productCode,opener){
    var accountContext={accountOffer:true,focusProductCode:productCode,accountUrl:'/lk',purchaseReturnUrl:location.href};
    function peek(){return api('/api/masterclass/account-offers?email='+encodeURIComponent(email)+'&focus_product_code='+encodeURIComponent(productCode))}
    function refresh(){return showAccountProduct(productCode,opener)}
    return peek().then(function(data){
      if(opener&&!opener.isConnected)return;
      if(!(data.product_presentations||{})[productCode])throw new Error('Описание курса пока недоступно');
      var container=document.createElement('div');container.className='mc mc-offer-page account-sale-host';
      document.getElementById('account-app').appendChild(container);
      openOfferProduct(data,productCode,opener,{container:container,refresh:refresh,onClose:function(){container.remove()},buy:function(code,details){return checkoutOffer(code,refresh,peek,details,accountContext)}});
    });
  }
  function offerCards(data,heading,refresh,peek){
    if(activeProductClose)activeProductClose();
    function bind(){
      Array.prototype.forEach.call(root().querySelectorAll('[data-offer]'),function(button){button.onclick=function(){checkoutOffer(button.dataset.offer,refresh,peek,button).catch(function(){});};});
      Array.prototype.forEach.call(root().querySelectorAll('[data-product-info]'),function(button){button.onclick=function(){openOfferProduct(data,button.dataset.productInfo,button,{refresh:refresh,buy:function(code,details){return checkoutOffer(code,refresh,peek,details)}});};});
      var accountBack=root().querySelector('[data-account-back]');
      if(accountBack)accountBack.onclick=function(){location.href=ctx.accountUrl||location.href;};
    }
    layout(offerPageTitle(heading),'',offerMarkup(data));
    var page=root().querySelector('.mc');
    page.classList.add('mc-offer-page','mc-offer-page--compact');
    page.querySelector('.lead').remove();
    if(ctx.accountOffer) {
      page.querySelector('h1').insertAdjacentHTML('afterend',
        '<button type="button" class="mc-offer-close" data-account-back aria-label="Закрыть и вернуться в личный кабинет">×</button>');
    }
    countdown(data.expires_at,root().querySelector('#mc-timer'),refresh);
    bind();
  }
  function offers(){function peek(){if(ctx.accountOffer){var focus=String(ctx.focusProductCode||'');return api('/api/masterclass/account-offers?email='+encodeURIComponent(email)+(focus?'&focus_product_code='+encodeURIComponent(focus):''));}return api('/api/masterclass/offers?email='+encodeURIComponent(email)+'&placement='+encodeURIComponent(ctx.placement||'offers-hub')+'&placement_token='+encodeURIComponent(ctx.placementToken||''));}function load(){return peek().then(function(d){if(d.legacy_upgrade){layout('Переход на обновляемый доступ','Получите все самостоятельные программы одним пакетом.','<section class="mc-card"><p><a href="'+esc(ctx.accountUrl||'/lk')+'">Посмотреть полный пакет и цену в личном кабинете →</a></p></section>');return d;}offerCards(d,null,load,peek);return d;}).catch(function(e){fail(e);throw e;});}load();}
  function publicTariffMarkup(data){var cards=(data.tariffs||[]).map(function(tariff){var old=tariff.compare_at_amount&&Number(tariff.compare_at_amount)>Number(tariff.sale_amount)?'<span class="offer-old">'+money(tariff.compare_at_amount)+'</span>':'';var date=tariff.group_start_date?new Date(tariff.group_start_date+'T06:00:00+03:00').toLocaleDateString('ru-RU',{day:'numeric',month:'long',timeZone:'Europe/Moscow'}):'';var action;if(tariff.sales_closed){action='<span>'+(date?'Набор завершён':'Пока нет свободных мест')+'</span>'}else if(date||tariff.course_support_amount){action='<a class="button" href="/#pricing">'+(date?'Забронировать':'Выбрать вариант')+'</a>'}else{action='<button data-tariff="'+esc(tariff.code)+'" data-tariff-title="'+esc(tariff.name)+'" data-tariff-price="'+esc(money(tariff.sale_amount))+'">Хочу</button>'}return '<article class="mc-offer-card"><div class="mc-offer-copy"><span class="mc-offer-kind">Тариф Мастер-класса</span><h2>'+esc(tariff.name)+'</h2><p>'+esc(tariff.descriptor)+'</p>'+(date?'<p>Старт '+esc(date)+' в 06:00 мск</p>':'')+'</div><div class="mc-offer-terms"><div class="mc-offer-prices">'+old+'<strong class="offer-price">'+money(tariff.sale_amount)+'</strong></div>'+action+'</div></article>';}).join('');return '<section class="mc-offers"><div class="offer-grid">'+cards+'</div><div class="mc-public-program"><p>Хотите сначала разобраться в программе?</p><a class="button" href="/">Подробнее о программе</a></div></section>';}
  function publicTariffs(){var back='<button type="button" class="mc-product-back" data-account-back>← Личный кабинет</button>';api('/api/pricing/site').then(function(data){layout('Мастер-класс','Три базовых тарифа с главной страницы.',back+publicTariffMarkup(data));root().querySelector('.mc').classList.add('mc-offer-page');root().querySelector('[data-account-back]').onclick=function(){location.href=ctx.accountUrl||location.href;};Array.prototype.forEach.call(root().querySelectorAll('[data-tariff]'),function(button){button.onclick=function(){nativeCheckout('/api/payments/robokassa/account-tariffs/checkout',{price_code:button.dataset.tariff},button.dataset.tariffTitle,button.dataset.tariffPrice).catch(function(){});};});}).catch(fail);}
  function gate(part){function peek(){return api('/api/masterclass/gate/'+part+'?email='+encodeURIComponent(email)+'&placement_token='+encodeURIComponent(ctx.placementToken||''));}function itemCards(items){var soon=(items||[]).filter(function(item){return item.status==='soon'||!item.openable;});if(!soon.length)return'<p>Здесь появятся карточки рецептов. Уже открытый доступ сохранится.</p>';return'<div class="mc-recipe-items">'+soon.map(function(item){return'<div class="mc-recipe-item soon" aria-disabled="true"><span>'+esc(item.title)+'</span><strong>Скоро</strong></div>'}).join('')+'</div>';}function load(){return peek().then(function(d){if(d.allowed){layout(esc(d.title||'Рецепты'),'Этот раздел входит в ваш тариф.','<section class="mc-card"><h2>Подборка открыта</h2><p>'+esc(d.message)+'</p>'+itemCards(d.items)+'</section>');}else{offerCards(d.offer,d.editorialTitle||'Рецепты пока недоступны',load,peek);if(d.editorialHtml){var prelude=document.createElement('article');prelude.className='article special-material-prelude';prelude.innerHTML=d.editorialHtml;root().querySelector('.mc').insertBefore(prelude,root().querySelector('.mc').firstChild);}}return d;}).catch(function(e){fail(e);throw e;});}load();}
  if(ctx.app==='onboarding-questionnaire')questionnaire('onboarding');else if(ctx.app==='closing-review')questionnaire('closing-review');else if(ctx.app==='masterclass-offers')(ctx.publicMasterclass?publicTariffs:offers)();else if(ctx.app==='recipes-part-1')gate(1);else if(ctx.app==='recipes-part-2')gate(2);
}());
