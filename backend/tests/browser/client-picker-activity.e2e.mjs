import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const {chromium}=await import(pathToFileURL(path.join(process.env.CODEX_NODE_MODULES,'playwright/index.mjs')).href);
const root=new URL('../../app/static/',import.meta.url),module=await readFile(new URL('app-client-picker.mjs',root),'utf8');
const output=process.env.QA_OUT;assert(output);await mkdir(output,{recursive:true});
const ids=[1,2,3,4].map(n=>'00000000-0000-4000-8000-'+String(n).padStart(12,'0'));
const clients=[['Анна','anna@example.test',true,1],['Борис','boris@example.test',true,45],['Виктор','viktor@example.test',false,0],['Поздний','late@example.test',false,0]].map(([display_name,email,used,days],i)=>({user_id:ids[i],display_name,email,has_record:used,has_plan:i===0,has_fact:i===0,last_workout_date:i===0?'2026-11-30':null,has_opened_app:used,first_opened_at:used?'2026-01-01T00:00:00Z':null,last_opened_at:used?new Date(Date.now()-days*86400000).toISOString():null}));
const browser=await chromium.launch({executablePath:process.env.QA_CHROMIUM_EXECUTABLE||undefined}),evidence=[];
try{for(const width of [360,430,600,601,768,1440]){
 const page=await browser.newPage({viewport:{width,height:900}}),requests=[],errors=[];let reads=0,lateRelease,lateGate=null,writeRelease,writeGate=null,serverFavorites={strength:[],global:[]};
 page.on('pageerror',e=>errors.push(e.message));
 const handleRoute=async route=>{
  const url=new URL(route.request().url());
  if(url.pathname==='/training')return route.fulfill({contentType:'text/html',body:'<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/assets/site-typography.css"><style>body{margin:0;padding:14px;background:#f5f5f7;font:14px var(--ed-font-body,Arial)}.st-top{display:flex;align-items:center}</style><div id="strength-app" data-journal-header="'+(width>=820?'desktop':'mobile')+'"><div class="st-top"><span class="st-top-email">owner@example.test</span><div class="st-header-tools"><a data-ed-app-navigation href="/lk">Личный кабинет</a></div></div></div><script type="module">import {mount} from "/assets/app-client-picker.mjs";const selected=new URL(location.href).searchParams.get("app_user");window.canSwitch=true;window.EdabalansAppContext={canSwitchClient:()=>window.canSwitch};mount(document.querySelector("#strength-app"),"strength",{can_manage:true,actor:{user_id:"owner",email:"owner@example.test"},selected:selected?{user_id:selected,email:"anna@example.test"}:null,dashboard_url:location.origin+"/admin/client-diary"},location.origin);</script></html>'});
  if(url.pathname==='/assets/app-client-picker.mjs')return route.fulfill({contentType:'text/javascript',body:module});
  if(url.pathname==='/api/apps/manager/favorites'){
   const body=route.request().method()==='POST' ? JSON.parse(route.request().postData()) : null;
   const code=body?.app_code ?? url.searchParams.get('app_code');
   if(body?.favorite && code==='strength' && writeGate) await writeGate;
   let ids=serverFavorites[code] || [];
   if(body?.import_ids) ids=[...new Set([...ids,...body.import_ids])];
   else if(body?.favorite) ids=[...new Set([...ids,body.user_id])];
   else if(body) ids=ids.filter(id=>id!==body.user_id);
   serverFavorites[code]=ids;
   return route.fulfill({json:{ok:true,favorite_ids:ids}});
  }
  if(url.pathname==='/api/apps/manager/users'){
   const params=url.searchParams,scope=params.get('scope'),q=(params.get('q')||'').toLowerCase(),favorites=params.getAll('favorite_ids');requests.push({scope,q,app:params.get('app_code')});
   if(q==='поздний'&&lateGate)await lateGate;
   if(q==='клиентов'){
    const users=Array.from({length:36},(_,index)=>({...clients[0],user_id:'overflow-'+index,display_name:'Клиент '+(index+1),email:'client'+(index+1)+'@example.test'}));
    return route.fulfill({json:{ok:true,users,more:false}});
   }
   const users=clients.filter(u=>((!q&&favorites.length)?favorites.includes(u.user_id): scope==='all'||favorites.includes(u.user_id)||(scope==='used'?u.has_record:(u.has_opened_app&&Date.parse(u.last_opened_at)>=Date.now()-30*86400000)))&&(!q||(u.display_name+' '+u.email).toLowerCase().includes(q))).sort((a,b)=>Number(favorites.includes(b.user_id))-Number(favorites.includes(a.user_id))||(Date.parse(b.last_workout_date)||0)-(Date.parse(a.last_workout_date)||0));
   return route.fulfill({json:{ok:true,users,more:false}});
  }
  if(url.pathname===`/admin/api/apps/strength/users/${ids[0]}`){reads++;return route.fulfill({json:{has_state:true}});}
  if(url.pathname===`/admin/api/apps/dqs/users/${ids[0]}`){reads++;return route.fulfill({json:{has_state:false}});}
  if(url.pathname===`/admin/api/apps/dqs/users/${ids[0]}/open`&&route.request().method()==='POST'){reads++;return route.fulfill({json:{ok:true}});}
  if(url.pathname==='/dqs')return route.fulfill({body:'DQS'});
  const asset=new URL(url.pathname.replace('/assets/',''),root);if(!asset.href.startsWith(root.href))return route.abort();
  try{return route.fulfill({contentType:({'.css':'text/css','.svg':'image/svg+xml'})[path.extname(asset.pathname)]||'font/woff2',body:await readFile(asset)});}catch{return route.abort();}
 };
 await page.route('http://127.0.0.1:8828/**',handleRoute);
 await page.goto('http://127.0.0.1:8828/training');await page.getByRole('button',{name:'Выбрать клиента',exact:true}).click();
 const dialog=page.getByRole('dialog',{name:'Выбрать клиента'}),rows=dialog.locator('.ed-client-row');
 const localStar = name => dialog.getByRole('button',{name:'Избранное в этом приложении: '+name,exact:true});
 const globalStar = name => dialog.getByRole('button',{name:'Избранное во всех приложениях: '+name,exact:true});
 const input=dialog.getByRole('searchbox'),filter=dialog.getByRole('button',{name:'Есть записи тренировок',exact:true});
 assert.equal(await filter.getAttribute('aria-pressed'),'false');
 assert.equal(await dialog.getByRole('button',{name:'Избранное',exact:true}).count(),0);
 await input.fill('Виктор');
 await rows.filter({hasText:'viktor@example.test'}).waitFor();
 assert.equal(requests[0].scope,'all');
 assert((await rows.innerText()).includes('Пока нет записей'));
 writeGate=new Promise(resolve=>{writeRelease=resolve;});
 await localStar('Виктор').click();
 await globalStar('Виктор').click();
 assert.equal(await dialog.locator('#ed-client-favorites').count(),0,'search shows one matching row, even when it is a favorite');
 await dialog.getByRole('button',{name:'Закрыть',exact:true}).click();
 await page.getByRole('button',{name:'Выбрать клиента',exact:true}).click();
 writeRelease();
 await page.waitForFunction(()=>document.querySelector('[aria-label="Избранное во всех приложениях: Виктор"]')?.ariaPressed==='true');
 assert.deepEqual(serverFavorites,{strength:[ids[2]],global:[ids[2]]});
 await page.screenshot({path:path.join(output,`${width}-selected-stars.png`)});
 const savedFavorite=dialog.locator('#ed-client-favorites').getByRole('button',{name:'Избранное в этом приложении: Виктор',exact:true});
 await savedFavorite.waitFor();
 assert.equal(await rows.count(),1,'two marks share one row');
 assert((await savedFavorite.boundingBox()).x<(await globalStar('Виктор').boundingBox()).x);
 const starStyle = star => star.locator('svg').evaluate(svg => {
  const {fill,stroke}=getComputedStyle(svg);
  return {fill,stroke};
 });
 assert.deepEqual(await starStyle(savedFavorite),{fill:'rgb(255, 194, 51)',stroke:'rgb(133, 77, 14)'});
 assert.deepEqual(await starStyle(globalStar('Виктор')),{fill:'rgb(43, 158, 240)',stroke:'rgb(7, 89, 133)'});
 await globalStar('Виктор').click();
 await page.waitForFunction(()=>document.querySelector('[aria-label="Избранное во всех приложениях: Виктор"]')?.ariaPressed==='false');
 assert.deepEqual(serverFavorites,{strength:[ids[2]],global:[]});
 assert.deepEqual(await starStyle(globalStar('Виктор')),{fill:'none',stroke:'rgb(82, 97, 117)'});
 assert.equal(reads,0,'favorite does not open or switch the account');
 lateGate=new Promise(resolve=>{lateRelease=resolve;});
 await input.fill('Поздний');
 await page.waitForRequest(request=>new URL(request.url()).searchParams.get('q')==='Поздний');
 assert.equal(await savedFavorite.count(),0,'starting a search hides the favorites group immediately');
 lateRelease();
 await input.fill('');await filter.click();
 assert.equal(await filter.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(237, 248, 255)');
 await rows.filter({hasText:'anna@example.test'}).waitFor();
 assert.equal(await rows.count(),2);
 assert((await rows.first().innerText()).includes('Последняя тренировка · 30 нояб. 2026'));
 assert((await rows.filter({hasText:'boris@example.test'}).innerText()).includes('Есть запись тренировки'));
 assert.equal(await dialog.locator('#ed-client-favorites').count(),0,'workout filter hides the favorites group');
 await localStar('Анна').click();
 await page.waitForFunction(()=>document.querySelector('[aria-label="Избранное в этом приложении: Анна"]')?.ariaPressed==='true');
 assert.equal(await rows.filter({hasText:'anna@example.test'}).count(),1,'favorite appears once among matching clients');
 await localStar('Анна').click();
 await page.waitForFunction(()=>document.querySelector('[aria-label="Избранное в этом приложении: Анна"]')?.ariaPressed==='false');
 await input.fill('Анна');
 await page.waitForFunction(()=>document.querySelectorAll('.ed-client-row').length===1);
 assert.equal(await savedFavorite.count(),0,'typed search only shows matching results');
 await input.fill('');await rows.filter({hasText:'boris@example.test'}).waitFor();
 const otherContext=await browser.newContext({viewport:{width:1440,height:900}}),otherPage=await otherContext.newPage();
 await otherPage.route('http://127.0.0.1:8828/**',handleRoute);
 const preloaded=otherPage.waitForResponse(response=>new URL(response.url()).searchParams.getAll('favorite_ids').includes(ids[2]));
 await otherPage.goto('http://127.0.0.1:8828/training');await (await preloaded).finished();
 await otherPage.evaluate(()=>new Promise(requestAnimationFrame));
 const immediatelyVisible=await otherPage.evaluate(()=>{
  document.querySelector('.ed-client-button').click();
  return document.querySelector('#ed-client-favorites .ed-client-row')?.textContent;
 });
 assert(immediatelyVisible?.includes('Виктор'),'first picker render already contains the preloaded favorite');
 await otherPage.getByRole('button',{name:'Избранное в этом приложении: Виктор',exact:true}).waitFor();
 assert.equal(await otherPage.evaluate(()=>localStorage.length),0,'second device sees server favorites without local storage');
 const own=dialog.getByRole('button',{name:'Мои данные',exact:true});
 assert.equal(await dialog.locator('header').getByRole('button',{name:'Мои данные',exact:true}).count(),1);
 assert(await own.isVisible());
 for(const star of await dialog.locator('.ed-client-favorite').all()){const target=await star.boundingBox();assert(target.width>=48&&target.height>=48,'stars are easy to tap');}
 const identity=rows.filter({hasText:'anna@example.test'}).locator('.ed-client-identity'),activity=rows.filter({hasText:'anna@example.test'}).locator('.ed-client-activity');
 const identityBox=await identity.boundingBox(),activityBox=await activity.boundingBox();assert(activityBox.y>=identityBox.y+identityBox.height,'date stays on the second line');
 assert.equal(await identity.evaluate(el=>getComputedStyle(el).whiteSpace),'nowrap');
 if(width<=600){const popup=await dialog.boundingBox();assert.deepEqual(popup,{x:0,y:0,width,height:900});}
 await page.evaluate(()=>document.fonts.ready);await page.screenshot({path:path.join(output,`${width}-favorites.png`)});
 assert.equal(await dialog.evaluate(el=>el.scrollWidth>el.clientWidth),false);
 const box=await dialog.boundingBox();assert(box.x>=0&&box.y>=0&&box.x+box.width<=width&&box.y+box.height<=900);
 if(width>=820){
  if(await filter.getAttribute('aria-pressed')==='true')await filter.click();
  await input.fill('клиентов');
  const list=dialog.locator('.ed-client-list');
  await rows.filter({hasText:'client36@example.test'}).waitFor();
  assert(await list.evaluate(area=>area.scrollHeight>area.clientHeight));
  await list.evaluate(area=>{area.scrollTop=area.scrollHeight;});
  assert.equal(await savedFavorite.count(),0);
  assert(await rows.filter({hasText:'client36@example.test'}).evaluate(node=>{
   const row=node.getBoundingClientRect(),area=node.closest('.ed-client-list').getBoundingClientRect();
   return row.bottom<=area.bottom&&row.top>=area.top;
  }));
  const full=await dialog.boundingBox();
  assert(full.y+full.height>=878&&full.y+full.height<=900,'the longer list uses available viewport height');
  await page.screenshot({path:path.join(output,`${width}-long-list.png`)});
 }
 await dialog.getByRole('button',{name:'Закрыть',exact:true}).click();await page.reload();await page.getByRole('button',{name:'Выбрать клиента',exact:true}).click();await rows.filter({hasText:'viktor@example.test'}).waitFor();assert((await rows.first().innerText()).includes('Виктор'));
 await filter.click();await rows.filter({hasText:'anna@example.test'}).waitFor();
 await page.evaluate(()=>window.canSwitch=false);await rows.filter({hasText:'anna@example.test'}).click();await dialog.getByText('Сначала сохраните текущие изменения или дождитесь сохранения.',{exact:true}).waitFor();assert.equal(reads,0);
 await filter.click();await savedFavorite.click();await page.waitForFunction(()=>document.querySelectorAll('.ed-client-row').length===0);
 await otherPage.evaluate(()=>window.dispatchEvent(new Event('focus')));
 await otherPage.waitForFunction(()=>document.querySelectorAll('.ed-client-row').length===0);
 assert.equal(await otherPage.locator('.ed-client-row').filter({hasText:'viktor@example.test'}).count(),0,'focus refresh synchronizes removal from the other device');
 await otherContext.close();
 lateGate=new Promise(resolve=>{lateRelease=resolve;});await input.fill('Поздний');await page.waitForRequest(r=>r.url().includes('q=')&&decodeURIComponent(r.url()).includes('Поздний'));
 await filter.click();await input.fill('');await rows.filter({hasText:'anna@example.test'}).waitFor();lateRelease();await page.waitForTimeout(80);assert.equal(await rows.filter({hasText:'late@example.test'}).count(),0);
 await page.evaluate(()=>window.canSwitch=true);await rows.filter({hasText:'anna@example.test'}).click();await page.waitForURL('**/training?app_user='+ids[0]);assert.equal(reads,1);
 await page.getByRole('button',{name:'Выбрать приложение'}).click();
 const apps=page.getByRole('navigation',{name:'Приложения'});
 assert.equal(await apps.getByRole('link').first().innerText(), 'Личный кабинет');
 assert.equal(await page.getByRole('button',{name:'Выбрать приложение',exact:true}).getAttribute('aria-expanded'),'true');
 assert(await apps.locator('[aria-current="page"]').getByText('Силовые').isVisible());
 assert(await page.locator('.ed-app-switch-trigger .ed-switch-label').evaluate(label=>label.clientWidth>=label.scrollWidth));
 for(const name of ['Авторский калькулятор метаболизма','Рецепты']){
  const link=apps.getByRole('link',{name,exact:true});
  assert.equal(new URL(await link.getAttribute('href')).searchParams.get('app_user'),ids[0]);
 }
 const appBox=await apps.boundingBox();assert(appBox.x>=0&&appBox.width<=width&&appBox.x+appBox.width<=width);
 const dashboard=new URL(await apps.getByRole('link',{name:'Дашборд клиента',exact:true}).getAttribute('href'));
 assert.equal(dashboard.origin,new URL(page.url()).origin);
 assert.equal(dashboard.searchParams.get('user'),ids[0]);
 assert.equal(dashboard.searchParams.get('view'),'apps');
 assert.equal(new URL(await apps.getByRole('link',{name:'Личный кабинет'}).getAttribute('href')).searchParams.get('account_user'),ids[0]);
 await page.screenshot({path:path.join(output,`${width}-applications.png`)});
 await page.evaluate(()=>window.canSwitch=false);await apps.getByRole('link',{name:'DQS',exact:true}).click();
 assert.equal(reads,1);
 await page.evaluate(()=>window.canSwitch=true);await apps.getByRole('link',{name:'DQS',exact:true}).click();
 await page.waitForURL('**/dqs?app_user='+ids[0]);assert.equal(reads,3);
 assert.deepEqual(errors,[]);evidence.push({width,requests:requests.length});await page.close();
}await writeFile(path.join(output,'evidence.json'),JSON.stringify(evidence,null,2));console.log('Client picker: global search, record filter, separate favorites, responsive app switch and unsaved guard PASS');}
finally{await browser.close();}
