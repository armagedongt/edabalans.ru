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
const payload={ok:true,email:identity.email,version:1,activeVariant:1,variants:{'1':fields},name:'Клиент проверки'};
const opened=[],requests=[];
const server=createServer(async(req,res)=>{
  const u=new URL(req.url,'http://localhost');requests.push([req.method,u.pathname]);
  const json=data=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(data));};
  if(u.pathname==='/api/account-auth/session')return json({authenticated:true,email:'owner@example.test'});
  if(u.pathname==='/api/apps/manager/context')return json({ok:true,can_manage:true,actor:{user_id:actor,email:'owner@example.test'},selected:u.searchParams.has('app_user')?identity:null,dashboard_url:'/admin/client-diary'});
  if(/client-favorites|manager\/favorites/.test(u.pathname))return json({ok:true,favorite_ids:[]});
  if(/client-directory|manager\/users/.test(u.pathname))return json({ok:true,users:[identity],more:false});
  if(u.pathname===`/admin/api/apps/metabolism/users/${client}/runtime`)return json(payload);
  if(u.pathname==='/api/apps/metabolism')return json({...payload,name:'Владелец',variants:{'1':{...fields,steps:777}}});
  if(u.pathname===`/admin/api/apps/dqs/users/${client}`)return json({ok:true,has_state:false});
  if(u.pathname===`/admin/api/apps/dqs/users/${client}/open`){opened.push('dqs');return json({ok:true,created:true});}
  if(['/owner-shell','/admin-shell','/admin-external-shell'].includes(u.pathname)){
    res.setHeader('Content-Type','text/html; charset=utf-8');return res.end(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><div data-edabalans-app="metabolism" ${u.pathname!=='/owner-shell'?`data-edabalans-admin-user="${client}" ${u.pathname==='/admin-external-shell'?'data-edabalans-external-admin-toolbar':''}`:''}></div><script src="/embed.js"></script>`);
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
const load=async path=>{await page.goto(base+path);try{await page.getByText('Данные загружены',{exact:true}).waitFor();}catch(e){console.error('Owner flow failed',errors,requests,(await page.locator('body').innerText()).slice(0,1000));throw e;}await page.evaluate(()=>document.fonts.ready);};
try{
  for(const width of [360,430,600,601,768,1440]){
    await page.setViewportSize({width,height:1000});await load('/owner-shell?app_user='+client);
    const toolbar=page.locator('#metabolism-app .top > .ed-product-client-row');
    const device=toolbar.getByRole('button',{name:'Вид телефона',exact:true});
    await device.waitFor();
    await device.click();
    assert.equal(await page.locator('.workspace').evaluate(e=>e.classList.contains('phone')),true);
    const bounds=await toolbar.boundingBox();
    assert(bounds.x>=0&&bounds.x+bounds.width<=width, JSON.stringify({width,bounds}));
    const desktop=toolbar.getByRole('button',{name:'Вид ПК',exact:true});
    await capture('native-phone-preview-'+width);
    await desktop.click();
    assert.equal(await page.locator('.workspace').evaluate(e=>e.classList.contains('phone')),false);
    assert.equal(await page.evaluate(()=>window.EdabalansAppContext.targetUserId),client);
    await page.locator('.ed-client-button').click();assert.equal(await page.locator('.ed-client-own').isVisible(),true);await capture('native-clients-'+width);await page.keyboard.press('Escape');
    await page.locator('.ed-app-switch-button').click();
    assert.match(await page.getByRole('link',{name:'Дашборд клиента',exact:true}).getAttribute('href'),new RegExp('user='+client));await capture('native-apps-'+width);await page.keyboard.press('Escape');
  }
  await page.locator('#personal').evaluate(e=>e.open=true);await page.locator('[data-person=weight]').fill('81');
  assert.equal(await page.evaluate(()=>window.EdabalansAppContext.canSwitchClient()),false);
  await page.locator('.ed-client-button').click();await page.locator('.ed-client-own').click();assert.equal(new URL(page.url()).searchParams.get('app_user'),client);await page.keyboard.press('Escape');
  await page.locator('#cancel-person').click();assert.equal(await page.evaluate(()=>window.EdabalansAppContext.canSwitchClient()),true);
  await page.locator('.ed-client-button').click();await page.locator('.ed-client-own').click();await page.waitForURL(u=>!u.searchParams.has('app_user'));await page.getByText('Данные загружены',{exact:true}).waitFor();assert.equal(await page.locator('#steps').inputValue(),'777');
  const adminToolbar=page.locator('#metabolism-app .top > .ed-product-client-row');
  for(const width of [360,430,768,1440]){
    await page.setViewportSize({width,height:1000});
    await load('/admin-shell');
    await adminToolbar.getByRole('button',{name:'Вид телефона',exact:true}).click();
    assert.equal(await page.locator('.workspace').evaluate(e=>e.classList.contains('phone')),true);
    await capture('admin-phone-preview-'+width);
    await adminToolbar.getByRole('button',{name:'Вид ПК',exact:true}).click();
    await capture('admin-desktop-preview-'+width);
  }
  await load('/admin-external-shell');
  assert.equal(await page.getByRole('button',{name:'Выбрать клиента'}).count(),0);
  assert.equal(await page.getByRole('button',{name:'Выбрать приложение'}).count(),0);
  await page.getByRole('button',{name:'Вид телефона',exact:true}).click();
  assert.equal(await page.locator('.workspace').evaluate(e=>e.classList.contains('phone')),true);
  await load('/admin-shell');
  assert.match(await adminToolbar.locator('#admin-account').innerText(),/client@example.test/);
  await adminToolbar.locator('#admin-account').click();await capture('admin-clients');await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Выбрать приложение',exact:true}).click();await capture('admin-apps');
  const link=page.getByRole('link',{name:'DQS',exact:true});assert.match(await link.getAttribute('href'),new RegExp('/admin/dqs\\?user='+client));await link.click();await page.waitForURL(u=>u.pathname==='/admin/dqs');assert.deepEqual(opened,['dqs']);
  assert.deepEqual(errors,[]);assert.ok(!requests.some(([method,p])=>method==='POST'&&p.includes('activity')));
  console.log('PASS actual embed owner/native/admin headers, own-profile return, draft guard, phone preview and shared app initialization');
}finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
