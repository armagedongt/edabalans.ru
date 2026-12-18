import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFileSync,mkdirSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const require=createRequire(import.meta.url);
const {chromium}=process.env.CODEX_NODE_MODULES?require(path.join(process.env.CODEX_NODE_MODULES,'playwright')):await import('playwright');
const staticRoot=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../app/static');
const read=name=>readFileSync(path.join(staticRoot,name),'utf8');
const legacyRules=read('apps/dqs-category-rules.js').replace(/,diversity:'(?:self|leader|child|none)'/g,'');
const startDate=new Date().toISOString().slice(0,10),day={v:2,p:[1.5,...Array(16).fill(0)],d:[true,false,false,false,false,null,null,null,false,null,null,null,null,null,null,null,null],updated:new Date().toISOString()};
let oldRequests=0,newRequests=0,saved=null,saveFailure=null;
const server=createServer((req,res)=>{
  const url=new URL(req.url,'http://fixture');
  if(url.pathname==='/warm'){res.setHeader('Content-Type','text/html');res.end('<script src="/apps/dqs-category-rules.js"></script>');return;}
  if(url.pathname==='/native'){res.setHeader('Content-Type','text/html');res.end('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><script>window.EdabalansIdentity={source:"native",email:"synthetic-dqs@example.test"};</script>'+read('apps/dqs.html'));return;}
  if(url.pathname==='/api/apps/dqs'){
    const callback=url.searchParams.get('callback');if(!/^\w+$/.test(callback||'')){res.writeHead(400);res.end();return;}
    let payload;if(url.searchParams.get('action')==='saveDay'){
      if(saveFailure==='transport'){res.writeHead(503);res.end();return;}
      if(saveFailure)payload={ok:false,error:saveFailure};
      else{saved=JSON.parse(url.searchParams.get('data'));payload={ok:true,data:saved};}
    }
    else payload={ok:true,email:'synthetic-dqs@example.test',startDate,needsStartDate:false,tutorialCompleted:true,days:[day],version:1};
    res.setHeader('Content-Type','application/javascript');res.end(callback+'('+JSON.stringify(payload)+');');return;
  }
  if(url.pathname==='/apps/dqs-category-rules.js'){
    res.setHeader('Content-Type','application/javascript');res.setHeader('Cache-Control','public,max-age=300');
    if(url.search){newRequests++;res.end(read('apps/dqs-category-rules.js'));}else{oldRequests++;res.end(legacyRules);}return;
  }
  if(url.pathname.startsWith('/assets/')||url.pathname.startsWith('/apps/')){
    const name=decodeURIComponent(url.pathname.replace(/^\/(?:assets\/)?/,'')),target=path.resolve(staticRoot,name);
    if(!target.startsWith(staticRoot+path.sep)){res.writeHead(404);res.end();return;}
    try{const mime={'.js':'application/javascript','.css':'text/css','.svg':'image/svg+xml','.woff2':'font/woff2'};res.setHeader('Content-Type',mime[path.extname(target)]||'application/octet-stream');res.end(readFileSync(target));return;}catch{}
  }
  res.writeHead(404);res.end();
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
let browser;
try{
  browser=await chromium.launch();const context=await browser.newContext({viewport:{width:1440,height:1000},timezoneId:'UTC'}),page=await context.newPage();
  await page.goto(origin+'/warm');await page.goto(origin+'/warm');assert.equal(oldRequests,1,'real browser reused the old HTTP cache');
  assert.equal(await page.evaluate(()=>window.EdabalansDqsCategoryRows[0].diversity),undefined);
  await page.goto(origin+'/native');await page.waitForSelector('.dqs-shell');
  assert.equal(newRequests,1,'native loader fetched the versioned metadata');assert.equal(oldRequests,1);
  assert.equal(await page.evaluate(()=>calcDayTotal(getDayData(1))),4);
  await page.locator('.dqs-counter-btn').nth(1).click();
  for(let i=0;i<60&&!saved;i++)await new Promise(resolve=>setTimeout(resolve,100));
  assert(saved,'ordinary native edit saved its day');assert.equal(saved.p[0],2);assert.equal(saved.d[0],true);assert.equal(saved.d[4],false);assert.equal(saved.d[5],null);
  assert.equal(await page.evaluate(()=>calcDayTotal(getDayData(1))),5);
  await page.setViewportSize({width:390,height:900});
  saveFailure='transport';await page.locator('.dqs-counter-btn').nth(1).click();
  const status=page.locator('.dqs-save-status');const retry=page.getByRole('button',{name:'Повторить сохранение',exact:true});
  await retry.waitFor();assert.match(await status.innerText(),/VPN/);
  assert.ok(await status.evaluate(node=>node.scrollWidth<=node.clientWidth),'failure text and retry fit at mobile width');
  assert.equal(saved.p[0],2,'failed request must not claim persistence');
  const cached=await page.evaluate(()=>loadLocalDay(currentUser.email,currentDay));
  assert.equal(cached.p[0],2.5,'unsaved edit stays in the local day');
  saveFailure='PORTION_MUST_BE_HALF_STEP';await retry.click();await status.filter({hasText:'Порции должны'}).waitFor();
  assert.doesNotMatch(await status.innerText(),/VPN|PORTION_MUST/);
  saveFailure='unexpected internal detail';await retry.click();await status.filter({hasText:'Неизвестная ошибка. Напишите мне.'}).waitFor();
  assert.doesNotMatch(await status.innerText(),/VPN|unexpected internal detail/);
  saveFailure=null;await retry.click();await status.filter({hasText:'Сохранено'}).waitFor();
  assert.equal(saved.p[0],2.5,'retry saves the preserved pending day');
  if(process.env.QA_OUT){mkdirSync(process.env.QA_OUT,{recursive:true});for(const width of[390,1440]){await page.setViewportSize({width,height:1000});await page.screenshot({path:path.join(process.env.QA_OUT,'native-'+width+'.png'),fullPage:true});}}
  console.log('PASS: real old HTTP cache, versioned native metadata, diversity preserved through ordinary edit/save');
}finally{await browser?.close();await new Promise(resolve=>server.close(resolve));}
