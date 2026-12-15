import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {mkdirSync} from 'node:fs';
const require=createRequire(import.meta.url);
const {chromium}=process.env.CODEX_NODE_MODULES?require(path.join(process.env.CODEX_NODE_MODULES,'playwright')):await import('playwright');
const backend=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const fixture={display:{bju:true,meals:true,energy:true},startDate:'2026-12-01',fromDate:'2026-12-01',toDate:'2026-12-08',categories:Array.from({length:17},(_,i)=>({id:'c'+i,icon:'🍎',label:'Категория '+i,scores:[],grams:null})),days:Array.from({length:8},(_,i)=>({date:'2026-12-0'+(i+1),p:Array(17).fill(1),scores:Array(17).fill(2),total:34,div:2,weight:80+i,steps:4000+i*100,kcal:2000,protein:123,meals:{breakfast:400,lunch:600,dinner:800,snacks:200},trainingName:i===0?'</script><img src=x onerror=alert(1)>':'',trainingFact:i===0?1:0,workouts:i===0?[{id:'one',label:'Силовая',details:'Жим и присед',kcal:200,source:'strength'},{id:'two',label:'Велосипед',details:'Спокойная поездка',kcal:100,source:'diary'}]:[],weightSma:79.25,weightDelta:-.3,weeklySteps:9999,weeklyCount:7,computedEnergy:{expense:2200}}))};
const built=spawnSync(process.env.PYTHON||'python',['-c',"import sys;from pathlib import Path;from app.admin_client_diary_share import ClientShareData,client_snapshot;sys.stdout.buffer.write(client_snapshot(ClientShareData.model_validate_json(sys.stdin.buffer.read()),Path('app/static')).encode('utf-8'))"],{cwd:backend,input:JSON.stringify(fixture),maxBuffer:8_000_000});
assert.equal(built.status,0,built.stderr.toString());
const html=built.stdout.toString('utf8');
const requests=[];
const server=createServer((req,res)=>{requests.push(req.url);res.setHeader('Content-Type','text/html;charset=utf-8');if(req.url==='/snapshot'){res.setHeader('Content-Security-Policy',"sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; frame-ancestors 'self'");return res.end(html);}res.end('<!doctype html><meta charset="utf-8"><style>body{margin:0}iframe{width:100%;height:100vh;border:0}</style><iframe src="/snapshot" sandbox="allow-scripts"></iframe>');});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch();
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 page.on('pageerror',e=>{errors.push(e.message);console.error('snapshot error:',e.message);});page.on('console',m=>{if(m.type()==='error')console.error('snapshot console:',m.text());});
 await page.goto('http://127.0.0.1:'+server.address().port);
 const frame=page.frameLocator('iframe');await frame.locator('.heat tbody tr').first().waitFor({timeout:8000});
 assert.equal(await frame.locator('[data-edit],textarea,form,[data-client],[data-apps],[data-notes],.app-header').count(),0);
 assert.equal(await frame.locator('[data-chart-settings]').isVisible(),false);assert.equal(await frame.locator('.data-table thead').getByText('Завтрак',{exact:true}).count(),1);assert.equal(await frame.locator('.data-table thead').getByText('Б, г',{exact:true}).count(),1);
 assert.equal(await frame.locator('[data-chart-quick]').isVisible(),false);
 const legend=await frame.locator('.chart-legend').innerText();assert.match(legend,/взвешивания/);assert.match(legend,/Вес · линия/);assert.match(legend,/Шаги/);assert.doesNotMatch(legend,/DQS|SMA|ккал|трениров/i);
 await frame.locator('[data-heat-mode=scores]').click();assert.equal(await frame.locator('.heat tbody tr').first().locator('td').nth(2).textContent(),'2,0');
 await frame.locator('[data-heat-mode=portions]').click();assert.equal(await frame.locator('.heat tbody tr').first().locator('td').nth(2).textContent(),'1,0');
 assert.match(await frame.locator('.week-average').first().innerText(),/9[\s\u00a0]999/,'Frozen weekly mean matches source even when raw context is excluded');
 assert.match(await frame.locator('.data-table').innerText(),/200/,'Computed canonical energy is preserved');
 assert.equal(await frame.locator('[data-workout-day="0"]').count(),2);await frame.locator('[data-workout-id=two]').focus();await frame.locator('[data-training-popover]').waitFor({state:'visible'});assert.match(await frame.locator('[data-training-popover]').innerText(),/Велосипед.*100 ккал.*Спокойная поездка/s);assert.equal(await frame.locator('[data-training-popover]').evaluate(e=>getComputedStyle(e).position),'fixed');if(process.env.CLIENT_SHARE_EVIDENCE){mkdirSync(process.env.CLIENT_SHARE_EVIDENCE,{recursive:true});await page.screenshot({path:path.join(process.env.CLIENT_SHARE_EVIDENCE,'client-tag-preview-1440.png')});await page.setViewportSize({width:430,height:1000});await frame.locator('[data-workout-id=two]').blur();await frame.locator('[data-workout-id=two]').focus();await page.screenshot({path:path.join(process.env.CLIENT_SHARE_EVIDENCE,'client-tag-preview-430.png')});await page.setViewportSize({width:1440,height:1000});}await frame.locator('[data-workout-id=two]').click();assert.match(await frame.locator('[data-diary-detail] .dialog-body').innerText(),/100 ккал.*Спокойная поездка/s);assert.doesNotMatch(await frame.locator('[data-diary-detail] .dialog-body').innerText(),/Жим/);await frame.locator('[data-close]').click();assert.equal(await frame.locator('textarea,form').count(),0);
 assert.equal(await frame.locator('img[src=x]').count(),0,'Training text cannot inject HTML');
 for(const width of [360,430,768,1440]){await page.setViewportSize({width,height:1000});assert.equal(await frame.locator('[data-edit]').count(),0);if(process.env.CLIENT_SHARE_EVIDENCE){mkdirSync(process.env.CLIENT_SHARE_EVIDENCE,{recursive:true});await page.screenshot({path:path.join(process.env.CLIENT_SHARE_EVIDENCE,'client-share-'+width+'.png')});await frame.locator('[data-diary-section=chart]').screenshot({path:path.join(process.env.CLIENT_SHARE_EVIDENCE,'client-chart-'+width+'.png')});}}
 assert.deepEqual(errors,[]);assert.ok(requests.every(p=>p==='/'||p==='/snapshot'||p==='/favicon.ico'),'Snapshot makes no API or external requests');
 console.log('PASS client snapshot: opaque sandbox, whitelist, fixed chart, heat toggle, no writes, four widths');
}finally{await browser.close();await new Promise(r=>server.close(r));}
