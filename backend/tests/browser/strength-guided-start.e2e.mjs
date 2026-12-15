import assert from 'node:assert/strict';
import {mkdir,readFile} from 'node:fs/promises';
import path from 'node:path';

const {chromium}=await import(process.env.PLAYWRIGHT_MODULE_URL||'playwright');
const evidence=process.env.QA_OUT;
if(evidence)await mkdir(evidence,{recursive:true});
const root=new URL('../../app/static/',import.meta.url);
const html=await readFile(new URL('apps/strength.html',root),'utf8');
const origin='http://127.0.0.1:8897';
const today='2026-12-15', yesterday='2026-12-14';
const tomorrow='2026-12-16';
const opened=Date.parse(today+'T10:00:00Z');
const user={user_id:'guided-fixture',email:'guided@example.test'};
const templates=['Верх','Ноги','Старая версия','Без истории'].map((title,i)=>({workout_type:i+1,title,active:true,sort_order:i+1}));
const catalogue={1:['bench','pull'],2:['squat','press'],3:['first','second'],4:['fresh-second','fresh-first']};
const exercise=id=>({exercise_id:id,exercise_name:id,active:true,source:'base',energy_category:'light',
  energy_unit:'reps',training:{rep_range:[10,12]}});
const draft=(session_id,session_number,date='',plan=12)=>({
  session_id,session_number,date,plan,workout_type:1,exercises:catalogue[1],
});
const scenarios=[
  {label:'incomplete',width:320, expected:null, active:'incomplete', legacy:true},
  {label:'reuse',width:1440, expected:'valid', drafts:[draft('valid',7)]},
  {label:'an unfinished opening from yesterday uses today in the same tab',width:390, expected:'overnight', overnight:true, drafts:[
    {...draft('overnight',null),queued_plan:true,created_at:today+'T10:00:00Z'},
  ]},
  {label:'first plan after the last fact',width:844, expected:'next-plan', active:'old-active', drafts:[
    draft('old-active',3,today),draft('different-date',7,tomorrow),draft('earlier-blank',8,today,''),
    {...draft('next-plan',9,'',''),weight:42},draft('later-plan',10,today),draft('latest-plan',12),
  ]},
  {label:'confirming a future date preserves the opened plan',width:430, expected:'today-plan', date:tomorrow, drafts:[
    {...draft('today-plan',7,today,12),queued_plan:true},draft('next-day-plan',8,tomorrow,15),
  ]},
  {label:'unnumbered plan with an extra exercise',width:350, expected:'fresh-undated', drafts:[
    {...draft('fresh-undated',null),created_at:today+'T11:00:00Z',exercises:[...catalogue[1],'press']},
  ]},
  {label:'old blank drafts do not start a workout',width:350, expected:null, drafts:[
    draft('older-blank',7,today,''),draft('latest-blank',8,today,''),
  ]},
  {label:'use an earlier queued workout instead of making a second one',width:390,expected:'prepared-yesterday',drafts:[
    {...draft('prepared-yesterday',7,yesterday,14),queued_plan:true,created_at:yesterday+'T11:00:00Z'},
    {...draft('prepared-today',8,today,15),queued_plan:true,created_at:today+'T10:00:00Z'},
  ]},
  {label:'prepared workouts keep their composition and order',width:390,manager:true,expected:'first-queued',drafts:[
    draft('old-manual',7,today),
    {...draft('second-queued',null),queued_plan:true,created_at:today+'T10:00:00Z'},
    {...draft('first-queued',null,'',14),queued_plan:true,created_at:today+'T09:30:00Z',exercises:['bench'],removed_exercise_ids:['pull']},
  ]},
  {label:'switch',width:350, expected:null, active:'other'},
  {label:'play loads the other template for subsequent journal use',width:390,type:2,expected:'ready-second',drafts:[
    {...draft('ready-second',12),workout_type:2,exercises:catalogue[2],queued_plan:true,created_at:today+'T10:00:00Z'},
  ]},
  {label:'legacy server and catalogue unavailable',width:350,type:3,expected:null},
  {label:'catalogue unavailable before first workout',width:350,type:4,expected:null},
];
const browser=await chromium.launch();
try{
  for(const scenario of scenarios){
    const rows=[
      draft('historical',1,'',8),
      {...draft('historical-undated',null,'',8),created_at:yesterday+'T11:00:00Z'},
      {session_id:'incomplete',workout_type:1,session_number:2,date:scenario.legacy?today:'',exercises:['bench']},
      {session_id:'other',workout_type:2,session_number:11,date:today,exercises:['squat','press']},
      {session_id:'partial',workout_type:1,session_number:4,date:today,created_at:today+'T09:00:00Z',exercises:['bench','pull'],fact:true},
      {session_id:'old-third',workout_type:3,session_number:5,date:'',date_unknown:true,exercises:['first','second']},
      {session_id:'example',workout_type:1,session_number:99,date:today,exercises:['bench'],
        fact:true,source:'model_example_at_owner_request'},
      ...(scenario.drafts||[]),
    ];
    const mobile=scenario.width<900;
    const page=await browser.newPage({viewport:{width:scenario.width,height:900},timezoneId:'Europe/Moscow',deviceScaleFactor:2,
      isMobile:mobile,hasTouch:mobile});
    const writes=[],errors=[];
    let energyReads=0;
    page.on('pageerror',error=>errors.push(error.message));
    await page.clock.setFixedTime(new Date(today+'T12:00:00Z'));
    await page.route(origin+'/**',async route=>{
      const url=new URL(route.request().url());
      if(url.pathname==='/training')return route.fulfill({contentType:'text/html; charset=utf-8',body:
        '<meta name="viewport" content="width=device-width,initial-scale=1"><script>window.EdabalansIdentity={source:"native",email:"guided@example.test"};</script>'+html});
      if(url.pathname==='/api/apps/strength'){
        const request=route.request();
        if(request.method()==='POST'){
          const body=request.postDataJSON();
          writes.push(body);
          return route.fulfill({json:{ok:true,version:writes.length+1,session:body.session}});
        }
        const action=url.searchParams.get('action');
        if(action==='openUser')return route.fulfill({json:{ok:true,user:{...user,can_coach:!!scenario.manager}}});
        if(action==='getWorkoutEnergy'){energyReads++;return route.fulfill({json:{ok:true}});}
        const type=Number(url.searchParams.get('type'))||1;
        if(scenario.type===type&&type>=3)return route.fulfill({status:503,json:{ok:false,error:'Тестовый сбой каталога'}});
        const workout={selected_type:type,version:1,workout_types:templates,
          ...(url.searchParams.has('initial')&&scenario.type!==3?{template_catalog_ids:catalogue}:{}),
          exercise_catalog:Object.values(catalogue).flat().map(id=>({...exercise(id),active:catalogue[type].includes(id)})),
          sessions:rows.map(({exercises,fact,plan,weight,...day})=>({source:'app',...day,guided_opened_at:day.session_id===scenario.active?opened:null})),
          session_exercises:rows.flatMap(day=>day.exercises.map((id,i)=>({...exercise(id),session_id:day.session_id,sort_order:i+1}))),
          sets:rows.flatMap(day=>day.exercises.map(id=>({session_id:day.session_id,exercise_id:id,set_number:1,
            plan_weight:day.weight??(day.plan===''?'':30),plan_reps:day.plan??8,fact_weight:day.fact&&id==='bench'?32:'',
            fact_reps:day.fact&&id==='bench'?(day.session_id==='example'?25:9):''})))};
        return route.fulfill({json:{ok:true,user,workout}});
      }
      if(!url.pathname.startsWith('/assets/'))return route.fulfill({status:404});
      const relative=url.pathname.slice('/assets/'.length);
      try{
        const body=await readFile(new URL(relative,root));
        const type={js:'application/javascript',mjs:'application/javascript',css:'text/css',svg:'image/svg+xml',woff2:'font/woff2'}[relative.split('.').at(-1)];
        return route.fulfill({body,contentType:type||'application/octet-stream'});
      }catch{return route.fulfill({status:404});}
    });
    await page.goto(origin+'/training');
    const toolbar=page.locator('.st-session-toolbar');
    await toolbar.waitFor();
    assert.equal(await page.locator('[data-journal-mode-choice="exercise"]').count(),scenario.manager?1:0);
    if(scenario.manager)assert(await page.locator('.st-journal-account [data-journal-mode-choice="exercise"]').isVisible());
    assert.equal(await page.locator('#strength-app').getAttribute('data-journal-header'),mobile?'mobile':'desktop');
    assert.equal(await toolbar.locator(':scope > .st-history-controls').isVisible(),!mobile);
    assert.equal(await toolbar.locator('.st-template-edit').isVisible(),!mobile);
    if(mobile){
      assert.deepEqual(await page.locator('.st-date-viewport').evaluate(node=>{
        const style=getComputedStyle(node);
        return [style.borderTopLeftRadius,style.borderTopRightRadius,style.borderBottomLeftRadius,style.borderBottomRightRadius];
      }),['0px','8px','0px','8px']);
      const tools=await toolbar.evaluate(node=>{
        const bounds=selector=>node.querySelector(selector).getBoundingClientRect();
        const plus=node.querySelector('.st-guided-empty'),play=node.querySelector('.st-guided-entry');
        return {template:bounds('.st-template-select > summary').right,plus:plus.getBoundingClientRect().left,
          play:play.getBoundingClientRect().right,toolbar:node.getBoundingClientRect().right,
          plusColor:getComputedStyle(plus).backgroundColor,playColor:getComputedStyle(play).backgroundColor,
          squares:['.st-help','.ed-app-account-link','.st-journal-mode-mobile > summary','.st-guided-empty','.st-guided-entry']
            .map(selector=>[bounds(selector).width,bounds(selector).height]),
          numberLabelsFit:[...node.parentElement.querySelectorAll('.st-workout-number-label')].every(label=>label.scrollWidth<=label.clientWidth+1),
          icon:plus.querySelector('svg').getBoundingClientRect().width};
      });
      assert(tools.plus>=tools.template-1&&tools.plus<=tools.template+8,JSON.stringify(tools));
      assert(tools.play<=tools.toolbar+1&&tools.play>=tools.toolbar-8,JSON.stringify(tools));
      assert.equal(tools.plusColor,'rgb(255, 240, 230)');
      assert.equal(tools.playColor,scenario.label==='switch'?'rgb(37, 131, 75)':'rgb(49, 166, 94)');
      assert.deepEqual(tools.squares,Array.from({length:5},()=>[40,40]));
      assert(tools.numberLabelsFit);
      assert(tools.icon>=18);
    }
    const type=scenario.type||1;
    const savedDraft=scenario.drafts?.find(day=>day.session_id===scenario.expected);
    const exercises=savedDraft?.exercises||catalogue[type];
    const template=page.locator('[data-guided-type="'+type+'"]');
    if(scenario.label==='switch'){
      await page.getByRole('button',{name:'Продолжить тренировку',exact:true}).click();
    }else{
      await page.getByRole('button',{name:'Начать',exact:true}).click();
    }
    await template.waitFor();
    if(scenario.legacy||type===4)await page.route('**/assets/strength-progression-model.mjs*',route=>route.abort());
    if(type===3)await page.route('**/assets/strength-progression-model.mjs*',()=>{});
    await template.click();
    const preview=page.locator('[data-guided-preview]');
    await preview.waitFor();
    assert.equal(writes.length,0);
    assert.equal(await page.locator('.st-date-modal').count(),0);
    if(scenario.legacy){
      await preview.getByRole('button',{name:'Закрыть',exact:true}).click();
      await preview.waitFor({state:'detached'});
      assert.equal(writes.length,0);
      await page.getByRole('button',{name:'Начать новую тренировку',exact:true}).click();
      await template.click();
      await preview.locator('input[data-field="factReps"]').first().click();
      await page.locator('.st-date-modal').getByRole('button',{name:'Закрыть',exact:true}).click();
      await preview.waitFor();
      await page.locator('.st-date-modal').waitFor({state:'detached'});
      assert.equal(writes.length,0);
    }
    const previewPlan=await preview.locator('input[data-field="planReps"]').evaluateAll(fields=>fields.map(field=>field.value));
    const firstFact=preview.locator('input[data-field="factReps"]').first();
    if(scenario.legacy){
      await firstFact.focus();
      assert.equal(await page.locator('.st-date-modal').count(),0);
      await firstFact.press('1');
    }else{
      await firstFact.click();
    }
    assert.equal(await page.locator('.st-date-days [aria-pressed=true]').getAttribute('data-workout-date'),today);
    if(scenario.legacy){
      const calendarDay=page.locator('.st-date-days [aria-current="date"]');
      const planned=calendarDay.locator('.st-calendar-marker[data-calendar-status="planned"]');
      const done=calendarDay.locator('.st-calendar-marker[data-calendar-status="done"]');
      assert((await planned.first().getAttribute('title')).includes('Запланирована'));
      assert((await done.first().getAttribute('title')).includes('Выполнена'));
      assert.equal(await planned.first().evaluate(node=>getComputedStyle(node).backgroundColor),'rgba(0, 0, 0, 0)');
      assert.notEqual(await done.first().evaluate(node=>getComputedStyle(node).backgroundColor),'rgba(0, 0, 0, 0)');
    }
    assert(await page.locator('.st-date-days [data-workout-date="'+yesterday+'"]').isDisabled());
    await page.locator('#st-session-date-text').fill('14.12.2026');
    await page.locator('#st-session-date-text').press('Enter');
    await page.getByRole('alert').filter({hasText:'Выберите сегодня или более позднюю дату.'}).waitFor();
    assert.equal(writes.length,0);
    const saved=page.waitForResponse(response=>response.request().method()==='POST',{timeout:6000});
    if(scenario.legacy){
      await page.evaluate(date=>{
        ST.chooseWorkoutDate(date);
        ST.chooseWorkoutDate(date);
      },today);
    }else if(scenario.date){
      await page.locator('.st-date-days [data-workout-date="'+scenario.date+'"]').click();
    }else{
      await page.getByRole('button',{name:'Выбрать сегодня',exact:true}).click();
    }
    assert((await saved).ok());
    await page.locator('.st-guided-workout').waitFor();
    assert.equal(await page.locator('.st-guided-workout .st-overview-template-caption').textContent(),templates[type-1].title);
    assert.equal(await page.locator('.st-guided-workout article').count(),exercises.length);
    assert.deepEqual(await page.locator('.st-guided-workout input[data-field="planReps"]').evaluateAll(
      fields=>fields.map(field=>field.value)),previewPlan);
    const start=writes[0];
    assert.equal(start.workout_type,type);
    assert.equal(start.session.date,scenario.date||today);
    assert.deepEqual(start.session.exercises.map(item=>item.exercise_id),exercises);
    if(scenario.expected){
      assert.equal(start.session.session_id,scenario.expected);
      if(savedDraft.plan)assert(start.session.exercises.every(item=>item.sets[0].plan_reps===savedDraft.plan));
      if(savedDraft.weight)assert(start.session.exercises.every(item=>item.sets[0].plan_weight===savedDraft.weight));
    }
    else assert(!rows.some(day=>day.session_id===start.session.session_id));
    if(scenario.legacy||type===3)assert(start.session.exercises.every(item=>item.sets.some(set=>set.plan_reps>0)));
    if(scenario.legacy)assert.deepEqual(start.session.exercises.map(item=>item.sets[0].plan_reps),[9,8]);
    if(type===3)assert.deepEqual(start.session.exercises.map(item=>item.sets[0].plan_reps),[8,8]);
    if(type===4)assert(start.session.exercises.every(item=>item.sets.every(set=>set.plan_reps===10&&!set.fact_reps)));
    if(scenario.label==='switch'){
      await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
      const prior=writes.find(item=>item.session.session_id==='other');
      assert.equal(prior.session.guided_opened_at,null);
      assert.equal(prior.session.date,today);
      assert.deepEqual(prior.session.exercises.map(item=>item.exercise_id),['squat','press']);
    }
    assert.equal(writes.filter(item=>item.session.guided_opened_at!=null).length,1);
    if(type===2){
      await page.getByRole('button',{name:'Свернуть тренировку',exact:true}).click();
      await page.waitForFunction(()=>!document.querySelector('.st-guided-empty')?.disabled);
      await toolbar.locator('.st-journal-mode-mobile summary').click();
      await toolbar.locator('.st-journal-mode-mobile [data-journal-mode-choice="training"]').click();
      await page.locator('.st-history-row > article').first().waitFor({state:'attached'});
    }
    if(scenario.overnight){
      await page.getByRole('button',{name:'Свернуть тренировку',exact:true}).click();
      await page.clock.setFixedTime(new Date(tomorrow+'T12:00:00Z'));
      await page.getByRole('button',{name:'Продолжить тренировку',exact:true}).click();
      await template.click();
      await preview.locator('input[data-field="factReps"]').first().click();
      assert.equal(await page.locator('.st-date-days [aria-pressed=true]').getAttribute('data-workout-date'),tomorrow);
      const restarted=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.date===tomorrow);
      await page.getByRole('button',{name:'Выбрать сегодня',exact:true}).click();
      assert.equal((await restarted).request().postDataJSON().session.session_id,start.session.session_id);
      await page.getByRole('button',{name:'Завершить',exact:true}).click();
      const cancellation=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.guided_opened_at===null);
      await page.getByRole('button',{name:'Отменить тренировку',exact:true}).click();
      const cancelled=(await cancellation).request().postDataJSON().session;
      assert.equal(cancelled.session_id,start.session.session_id);
      assert.equal(cancelled.date,'');
      assert.equal(cancelled.session_number,null);
    }
    if(scenario.expected==='prepared-yesterday'){
      await page.getByRole('button',{name:'Свернуть тренировку',exact:true}).click();
      await page.getByRole('button',{name:'Продолжить тренировку',exact:true}).click();
      await page.locator('.st-guided-workout').waitFor();
      assert.equal(writes.length,1);
      await page.getByRole('button',{name:'Завершить',exact:true}).click();
      const cancellation=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.guided_opened_at===null);
      await page.getByRole('button',{name:'Отменить тренировку',exact:true}).click();
      const cancelled=(await cancellation).request().postDataJSON().session;
      assert.equal(cancelled.session_id,'prepared-yesterday');
      assert.equal(cancelled.date,yesterday);
      assert.deepEqual(cancelled.exercises,start.session.exercises);
    }
    if(scenario.manager){
      assert.deepEqual(start.session.removed_exercise_ids,['pull']);
      const currentEnergyReads=energyReads;
      const factSaved=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.exercises.some(item=>item.sets.some(set=>Number(set.fact_reps)===11)));
      const reps=page.locator('.st-guided-workout input[data-field="factReps"]').first();
      await reps.fill('11');
      await reps.press('Tab');
      await factSaved;
      await page.waitForFunction(()=>document.querySelector('.st-workout-overview #st-save-state')?.textContent.includes('Сохранено'));
      assert.equal(energyReads,currentEnergyReads,'saving a set uses the rules already loaded');
      await page.getByRole('button',{name:'Завершить',exact:true}).click();
      await page.getByRole('button',{name:'Отменить тренировку',exact:true}).click();
      await page.getByText('Введённые результаты и фактическое время будут удалены.',{exact:false}).waitFor();
      const savedCancellation=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.guided_opened_at===null);
      await page.getByRole('button',{name:'Отменить тренировку',exact:true}).click();
      await savedCancellation;
      assert.equal(writes.at(-1).session.session_id,start.session.session_id);
      assert.equal(writes.at(-1).session.date,'');
      assert.equal(writes.at(-1).session.guided_opened_at,null);
      assert.deepEqual(writes.at(-1).session.exercises,start.session.exercises);
      await toolbar.locator('.st-journal-mode-mobile summary').click();
      await toolbar.locator('.st-journal-mode-mobile').getByRole('button',{name:'Отменить действие',exact:true}).click();
      assert(await page.getByRole('button',{name:'Продолжить тренировку',exact:true}).isVisible());
      await toolbar.locator('.st-journal-mode-mobile summary').click();
      await toolbar.locator('.st-journal-mode-mobile').getByRole('button',{name:'Повторить действие',exact:true}).click();
      assert(await page.getByRole('button',{name:'Начать новую тренировку',exact:true}).isVisible());
      const compact=page.locator('.st-journal-account [data-journal-mode-choice="exercise"]');
      await compact.click();
      assert.equal(await compact.getAttribute('aria-pressed'),'true');
      await compact.click();
      assert.equal(await compact.getAttribute('aria-pressed'),'false');
      const created=page.waitForResponse(response=>response.request().method()==='POST'&&response.request().postDataJSON().session.session_id!==start.session.session_id);
      await page.getByRole('button',{name:'Добавить пустую тренировку',exact:true}).click();
      const added=(await created).request().postDataJSON().session;
      assert.equal(added.queued_plan,true);
      await page.locator('.st-date-track [data-workout-id="'+added.session_id+'"]').waitFor({state:'attached'});
      await toolbar.locator('.st-journal-mode-mobile summary').click();
      await toolbar.locator('.st-journal-mode-mobile [data-journal-mode-choice="training"]').click();
      await page.locator('.st-date-track [data-workout-id="'+added.session_id+'"]').waitFor({state:'attached'});
    }
    if(evidence&&scenario.width===844){
      await page.getByRole('button',{name:'Свернуть тренировку',exact:true}).click();
      await page.screenshot({path:path.join(evidence,'wide-phone.png')});
    }
    if(scenario.legacy){
      const measureOverview=()=>page.locator('.st-guided-workout').evaluate(dialog=>{
        const height=selector=>dialog.querySelector(selector).getBoundingClientRect().height;
        const body=dialog.querySelector('.st-overview-body');
        return {header:height('.st-overview-header'),date:height('.st-journal-date-text'),
          box:height('.st-overview-exercise'),overflow:body.scrollWidth>body.clientWidth+1};
      });
      const normal=await measureOverview();
      const cdp=await page.context().newCDPSession(page);
      const body=await page.locator('.st-overview-content').boundingBox();
      const fingers=distance=>[0,1].map(id=>({id,x:scenario.width/2+(id?1:-1)*distance/2,y:body.y+72}));
      await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:fingers(100)});
      for(const distance of [115,130,150])await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:fingers(distance)});
      await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
      await page.waitForFunction(()=>document.querySelector('.st-scale-button').value==='150');
      await cdp.detach();
      const enlarged=await measureOverview();
      assert.equal(enlarged.header,normal.header);
      assert(Math.abs(enlarged.date-normal.date*1.5)<2&&enlarged.box>normal.box,JSON.stringify({normal,enlarged}));
      assert.equal(enlarged.overflow,false);
      assert(await page.locator('.st-guided-workout .st-grid-set input').evaluateAll(fields=>{
        const measure=document.createElement('canvas').getContext('2d');
        return fields.every(field=>{
          const style=getComputedStyle(field);
          measure.font=style.font;
          return measure.measureText(field.value).width<=field.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)+1;
        });
      }),'saved values fit their fields at 150%');
      if(evidence)await page.screenshot({path:path.join(evidence,'workout-zoom-150-mobile.png')});
      await page.evaluate(()=>ST.setScale(100));
      await page.getByRole('button',{name:'Свернуть тренировку',exact:true}).click();
      const settings=toolbar.locator('.st-journal-mode-mobile > summary');
      await settings.click();
      assert.equal(await page.getByRole('button',{name:'Отменить действие',exact:true}).count(),1);
      assert.equal(await page.getByRole('button',{name:'Повторить действие',exact:true}).count(),1);
      if(evidence)await page.screenshot({path:path.join(evidence,'mobile-settings.png')});
      if(evidence){
        const menu=toolbar.locator('.st-journal-mode-options');
        await menu.screenshot({path:path.join(evidence,'journal-view.png')});
        const geometry=await menu.evaluate(node=>{
          const rect=node.getBoundingClientRect();
          const box=element=>{const r=element.getBoundingClientRect();return [r.x-rect.x,r.y-rect.y,r.width,r.height].map(Math.round);};
          return {width:Math.round(rect.width),height:Math.round(rect.height),choices:[...node.querySelectorAll('[data-journal-mode-choice]')].map(box),
            stats:box(node.querySelector('.st-journal-settings-actions>button')),history:box(node.querySelector('.st-journal-history-actions'))};
        });
        console.log('Journal tutorial geometry',JSON.stringify(geometry));
      }
      await toolbar.locator('.st-template-select > summary').click();
      await toolbar.getByRole('button',{name:'Изменить',exact:true}).waitFor();
      if(evidence)await page.screenshot({path:path.join(evidence,'mobile-templates.png')});
    }
    assert.deepEqual(errors,[]);
    await page.close();
  }
  console.log('Guided start rejects past dates, skips incomplete records, reuses complete drafts and falls back when templates or formulas are unavailable.');
}finally{await browser.close();}
