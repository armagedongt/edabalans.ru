const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const staticRoot = path.resolve(__dirname, '../../app/static');
const discussion = fs.readFileSync(path.join(staticRoot, 'masterclass-discussion.js'), 'utf8');
const account = fs.readFileSync(path.join(staticRoot, 'apps/account.html'), 'utf8');
const accountErrorReporter = account.slice(account.indexOf('  function reportAccountError('), account.indexOf('  function mountAccountNotifications('));
const accountProfile = account.slice(account.indexOf('  function mountAccountDiscussionProfile('), account.indexOf('  function renderAccountMessengers('));
const messengerRequest = account.slice(account.indexOf('  function messengerRequest('), account.indexOf('  function mountAccountDiscussionProfile('));
const messengerEditor = account.slice(account.indexOf('  function renderAccountMessengers('), account.indexOf('  async function loadAccountMessengers('));
const legalAcceptance = account.slice(account.indexOf('  function bindLegal('),account.indexOf('  function openOffer('));
const base = 'http://127.0.0.1';
const unknown = 'Неизвестная ошибка. Напишите мне.';
const profile = {name:'Тест',about:'',avatar:null,defaultName:'Участник'};
const thread = {posts:[],updates:[],related:[],answers:{},more:false,unread:0,total:0,firstUnread:null,canAuthor:true,viewerId:'fixture',profile,checkedAt:'2026-12-18T07:00:00Z'};

