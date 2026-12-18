(function(){
  'use strict';
  var ctx=window.EdabalansAppContext||{}, identity=window.EdabalansIdentity||{}, email=identity.email||'', sessionToken=identity.sessionToken||'', purchasePoll=null, activeProductClose=null, stopOfferTimer=null;
  var API=window.EdabalansAppHost||location.origin;
  if(!document.getElementById('edabalans-masterclass-css')){var css=document.createElement('link');css.id='edabalans-masterclass-css';css.rel='stylesheet';css.href=API+'/assets/masterclass.css?v=20261218-offer-description-full-width';document.head.appendChild(css);}
  function root(){return document.getElementById(ctx.app+'-app');}
  function esc(v){return String(v||'').replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  async function api(path,options){options=options||{};options.headers=options.headers||{};if(sessionToken)options.headers.Authorization='Bearer '+sessionToken;var r=await fetch(API+path,options).catch(function(error){error.questionnaireConnectionFailed=true;throw error});var j=await r.json().catch(function(error){error.status=r.status;if(options.method&&options.method!=='GET'&&(error.name==='TypeError'||error.name==='AbortError'))error.questionnaireConnectionFailed=true;throw error});if(r.status===401&&sessionToken){try{localStorage.removeItem('edabalans_identity_v1');}catch(e){}throw Object.assign(new Error('Сессия входа закончилась. Обновите страницу и подтвердите email ещё раз.'),{status:401});}if(!r.ok){var error=new Error(j.detail||j.error||'Ошибка сервера');error.status=r.status;error.detail=j.detail;throw error;}return j;}
  function layout(title,lead,body){root().innerHTML='<main class="mc"><h1>'+esc(title)+'</h1><p class="lead">'+esc(lead)+'</p>'+body+'</main>';}
  function fail(e){layout('Не удалось открыть приложение',String(e.message||e),'<section class="mc-card mc-error">Если ошибка повторится, напишите мне: <b>@FitnessSergey</b></section>');}
  function questionnaireSaveMessage(error,action){
    if(error?.questionnaireConnectionFailed||error?.status===408||error?.status===504)return 'Не удалось связаться с сервером. Если включён VPN, попробуйте выключить его. '+action;
    if(error?.messengerNotLinked)return 'Мессенджер не подключён к личному кабинету. Напишите мне: @FitnessSergey.';
    if(error?.detail==='questionnaire choice is already completed')return 'Вариант ответа уже выбран. Вернитесь к материалам дня, чтобы продолжить.';
    if(error?.detail==='unknown question')return 'Вопрос больше недоступен. Ответ остался в форме. Напишите мне.';
    if(error?.status===401)return 'Сессия входа закончилась. Войдите в личный кабинет, чтобы сохранить изменения.';
    if(error?.status===403)return 'Анкета сейчас недоступна. Проверьте доступ к материалу.';
    if(error?.status===422)return 'Проверьте заполненные ответы и повторите действие.';
    if(error?.status===429)return 'Слишком много запросов. Подождите немного. '+action;
    return 'Неизвестная ошибка. Напишите мне.';
  }
  function reportQuestionnaireFailure(action,error){
    if(error?.messengerNotLinked||error?.name==='AbortError'||[400,401,403,409,413,415,422,429].includes(error?.status))return;
    if(error?.questionnaireConnectionFailed||(error?.name==='TypeError'&&error.status>0&&error.status<400))error.noResponse=true;
    window.EdabalansBrowserErrors?.report(action,error,{surface:'masterclass-course'});
  }
  function questionnaire(kind){api('/api/masterclass/questionnaires/'+kind+'?email='+encodeURIComponent(email)).then(function(data){
    var copy=data.copy||{},help={};(copy.questions||[]).forEach(function(q){help[q.code]=q.promptHtml||''});var title=kind==='onboarding'?'Небольшая анкета перед началом':'Саморевью по итогам мастер-класса';
    var lead=kind==='onboarding'?'Отвечайте в свободной форме. Каждый ответ сохраняется отдельно и автоматически.':'Эта анкета нужна не только перед консультацией. Она поможет собрать выводы по мастер-классу, увидеть изменения и понять, что делать дальше.';
    var closingNote=kind==='closing-review'?'<section class="mc-card"><p>После заполнения бот пришлёт вам копию всех ответов. Можете сохранить её для себя или переслать мне в личные сообщения, если захотите обсудить ответы или получить консультацию.</p><p>После отправки откроется следующий материал — «Как проходит консультация».</p></section>':'<section class="mc-card"><p>После заполнения нажмите «Отправить в мессенджер». Анкета и основная информация о вас отправятся в мессенджер, который вы подключили к личному кабинету.</p></section>';
    if(typeof copy.noteHtml==='string')closingNote='<section class="mc-card">'+copy.noteHtml+'</section>';layout(copy.title||title,lead,'<div class="mc-questionnaire">'+data.questions.map(function(q,i){return '<section class="mc-question"><h2><span>'+(i+1)+'.</span> '+esc(q.title)+'</h2>'+(help[q.code]||'<p>'+esc(q.prompt)+'</p>')+'<textarea data-code="'+esc(q.code)+'">'+esc(q.answer)+'</textarea></section>';}).join('')+'</div>'+closingNote+'<div class="mc-actions"><button id="mc-submit">'+esc(copy.button||(kind==='onboarding'?'Отправить в мессенджер':'Получить саморевью в Telegram'))+'</button></div><p class="save" id="mc-status">Ответы сохраняются автоматически</p>');
    if(typeof copy.leadHtml==='string')root().querySelector('.lead').outerHTML='<div class="lead"'+(!copy.leadHtml?' hidden':'')+'>'+copy.leadHtml+'</div>';if(kind==='onboarding')window.EdabalansQuestionnairePerson.render(root().querySelector('.mc-questionnaire'),data);var fields=Array.from(root().querySelectorAll('textarea,[data-person-field]')),status=root().querySelector('#mc-status'),submit=root().querySelector('#mc-submit'),submitting=false;
    function saveAnswer(field,answerText){return api('/api/masterclass/questionnaires/'+kind+'/answer',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email,question_code:field.dataset.code,answer_text:answerText})})}
    function showStatus(){
      if(submitting||!status.isConnected)return;
      var failed=fields.filter(function(field){return field.saveFailure});
      if(failed.length){
        status.textContent=questionnaireSaveMessage(failed[0].saveFailure,'Нажмите «Повторить».')+' ';
        var retry=document.createElement('button');retry.type='button';retry.textContent='Повторить';retry.onclick=function(){failed.forEach(queueAnswer)};status.appendChild(retry);
      }else status.textContent=fields.some(function(field){return field.savePending})?'Сохраняю…':'Ответы сохранены';
    }
    function queueAnswer(field){
      clearTimeout(field.saveTimer);field.saveTimer=null;field.saveFailure=null;field.savePending=true;var answerText=field.value;
      var request=Promise.resolve(field.saveRequest).catch(function(){}).then(function(){return saveAnswer(field,answerText)});
      field.saveRequest=request;showStatus();
      request.then(function(){if(field.saveRequest===request){field.saveFailure=null;field.savePending=Boolean(field.saveTimer);showStatus()}}).catch(function(error){if(field.saveRequest===request&&!field.saveTimer){field.savePending=false;field.saveFailure=error;if(!submitting&&status.isConnected)reportQuestionnaireFailure('app-save',error);showStatus()}});
    }
    fields.forEach(function(field){field.addEventListener('input',function(){field.saveFailure=null;clearTimeout(field.saveTimer);field.savePending=true;field.saveTimer=setTimeout(function(){queueAnswer(field)},500);showStatus()})});
    async function saveAll(){await Promise.all(fields.map(function(field){clearTimeout(field.saveTimer);field.saveTimer=null;var answerText=field.value;field.saveFailure=null;field.savePending=true;var request=Promise.resolve(field.saveRequest).catch(function(){}).then(function(){return saveAnswer(field,answerText)}).then(function(result){if(field.saveRequest===request)field.savePending=Boolean(field.saveTimer);return result}).catch(function(error){if(field.saveRequest===request&&!field.saveTimer){field.savePending=false;field.saveFailure=error}throw error});field.saveRequest=request;return request}));}
    submit.onclick=async function(){if(submitting)return;submitting=true;submit.disabled=true;var disabled=fields.map(function(field){var previous=field.disabled;field.disabled=true;return previous});status.textContent='Сохраняю…';try{await saveAll();var result=await api('/api/masterclass/questionnaires/'+kind+'/submit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email})});if(kind==='onboarding'){if(result.messenger_link_status!=='queued')throw Object.assign(new Error('Не найден мессенджер, подключённый к личному кабинету. Напишите мне: @FitnessSergey'),{messengerNotLinked:true});layout('Анкета отправлена','Анкета и основная информация о вас отправлены в мессенджер, который вы подключили к личному кабинету.','');window.dispatchEvent(new CustomEvent('edabalans:app-completed',{detail:{app:'onboarding-questionnaire'}}));}else{layout('Саморевью сохранено','Копия придёт вам в Telegram.','<section class="mc-card"><p>Можете оставить её себе или переслать мне в личные сообщения, если захотите обсудить ответы или получить консультацию.</p><p><a href="'+esc(data.consultation_description_url||'#')+'">Как проходит консультация</a></p></section>');window.dispatchEvent(new CustomEvent('edabalans:app-completed',{detail:{app:'closing-review'}}));}}catch(e){reportQuestionnaireFailure('app-save',e);status.textContent=questionnaireSaveMessage(e,'Нажмите «'+submit.textContent+'» ещё раз.');}finally{submitting=false;submit.disabled=false;fields.forEach(function(field,index){field.disabled=disabled[index]});}};
  }).catch(function(error){if(root()?.isConnected){reportQuestionnaireFailure('app-load',error);fail(error)}});}
  function countdown(value,node,onExpire){if(!value||!node)return;var end=new Date(value),timerId=null,disposed=false,productTimer=node.classList.contains('mc-product-countdown'),exact=end.toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});function cleanup(){disposed=true;if(timerId)clearInterval(timerId);window.removeEventListener('edabalans:app-dispose',dispose)}function dispose(){cleanup()}function tick(){if(disposed)return;var left=end-new Date();if(left<=0){cleanup();var appRoot=root();if(!appRoot)return;node.innerHTML='<span>Срок предложения завершён</span><button type="button" class="mc-refresh-offers">Обновить цены</button>';Array.prototype.forEach.call(appRoot.querySelectorAll('[data-offer]'),function(button){button.disabled=true;});if(onExpire)node.querySelector('.mc-refresh-offers').onclick=onExpire;return;}var total=Math.floor(left/6e4),days=Math.floor(total/1440),hours=Math.floor(total%1440/60),minutes=total%60;node.innerHTML=productTimer?'<span>Цена до '+esc(exact)+'</span>':'<span>Цена действует до '+esc(exact)+' по вашему времени</span><strong>Осталось: '+(days?days+' дн. ':'')+hours+' ч '+minutes+' мин</strong>';}window.addEventListener('edabalans:app-dispose',dispose);tick();if(end>new Date())timerId=setInterval(tick,60000);return cleanup;}
  function money(value){return Number(value||0).toLocaleString('ru-RU')+' ₽';}
  function offerPageTitle(heading){return heading||'Можно добавить к Мастер-классу';}
  function offerPageHeaderMarkup(){return '<h1>'+esc(offerPageTitle())+'</h1>';}
  function openTildaCart(command){var match=/^#order:([^=]+)=(\d+(?:\.\d+)?)$/.exec(String(command||''));if(match&&typeof window.tcart__addProduct==='function'&&typeof window.tcart__openCart==='function'){window.tcart__addProduct({name:match[1],price:Number(match[2]),quantity:1});window.tcart__openCart();return;}location.hash=command;}
  function submitPaymentForm(paymentForm){var form=document.createElement('form');form.method=paymentForm.method||'POST';form.action=paymentForm.action;Object.keys(paymentForm.fields||{}).forEach(function(name){var input=document.createElement('input');input.type='hidden';input.name=name;input.value=String(paymentForm.fields[name]);form.appendChild(input);});document.body.appendChild(form);form.submit();}
  let saleDialogId = 0;
  function saleDialog(host, title, markup, opener, options) {
    options = options || {};
    const id = 'mc-sale-title-' + (++saleDialogId);
    const dialog = document.createElement('dialog');
    dialog.className = 'mc mc-offer-page mc-offer-page--compact mc-sale-dialog' + (options.wide ? ' mc-sale-dialog--wide' : options.compact ? ' mc-sale-dialog--small' : '');
    dialog.setAttribute('aria-labelledby', id);
    dialog.innerHTML = '<header class="mc-sale-header"><h1 id="' + id + '">' + esc(title)
      + '</h1><button type="button" class="mc-sale-close" autofocus aria-label="Закрыть"><svg aria-hidden="true"><use href="'
      + esc(API) + '/assets/ui-icons/lucide.svg#x"/></svg></button></header><div class="mc-sale-body">'
      + markup + '</div>';
    const reopen = document.createElement('button');
    reopen.type = 'button';
    reopen.className = 'mc-sale-trigger';
    reopen.textContent = title;
    function open() {
      if (!dialog.isConnected || dialog.open) return;
      dialog.showModal();
      requestAnimationFrame(function(){
        if (dialog.open && !dialog.contains(document.activeElement)) closeButton.focus();
      });
    }
    function close() { dialog.close(); }
    const closeButton = dialog.querySelector('.mc-sale-close');
    closeButton.onclick = close;
    reopen.onclick = open;
    dialog.addEventListener('keydown', function(event) {
      if (event.key !== 'Escape' || event.defaultPrevented
        || event.target.closest('dialog') !== dialog) return;
      event.preventDefault();
      event.stopPropagation();
      close();
    });
    let downOnBackdrop = false;
    dialog.addEventListener('pointerdown', function(event) { downOnBackdrop = event.target === dialog; });
    dialog.addEventListener('click', function(event) {
      if (event.target !== dialog || !downOnBackdrop) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) close();
    });
    dialog.addEventListener('close', function() {
      if (options.onClose) options.onClose();
      if (opener && opener.isConnected && opener !== document.body) opener.focus();
      else if (reopen.isConnected) reopen.focus();
    });
    host.replaceChildren();
    if (!options.modalOpener) host.appendChild(reopen);
    host.appendChild(dialog);
    open();
    return dialog;
  }
  function reportCheckout(action, error) {
    var diagnostic = error;
    // The payment API also returns 422 for internal configuration failures.
    if (action === 'checkout-start' && error?.status === 422 && [
        'Не заполнены реквизиты магазина Robokassa',
        'Не поддерживается алгоритм подписи Robokassa',
        'Не заполнена ставка налога для чека Robokassa',
        'Не настроен сертификат ResultUrl2',
        'Сертификат ResultUrl2 не содержит RSA-ключ',
        'Заказ Robokassa сформирован не полностью',
      ].includes(error.detail)) diagnostic = {status: 500};
    if (diagnostic?.status >= 400 && diagnostic.status < 500 && ![404, 408].includes(diagnostic.status)) return;
    if (error?.name === 'TypeError' && (error.status < 400 || (!error.status && error.questionnaireConnectionFailed))) {
      diagnostic = {noResponse: true};
    }
    window.EdabalansBrowserErrors?.report(action, diagnostic, {surface: 'checkout'});
  }
  function nativeCheckout(endpoint,body,title,amount){
    return new Promise(function(resolve,reject){
      var overlay=document.createElement('div');
      overlay.className='mc-native-checkout';
      overlay.innerHTML='<div class="mc-native-checkout__backdrop"></div><section class="mc-native-checkout__dialog" role="dialog" aria-modal="true" aria-label="Переход к оплате"><button type="button" class="mc-native-checkout__close" aria-label="Закрыть">×</button><h2>Переход к оплате</h2><p>'+esc(title)+'</p><p class="mc-native-checkout__amount">'+esc(amount)+'</p>'+
        '<label><input type="checkbox" name="accept_offer"> Я принимаю <a href="/legal/offer" target="_blank" rel="noopener">публичную оферту</a>.</label>'+
        '<label><input type="checkbox" name="data_consent"> Я даю <a href="/legal/consent" target="_blank" rel="noopener">согласие на обработку персональных данных</a>.</label>'+
        '<p class="mc-native-checkout__error" aria-live="polite"></p><button type="button" class="mc-native-checkout__submit">Перейти к оплате</button></section>';
      var modal = document.createElement('dialog');
      modal.className = 'mc-native-checkout-modal';
      modal.setAttribute('aria-label','Переход к оплате');
      overlay.querySelector('[role=dialog]').removeAttribute('role');
      overlay.querySelector('[aria-modal]').removeAttribute('aria-modal');
      var opener = document.activeElement;
      modal.appendChild(overlay);
      document.body.appendChild(modal);
      modal.showModal();
      var closeButton=overlay.querySelector('.mc-native-checkout__close');
      var offer=overlay.querySelector('[name="accept_offer"]'), consent=overlay.querySelector('[name="data_consent"]');
      var error=overlay.querySelector('.mc-native-checkout__error'), submit=overlay.querySelector('.mc-native-checkout__submit');
      closeButton.focus();
      function close(){modal.close();}
      modal.addEventListener('close',function(){
        modal.remove();
        if (opener && opener.isConnected) opener.focus();
        resolve(null);
      },{once:true});
      closeButton.onclick=close;
      overlay.querySelector('.mc-native-checkout__backdrop').onclick=close;
      submit.onclick=function(){
        if(!offer.checked||!consent.checked){error.textContent='Примите оферту и подтвердите согласие на обработку данных.';return;}
        submit.disabled=true;
        submit.textContent='Создаю счёт…';
        var confirmed=Object.assign({},body,{accept_offer:offer.checked,data_consent:consent.checked});
        api(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(confirmed)}).then(function(result){
          if(body.expected_price!=null&&Number(result.amount)!==Number(body.expected_price))throw Object.assign(Error('Цена изменилась. Обновите предложение.'),{status:409});
          submitPaymentForm(result.payment_form);
        }).catch(function(cause){
          if (modal.open) reportCheckout('checkout-start', cause);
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
  function offerChecklist(items) {
    return items.length ? '<ul class="mc-offer-checklist" role="list">' +
      items.map(function (item) {
        const name = esc(item.name);
        const label = item.code === 'consultation' ? '<strong>' + name + '</strong>' : '<span>' + name + '</span>';
        const details = item.info ? '<button type="button" class="mc-offer-item-info" data-product-info="' + esc(item.code) +
          '" aria-label="Подробнее: ' + name + '" aria-haspopup="dialog"><svg aria-hidden="true"><use href="' +
          esc(API) + '/assets/ui-icons/lucide.svg#circle-help"/></svg></button>' : '';
        return '<li>' + label + details + '</li>';
      }).join('') + '</ul>' : '';
  }
  function offerDisplayTitle(offer, names) {
    if (offer.composition !== 'bundle') return names[offer.items?.[0]]?.full || offer.title;
    const codes = offer.items || [];
    const includesConsultation = codes.includes('consultation');
    if (codes.length === (includesConsultation ? 4 : 3) &&
        ['recipes', 'discussion', 'calories'].every(function (code) { return codes.includes(code); })) {
      return includesConsultation ? 'Все вместе с консультацией' : 'Все вместе без консультации';
    }
    const items = (offer.details || []).filter(function (item) { return item.code !== 'consultation'; });
    const programs = items.map(function (item) { return names[item.code]?.short || item.name; }).join(' + ');
    return includesConsultation && programs ? programs + ' + консультация' : programs || offer.title;
  }
  function offerAccessMarkup(owned, names) {
    if (!owned.length) return '';
    const tags = owned.map(function (product) {
      const isApp = product.code?.startsWith('app:');
      const name = names[product.code]?.short || product.name;
      const label = isApp && !/^Приложение(?:\s|:|$)/i.test(name) ? 'Приложение: ' + name : name;
      return '<li data-owned-product="' + esc(product.code) + '"' +
        (product.purchased ? ' title="Куплено"' : '') + '>' + esc(label) + '</li>';
    });
    return '<section class="mc-owned"><ul class="mc-owned-tags" role="list" aria-label="У вас уже есть">' +
      '<li class="mc-owned-title" aria-hidden="true">У вас уже есть:</li>' + tags.join('') + '</ul></section>';
  }
  function offerContactMarkup() {
    return '<p class="mc-offer-contact">Есть вопросы или сомневаетесь, что выбрать? Напишите мне лично в ' +
      '<a href="https://t.me/FitnessSergey" target="_blank" rel="noopener">Telegram</a> или в ' +
      '<a href="https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw" target="_blank" rel="noopener">MAX</a>. ' +
      'Расскажу, чем отличаются программы, и помогу понять, что подойдёт вам.</p>';
  }
  function offerMarkup(data) {
    var owned = data.owned_products || [];
    var ownedCodes = new Set(owned.map(function (product) { return product.code; }));
    var names = data.product_names || {};
    var ownedSection = offerAccessMarkup(owned, names);
    var courseApps = {training: 'app:strength', calories: 'app:metabolism'};
    var presentations = data.product_presentations || {};
    function checklistItem(code, name) {
      return {code: code, name: name, info: Boolean(presentations[code])};
    }
    function includedApp(code) {
      var app = courseApps[code];
      var name = names[app]?.full;
      return name && !ownedCodes.has(app) ? [checklistItem(app, name)] : [];
    }
    var timer = data.expires_at ? '<div class="mc-countdown" id="mc-timer" role="timer"></div>' : '';
    function renderCard(offer) {
      var bundle = offer.composition === 'bundle';
      var featured = offer.code === 'single:consultation' ? ' is-featured' : '';
      var product = !bundle && offer.items && offer.items[0];
      var title = offerDisplayTitle(offer, names);
      var hasPresentation = product && presentations[product];
      var info = hasPresentation ? '<button type="button" class="mc-offer-info" data-product-info="' + esc(product) +
        '" aria-haspopup="dialog"><span class="mc-offer-info-paren" aria-hidden="true">(</span>' +
        '<span class="mc-offer-info-full">подробное описание</span><span class="mc-offer-info-short">подробнее</span>' +
        '<svg aria-hidden="true"><use href="' + esc(API) + '/assets/ui-icons/lucide.svg#external-link"/></svg>' +
        '<span class="mc-offer-info-paren" aria-hidden="true">)</span>' +
        '<span class="mc-offer-info-context">: ' + esc(title) + '</span></button>' : '';
      var old = offer.saving > 0 ? '<span class="offer-old">' + money(offer.standard_price) + '</span>' : '';
      var saving = offer.saving > 0 ? '<span class="offer-saving">Выгода ' + offer.saving_percent + '%</span>' : '';
      var description = offer.description ? '<p>' + esc(offer.description) + '</p>' : '';
      var longText = offer.long_description && !hasPresentation ? '<p>' + esc(offer.long_description) + '</p>' : '';
      var contents = bundle
        ? (offer.details || []).flatMap(function (item) {
          return [checklistItem(item.code, names[item.code]?.full || item.name)].concat(includedApp(item.code));
        })
        : includedApp(product);
      return '<article class="mc-offer-card mc-offer-card--compact' + featured + (bundle ? ' mc-offer-card--bundle' : '') + '">'
        + '<div class="mc-offer-name"><div class="mc-offer-heading"><h3>' + esc(title) + '</h3>' +
        (bundle ? '<span class="mc-offer-bundle-label">' + (offer.saving > 0 ? 'Набором дешевле' : 'Набор') + '</span>' : info) + '</div>' +
        (bundle ? offerChecklist(contents) : '') + '</div>' +
        '<div class="mc-offer-pricing"><strong class="offer-price">' + money(offer.price) + '</strong>' +
        '<button type="button" class="mc-offer-buy" data-offer="' + esc(offer.code) + '" data-offer-title="' + esc(title) +
        '" data-offer-amount="' + esc(offer.price) + '" data-staged="' + String(Boolean(data.staged_upsells)) +
        '" data-offer-price="' + esc(money(offer.price)) + '">Хочу</button>' +
        (saving ? '<div class="mc-offer-discount">' + old + saving + '</div>' : '') + '</div>' +
        '<div class="mc-offer-details">' + description + (offer.access_note ? '<p>'+esc(offer.access_note)+'</p>' : '') + longText + (bundle ? '' : offerChecklist(contents)) + '</div></article>';
    }
    var singles = data.offers.filter(function (offer) { return offer.composition !== 'bundle'; });
    var bundles = data.offers.filter(function (offer) { return offer.composition === 'bundle'; });
    var cards = singles.concat(bundles).map(renderCard).join('');
    return '<section class="mc-offers"><div class="mc-offer-summary' + (timer ? ' has-timer' : '') + '">' + ownedSection + timer + '</div>' +
      (cards ? '<h2 class="mc-offer-list-title">Вы можете приобрести дополнительно:</h2>' +
        '<div class="offer-grid">' + cards + '</div>' :
        '<section class="mc-card mc-offer-empty"><h2>Подходящих предложений сейчас нет</h2></section>') +
      offerContactMarkup() + '</section>';
  }
  function productPresentationMarkup(data, productCode, dialogHeading) {
    const product = (data.product_presentations || {})[productCode];
    if (!product) return '';
    const actions = (data.product_offer_actions || {})[productCode] || [];
    const features = (product.features || []).map(function(item) {
      return '<li><strong>' + esc(item.name) + '</strong><span>' + esc(item.description) + '</span></li>';
    }).join('');
    const program = (product.program || []).map(function(item) {
      return '<li><strong>' + esc(item.title) + '</strong><span>' + esc(item.description) + '</span></li>';
    }).join('');
    const plainDescription = (product.full_description || '').trim();
    const publicContent = product.canonical_html
      ? '<div class="mc-product-section edb-program-card" data-program-card="' + esc(productCode) + '">' + product.canonical_html + '</div>'
      : '';
    const presentation = publicContent || (plainDescription ? '<div class="mc-product-section mc-product-plain">' +
      plainDescription.split(/\n\s*\n/).map(function (paragraph) { return '<p>' + esc(paragraph) + '</p>'; }).join('') + '</div>'
      : '<p class="mc-product-intro">' + esc(product.intro) + '</p><section class="mc-product-section"><h2>Что вы получите</h2>'
        + '<ul class="mc-product-features">' + features + '</ul></section><section class="mc-product-section"><h2>Программа</h2>'
        + '<ul class="mc-product-program">' + program + '</ul></section>');
    const buttons = actions.map(function(action) {
      const card = data.offers?.find(function (offer) { return offer.code === action.offer_code; });
      const title = card ? offerDisplayTitle(card, data.product_names || {}) : action.title;
      const note = action.composition === 'single' ? 'Отдельно' : 'В составе «' + esc(title) + '»';
      const saving = action.saving > 0
        ? '<span class="mc-offer-discount"><span class="offer-old">' + money(action.standard_price)
          + '</span><span class="offer-saving">Выгода ' + action.saving_percent + '%</span></span>'
        : '';
      const price = esc(money(action.price));
      return '<div class="mc-product-action"><p><span>' + note + '</span>' + saving + (card?.access_note && !product.access_note ? '<span class="mc-loyalty-access-note">'+esc(card.access_note)+'</span>' : '') + '</p>'
        + '<button type="button" class="mc-product-buy" data-product-buy="' + esc(action.offer_code)
        + '" data-offer-title="' + esc(title) + '" data-offer-amount="' + esc(action.price)
        + '" data-staged="' + String(Boolean(data.staged_upsells)) + '" data-offer-price="' + price
        + '">Купить · ' + price + '</button></div>';
    }).join('');
    const timer = data.expires_at ? '<div class="mc-countdown mc-product-countdown" role="timer"></div>' : '';
    return '<section class="mc-product-sheet ' + (product.canonical_html ? 'has-canonical-program-card' : '') + '">'
      + (dialogHeading ? '' : '<h1>' + esc(product.name) + '</h1>')
      + (product.canonical_html || plainDescription ? '' : '<p class="lead">' + esc(product.description) + '</p>')
      + (product.access_note ? '<p><strong>'+esc(product.access_note)+'</strong></p>' : '') + presentation + timer + (buttons ? '<section class="mc-product-actions">' + buttons + '</section>' : '') +
      offerContactMarkup() + '</section>';
  }
  window.EdabalansMasterclassOfferView={markup:offerMarkup,productPresentationMarkup:productPresentationMarkup,headerMarkup:offerPageHeaderMarkup,showAccountProduct:showAccountProduct,openProduct:openOfferProduct,openPreview:openOfferPreview,checkout:nativeCheckout};
  function checkoutOffer(code,refresh,peek,button,offerContext){var checkoutContext=offerContext||ctx,account=Boolean(checkoutContext.accountOffer),path=account?'/api/masterclass/account-offers/checkout':'/api/masterclass/checkout',body=account?{email:email,offer_code:code,focus_product_code:checkoutContext.focusProductCode}:{email:email,placement:checkoutContext.placement||'offers-hub',placement_token:checkoutContext.placementToken||'',offer_code:code};if(identity.source==='native'){var endpoint=account?'/api/payments/robokassa/account-offers/checkout':'/api/payments/robokassa/course-offers/checkout',nativeBody=account?{offer_code:code,focus_product_code:checkoutContext.focusProductCode||null}:{offer_code:code,placement:body.placement,placement_token:body.placement_token};if(button&&button.dataset.offerAmount&&(button.dataset.staged==='true'||(account&&code.startsWith('upgrade:'))))nativeBody.expected_price=Number(button.dataset.offerAmount);return nativeCheckout(endpoint,nativeBody,button&&button.dataset.offerTitle||'Дополнение к программе',button&&button.dataset.offerPrice||'').then(function(result){if(result!==null)watchPurchase(code,refresh,peek,account,checkoutContext);});}return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(result){openTildaCart(result.cart_command);watchPurchase(code,refresh,peek,account,checkoutContext);});}
  function openOfferProduct(data, productCode, opener, options) {
    options = options || {};
    const product = (data.product_presentations || {})[productCode];
    if (!product) return;
    if (activeProductClose) activeProductClose();

    const host = document.createElement('div');
    (options.container || root()).appendChild(host);
    let purchaseButton;
    let stopTimer;
    function cleanup() {
      if (!host.isConnected && activeProductClose !== close) return;
      if (stopTimer) stopTimer();
      window.removeEventListener('edabalans:app-dispose', close);
      if (activeProductClose === close) activeProductClose = null;
      host.remove();
      if (options.onClose) options.onClose();
    }
    const dialog = saleDialog(host, product.name, productPresentationMarkup(data, productCode, true), opener, {
      modalOpener: true,
      onClose: function() {
        cleanup();
        if (purchaseButton) queueMicrotask(function() {
          options.buy(purchaseButton.dataset.productBuy, purchaseButton).catch(function(){});
        });
      },
    });
    function close() {
      if (dialog.open) dialog.close();
      cleanup();
    }
    dialog.classList.add('mc-sale-dialog--product');
    activeProductClose = close;
    window.addEventListener('edabalans:app-dispose', close);
    stopTimer = countdown(data.expires_at, dialog.querySelector('.mc-product-countdown'), options.refresh);
    const canonical = dialog.querySelector('.edb-program-card');
    if (canonical && window.EdabalansProgramCard) window.EdabalansProgramCard.enhance(canonical, productCode);
    dialog.querySelectorAll('[data-product-buy]').forEach(function(button) {
      if (!options.buy) button.disabled = true;
      else button.onclick = function() {
        purchaseButton = button;
        dialog.close();
      };
    });
  }

  function openOfferPreview(opener, stages, load, signal) {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const dialog = saleDialog(host, offerPageTitle(),
      '<div data-preview-offers aria-live="polite"></div>', opener, {
        modalOpener: true, onClose: function() {
          if (activeProductClose && host.querySelector('.mc-sale-dialog--product')) activeProductClose();
          if (signal) signal.removeEventListener('abort', close);
          host.remove();
        },
      });
    const header = dialog.querySelector('.mc-sale-header');
    header.classList.add('mc-sale-header--preview');
    const stageBar = document.createElement('nav');
    stageBar.className = 'mc-preview-stages';
    stageBar.setAttribute('aria-label', 'Этапы допродаж');
    header.appendChild(stageBar);
    const content = dialog.querySelector('[data-preview-offers]');
    const buttons = Object.entries(stages).map(function([stage, label]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.disabled = !load;
      button.setAttribute('aria-pressed', 'false');
      button.onclick = function() { render(button, stage); };
      stageBar.appendChild(button);
      return [button, stage];
    });
    function close() { dialog.close(); }
    if (signal) signal.addEventListener('abort', close, {once:true});
    let lastRequest = 0;
    async function render(selected, stage) {
      const current = ++lastRequest;
      for (const [button] of buttons) button.setAttribute('aria-pressed', String(button === selected));
      content.textContent = 'Загружаю предложения…';
      try {
        const data = await load(stage);
        if (!dialog.open || current !== lastRequest) return;
        content.innerHTML = offerMarkup(data);
        content.querySelectorAll('[data-offer]').forEach(function(button) { button.disabled = true; });
        content.querySelectorAll('[data-product-info]').forEach(function(button) {
          button.onclick = function() {
            openOfferProduct(data, button.dataset.productInfo, button, {container: host});
          };
        });
      } catch (error) {
        if (dialog.open && current === lastRequest) content.textContent = error.message;
      }
    }
    if (load) render(...buttons[0]);
    else content.textContent = 'Выберите входной тариф в матрице, чтобы увидеть предложения.';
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
    if(stopOfferTimer)stopOfferTimer();
    function bind(){
      Array.prototype.forEach.call(root().querySelectorAll('[data-offer]'),function(button){button.onclick=function(){checkoutOffer(button.dataset.offer,refresh,peek,button).catch(function(){});};});
      Array.prototype.forEach.call(root().querySelectorAll('[data-product-info]'),function(button){button.onclick=function(){openOfferProduct(data,button.dataset.productInfo,button,{refresh:refresh,buy:function(code,details){return checkoutOffer(code,refresh,peek,details)}});};});
      var accountBack=root().querySelector('[data-account-back]');
      if(accountBack)accountBack.onclick=function(){location.href=ctx.accountUrl||location.href;};
    }
    var host = root();
    var embeddedHomepage = Boolean(host.closest('#pricing'));
    var page = host.querySelector('.mc-sale-dialog:not(.mc-sale-dialog--product)');
    if (embeddedHomepage) {
      host.innerHTML = '<section class="mc mc-offer-page mc-offer-page--compact mc-offer-page--inline">' +
        offerMarkup(data) + '</section>';
    } else if (page) {
      page.querySelector('.mc-sale-body').innerHTML = offerMarkup(data);
    } else {
      page = saleDialog(host, offerPageTitle(heading), offerMarkup(data),
        host.edabalansOfferOpener || document.activeElement, {
          modalOpener: host.edabalansOfferOpener,
          onClose: host.edabalansOfferOpener ? function() {
            if (activeProductClose) activeProductClose();
            if (stopOfferTimer) stopOfferTimer();
            if (purchasePoll) { clearInterval(purchasePoll); purchasePoll = null; }
            host.remove();
          } : null,
        });
    }
    stopOfferTimer=countdown(data.expires_at,root().querySelector('#mc-timer'),refresh);
    bind();
  }
  function offers() {
    var host = root();
    function peek() {
      if (ctx.accountOffer) {
        var focus = String(ctx.focusProductCode || '');
        return api('/api/masterclass/account-offers?email=' + encodeURIComponent(email)
          + (focus ? '&focus_product_code=' + encodeURIComponent(focus) : ''));
      }
      return api('/api/masterclass/offers?email=' + encodeURIComponent(email)
        + '&placement=' + encodeURIComponent(ctx.placement || 'offers-hub')
        + '&placement_token=' + encodeURIComponent(ctx.placementToken || ''));
    }
    function load() {
      return peek().then(function(data) {
        if (!host.isConnected) return data;
        if (data.legacy_upgrade) {
          const title = 'Переход на обновляемый доступ';
          const message = '<p>Получите все самостоятельные программы одним пакетом.</p><a class="mc-sale-link" href="'
            + esc(ctx.accountUrl || '/lk') + '">Посмотреть полный пакет и цену</a>';
          if (host.closest('#pricing')) {
            layout(title, '', message);
          } else {
            saleDialog(host, title, message, host.edabalansOfferOpener, {
              modalOpener: host.edabalansOfferOpener,
              onClose: host.edabalansOfferOpener ? function() { host.remove(); } : null,
            });
          }
        } else {
          offerCards(data, null, load, peek);
        }
        return data;
      }).catch(function(error) {
        if (!host.isConnected) return null;
        reportCheckout('checkout-prices', error);
        if (host.closest('#pricing')) {
          fail(error);
          return null;
        }
        const previous = host.querySelector('.mc-sale-dialog');
        const message = '<p>' + esc(error.message || 'Не удалось загрузить предложения') + '</p>'
          + '<button type="button" class="mc-sale-trigger" data-sale-retry>Повторить</button>';
        const dialog = previous || saleDialog(host, offerPageTitle(), message, host.edabalansOfferOpener, {
          modalOpener: host.edabalansOfferOpener,
          onClose: host.edabalansOfferOpener ? function() { host.remove(); } : null,
        });
        if (previous) dialog.querySelector('.mc-sale-body').innerHTML = message;
        dialog.querySelector('[data-sale-retry]').onclick = function(event) {
          event.currentTarget.disabled = true;
          load();
        };
        return null;
      });
    }
    const request = load();
    window.EdabalansEmbed?.waitUntilReady?.(host, request);
  }
  function loadTariffRenderer() {
    if (window.EdabalansTariffCards) return Promise.resolve();
    return new Promise(function(resolve, reject) {
      var script = document.createElement('script');
      script.src = API + '/assets/homepage-tariff-cards.js';
      script.onload = resolve;
      script.onerror = reject;
      document.head.appendChild(script);
    });
  }

  function publicTariffs() {
    var host = root();
    var opener = host.edabalansOfferOpener || document.activeElement;
    var request = Promise.all([
      api('/api/pricing/site'),
      fetch(API + '/assets/homepage-tariff-cards.html').then(function(response) {
        if (!response.ok) throw Object.assign(new Error('Не удалось загрузить тарифы'), {status: response.status});
        return response.text().catch(function(error) { error.status = response.status; throw error; });
      }),
      loadTariffRenderer()
    ]).then(function(results) {
      if (!host.isConnected) return;
      var data = results[0];
      var homepage = esc(new URL('/', API).href);
      var homepageButton = '<a class="ed-primary-action mc-tariff-homepage" href="' + homepage + '">Перейти на главную</a>';
      var intro = '<div class="mc-tariff-intro"><p>Читайте подробное описание Мастер-класса, программу и отзывы участников '
        + '<a href="' + homepage + '">на главной странице моего сайта</a>.</p>' + homepageButton + '</div>';
      var outro = '<footer class="mc-tariff-outro"><p>Мастер-класс длится 21 день.</p>'
        + '<p>Доступ к материалам и всем обновлениям — навсегда.</p>' + homepageButton + '</footer>';
      var mount = '<section id="pricing" aria-label="Тарифы Мастер-класса"><div id="edb-pricing-neurozeh-v1" data-variant="vip">'
        + results[1] + '</div></section>';
      var surface = saleDialog(host, 'Тарифы Мастер-класса', intro + mount + outro, opener, {
        wide: true, modalOpener: host.edabalansOfferOpener,
        onClose: host.edabalansOfferOpener ? function() { host.remove(); } : null,
      });
      var list = surface.querySelector('.edb-pricing-list');
      var byCode = new Map((data.tariffs || []).map(function(tariff) { return [tariff.code, tariff]; }));
      list.querySelectorAll('[data-price-code]').forEach(function(plan) {
        var tariff = byCode.get(plan.dataset.priceCode);
        plan.hidden = !tariff;
        if (!tariff) return;
        window.EdabalansTariffCards.setup(plan, function(event) {
          var noteHost = document.createElement('div');
          surface.appendChild(noteHost);
          saleDialog(noteHost, 'О местах на консультацию', window.EdabalansTariffCards.placesInfo,
            event.currentTarget, {compact:true, modalOpener:event.currentTarget, onClose:function(){noteHost.remove();}});
        });
        window.EdabalansTariffCards.render(plan, tariff);
        plan.querySelector('.edb-pricing-button').onclick = function() {
          if (tariff.group_start_date || tariff.course_support_amount) {
            location.assign(new URL('/#pricing', API).href);
            return;
          }
          nativeCheckout('/api/payments/robokassa/account-tariffs/checkout', {price_code: tariff.code},
            tariff.name, money(tariff.sale_amount)).catch(function() {});
        };
      });
      if (byCode.size) list.hidden = false;
      else list.insertAdjacentHTML('beforebegin','<p>Сейчас тарифы недоступны.</p>');
    }).catch(function(error) {
      if (!host.isConnected) return;
      reportCheckout('checkout-prices', error);
      saleDialog(host, 'Тарифы Мастер-класса',
        '<p>' + esc(error.message || 'Не удалось загрузить тарифы') + '</p>', opener, {
          modalOpener: host.edabalansOfferOpener,
          onClose: host.edabalansOfferOpener ? function() { host.remove(); } : null,
        });
    });
    if (window.EdabalansEmbed) window.EdabalansEmbed.waitUntilReady?.(host, request);
  }
  function gate(part){function peek(){return api('/api/masterclass/gate/'+part+'?email='+encodeURIComponent(email)+'&placement_token='+encodeURIComponent(ctx.placementToken||''));}function itemCards(items){var soon=(items||[]).filter(function(item){return item.status==='soon'||!item.openable;});if(!soon.length)return'<p>Здесь появятся карточки рецептов. Уже открытый доступ сохранится.</p>';return'<div class="mc-recipe-items">'+soon.map(function(item){return'<div class="mc-recipe-item soon" aria-disabled="true"><span>'+esc(item.title)+'</span><strong>Скоро</strong></div>'}).join('')+'</div>';}function load(){return peek().then(function(d){if(d.allowed){layout(esc(d.title||'Рецепты'),'Этот раздел входит в ваш тариф.','<section class="mc-card"><h2>Подборка открыта</h2><p>'+esc(d.message)+'</p>'+itemCards(d.items)+'</section>');}else{offerCards(d.offer,d.editorialTitle||'Рецепты пока недоступны',load,peek);if(d.editorialHtml){var prelude=document.createElement('article');prelude.className='article special-material-prelude';prelude.innerHTML=d.editorialHtml;var content=root().querySelector('.mc-sale-body')||root().querySelector('.mc');content.prepend(prelude);}}return d;}).catch(function(e){fail(e);throw e;});}load();}
  if(ctx.app==='onboarding-questionnaire')questionnaire('onboarding');else if(ctx.app==='closing-review')questionnaire('closing-review');else if(ctx.app==='masterclass-offers')(ctx.publicMasterclass?publicTariffs:offers)();else if(ctx.app==='recipes-part-1')gate(1);else if(ctx.app==='recipes-part-2')gate(2);
}());
