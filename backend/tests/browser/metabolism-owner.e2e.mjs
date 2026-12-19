import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile,mkdir} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE_URL||'playwright');
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../app/static');
const actor='00000000-0000-4000-8000-000000000000',client='00000000-0000-4000-8000-000000000001';
const identity={user_id:client,email:'client@example.test',display_name:'Клиент проверки',has_opened_app:true,last_opened_at:'2026-12-01T10:00:00Z'};
const fields={gender:'Женщина',age:35,height:170,weight:80,fat_percent:30,protein:100,steps:6000,active_steps_percent:50,train_week:0,deficit:300,time:30};
const payload={ok:true,version:1,activeVariant:1,variants:{'1':fields},name:'Клиент проверки'};
const opened=[],requests=[];
let adminOnly=false, managerAllowed=true, hasState=true, hasAccess=true, expired=false;
const other={...identity,user_id:"00000000-0000-4000-8000-000000000002",email:"other@example.test",display_name:"Другой клиент"};
const server=createServer(async(req,res)=>{
  const u=new URL(req.url,'http://localhost');requests.push([req.method,u.pathname]);
  const json=data=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));};
  if(u.pathname==='/api/account-auth/session')return json({authenticated:true,email:'owner@example.test'});
  if(u.pathname==='/api/apps/manager/context'&&expired){res.statusCode=401;return json({detail:'Требуется вход в личный кабинет'});}
  if(u.pathname==='/api/apps/manager/context')return json({ok:true,can_manage:managerAllowed,actor:adminOnly?null:{user_id:actor,email:'owner@example.test'},selected:managerAllowed&&u.searchParams.has('app_user')?(u.searchParams.get('app_user')===other.user_id?other:identity):null,dashboard_url:'/admin/client-diary'});
  if(/client-favorites|manager\/favorites/.test(u.pathname))return json({ok:true,favorite_ids:[]});
  if(/client-directory|manager\/users/.test(u.pathname))return json({ok:true,users:[identity,other],more:false});
  if(u.pathname===`/admin/api/apps/metabolism/users/${client}`||u.pathname===`/admin/api/apps/metabolism/users/${other.user_id}`)return json({ok:true,has_state:hasState,has_access:hasAccess});
  if(u.pathname===`/admin/api/apps/metabolism/users/${client}/open`){opened.push('metabolism');hasState=true;return json({ok:true,created:true});}
  if(u.pathname===`/admin/api/apps/metabolism/users/${client}/runtime`||u.pathname===`/admin/api/apps/metabolism/users/${other.user_id}/runtime`)return json(payload);
  if(u.pathname==='/api/apps/metabolism')return json({...payload,name:'Владелец',variants:{'1':{...fields,steps:777}}});
  if(u.pathname===`/admin/api/apps/dqs/users/${client}`)return json({ok:true,has_state:false});
  if(u.pathname===`/admin/api/apps/dqs/users/${client}/open`){opened.push('dqs');return json({ok:true,created:true});}
  if(u.pathname==='/owner-shell'||u.pathname==='/admin-shell'||(u.pathname==='/metabolism'&&u.searchParams.has('app_manager'))){
    res.setHeader('Content-Type','text/html; charset=utf-8');return res.end(`<div data-edabalans-app="metabolism" ${u.pathname==='/admin-shell'?`data-edabalans-admin-user="${client}"`:''}></div><script src="/embed.js"></script>`);
  }
  let name=u.pathname==='/metabolism'?'apps/metabolism.html':u.pathname.replace(/^\/(?:assets\/)?/,'');
  try{
    const data=await readFile(path.join(root,name));
    res.setHeader('Content-Type',/\.m?js$/.test(name)?'text/javascript; charset=utf-8':name.endsWith('.html')?'text/html; charset=utf-8':name.endsWith('.css')?'text/css; charset=utf-8':name.endsWith('.svg')?'image/svg+xml':'font/woff2');res.end(data);
  }catch{res.writeHead(404).end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const base=`http://127.0.0.1:${server.address().port}`,browser=await chromium.launch(),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(10000);
const capture=async name=>{if(process.env.QA_OUT){await mkdir(process.env.QA_OUT,{recursive:true});await page.screenshot({path:process.env.QA_OUT+'/'+name+'.png',fullPage:true});}};
const load=async path=>{await page.goto(base+path);try{await page.locator('[data-metabolism-ready]').waitFor();}catch(e){console.error('Owner flow failed',errors,requests,(await page.locator('body').innerText()).slice(0,1000));throw e;}await page.evaluate(()=>document.fonts.ready);};
try{
  for(const width of [360,430,600,601,768,1440]){
    await page.setViewportSize({width,height:1000});await load('/owner-shell?app_user='+client);
    const toolbar=page.locator('#metabolism-app .top');
    await toolbar.locator('.ed-client-button').waitFor();
    assert.equal(await page.getByRole('button',{name:'Вид телефона',exact:true}).isVisible(),false);
    assert.equal(await page.evaluate(()=>window.EdabalansAppContext.targetUserId),client);
    if(width===1440){
      assert.equal(await toolbar.locator('.ed-switch-label').innerText(),'Метаболизм');
      assert.ok(await toolbar.locator('.ed-switch-label').evaluate(e=>e.scrollWidth<=e.clientWidth));
      const [variants,profile,help,apps]=await Promise.all(['#variants','.ed-client-button','.toolbar-help','.ed-app-switch-trigger'].map(selector=>toolbar.locator(selector).boundingBox()));
      assert.ok(Math.abs(profile.y-variants.y)<2 && Math.abs(profile.height-variants.height)<2,'Owner switch and variants share a desktop row');
      assert.ok(variants.x<help.x && help.x<apps.x,'Variants, help and applications share the main row');

    }
    await page.locator('.ed-client-button').click();assert.equal(await page.locator('.ed-client-own').isVisible(),true);await capture('native-clients-'+width);await page.keyboard.press('Escape');
    await page.locator('.ed-app-switch-button').click();
    assert.match(await page.getByRole('link',{name:'Дашборд клиента',exact:true}).getAttribute('href'),new RegExp('user='+client));await capture('native-apps-'+width);await page.keyboard.press('Escape');
  }
  await page.locator('#personal').evaluate(e=>e.open=true);await page.locator('[data-person=weight]').fill('81');
  assert.equal(await page.evaluate(()=>window.EdabalansAppContext.canSwitchClient()),false);
  await page.locator('.ed-client-button').click();await page.locator('.ed-client-own').click();assert.equal(new URL(page.url()).searchParams.get('app_user'),client);await page.keyboard.press('Escape');
  await page.locator('[data-person=weight]').press('Escape');await page.waitForFunction(()=>window.EdabalansAppContext.canSwitchClient());
  assert.equal(await page.locator('[data-person=weight]').inputValue(),'80','discard restores the client’s saved anthropometry');
  await page.locator('.ed-client-button').click();await page.locator('.ed-client-own').click();await page.waitForURL(u=>!u.searchParams.has('app_user'));await page.locator('[data-metabolism-ready]').waitFor();assert.equal(await page.locator('#steps').inputValue(),'777');
  const adminToolbar=page.locator('#metabolism-app .top .ed-app-switch-bar');
  for(const width of [360,430,768,1440]){
    await page.setViewportSize({width,height:1000});
    await load('/admin-shell');
    assert.equal(await adminToolbar.getByRole('button',{name:'Вид телефона',exact:true}).count(),0);
    assert.equal(await page.locator('#metabolism-app').evaluate(e=>e.hasAttribute('data-desktop-layout')),width===1440);
    await capture('admin-header-'+width);
  }
  await adminToolbar.locator('#admin-account').click();await capture('admin-clients');await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Выбрать приложение',exact:true}).click();await capture('admin-apps');
  const link=page.getByRole('link',{name:'DQS',exact:true});assert.match(await link.getAttribute('href'),new RegExp('/admin/dqs\\?user='+client));await link.click();await page.waitForURL(u=>u.pathname==='/admin/dqs');assert.deepEqual(opened,['dqs']);
  // Same standalone entry used by administrative legacy redirects and the catalog.
  adminOnly=true;await page.setViewportSize({width:360,height:800});
  await page.goto(base+'/metabolism?app_manager=1');
  const picker=page.getByRole('dialog',{name:'Выбрать клиента'});await picker.waitFor();
  assert.equal(await picker.locator('.ed-client-own').isVisible(),false);
  assert.equal(await page.locator('#metabolism-app').count(),0);
  await picker.getByRole('searchbox').fill('other');
  await picker.getByRole('button',{name:/other@example.test/}).first().click();
  await page.waitForURL(u=>u.searchParams.get('app_user')===other.user_id);
  await page.locator('[data-metabolism-ready]').waitFor();
  assert.equal(await page.evaluate(()=>window.EdabalansAppContext.targetUserId),other.user_id);
  await page.goBack();await picker.waitFor();await page.keyboard.press('Escape');
  hasState=false;await page.goto(base+'/metabolism?app_manager=1');await picker.waitFor();
  await picker.getByRole('searchbox').fill('client');
  await picker.getByRole('button',{name:/client@example.test/}).first().click();
  await page.waitForURL(u=>u.searchParams.get('app_user')===client);
  assert.deepEqual(opened,['dqs'], 'selecting the client must not create state');
  const explicit=page.getByRole('button',{name:'Открыть приложение'});await explicit.waitFor();
  assert.equal(await page.locator('#metabolism-app').count(),0);
  await explicit.click();await page.locator('[data-metabolism-ready]').waitFor();assert.deepEqual(opened,['dqs','metabolism']);
  hasState=false;hasAccess=false;await page.goto(base+'/metabolism?app_manager=1&app_user='+client);
  await page.getByText('У клиента пока нет данных и действующего доступа.').waitFor();assert.equal(await explicit.count(),0);
  managerAllowed=false;await page.goto(base+'/metabolism?app_manager=1&app_user='+client);
  await page.getByText('Выбор клиента доступен только владельцу приложения').waitFor();assert.equal(await page.locator('#metabolism-app').count(),0);
  const login=await page.getByRole('link',{name:'Войти в админку'}).getAttribute('href');
  assert.equal(new URL(login,base).searchParams.get('next'),'/metabolism?app_manager=1&app_user='+client);
  expired=true;await page.reload();
  await page.getByText('Требуется вход в личный кабинет').waitFor();
  const expiredLogin=await page.getByRole('link',{name:'Войти в админку'}).getAttribute('href');
  assert.equal(new URL(expiredLogin,base).searchParams.get('next'),'/metabolism?app_manager=1&app_user='+client);
  assert.deepEqual(errors,[]);assert.ok(!requests.some(([method,p])=>method==='POST'&&p.includes('activity')));
  console.log('PASS actual embed owner/native/admin headers, own-profile return, draft guard, responsive layout and shared app initialization');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
