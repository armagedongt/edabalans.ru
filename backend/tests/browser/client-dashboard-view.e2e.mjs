import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFileSync,mkdirSync,writeFileSync,mkdtempSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import os from 'node:os';
const require=createRequire(import.meta.url);
const {chromium}=process.env.CODEX_NODE_MODULES?require(path.join(process.env.CODEX_NODE_MODULES,'playwright')):await import('playwright');
const staticRoot=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../app/static');
const requests=[];
const server=createServer((req,res)=>{
 const url=new URL(req.url,'http://localhost');requests.push({path:url.pathname,method:req.method});
 const name=url.pathname.replace(/^\/(?:admin\/static|assets)\//,'');
 if(name.includes('..'))return res.writeHead(404).end();
 try{
  const file=readFileSync(path.join(staticRoot,name));
  res.setHeader('Access-Control-Allow-Origin','*');
  res.setHeader('Content-Type',/\.m?js$/.test(name)?'text/javascript':name.endsWith('.css')?'text/css':name.endsWith('.woff2')?'font/woff2':'image/svg+xml');res.end(file);
 }catch{res.writeHead(404).end();}
});
await new Promise(r=>server.listen(0,'127.0.0.1',r));
const origin='http://127.0.0.1:'+server.address().port;
const temp=mkdtempSync(path.join(process.env.TEMP||os.tmpdir(),'diary-view-'));
const file=path.join(temp,'private-view.html');
writeFileSync(file,'<!doctype html><meta charset="utf-8"><title>Shared view fixture</title><style>body{margin:19px;background:#fff}.host-journal{font:17px Georgia;color:rgb(90,20,30)}</style><p class="host-journal">Existing journal</p><div id="a"></div><div id="b"></div><div id="c"></div>');
const browser=await chromium.launch();
try{
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.goto(pathToFileURL(file).href);
 const outside=await page.locator('.host-journal').evaluate(e=>({font:getComputedStyle(e).fontFamily,color:getComputedStyle(e).color,bodyMargin:getComputedStyle(document.body).margin}));
 await page.addStyleTag({url:origin+'/assets/site-typography.css'});
 await page.addStyleTag({url:origin+'/admin/static/client-dashboard-view.css'});
 await page.evaluate(async({origin})=>{
  // The host preloads the canonical sprite, allowing local <use> in a file:// document.
  const text=await (await fetch(origin+'/assets/ui-icons/lucide.svg')).text();
  const sprite=new DOMParser().parseFromString(text,'image/svg+xml').documentElement;
  for(const node of sprite.querySelectorAll('[id]'))node.id='fixture-'+node.id;
  sprite.setAttribute('width','0');sprite.setAttribute('height','0');sprite.style.position='absolute';document.body.prepend(document.importNode(sprite,true));
  const module=await import(origin+'/admin/static/client-dashboard-view.mjs');
  const categories=Array.from({length:17},(_,i)=>({id:'c'+i,icon:'🍎',label:i===0?'<img src=x onerror=alert(1)>':'Категория '+i}));
  const days=[{date:'2026-12-09',p:Array(17).fill(1),scores:Array(17).fill(null),total:null,div:null},{date:'2026-12-10',p:Array(17).fill(2),scores:Array(17).fill(null),total:null,div:null},{date:'2026-12-11',p:Array(17).fill(0),scores:Array(17).fill(null),total:null,div:null}];
  days[0].div='<img src=x onerror="window.__injected=true">';days[0].p[1]=null;
  const activity=[{date:'2026-12-09',weight:80,kcal:1800,protein:110.4,fat:70,carbs:190,steps:5000,training:300,trainingName:'Плавание',base:1500,fixed:0,stepRate:.04},{date:'2026-12-10',weight:81,kcal:2000,protein:120,steps:0,training:0,trainingName:'Отдых',base:1500,fixed:0,stepRate:.04},{date:'2026-12-11',weight:82,kcal:2100,protein:130,steps:null,training:null,base:null,fixed:null,stepRate:null}];
  window.inputData={days,categories};window.inputBefore=JSON.stringify(window.inputData);
  window.activityData=activity;
  window.rangeEvents=[];window.observers=[];
  const NativeObserver=window.ResizeObserver;
  window.ResizeObserver=class extends NativeObserver{constructor(fn){super(fn);window.observers.push(this);}disconnect(){this.wasDisconnected=true;super.disconnect();}};
  const common={initialDays:3,iconHref:name=>'#fixture-'+name};
  window.mountView=module.mountClientDiaryView;
  window.a=module.mountClientDiaryView(document.querySelector('#a'),{...common,storageKey:'private-dqs',features:['heat'],data:window.inputData,onRangeChange:r=>{window.rangeEvents.push(r);if(window.refreshOnRange){window.refreshCount++;window.a.update(window.inputData);}}});
  window.b=module.mountClientDiaryView(document.querySelector('#b'),{...common,storageKey:'private-activity',minNumericWidth:52,features:['daily','chart'],initialToggles:{bju:true,energy:true,workout:true},energyBalanceMode:'intake-minus-expense',data:{days:activity}});
  window.c=module.mountClientDiaryView(document.querySelector('#c'),{...common,storageKey:'admin-check',features:['daily'],initialToggles:{energy:true},data:{days:activity}});
 },{origin});
 assert.equal(await page.evaluate(()=>location.protocol),'file:');
 assert.equal(await page.locator('#a .heat tbody tr').count(),3);
 assert.equal(await page.locator('#a .heat tbody tr').first().locator('td').first().textContent(),'—','Unknown daily DQS is explicit');
 await page.locator('#a [data-heat-mode=scores]').click();
 assert.equal(await page.locator('#a .heat tbody tr').first().locator('td').nth(2).textContent(),'—','Unknown category score is explicit');
 assert.equal(await page.locator('#a img').count(),0,'Imported values cannot inject markup');assert.equal(await page.evaluate(()=>window.__injected),undefined);
 assert.equal(await page.locator('#a .heat tbody tr').first().locator('td').nth(3).getAttribute('class'),'','Unknown portion has no heat signal');
 await page.locator('#a [data-heat-mode=portions]').click();
 assert.equal(await page.locator('#a .heat tbody tr').first().locator('td').nth(2).textContent(),'1,0');
 assert.equal(await page.locator('#b .data-table tbody tr').count(),3);
 assert.equal(await page.locator('#b [data-edit]').count(),0,'No editor or writes without host capability');
 assert.equal(await page.locator('#b [data-toggle=bju]').getAttribute('aria-pressed'),'true');
 await page.addStyleTag({content:'#b .data-table td{font-size:15px}'});
 assert.equal(await page.locator('#b [data-row="1"][data-col="7"]').textContent(),'120');
 assert.ok(await page.locator('#b [data-row="1"][data-col="7"]').evaluate(cell=>{const range=document.createRange();range.selectNodeContents(cell);const style=getComputedStyle(cell);return range.getBoundingClientRect().width+parseFloat(style.paddingLeft)+parseFloat(style.paddingRight)<=cell.clientWidth;}),'Three-digit protein fits at15px with the configured numeric minimum');

 const energyCell=async(root,label,row=0)=>page.locator(root+' .data-table').evaluate((table,{label,row})=>{const ix=[...table.tHead.rows[0].cells].findIndex(c=>c.textContent.trim()===label);return table.tBodies[0].rows[row].cells[ix]?.textContent;},{label,row});
 assert.equal(await energyCell('#b','Сальдо'),'-200');
 assert.equal(await energyCell('#c','Дефицит'),'200');
 assert.equal(await energyCell('#b','Сальдо',2),'','Open/unknown day energy stays blank');
 for(const flag of ['dayClosed','foodComplete','workoutsComplete']){
  await page.evaluate(flag=>window.c.update({days:[{date:'2026-12-09',kcal:1800,steps:5000,training:300,base:1500,fixed:0,stepRate:.04,[flag]:false}]}),flag);
  assert.equal(await energyCell('#c','Расход'),'','Explicit incomplete '+flag+' cannot yield a complete expense');
  assert.equal(await energyCell('#c','Дефицит'),'','Explicit incomplete '+flag+' cannot yield a complete deficit');
  assert.equal(await page.evaluate(()=>window.c.exportClientData().days[0].computedEnergy.expense),null);
 }
 await page.evaluate(()=>window.c.update({days:[{date:'2026-12-09',trainingFact:1,training:100,trainingName:'Плавание',trainingSessions:[{id:'unknown',type:'Плавание',start:null,moving_seconds:null,elapsed_seconds:null,kcal_total:null,kcal_active:100},{id:'zero',type:'Контроль',start:null,moving_seconds:0,elapsed_seconds:0,kcal_total:0,kcal_active:0}]}]}));
 await page.locator('#c [data-training-cell]').first().focus();await page.locator('#c [data-training-history]').click();
 const sessionHistory=await page.locator('#c [data-diary-detail] .dialog-body').textContent();
 assert.match(sessionHistory,/Чистое: — мин; общее: — мин/,'Unknown durations do not become zero in history');
 assert.match(sessionHistory,/Чистое: 0 мин; общее: 0 мин/,'Known zero durations remain zero');
 assert.match(sessionHistory,/Калории: — общие; 100,0 активные/);
 await page.locator('#c [data-diary-detail] [data-close]').click();
 await page.evaluate(()=>{window.c.destroy();window.c=window.mountView(document.querySelector('#c'),{storageKey:'admin-check',features:['daily'],initialDays:3,initialToggles:{energy:true},iconHref:name=>'#fixture-'+name,data:{days:window.activityData}});});
 await page.evaluate(()=>{
  const host=document.createElement('div');host.id='d';document.body.append(host);
  const scoreA=Array(17).fill(0),scoreB=Array(17).fill(0);scoreA[0]=2;scoreA[2]=-1.5;scoreB[0]=4;scoreB[2]=-2;
  window.d=window.mountView(host,{storageKey:'supplied-dqs',initialDays:3,features:['quality','heat','daily','chart'],iconHref:name=>'#fixture-'+name,data:{categories:window.inputData.categories,days:[
   {date:'2026-12-09',p:Array(17).fill(1),scores:scoreA,total:.5,div:0},
   {date:'2026-12-10',p:Array(17).fill(2),scores:scoreB,total:2,div:3},
   {date:'2026-12-11',p:Array(17).fill(3),scores:Array(17).fill(null),total:null,div:null}
  ]}});
 });
 await page.locator('#d [data-heat-mode=scores]').click();
 const dRow=page.locator('#d .heat tbody tr');
 assert.deepEqual(await dRow.nth(0).locator('td').allTextContents(),['0,5','0','2,0','0,0','-1,5',...Array(14).fill('0,0')],'Supplied zero, negative and fractional scores remain numbers');
 assert.deepEqual(await dRow.nth(2).locator('td').allTextContents(),Array(19).fill('—'),'Unknown DQS scores, total and diversity are never coerced to zero');
 assert.equal(await page.locator('#d [data-total]').textContent(),'1,3');
 assert.equal(await page.locator('#d [data-plus]').textContent(),'+3,0');
 assert.equal(await page.locator('#d [data-minus]').textContent(),'-1,8');
 assert.deepEqual(await page.locator('#d .points').allTextContents(),['3,0','0,0','-1,8',...Array(14).fill('0,0')]);
 await page.evaluate(()=>window.d.setRange('2026-12-10','2026-12-10'));
 assert.equal(await page.locator('#d [data-total]').textContent(),'2,0');
 assert.equal(await page.locator('#d [data-plus]').textContent(),'+4,0');
 assert.equal(await page.locator('#d [data-minus]').textContent(),'-2,0');
 await page.evaluate(()=>window.d.setRange('2026-12-11','2026-12-11'));
 for(const field of ['total','plus','minus'])assert.equal(await page.locator('#d [data-'+field+']').textContent(),'—');
 assert.equal(await page.locator('#d .averages th').nth(1).textContent(),'—');
 assert.equal(await page.locator('#d .data-table tbody tr').last().locator('td').first().textContent(),'—');
 assert.equal(await page.locator('#d .data-table tbody tr').last().locator('td').nth(1).textContent(),'','Non-DQS unknown weight keeps the accepted blank formatting');
 const scoreOut=process.env.DASHBOARD_EVIDENCE;if(scoreOut){mkdirSync(scoreOut,{recursive:true});await page.evaluate(()=>window.d.setRange('2026-12-09','2026-12-11'));for(const width of [360,430,768,1440]){await page.setViewportSize({width,height:1000});await page.locator('#d').screenshot({path:path.join(scoreOut,'supplied-dqs-'+width+'.png')});}}
 await page.evaluate(()=>window.d.destroy());

 for(const key of ['protein','fat','carbs','tef','expense','deficit'])assert.equal(await page.locator('#b [data-chart-quick] [data-chart-key='+key+']').count(),0,'Advanced metric stays out of compact controls');
 assert.equal(await page.locator('#b .chart-toolbar > [data-chart-settings]').count(),1,'Settings remain beside the compact controls');
 const stamps=await page.evaluate(()=>{const root=document.querySelector('#b'),ctx=root.querySelector('canvas').getContext('2d'),original=ctx.fillText,log=[];ctx.fillText=function(text,x,y,...rest){const t=this.getTransform();log.push({text,x,y,originY:t.f,rotated:Math.abs(t.b)>.1,width:this.measureText(text).width});return original.call(this,text,x,y,...rest);};const p=root.querySelector('[data-chart-quick] [data-chart-key=presence]');p.checked=false;p.dispatchEvent(new Event('change',{bubbles:true}));log.length=0;p.checked=true;p.dispatchEvent(new Event('change',{bubbles:true}));ctx.fillText=original;return log;});
 const fires=stamps.filter(s=>s.text==='🔥');assert.equal(fires.length,1,'Only a confirmed training gets a flame; rest and unknown do not');const dateStamp=stamps.find(s=>s.text==='9 дек'),dateBottom=dateStamp.originY+(dateStamp.rotated?dateStamp.width:6);assert.ok(fires[0].y-dateBottom>=8&&fires[0].y-dateBottom<=22,'Flame stays directly below the date, away from the legend: '+JSON.stringify({fire:fires[0],dateStamp}));
 const fixedCanvas=page.locator('#b [data-diary-chart]');await fixedCanvas.scrollIntoViewIfNeeded();const fixedBox=await fixedCanvas.boundingBox(),beforeDrag=await page.locator('#b [data-local-period]').allTextContents();await page.mouse.move(fixedBox.x+fixedBox.width*.25,fixedBox.y+100);await page.mouse.down();await page.mouse.move(fixedBox.x+fixedBox.width*.75,fixedBox.y+120,{steps:5});await page.mouse.up();assert.deepEqual(await page.locator('#b [data-local-period]').allTextContents(),beforeDrag,'Canvas dragging cannot change the shared date range');
 await page.evaluate(()=>window.b.setRange('2026-12-10','2026-12-11'));
 assert.equal(await page.locator('#b .averages th').nth(1).textContent(),'81,50');
 await page.evaluate(()=>{window.refreshOnRange=true;window.refreshCount=0;window.a.setRange('2026-12-09','2026-12-09');});
 assert.equal(await page.evaluate(()=>window.refreshCount),1,'A host can refresh data on range change without render/update recursion');
 for(const label of await page.locator('#a [data-local-period]').allTextContents())assert.match(label,/9 дек — 9 дек/,'Every period label updates with the selected range');
 assert.equal(await page.evaluate(()=>JSON.stringify(window.inputData)===window.inputBefore),true,'Mount and padding never mutate source data');
 await page.evaluate(()=>window.b.update({days:[{date:'2026-12-09',weight:90,kcal:1500}]}));
 assert.equal(await page.locator('#b .data-table [data-row="0"]').first().textContent(),'90,00');
 assert.equal(await page.locator('#a .heat tbody tr').count(),3,'Other mounted instance keeps its data');
 assert.equal(await page.locator('#b [data-notes],#b [data-client],#b [data-apps],#b form button[type=submit]').count(),0,'Readonly training history may open, but has no save action or admin controls');
 assert.deepEqual(await page.locator('.host-journal').evaluate(e=>({font:getComputedStyle(e).fontFamily,color:getComputedStyle(e).color,bodyMargin:getComputedStyle(document.body).margin})),outside,'Scoped CSS preserves the existing journal');
 const out=process.env.DASHBOARD_EVIDENCE;if(out)mkdirSync(out,{recursive:true});
 for(const width of [360,430,768,1440]){
  await page.setViewportSize({width,height:1000});await page.evaluate(()=>{scrollTo(0,0);return document.fonts.ready;});
  assert.equal(await page.evaluate(()=>document.fonts.check('14px Manrope')),true);
  if(out)await page.screenshot({path:path.join(out,'shared-'+width+'.png'),fullPage:true});
 }
 await page.evaluate(()=>{window.a.destroy();window.b.destroy();window.c.destroy();});
 assert.equal(await page.locator('#a > *,#b > *,#c > *').count(),0);
 assert.equal(await page.evaluate(()=>window.observers.every(o=>o.wasDisconnected)),true);
 await page.setViewportSize({width:430,height:900});
 await page.evaluate(()=>{window.a=window.mountView(document.querySelector('#a'),{features:['daily'],storageKey:'private-remount',initialDays:3,data:{days:[{date:'2026-12-10',weight:65}]}});window.a.setRange('2026-12-10','2026-12-10');});
 assert.equal(await page.locator('#a .averages th').nth(1).textContent(),'65,00');
 await page.evaluate(()=>{window.a.destroy();window.a=window.mountView(document.querySelector('#a'),{storageKey:'unknown-scores',initialDays:3,features:['quality'],data:window.inputData});});
 assert.equal(await page.locator('#a [data-total]').textContent(),'—');assert.equal(await page.locator('#a [data-plus]').textContent(),'—');assert.equal(await page.locator('#a .points').first().textContent(),'—');assert.equal(await page.locator('#a .summary tbody tr').first().locator('td').nth(2).textContent(),'');
 const longCategoryWidth=await page.locator('#a .summary col').first().evaluate(e=>parseFloat(e.style.width));await page.evaluate(()=>window.a.update({...window.inputData,categories:window.inputData.categories.map(c=>({...c,label:'Фрукты'}))}));assert.ok(await page.locator('#a .summary col').first().evaluate(e=>parseFloat(e.style.width))<longCategoryWidth,'Category column shrinks when labels become shorter');
 await page.evaluate(()=>window.a.destroy());
 await page.evaluate(()=>{window.a=window.mountView(document.querySelector('#a'),{storageKey:'expanded-heat',initialDays:50,features:['heat'],data:window.inputData});});
 await page.locator('#a [data-more-heat]').click();assert.equal(await page.locator('#a .heat tbody tr').count(),70);
 await page.evaluate(()=>window.a.update(window.inputData));assert.equal(await page.locator('#a .heat tbody tr').count(),70,'Data refresh preserves the expanded heat rows');
 await page.evaluate(()=>window.a.destroy());
 assert.equal(requests.some(r=>r.path.includes('/api/')||r.method!=='GET'),false,'Renderer never calls data APIs or sends writes');
 assert.deepEqual(errors,[]);
 await page.evaluate(()=>{const c=(mode,color)=>({enabled:true,mode,color,smooth:'#abcdef'});localStorage.setItem('legacy-chart:chart',JSON.stringify({weight:c('bars','#123456'),kcal:c('line','#654321'),deficit:c('bars','#aa1122')}));window.a=window.mountView(document.querySelector('#a'),{storageKey:'legacy-chart',features:['chart'],data:{days:[{date:'2026-12-09',weight:80,kcal:2000}]}});});
 const migrated=await page.evaluate(()=>JSON.parse(localStorage.getItem('legacy-chart:chart')));assert.equal(migrated.weight.mode,'line');assert.equal(migrated.kcal.mode,'bars');assert.equal(migrated.deficit.enabled,false);assert.equal(migrated.weight.smooth,migrated.weight.color,'Compact preset starts with one color per metric');
 const weightChoice=view=>page.locator('#a [data-weight-view='+view+']');
 await weightChoice('points').uncheck();await weightChoice('sma').uncheck();
 assert.doesNotMatch(await page.locator('#a canvas').getAttribute('aria-label'),/Вес/,'No weight series when all three choices are off');
 await weightChoice('rawLine').check();
 assert.equal(await page.locator('#a .chart-legend .series-key').filter({hasText:'Вес · линия'}).getAttribute('data-style'),'line');
 assert.doesNotMatch(await page.locator('#a canvas').getAttribute('aria-label'),/взвешивания|SMA 7/,'Raw line does not implicitly enable points or SMA');
 await weightChoice('points').check();
 assert.equal(await page.locator('#a .chart-legend .series-key').filter({hasText:'взвешивания'}).getAttribute('data-style'),'points');
 await weightChoice('sma').check();
 assert.equal(await page.locator('#a .chart-legend .series-key').filter({hasText:'Вес · SMA 7'}).getAttribute('data-style'),'line');
 await weightChoice('points').uncheck();
 await page.locator('#a [data-chart-settings]').click();await page.locator('#a [data-editor-weight=rawLine]').uncheck();await page.locator('#a [data-editor-weight=sma]').uncheck();await weightChoice('rawLine').check();assert.equal(await weightChoice('points').isChecked(),false);assert.equal(await weightChoice('sma').isChecked(),false,'Quick choice after disabling the advanced master enables only that choice');await weightChoice('sma').check();await page.locator('#a [data-chart-settings]').click();
 await page.locator('#a [data-chart-settings]').click();await page.locator('#a [data-metric-row=weight-rawLine] [data-color=rawColor]').evaluate(e=>{e.value='#abcdef';e.dispatchEvent(new Event('change',{bubbles:true}));});await page.locator('#a [data-metric-row=weight-sma] [data-color=smooth]').evaluate(e=>{e.value='#445566';e.dispatchEvent(new Event('change',{bubbles:true}));});
 await page.evaluate(()=>{window.a.destroy();window.a=window.mountView(document.querySelector('#a'),{storageKey:'legacy-chart',features:['chart'],data:{days:[{date:'2026-12-09',weight:80,kcal:2000}]}});});
 assert.equal(await weightChoice('points').isChecked(),false);assert.equal(await weightChoice('rawLine').isChecked(),true);assert.equal(await weightChoice('sma').isChecked(),true);assert.doesNotMatch(await page.locator('#a [data-diary-chart]').getAttribute('aria-label'),/Дефицит/,'Removed metrics stay out of chart');await page.locator('#a [data-chart-settings]').click();assert.equal(await page.locator('#a [data-color=rawColor]').inputValue(),'#abcdef');assert.equal(await page.locator('#a .series-key').filter({hasText:'Вес · линия'}).evaluate(e=>e.style.getPropertyValue('--series-color')),'#abcdef');assert.equal(await page.locator('#a .series-key').filter({hasText:'Вес · SMA 7'}).evaluate(e=>e.style.getPropertyValue('--series-color')),'#445566');assert.equal(await page.locator('#a [data-metric-row=weight-sma] [data-color=smooth]').inputValue(),'#445566','Advanced SMA color survives reopening after migration');await page.evaluate(()=>window.a.destroy());
 await page.evaluate(()=>{window.a=window.mountView(document.querySelector('#a'),{storageKey:'weight-values',features:['chart'],initialDays:8,data:{days:Array.from({length:8},(_,i)=>({date:'2026-12-'+String(i+1).padStart(2,'0'),weight:80+i}))}});});
 await page.locator('#a [data-chart-quick] input[data-chart-key=steps]').uncheck();await page.locator('#a [data-chart-quick] input[data-chart-key=presence]').uncheck();
 await weightChoice('points').uncheck();await weightChoice('sma').uncheck();await weightChoice('rawLine').check();
 const lastWeightHover=()=>page.locator('#a canvas').evaluate(canvas=>{const box=canvas.getBoundingClientRect(),x=66+(box.width-80)*7.5/8,values=new Set();for(let y=24;y<box.height-50;y++){canvas.dispatchEvent(new PointerEvent('pointermove',{clientX:box.left+x,clientY:box.top+y}));if(canvas.dataset.hover)values.add(canvas.dataset.hover);}canvas.dispatchEvent(new PointerEvent('pointerleave'));return [...values];});
 assert.ok((await lastWeightHover()).some(text=>/Вес · линия · 87,00/.test(text)),'Actual weight line plots the recorded87, not the SMA84');
 await weightChoice('rawLine').uncheck();await weightChoice('sma').check();
 assert.ok((await lastWeightHover()).some(text=>/Вес · SMA 7 · 84,00/.test(text)),'SMA7 plots the average of the last seven weighings81 through87');
 await weightChoice('sma').uncheck();await weightChoice('points').check();
 assert.ok((await lastWeightHover()).some(text=>/Вес · взвешивания · 87,00/.test(text)),'Actual weighing points retain the recorded87');
 await page.evaluate(()=>window.a.destroy());
 await page.evaluate(()=>{window.a=window.mountView(document.querySelector('#a'),{storageKey:'period-export',features:['daily','chart'],initialDays:15,data:{days:Array.from({length:15},(_,i)=>({date:'2026-12-'+String(i+1).padStart(2,'0'),weight:80+i,steps:100+i*100,note:'DO NOT SHARE',source:'PRIVATE SOURCE',trainingFact:i===14?1:0,strengthDisplay:i===14?[{id:'s1',label:'Силовая',details:'Жим',source:'strength',kcal:100}]:[],diaryDisplay:[],diaryTrainingName:i===14?'Плавание':'',diaryTraining:i===14?200:null,training:i===14?300:null}))}});window.a.setRange('2026-12-15','2026-12-15');});
 const exported=await page.evaluate(()=>window.a.exportClientData());assert.equal(exported.startDate,'2026-12-15');assert.equal(exported.days.length,1);assert.equal(exported.days[0].weightSma,91);assert.equal(exported.days[0].weightDelta,7);assert.equal(exported.days[0].weeklySteps,1450);assert.equal(exported.days[0].weeklyCount,2);assert.equal(exported.days[0].workouts.length,2);assert.ok(!JSON.stringify(exported).includes('DO NOT SHARE'));assert.ok(!JSON.stringify(exported).includes('PRIVATE SOURCE'));await page.evaluate(()=>window.a.destroy());
 console.log('PASS shared view: file origin, isolated mounts, null scores, balance/deficit, update/range/destroy, CSS and readonly');
}finally{await browser.close();await new Promise(r=>server.close(r));}

