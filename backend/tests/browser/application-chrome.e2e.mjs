import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import {createServer} from 'node:http';
import {readFile,mkdir} from 'node:fs/promises';
import path from 'node:path';
const root=fileURLToPath(new URL('../../app/static/',import.meta.url));
const id='00000000-0000-4000-8000-000000000001';
const identity={user_id:id,email:'client.long.address@example.test',display_name:'Клиент проверки',has_opened_app:true,last_opened_at:'2026-12-01T10:00:00Z'};
const fields={gender:'Женщина',age:35,height:170,weight:80,fat_percent:30,protein:100,steps:6000,active_steps_percent:50,train_week:0,deficit:300,time:30};
const metabolism={ok:true,email:identity.email,name:identity.display_name,version:1,activeVariant:1,variants:{'1':fields}};
const dqs={ok:true,email:identity.email,startDate:'2026-12-01',days:[],tutorialCompleted:true};
const strength={ok:true,user:{...identity,can_coach:true,can_calculate_progression:true},workout:{version:1,selected_type:1,workout_types:[{workout_type:1,title:'Верх',active:true}],exercise_catalog:[{exercise_id:'bench',exercise_name:'Жим лёжа',active:true,source:'base',sort_order:1}],sessions:[{session_id:'session-1',workout_type:1,session_number:1,date:'2026-12-10',source:'app'}],sets:[{session_id:'session-1',exercise_id:'bench',set_number:1,role:'work',plan_weight:20,plan_reps:10,fact_weight:20,fact_reps:10,rpe:8}],session_exercises:[{session_id:'session-1',exercise_id:'bench',exercise_name:'Жим лёжа',source:'base',sort_order:1}]}};
const applications=[{code:'strength',title:'Силовые',app:'strength'},{code:'dqs',title:'DQS',app:'dqs'},{code:'metabolism',title:'Калькулятор метаболизма',app:'metabolism'},{code:'recipes',title:'Рецепты',app:'recipes'}];
const server=createServer(async(req,res)=>{
 const u=new URL(req.url,'http://localhost'),json=data=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));};
 if(u.pathname==='/api/account-auth/session')return json({authenticated:true,email:identity.email});
 if(u.pathname==='/api/apps/manager/context')return json({ok:true,can_manage:!req.headers.referer?.includes('/public'),actor:{user_id:'00000000-0000-4000-8000-000000000000',email:'owner@example.test'},selected:identity,dashboard_url:'/admin/client-diary'});
 if(/client-favorites|manager\/favorites/.test(u.pathname))return json({ok:true,favorite_ids:[]});
 if(/client-directory|manager\/users/.test(u.pathname))return json({ok:true,users:[identity],more:false});
 if(u.pathname==='/api/account-auth/account')return json({applications});
 if(u.pathname.includes('/api/')&&u.pathname.includes('/dqs')){if(u.searchParams.has('callback')){res.setHeader('Content-Type','text/javascript');return res.end(u.searchParams.get('callback')+'('+JSON.stringify(dqs)+');');}return json(dqs);}
 if(u.pathname.includes('/api/')&&u.pathname.includes('/recipes'))return json({ok:true,recipes:[],products:[],originals:[],help:[{title:'Продукты',body:'Описание продуктов'}],tutorialCompleted:!req.headers.referer?.includes('mandatory=1')});
 if(u.pathname.includes('/api/')&&u.pathname.includes('/metabolism'))return json(metabolism);
 if(u.pathname.includes('/api/')&&u.pathname.includes('/strength'))return json(strength);
 if(u.pathname.startsWith('/preview/')){
  const [, ,rawApp,mode]=u.pathname.split('/'),app=['dqs','strength','metabolism','recipes'].includes(rawApp)?rawApp:'dqs';
  const toolbar=mode==='admin'?`<section class="admin-managed-toolbar admin-product-toolbar" style="display:flex;gap:8px;position:sticky;top:0"><button class="ed-client-button" id="fixture-client"><span>${identity.email} · ${identity.display_name}</span></button><span id="fixture-app"></span></section><style>.admin-managed-toolbar{z-index:45;background:white}</style>`:'';
  const bind=mode==='admin'?`<script type="module">import {mount} from '/assets/app-client-picker.mjs';const toolbar=document.querySelector('.admin-product-toolbar');const p=mount(toolbar,${JSON.stringify(app)},{can_manage:true,selected:{user_id:${JSON.stringify(id)}}},location.origin,{button:document.querySelector('#fixture-client'),maySwitch:()=>window.EdabalansAppContext?.canSwitchClient?.()!==false,appHref:(code,id)=>(code==='account'?'/lk?account_user=':code==='recipes'?'/recipes?app_user=':'/admin/'+code+'?user=')+id,navigate:id=>location.assign('/admin/${app}?user='+id)});document.querySelector('#fixture-app').replaceWith(p.appSwitchButton(true));</script>`:'';
  res.setHeader('Content-Type','text/html; charset=utf-8');return res.end(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/assets/site-typography.css"><style>body{margin:0;background:#f5f5f7}</style>${toolbar}<div data-edabalans-app="${app}" ${mode==='admin'?`data-edabalans-admin-user="${id}" data-edabalans-external-admin-toolbar`:''}></div><script src="/embed.js"></script>${bind}`);
 }

 let name=u.pathname.replace(/^\/(?:assets\/)?/,'');
 if(name==='brain-logo.png')name='homepage-preview/favicon-no-outline.png';
 try{const data=await readFile(path.join(root,name));res.setHeader('Content-Type',/\.m?js$/.test(name)?'text/javascript':name.endsWith('.html')?'text/html; charset=utf-8':name.endsWith('.css')?'text/css':name.endsWith('.svg')?'image/svg+xml':name.endsWith('.woff2')?'font/woff2':'image/png');res.end(data);}catch{res.writeHead(404).end();}
});