(async()=>{
  const browser = await chromium.launch();
  const context = await browser.newContext({viewport:{width:430,height:900}});
  await context.addInitScript(()=>{
    window.__reportCalls=[];
    window.EdabalansBrowserErrors={report(action,error,scope){
      window.__reportCalls.push({action,surface:scope.surface,day:scope.day,status:error.status,noResponse:Boolean(error.noResponse),timeout:Boolean(error.timeout),name:error.name});
    }};
  });
  const reports=()=>page.evaluate(()=>window.__reportCalls);
  async function lastReport(action,surface,options={}){
    const item=(await reports()).at(-1);
    assert.equal(item.action,action);assert.equal(item.surface,surface);
    for(const [key,value] of Object.entries(options))assert.equal(item[key],value,key);
  }
  let response = 'network';
  const writes = [];
  await context.route('**/*', async route => {
    const req = route.request();
    const url = new URL(req.url());
    assert.equal(url.origin,base,'No external requests in fixtures');
    if(req.resourceType()==='document') return route.fulfill({contentType:'text/html',body:'<main id="day"><div id="assignment"></div></main><div id="notices"></div>'});
    if(url.pathname.endsWith('/status')) {if(response==='status-network')return route.abort('failed');return route.fulfill({json:{mode:response==='expired'?'expired':'owner',total:0,unread:0}});}
    if(url.pathname.endsWith('/thread')) return route.fulfill({json:thread});
    if(url.pathname.endsWith('/account')) return route.fulfill({json:{state:'ready'}});
    if(url.pathname.endsWith('/push/preferences')) return route.fulfill({json:{enabled:true,replies:true,new_posts:true}});
    if(url.pathname.endsWith('/push/key')) return route.fulfill({json:{key:'AA'}});
    if(url.pathname.endsWith('/messenger-links')) return route.fulfill({status:503,json:{detail:'service unavailable'}});
    if(url.pathname.endsWith('/legal-acceptances')) {
      writes.push({url:url.pathname,method:req.method(),body:req.postDataJSON()});
      return route.fulfill({status:response==='legal-expected'?422:503,json:{detail:response==='legal-expected'?'validation':'service unavailable'}});
    }
    if(url.pathname.endsWith('/messengers/preferred')) {
      writes.push({url:url.pathname,method:req.method(),body:req.postDataJSON()});
      if(response==='network') return route.abort('failed');
      if(response==='unlinked') return route.fulfill({status:409,json:{detail:'MAX ещё не подключён'}});
      if(response==='unknown') return route.fulfill({status:500,json:{detail:'internal SQL stack'}});
      return route.fulfill({json:{linked:{telegram:{linked:true},max:{linked:true}},preferred_platform:'max'}});
    }
    if(url.pathname.endsWith('/posts') || url.pathname.endsWith('/posts/1') || url.pathname.endsWith('/profile') || url.pathname.endsWith('/push/subscription')) {
      writes.push({url:url.pathname,method:req.method(),body:req.postData()});
      if(response==='network') return route.abort('failed');
      if(response==='photo-fail-once'&&url.pathname.endsWith('/posts')){response='ok';return route.abort('failed')}
      if(response==='empty') return route.fulfill({status:422,json:{detail:'Добавьте текст сообщения.'}});
      if(response==='gone') return route.fulfill({status:404,json:{detail:'Сообщение удалено.'}});
      if(response==='known') return route.fulfill({status:413,json:{detail:'Фото должно быть до 8 МБ.'}});
      if(response==='timeout') return route.fulfill({status:504,json:{detail:'Gateway internals'}});
      if(response==='unknown') return route.fulfill({status:500,json:{detail:'internal SQL stack'}});
      if(url.pathname.endsWith('/profile')) return route.fulfill({json:{profile,avatar:null}});
      if(url.pathname.endsWith('/push/subscription')) return route.fulfill({json:{enabled:req.method()!=='DELETE'}});
      if(req.method()==='DELETE') return route.fulfill({json:{...thread,posts:[{id:1,removed:true,isOwn:true,changedAt:'2026-12-18T07:01:00Z'}]}});
      return route.fulfill({json:{...thread,total:1,posts:[{id:1,text:'Тестовое сообщение',name:'Тест',isOwn:true,isAuthor:true,at:'2026-12-18T07:00:00Z',editableUntil:'2099-01-01T00:00:00Z'}]}});
    }
    return route.fulfill({json:{}});
  });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  try {
    await page.goto(base+'/preview/discussion');
    await page.evaluate(()=>localStorage.setItem('masterclass-discussion-guide-v1','seen'));
    await page.addScriptTag({content:discussion});
    await page.evaluate(()=>EdabalansMasterclassDiscussion.mount(document.querySelector('#day'),document.querySelector('#assignment'),4));
    await page.getByRole('button',{name:'Обсуждение. Сообщений: 0, непрочитанных: 0'}).click();
    const composer=page.getByRole('textbox',{name:'Сообщение',exact:true});
    const send=page.getByRole('button',{name:'Отправить',exact:true});
    const status=page.locator('.day-discussion-compose-status');
    await composer.fill('Тестовое сообщение');
    await send.click();
    await status.getByText('Если включён VPN', {exact:false}).waitFor();
    assert.match(await status.innerText(), /«Отправить»/);
    assert.equal(await composer.inputValue(),'Тестовое сообщение');
    assert.equal(await send.isEnabled(),true);
    assert.equal(writes.length,1);
    assert.equal((await reports()).length,1);
    await lastReport('discussion-save','discussion',{day:4,noResponse:true});
    const nonce=body=>body.match(/name="nonce"\r?\n\r?\n([^\r\n]+)/)?.[1];
    assert(nonce(writes[0].body));
    response='unknown';await send.click();await status.getByText(unknown,{exact:true}).waitFor();
    assert.equal(nonce(writes[0].body),nonce(writes[1].body));
    await lastReport('discussion-save','discussion',{day:4,status:500});
    // The server may have committed before the response body was lost; replay the same nonce on demand.
    response='ok';
    await page.evaluate(()=>{const original=window.fetch;window.fetch=async (...args)=>{
      const result=await original(...args);
      if(args[1]?.method==='POST'&&String(args[0]).endsWith('/posts')){
        window.fetch=original;result.json=()=>Promise.reject(new TypeError('response stream closed'));
      }
      return result;
    }});
    await send.click();await status.getByText('Если включён VPN',{exact:false}).waitFor();
    assert.equal(nonce(writes[0].body),nonce(writes[2].body));
    await lastReport('discussion-save','discussion',{day:4,noResponse:true,status:200});
    await send.click();await status.getByText('Сообщение отправлено.',{exact:true}).waitFor();
    assert.equal(nonce(writes[0].body),nonce(writes[3].body));
    assert.equal(await composer.inputValue(),'');
    assert.equal((await reports()).length,3,'Only final failing attempts produce reports');

    // Editing and removal use the existing controls and safely describe failed writes.
    const item=page.locator('#day-discussion-message-1');
    const menu=item.locator('summary[aria-label="Действия с сообщением"]');
    await menu.click();await item.getByRole('button',{name:'Изменить',exact:true}).click();
    const edit=page.getByRole('dialog',{name:'Изменить сообщение'});
    await edit.getByRole('textbox').fill('Изменённый текст');
    response='empty';await edit.getByRole('button',{name:'Сохранить'}).click();await edit.getByText('Добавьте текст сообщения.',{exact:true}).waitFor();
    await lastReport('app-save','discussion',{day:4,status:422}); // collector filters this ordinary validation
    const beforeGone=(await reports()).length;response='gone';await edit.getByRole('button',{name:'Сохранить'}).click();await edit.getByText('Сообщение удалено.',{exact:true}).waitFor();
    assert.equal((await reports()).length,beforeGone,'Expected deleted message is not a site incident');
    response='network';await edit.getByRole('button',{name:'Сохранить'}).click();await edit.getByText('Если включён VPN',{exact:false}).waitFor();
    await lastReport('app-save','discussion',{day:4,noResponse:true});
    assert.equal(await edit.getByRole('textbox').inputValue(),'Изменённый текст');
    response='ok';await edit.getByRole('button',{name:'Сохранить'}).click();await edit.waitFor({state:'hidden'});
    await menu.click();page.once('dialog',dialog=>dialog.accept());
    response='network';await item.getByRole('button',{name:'Удалить',exact:true}).click();
    await status.getByText('Снова выберите «Удалить»',{exact:false}).waitFor();
    await lastReport('app-action','discussion',{day:4,noResponse:true});
    await menu.click();page.once('dialog',dialog=>dialog.accept());
    response='ok';await item.getByRole('button',{name:'Удалить',exact:true}).click();
    await item.getByText('Сообщение удалено',{exact:true}).waitFor();

    // The existing one-shot photo retry does not report its intermediate failure.
    const reportsBeforePhoto=(await reports()).length, writesBeforePhoto=writes.length;
    await page.locator('input[aria-label="Файл фотографии"]').setInputFiles({name:'fixture.png',mimeType:'image/png',buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLttAAAAABJRU5ErkJggg==','base64')});
    await page.waitForFunction(()=>!document.querySelector('.day-discussion-actions button[aria-label="Отправить"]').disabled);
    response='photo-fail-once';await send.click();await status.getByText('Сообщение отправлено.',{exact:true}).waitFor();
    assert.equal(writes.length,writesBeforePhoto+2);
    assert.equal(nonce(writes[writesBeforePhoto].body),nonce(writes[writesBeforePhoto+1].body));
    assert.equal((await reports()).length,reportsBeforePhoto,'Recovered internal retry is not a failure episode');

    // Profile inside discussion: known server rejection, then timeout, then successful retry.
    await page.getByRole('button',{name:'Мой профиль',exact:true}).click();
    const section=page.locator('.day-discussion-settings');
    const save=section.getByRole('button',{name:'Сохранить',exact:true});
    response='known';await save.click();await section.getByText('Фото должно быть до 8 МБ.',{exact:true}).waitFor();
    response='timeout';await save.click();await section.getByText('Если включён VPN',{exact:false}).waitFor();
    await lastReport('app-save','discussion',{day:4,status:504});
    assert.match(await section.innerText(),/«Сохранить»/);
    response='ok';await save.click();await section.waitFor({state:'hidden'});

    // Device choices roll back to the last saved state after an uncertain write.
    await page.evaluate(()=>{
      const subscription={endpoint:'https://synthetic.invalid/push',toJSON(){return {endpoint:this.endpoint}},unsubscribe:async()=>true};
      Object.defineProperty(navigator,'serviceWorker',{configurable:true,value:{getRegistration:async()=>({pushManager:{getSubscription:async()=>subscription}})}});
    });
    await page.evaluate(()=>EdabalansMasterclassDiscussion.mountNotifications(document.querySelector('#notices')));
    const notices=page.locator('#notices');
    const checkbox=notices.getByRole('checkbox',{name:'Ответы на мои вопросы'});
    await checkbox.waitFor();
    await page.waitForFunction(()=>document.querySelector('#notices [role="switch"]')?.getAttribute('aria-checked')==='true');
    response='network';await checkbox.click();await notices.getByText('Повторите изменение флажка нужного вида уведомлений.',{exact:false}).waitFor();
    await lastReport('app-save','account',{noResponse:true});
    assert.equal(await checkbox.isChecked(),true);
    response='ok';await checkbox.uncheck();await notices.getByText('Настройки этого устройства сохранены.',{exact:true}).waitFor();
    assert.equal(await checkbox.isChecked(),false);

    const toggle=notices.getByRole('switch',{name:'Уведомления на этом устройстве'});
    response='timeout';await toggle.click();await notices.getByText('Снова нажмите переключатель',{exact:false}).waitFor();
    await lastReport('app-save','account',{status:504});
    assert.equal(await toggle.getAttribute('aria-checked'),'true');
    response='ok';await toggle.click();await notices.getByText('Уведомления отключены.',{exact:true}).waitFor();
    assert.equal(await toggle.getAttribute('aria-checked'),'false');

    // Exercise the real LK profile handler with its normal form structure and mocked requests.
    await page.evaluate(()=>{document.body.innerHTML='<section id="profile"><form hidden><input name="name"><textarea name="about"></textarea><img><input name="photo" type="file"><span data-profile-photo-status></span><button type="button" data-profile-remove>Убрать фото</button><button type="submit">Сохранить</button></form><p data-profile-status></p></section>'});
    await page.addScriptTag({content:accountErrorReporter+accountProfile+'\nmountAccountDiscussionProfile(document.querySelector("#profile"));'});
    const lk=page.locator('#profile');const lkSave=lk.getByRole('button',{name:'Сохранить'});
    await lkSave.waitFor();await lk.locator('[name=name]').fill('Новый псевдоним');
    response='unknown';await lkSave.click();await lk.getByText(unknown,{exact:true}).waitFor();
    await lastReport('app-save','account',{status:500});
    assert.equal(await lk.locator('[name=name]').inputValue(),'Новый псевдоним');
    response='network';await lkSave.click();await lk.getByText('Если включён VPN',{exact:false}).waitFor();
    await lastReport('app-save','account',{noResponse:true});
    assert.match(await lk.innerText(),/«Сохранить»/);
    response='ok';
    await page.evaluate(()=>{const original=window.fetch;window.fetch=async (...args)=>{
      const result=await original(...args);
      if(args[1]?.method==='PUT'&&String(args[0]).endsWith('/profile')){
        window.fetch=original;result.json=()=>Promise.reject(new TypeError('response stream closed'));
      }
      return result;
    }});
    await lkSave.click();await lk.getByText('Если включён VPN',{exact:false}).waitFor();
    await lastReport('app-save','account',{noResponse:true});
    assert.equal(await lk.locator('[name=name]').inputValue(),'Новый псевдоним');
    await lkSave.click();await lk.getByText('Сохранено.',{exact:true}).waitFor();
    assert.equal(await lkSave.isEnabled(),true);
    // First-time enable can lose the response body even before creating a subscription.
    await page.goto(base+'/lk');await page.addScriptTag({content:discussion});
    await page.evaluate(()=>{
      const subscription={endpoint:'https://synthetic.invalid/push',toJSON(){return {endpoint:this.endpoint}},unsubscribe:async()=>true};
      const registration={pushManager:{getSubscription:async()=>null,subscribe:async()=>subscription}};
      Object.defineProperty(navigator,'serviceWorker',{configurable:true,value:{getRegistration:async()=>registration,register:async()=>registration,ready:Promise.resolve(registration)}});
      Object.defineProperty(window,'Notification',{configurable:true,value:{permission:'denied',requestPermission:async()=> 'denied'}});
      Object.defineProperty(window,'PushManager',{configurable:true,value:function(){}});
      const original=window.fetch;window.fetch=async (...args)=>{
        const result=await original(...args);
        if(String(args[0]).endsWith('/push/key')){window.fetch=original;result.json=()=>Promise.reject(new TypeError('response stream closed'))}
        return result;
      };
    });
    await page.evaluate(()=>EdabalansMasterclassDiscussion.mountNotifications(document.querySelector('#notices')));
    const firstToggle=page.locator('#notices').getByRole('switch',{name:'Уведомления на этом устройстве'});
    await firstToggle.click();await page.locator('#notices').getByText('Разрешите уведомления',{exact:false}).waitFor();
    assert.equal((await reports()).length,0,'Permission denial is an expected decision');
    await page.evaluate(()=>{window.Notification.permission='granted'});
    await firstToggle.click();await page.locator('#notices').getByText('Снова нажмите переключатель',{exact:false}).waitFor();
    await lastReport('app-save','account',{noResponse:true,status:200});
    assert.equal(await firstToggle.getAttribute('aria-checked'),'false');
    await firstToggle.click();await page.locator('#notices').getByText('Настройки этого устройства сохранены.',{exact:true}).waitFor();
    assert.equal(await firstToggle.getAttribute('aria-checked'),'true');
    // Existing LK operation: selection remains unchanged on error and only the user retries.
    await page.evaluate(()=>{document.body.innerHTML='<section id="messengers"></section>'});
    await page.addScriptTag({content:'var host=location.origin,identity={email:"fixture@example.invalid"};'+accountErrorReporter+messengerRequest+messengerEditor+'\nrenderAccountMessengers(document.querySelector("#messengers"),{linked:{telegram:{linked:true},max:{linked:true}},preferred_platform:"telegram"});'});
    const messengers=page.locator('#messengers');const preferred=messengers.getByRole('button',{name:'Сделать основным MAX'});
    const startWrites=writes.length;
    response='unlinked';await preferred.click();await messengers.getByText('MAX ещё не подключён.',{exact:false}).waitFor();
    await lastReport('messenger-preferred','account',{status:409});
    assert.equal(await preferred.isEnabled(),true);
    response='unknown';await preferred.click();await messengers.getByText(unknown,{exact:true}).waitFor();
    await lastReport('messenger-preferred','account',{status:500});
    response='network';await preferred.click();await messengers.getByText('Если включён VPN',{exact:false}).waitFor();
    await lastReport('messenger-preferred','account',{noResponse:true});
    assert.match(await messengers.innerText(),/«Сделать основным»/);
    response='ok';await page.evaluate(()=>{const original=window.fetch;window.fetch=async (...args)=>{
      const result=await original(...args);
      if(String(args[0]).endsWith('/messengers/preferred')){window.fetch=original;result.json=()=>Promise.reject(new TypeError('response stream closed'))}
      return result;
    }});
    await preferred.click();await messengers.getByText('Если включён VPN',{exact:false}).waitFor();
    await lastReport('messenger-preferred','account',{noResponse:true});
    assert.equal(writes.length,startWrites+4);
    assert.equal(await preferred.isEnabled(),true);
    await preferred.click();await messengers.getByRole('button',{name:'Сделать основным Telegram'}).waitFor();
    assert.equal(writes.length,startWrites+5);
    for(const write of writes.slice(startWrites))assert.deepEqual(write.body,{email:'fixture@example.invalid',platform:'max'});
    // Link generation failure uses the existing messenger-open label without navigating.
    await page.evaluate(()=>renderAccountMessengers(document.querySelector('#messengers'),{linked:{telegram:{linked:true},max:{linked:false}},preferred_platform:'telegram'}));
    await messengers.getByRole('button',{name:'Подключить MAX'}).click();await messengers.getByText('service unavailable',{exact:true}).waitFor();
    await lastReport('messenger-open','account',{status:503});
    assert.equal(new URL(page.url()).origin,base);

    // Failed initial status is reported once, and the normal retry can mount the entry.
    response='status-network';await page.goto(base+'/preview/discussion');await page.addScriptTag({content:discussion});
    await page.evaluate(()=>EdabalansMasterclassDiscussion.mount(document.querySelector('#day'),document.querySelector('#assignment'),4));
    await lastReport('discussion-load','discussion',{day:4,noResponse:true});
    assert.equal((await reports()).length,1);
    response='ok';await page.evaluate(()=>EdabalansMasterclassDiscussion.mount(document.querySelector('#day'),document.querySelector('#assignment'),4));
    await page.locator('.day-discussion-entry').waitFor();assert.equal((await reports()).length,1);
    response='expired';await page.goto(base+'/preview/discussion');await page.addScriptTag({content:discussion});
    await page.evaluate(()=>{window.EdabalansEmbed={ensureFooterRenderer:()=>Promise.reject(new TypeError('Failed to fetch'))}});
    await page.evaluate(()=>EdabalansMasterclassDiscussion.mount(document.querySelector('#day'),document.querySelector('#assignment'),4));
    await page.getByRole('button',{name:'Открыть обсуждение'}).click();await page.getByText('Не удалось загрузить контакты.',{exact:false}).waitFor();
    await lastReport('app-load','discussion',{day:4,name:'TypeError'});
    // Consent text and request remain unchanged. The collector filters ordinary HTTP refusal.
    await page.goto(base+'/lk');await page.evaluate(()=>{document.body.innerHTML='<main id="legal"><input type="checkbox" data-legal><input type="checkbox" data-legal><button id="accept-legal">Подтвердить</button><p id="legal-error"></p></main>'});
    await page.addScriptTag({content:'var root=document.querySelector("#legal"),host=location.origin;'+accountErrorReporter+legalAcceptance+'\nbindLegal({legal:{documents:[{code:"fixture-a"},{code:"fixture-b"}]}});'});
    const legal=page.locator('#legal');const accept=legal.locator('#accept-legal');
    assert.equal(await accept.isEnabled(),false);for(const checkbox of await legal.getByRole('checkbox').all())await checkbox.check();
    const legalBefore=writes.length;
    response='legal-expected';await accept.click();await legal.getByText('validation',{exact:true}).waitFor();
    await lastReport('app-action','account',{status:422});assert.equal(await accept.isEnabled(),true);
    response='legal-unexpected';await accept.click();await legal.getByText('service unavailable',{exact:true}).waitFor();
    await lastReport('app-action','account',{status:503});assert.equal(await accept.isEnabled(),true);
    assert.equal(writes.length,legalBefore+2);
    for(const write of writes.slice(legalBefore))assert.deepEqual(write.body,{document_codes:['fixture-a','fixture-b']});
    console.log(JSON.stringify({status:'pass',scenarios:13,allRequestsSynthetic:true}));
  } finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