await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const origin='http://127.0.0.1:'+server.address().port;
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE_URL||'playwright');
const browser=await chromium.launch(),page=await browser.newPage(),errors=[];
page.setDefaultTimeout(10000);page.on('pageerror',error=>errors.push(error.message));
const capture=async name=>{if(process.env.QA_OUT){await mkdir(process.env.QA_OUT,{recursive:true});await page.screenshot({path:process.env.QA_OUT+'/'+name+'.png'});}};
try{
 for(const app of ['dqs','strength','metabolism','recipes'])for(const mode of ['owner','public','admin'])for(const width of [390,1440]){
  await page.setViewportSize({width,height:1000});await page.goto(origin+'/preview/'+app+'/'+mode+(mode==='owner'?'?app_user='+id:''));
  const root=page.locator('#'+(app==='recipes'?'recipes':app)+'-app');
  const chrome=mode==='admin'?page.locator('.admin-product-toolbar'):root;
  await root.locator(app==='dqs'?'.dqs-shell':app==='strength'?'.st-top':app==='recipes'?'.recipe-shell':'.workspace').waitFor();
  await chrome.locator('.ed-app-switch-button').first().waitFor();await page.evaluate(()=>document.fonts.ready);
  assert.equal(await chrome.locator('.ed-app-switch-button').count(),1,'One current-application trigger');
  if(mode==='public')assert.equal(await chrome.locator('.ed-client-button').count(),0,'Ordinary client cannot choose another identity');
  else assert.equal(await chrome.locator('.ed-client-button').first().innerText(),identity.email,'Email is separate from application name');
  if(app==='dqs'&&width===1440&&mode!=='admin'){const boxes=await root.locator('.dqs-sticky button:visible').evaluateAll(nodes=>nodes.filter(n=>!n.closest('.ed-app-switch-inline')).map(n=>n.getBoundingClientRect()));assert.ok(Math.max(...boxes.map(b=>b.top+b.height/2))-Math.min(...boxes.map(b=>b.top+b.height/2))<3,'DQS desktop header keeps one row');}
  await capture(app+'-'+mode+'-'+width);
  const trigger=chrome.locator('.ed-app-switch-button');await trigger.click();const menu=page.getByRole('navigation',{name:'Приложения',exact:true});await menu.waitFor();
  await menu.locator('[aria-current=page]').waitFor();assert.equal(await menu.locator('[aria-current=page]').count(),1);assert.equal(new URL(await menu.getByRole('link',{name:'Личный кабинет',exact:true}).getAttribute('href'),origin).pathname,'/lk');
  for(const link of await menu.getByRole('link').all())assert.equal(await link.evaluate(e=>{const b=e.getBoundingClientRect();return b.left>=0&&b.right<=innerWidth+1&&e.scrollWidth<=e.clientWidth+1&&e.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2));}),true,'Menu text fits and links are not covered');
  assert.equal(await menu.locator('.ed-switch-icon').first().isVisible(),true,'Menu keeps application icons');
  if(mode==='owner')assert.match(await menu.getByRole('link',{name:/DQS/}).getAttribute('href'),new RegExp(id));
  await capture(app+'-'+mode+'-menu-'+width);await page.keyboard.press('Escape');await menu.waitFor({state:'detached'});assert.equal(await trigger.evaluate(e=>document.activeElement===e),true);
  if(mode!=='public'){await chrome.locator('.ed-client-button').first().click();await page.locator('.ed-client-popup[open]').waitFor();await capture(app+'-'+mode+'-picker-'+width);await page.keyboard.press('Escape');}
  if(app==='dqs'){
   await root.locator('.dqs-chip-date').click();
   const date=page.locator('#dqs-modal-overlay');
   assert.equal(await date.getByRole('dialog',{name:'Выбрать день'}).isVisible(),true);
   await date.locator('#dqs-modal-ok').click();
   await date.waitFor({state:'detached'});
   await root.locator('.dqs-cat-pill').first().click();
   const help=page.locator('#dqs-help-overlay');await help.waitFor();await capture(app+'-'+mode+'-help-'+width);
   await help.locator('.dqs-help-back').click();await help.waitFor({state:'detached'});
   await root.locator('.dqs-chip-score').click();
   const summary=page.locator('#dqs-modal-overlay');await summary.waitFor();await capture(app+'-'+mode+'-summary-'+width);
   await summary.locator('#dqs-modal-ok').click();await summary.waitFor({state:'detached'});
   await root.locator('.dqs-header-help').click();
   const tutorial=page.locator('#dqs-tutorial-overlay');await tutorial.waitFor();await capture(app+'-'+mode+'-tutorial-'+width);
   await tutorial.locator('.dqs-tutorial-skip').click();await tutorial.waitFor({state:'detached'});
  }else if(app==='metabolism'){
   await root.locator('[data-help=balance]').click();const help=root.locator('#help');assert.equal(await help.evaluate(e=>e.open),true);await capture(app+'-'+mode+'-help-'+width);await help.locator('[data-close]').click();
  }else if(app==='strength'){
   await page.waitForFunction(()=>{const r=document.querySelector('#strength-app');return r?.dataset.journalHeader===(r.clientWidth<700?'mobile':'desktop');});
   const mobile=await root.getAttribute('data-journal-header')==='mobile';
   async function chooseView(mode){
    const controls=root.locator(mobile?'.st-journal-mode-mobile':'.st-journal-mode-buttons');
    if(mobile)await controls.locator('summary').click();
    await controls.locator('[data-journal-mode-choice="'+mode+'"]').click();
    assert.equal(await root.getAttribute('data-journal-mode'),mode);
   }
   const dates=root.locator('.st-date-viewport');
   const original=await dates.boundingBox();
   for(const mode of ['workouts','exercise','training']){
    await chooseView(mode);
    const header=await dates.boundingBox();
    assert(Math.abs(header.y-original.y)<1&&Math.abs(header.height-original.height)<1,'Date strip stays in place in every journal mode');
    assert(await dates.evaluate(el=>{
     const strip=getComputedStyle(el);
     const toolbar=getComputedStyle(el.previousElementSibling);
     return getComputedStyle(el.parentElement).backgroundColor==='rgb(255, 255, 255)' &&
      strip.backgroundColor==='rgba(0, 0, 0, 0)' && toolbar.backgroundColor==='rgba(0, 0, 0, 0)' &&
      strip.borderBottomStyle!=='dashed';
    }),'Both rows leave the shared white header and its border visible');
    assert.equal(await root.locator('.st-history-column [data-workout-header]').count(),0);
    assert(await root.locator('.st-template-row').isVisible(),'Templates stay in the workout journal toolbar');
   }
   if(mobile){
    assert.equal(await root.locator('.st-plan-visibility-toggle').isVisible(),false);
    if(mode==='owner'){
     const gaps=await root.locator('.st-session-sticky').evaluate(header=>{
      const frame=header.getBoundingClientRect();
      const rows=['.ed-client-button','.st-toolbar-add','.st-session-number']
       .map(selector=>header.querySelector(selector).getBoundingClientRect());
      return [rows[0].top-frame.top,rows[1].top-rows[0].bottom,
       rows[2].top-rows[1].bottom,frame.bottom-rows[2].bottom];
     });
     assert(gaps.every(gap=>Math.abs(gap-6)<1),'The client, controls and dates are separated by 6px');
     const disclosures=await root.locator('.st-session-sticky').evaluate(header=>{
      const client=header.querySelector('.ed-client-button');
      const template=header.querySelector('.st-template-select > summary');
      const clientChevron=getComputedStyle(client,'::after');
      const templateChevron=getComputedStyle(template.querySelector('.st-template-chevron'));
      return [clientChevron,templateChevron].map((badge,index)=>({
       width:badge.width,height:badge.height,radius:getComputedStyle(index===0?client:template).borderRadius
      }));
     });
     assert.deepEqual(disclosures,[{width:'20px',height:'20px',radius:'8px'},{width:'20px',height:'20px',radius:'8px'}],
      'Client and template disclosures use the same corners and chevron badge');
    }
   }
   assert.equal(await root.locator('.st-journal-canvas [data-add-session-index]:visible').count(),0);
   await dates.locator('.st-session-number').first().click();
   const overview=root.locator('.st-workout-overview');
   const add=overview.locator('[data-add-session-index]');await add.click();
   const modal=root.locator('.st-modal-bg:not(.st-overview-screen) .st-modal');await modal.waitFor();
   assert.equal(await modal.locator('.st-modal-close').count(),1);
   await capture(app+'-'+mode+'-dialog-'+width);
   await modal.locator('.st-modal-close').click();await modal.waitFor({state:'detached'});
   await overview.getByRole('button',{name:'Закрыть',exact:true}).click();
   await overview.waitFor({state:'detached'});
   const templateEdit=root.locator('.st-session-toolbar').getByRole('button',{name:'Управление шаблонами',exact:true});
   if(mobile&&mode==='owner'){
    const view=page.viewportSize();
    const tools=root.locator('.st-session-toolbar :is(.st-history-controls button svg, .st-journal-mode-mobile summary svg, .st-header-tools .st-icon-link svg, .ed-switch-icon svg, .st-template-chevron):visible');
    const iconWidths=()=>tools.evaluateAll(icons=>icons.map(icon=>icon.getBoundingClientRect().width));
    const wideIcons=await iconWidths();
    await templateEdit.waitFor({state:'visible'});
    await page.setViewportSize({...view,width:768});
    await page.waitForFunction(()=>document.querySelector('#strength-app').dataset.journalHeader==='desktop');
    await root.locator('.st-template-select > summary').waitFor();
    await templateEdit.waitFor({state:'hidden'});
    const templateLabel=await root.locator('.st-template-select > summary > span').first().evaluate(label=>({
     name:label.textContent, available:label.clientWidth, needed:label.scrollWidth
    }));
    assert(templateLabel.available>=templateLabel.needed,JSON.stringify(templateLabel));
    await page.setViewportSize({...view,width:360});
    await page.waitForFunction(()=>document.querySelector('#strength-app').dataset.journalHeader==='mobile');
    await templateEdit.waitFor({state:'hidden'});
    assert.deepEqual(await iconWidths(),wideIcons,'Narrowing the template control keeps the icon sizes');
    await root.locator('.st-template-select summary').click();
    const editOption=root.locator('.st-template-options').getByRole('button',{name:'Редактировать',exact:true});
    await editOption.click();
    await root.locator('.st-template-board').waitFor();
    await capture(app+'-'+mode+'-template-edit-360');
    await page.setViewportSize(view);
   }else{
    await templateEdit.click();
    await root.locator('.st-template-board').waitFor();
   }
   const remove=root.locator('[onclick="ST.removeTemplate(1)"]');await remove.click();const editor=page.locator('.st-action-dialog[open]');await editor.waitFor();await capture(app+'-'+mode+'-editor-'+width);await editor.getByRole('button',{name:'Закрыть',exact:true}).click();await editor.waitFor({state:'detached'});assert.equal(await remove.evaluate(e=>e===document.activeElement),true);await remove.click();await editor.waitFor();await page.mouse.click(0,0);await editor.waitFor({state:'detached'});assert.equal(await root.getByRole('textbox',{name:'Название шаблона 1',exact:true}).inputValue(),'Верх');
  }else{
   await root.locator('.open-library').click();const library=root.locator('.recipe-library');assert.equal(await library.evaluate(e=>e.open),true);await capture(app+'-'+mode+'-library-'+width);await library.locator('.close-library').click();assert.equal(await root.locator('.open-library').evaluate(e=>e===document.activeElement),true);
   await root.locator('.recipe-tutorial-link').click();const tutorial=root.locator('.recipe-tutorial');await capture(app+'-'+mode+'-tutorial-'+width);await tutorial.locator('.recipe-dialog-close').click();assert.equal(await tutorial.evaluate(e=>e.open),false);
  }
 }
 await page.goto(origin+'/preview/recipes/public?mandatory=1');await page.locator('.recipe-tutorial[open]').waitFor();await page.waitForFunction(()=>document.querySelector('.recipe-tutorial-body')?.textContent.includes('Описание продуктов'));assert.equal(await page.locator('.recipe-dialog-close').isVisible(),false);await page.keyboard.press('Escape');assert.equal(await page.locator('.recipe-tutorial').evaluate(e=>e.open),true,'Required first-use tutorial remains required');
 assert.deepEqual(errors,[]);console.log('PASS application chrome: one switcher, separate email, owner/public/admin, menus, focus and subject dialogs');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
