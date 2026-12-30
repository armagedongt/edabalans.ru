import {readFile} from 'node:fs/promises';
import assert from 'node:assert/strict';

const {chromium}=await import(process.env.PLAYWRIGHT_MODULE_URL||'playwright');
const assets=new URL('../../app/static/',import.meta.url);
const html=await readFile(new URL('apps/strength.html',assets),'utf8');
const origin='http://127.0.0.1:8823';
const workoutTypes=[{workout_type:1,title:'Верх',active:true},{workout_type:2,title:'Низ',active:true}];
const exercise={exercise_id:'bench-press',exercise_name:'Жим штанги',source:'base',active:true,sort_order:1,energy_category:'medium',energy_unit:'reps'};
const otherExercise={exercise_id:'reverse-fly',exercise_name:'Разведение рук',source:'base',sort_order:2};
const user={user_id:'fixture',email:'future@example.test',can_coach:true,can_calculate_progression:true};
const clientId='11111111-2222-4333-8444-555555555555';
let version=1,writes=[],mixedStats=false,energyAvailable=true,saveFailure=null;
const energyRules={categories:{medium:{seconds:3,rest:120,met_points:1}},setup:5,transition:120,preparation:60,finish:60,
  warmup_rest:60,warmup_weight:.5,warmup_work_rpe:8,slowdown:{},met_base:5,recovery_percent:10,rounding_kcal:5};
let sessions=[
  {session_id:'not-in-current-template',workout_type:1,session_number:73,date:'2026-12-01',source:'app',weight:15},
  {session_id:'dated-empty',workout_type:2,session_number:74,date:'2026-12-02',source:'app',weight:''},
  {session_id:'done',workout_type:2,session_number:75,date:'2026-12-03',source:'app',weight:60},
  {session_id:'first',workout_type:2,session_number:null,date:'',source:'app',created_at:'2026-12-04T10:00:00Z',weight:0},
  {session_id:'second',workout_type:2,session_number:null,date:'',source:'app',created_at:'2026-12-04T11:00:00Z',weight:20},
];
function workout(type,catalogOnly=false) {
  const rows=catalogOnly?[]:sessions;
  const exerciseFor=row=>row.session_id==='not-in-current-template'?otherExercise:exercise;
  return {version,selected_type:type,workout_types:workoutTypes,exercise_catalog:[exercise,{...otherExercise,active:type===1}],sessions:rows,
    session_exercises:rows.map(row=>({session_id:row.session_id,...exerciseFor(row)})),
    sets:rows.flatMap(row=>[{session_id:row.session_id,exercise_id:exerciseFor(row).exercise_id,
      set_number:1,role:'work',plan_weight:row.weight,plan_reps:row.session_id==='dated-empty'?'':8,
      ...(row.session_id==='done'?{fact_weight:60,fact_reps:8,rpe:9}:{})},...(mixedStats&&row.session_id==='done'?
      [{role:'warmup',fact_reps:8,rpe:9},{role:'work',fact_reps:8,rpe:7},{role:'work',fact_reps:8,rpe:''},{role:'work',plan_reps:8,rpe:9},
        {role:'work',fact_reps:10,fact_weight:53,rpe:''},{role:'work',fact_reps:12,fact_weight:46,rpe:''},
        {role:'warmup',fact_reps:12,fact_weight:70,rpe:10}].map((set,index)=>({
        session_id:row.session_id,exercise_id:exerciseFor(row).exercise_id,set_number:index+2,fact_weight:10,...set
      })):[])])};
}
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:1440,height:950}});
  const errors=[], accountScopes=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.clock.setFixedTime(new Date('2026-12-05T12:00:00Z'));
  await page.route(origin+'/**',async route=>{
    const url=new URL(route.request().url()),request=route.request();
    if(url.pathname==='/training'){
      const selected=url.searchParams.has('app_user')||url.searchParams.has('account_user');
      const context={...(url.searchParams.has('app_user')?{mode:'admin',targetUserId:clientId,nativeManager:true}:{}),
        accountUrl:origin+'/lk'+(selected?'?account_user='+clientId:'')};
      return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><script>window.EdabalansIdentity={source:"native",email:"future@example.test"};window.EdabalansAppContext='+JSON.stringify(context)+';</script>'+html+
        '<script type="module">import {mountPublicAppNavigation} from "/assets/app-client-picker.mjs";mountPublicAppNavigation(document.querySelector("#strength-app"),"strength",window.EdabalansAppContext,location.origin);</script>'});
    }
    if(url.pathname==='/api/account-auth/account'){
      accountScopes.push(request.headers()['x-edabalans-account-user']);
      return route.fulfill({json:{applications:[
      {code:'strength',title:'Дневник силовых тренировок',app:'strength',owned:true},
      {code:'dqs',title:'Система оценки качества питания',app:null,owned:false},
      {code:'recipes',title:'Калькулятор и каталог рецептов',app:'recipes',owned:true},
      {code:'metabolism',title:'Калькулятор метаболизма',app:null,owned:true,summary:'Откроется после программы.'}
      ]}});
    }
    if(url.pathname==='/api/apps/strength'){
      if(request.method()==='GET'&&url.searchParams.get('action')==='getWorkoutEnergy')return energyAvailable?route.fulfill({json:{ok:true,version:1,rules:energyRules,basal_profile:{gender:'Мужчина',weight:75,height:180,age:40,fat_percent:20}}}):route.fulfill({status:503,json:{detail:'Rules unavailable'}});
      if(request.method()==='GET')return route.fulfill({json:{ok:true,user,workout:workout(Number(url.searchParams.get('type'))||1,url.searchParams.has('catalog_only'))}});
      const body=request.postDataJSON();
      writes.push(body);
      if(['saveSession','saveWorkoutTypes','saveExerciseEnergy'].includes(body.action)&&saveFailure){
        if(saveFailure==='network')return route.abort('failed');
        if(saveFailure==='timeout')return;
        if(saveFailure==='unavailable')return route.fulfill({status:503,json:{detail:'unavailable'}});
        if(saveFailure==='auth')return route.fulfill({status:401,json:{detail:'authentication required'}});
        if(saveFailure==='missing-endpoint')return route.fulfill({status:404,json:{detail:'Not Found'}});
        return route.fulfill({json:{ok:false,error:saveFailure}});
      }
      version++;
      if(body.action==='saveWorkoutTypes')return route.fulfill({json:{ok:true,version}});
      if(body.action==='saveExerciseEnergy')return route.fulfill({json:{ok:true,version,energy_category:body.energy_category,energy_unit:body.energy_unit}});
      if(body.action==='moveStrengthExercise'){
        const moved=workout(body.workout_type);
        for(const row of [...moved.session_exercises,...moved.sets]){
          if(row.session_id===body.source_session_id&&row.exercise_id===body.exercise_id)row.session_id=body.target_session_id;
        }
        return route.fulfill({json:{ok:true,version,workout:moved}});
      }
      if(body.session.timer_started_at!=null||body.session.actual_duration_minutes!=null){
        const row=sessions.find(session=>session.session_id===body.session.session_id);
        for(const key of ['timer_started_at','timer_finished_at','actual_duration_minutes','duration_source'])row[key]=body.session[key];
        return route.fulfill({json:{ok:true,version,session:body.session}});
      }
      if(body.session.deleted){
        sessions=sessions.filter(session=>session.session_id!==body.session.session_id);
        return route.fulfill({json:{ok:true,version,session:body.session}});
      }
      if(body.restore_session_number){
        sessions.push({...body.session,workout_type:body.workout_type,weight:body.session.exercises[0].sets[0].plan_weight});
        return route.fulfill({json:{ok:true,version,session:body.session}});
      }
      if(!body.start_from_queue&&['second','dated-empty'].includes(body.session.session_id)){
        return route.fulfill({json:{ok:true,version,session:body.session}});
      }
      if(!body.start_from_queue){
        assert.equal(body.session.session_number,null);
        assert.equal(body.session.date,'');
        const session={...body.session,workout_type:body.workout_type,weight:'',source:'app',created_at:'2026-12-05T12:00:00Z'};
        sessions.push(session);
        return route.fulfill({json:{ok:true,version,session}});
      }
      assert.equal(body.workout_type,2);
      assert.equal(body.session.session_id,'second');
      assert.equal(body.session.date,'2026-12-05');
      const [hidden,empty,done,first,second,created]=sessions;
      const session={...second,session_number:76,date:body.session.date,weight:first.weight};
      sessions=[hidden,empty,done,session,{...second,session_id:'remaining'},created];
      return route.fulfill({json:{ok:true,version,session,workout:workout(2)}});
    }
    const asset=new URL(url.pathname.replace(/^\/(assets\/)?/,''),assets);
    try{
      const extension=asset.pathname.split('.').at(-1);
      return route.fulfill({contentType:({js:'text/javascript',mjs:'text/javascript',css:'text/css',svg:'image/svg+xml',woff2:'font/woff2'})[extension]||'application/octet-stream',body:await readFile(asset)});
    }catch{return route.abort();}
  });
  await page.addInitScript(()=>{
    window.strengthReports=[];
    window.EdabalansBrowserErrors={report(action,error,context){
      window.strengthReports.push({action,surface:context.surface,status:error?.status,timeout:error?.timeout===true,noResponse:error?.noResponse===true});
    }};
  });
  const reports=()=>page.evaluate(()=>window.strengthReports);
  await page.goto(origin+'/training?guided_start=0');
  const appSwitch=page.getByRole('button',{name:'Выбрать приложение',exact:true});
  await appSwitch.click();
  const apps=page.locator('.ed-app-switch-inline').filter({has:page.getByRole('navigation',{name:'Приложения',exact:true})});
  assert.equal(await apps.getByRole('link',{name:'Калькулятор и каталог рецептов'}).getAttribute('href'),'/recipes');
  assert.equal(await apps.getByRole('link',{name:'Система оценки качества питания'}).getAttribute('href'),'/lk?product=masterclass');
  assert.equal(await apps.getByRole('link',{name:'Калькулятор метаболизма'}).getAttribute('href'),'/lk?product=calories');
  assert.equal(accountScopes.at(-1),undefined);
  assert.equal(await apps.getByText('Нет доступа',{exact:true}).count(),0);
  await page.evaluate(()=>{
    const context=window.EdabalansAppContext;
    window.restoreAppSwitchGuard=context.canSwitchClient;
    context.canSwitchClient=()=>false;
  });
  await apps.getByRole('link',{name:'Калькулятор и каталог рецептов'}).click();
  await apps.getByText('Сначала сохраните текущие изменения или дождитесь сохранения.').waitFor();
  assert.equal(new URL(page.url()).pathname,'/training');
  await page.evaluate(()=>{window.EdabalansAppContext.canSwitchClient=window.restoreAppSwitchGuard;});
  const currentApp=apps.getByRole('link',{name:'Силовые тренировки',exact:true});
  assert.equal(await currentApp.getAttribute('aria-current'),'page');
  await page.keyboard.press('Escape');
  await apps.waitFor({state:'hidden'});
  await page.waitForFunction(()=>document.activeElement?.matches('.ed-product-switch-trigger'));

  for(const scope of ['account_user','app_user']){
    await page.goto(origin+'/training?guided_start=0&'+scope+'='+clientId);
    await appSwitch.click();
    assert.equal(await apps.getByRole('link',{name:'Калькулятор и каталог рецептов'}).getAttribute('href'),'/recipes?account_user='+clientId);
    assert.equal(await apps.getByRole('link',{name:'Система оценки качества питания'}).getAttribute('href'),'/lk?product=masterclass&account_user='+clientId);
    assert.equal(accountScopes.at(-1),clientId);
  }
  await page.goto(origin+'/training?guided_start=0');

  await page.getByRole('button',{name:'По шаблону',exact:true}).click();
  await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();
  await page.getByRole('button',{name:'Добавить в список',exact:true}).click();
  await page.getByRole('button',{name:'Вернуться к тренировкам',exact:true}).click();
  await page.locator('.st-template-select > summary').click();
  await page.getByRole('button',{name:'Низ',exact:true}).click();
  assert.equal(await page.locator('.st-date-cell [data-workout-id="not-in-current-template"]').count(),0);
  assert.equal(await page.locator('.st-date-cell [data-workout-id="done"] .st-workout-number-label').textContent(),'№2','numbering includes sessions outside the selected template');
  const emptyNumber=page.locator('.st-date-cell [data-workout-id="dated-empty"]');
  assert.equal(await emptyNumber.locator('.st-workout-number-label').textContent(),'———','a blank dated workout has no number');
  const emptyCard=page.locator('article[data-session-index="1"][data-exercise-id="bench-press"]');
  const emptyWeight=emptyCard.getByRole('textbox',{name:'План вес',exact:true});
  const emptyReps=emptyCard.getByRole('textbox',{name:'План повторения',exact:true});
  for(const [value,label] of [['0','№2'],['','———']]){
    await emptyWeight.fill(value);
    await emptyWeight.press('Tab');
    await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
    assert(await emptyReps.evaluate(field=>field===document.activeElement),'saving must preserve focus in the next field');
    const done=emptyCard.getByRole('button',{name:'Заполнить факт по плану',exact:true});
    await emptyReps.press('Tab');
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(resolve)));
    assert(await done.evaluate(button=>button===document.activeElement),'number refresh must preserve keyboard focus on the next button');
    await done.blur();
    await page.waitForFunction(number=>document.querySelector('.st-date-cell [data-workout-id="dated-empty"] .st-workout-number-label')?.textContent===number,label);
    assert.equal(await emptyNumber.locator('.st-workout-number-label').textContent(),label);
  }
  await page.locator('.st-template-select > summary').click();
  await page.getByRole('button',{name:'История упражнений',exact:true}).click();
  assert.equal(await emptyNumber.count(),0,'a blank dated workout is skipped in All');
  assert.equal(await page.locator('[data-row-exercise="reverse-fly"]').count(),0,'plan-only exercises are absent from performed history');
  await page.locator('.st-template-select > summary').click();
  await page.getByRole('button',{name:'Низ',exact:true}).click();
  const snapshots=()=>page.locator('article[data-exercise-id="bench-press"] [data-field="planWeight"]').evaluateAll(fields=>fields.map(field=>field.value));
  assert.deepEqual(await snapshots(),['','60','0','20']);
  const drafts=page.getByRole('button',{name:'Выбрать черновик',exact:true});
  assert.equal(await drafts.count(),2);
  assert.deepEqual(await drafts.locator('.st-workout-number-label').allTextContents(),['———','———']);
  await page.locator('.st-template-select > summary').click();
  await page.getByRole('button',{name:'Добавить тренировку: Низ',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('[aria-label="Выбрать черновик"]').length===3);
  assert(!writes.at(-1).start_from_queue);
  await drafts.nth(1).click();
  const draft=page.getByRole('dialog',{name:'Черновик тренировки'});
  await draft.waitFor();
  assert.equal(await draft.locator('h2').textContent(),'Тренировка');
  assert.equal(await draft.getByRole('textbox',{name:'План вес'}).inputValue(),'20');
  await draft.getByRole('textbox',{name:'Факт вес'}).click();
  const datePicker=page.getByRole('dialog',{name:'Дата тренировки',exact:true});
  await datePicker.waitFor();
  const todayCell=datePicker.locator('[aria-current=date]');
  const todayKey=await todayCell.getAttribute('data-workout-date');
  assert.equal(await todayCell.evaluate(e=>getComputedStyle(e).borderTopColor),'rgb(229, 121, 70)');
  const firstNextMonth=new Date(todayKey+'T00:00:00Z');
  firstNextMonth.setUTCDate(1);firstNextMonth.setUTCMonth(firstNextMonth.getUTCMonth()+1);
  await datePicker.locator('[data-date-step="1"]').click();
  assert(await datePicker.locator('[data-workout-date="'+firstNextMonth.toISOString().slice(0,10)+'"]').isVisible());
  await datePicker.locator('[data-date-step="-1"]').click();
  assert.equal(await todayCell.getAttribute('data-workout-date'),todayKey);
  await page.locator('.st-modal-bg:not([inert])').click({position:{x:2,y:2}});
  await draft.waitFor();
  await draft.getByRole('button',{name:'RPE ',exact:true}).click();
  await datePicker.getByRole('button',{name:'Закрыть',exact:true}).click();
  await draft.waitFor();
  await draft.getByRole('button',{name:'Заполнить факт по плану'}).click();
  saveFailure='network';
  await datePicker.getByRole('button',{name:'Выбрать сегодня',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#st-session-date-error')?.textContent.includes('Если включён VPN'));
  assert.match(await datePicker.locator('#st-session-date-error').textContent(),/повторите действие/);
  saveFailure=null;
  await datePicker.getByRole('button',{name:'Выбрать сегодня',exact:true}).click();
  const number=page.locator('.st-session-number[aria-label="Выбрать тренировку №3"]');
  const overview=page.getByRole('dialog',{name:'Тренировка №3'});
  await overview.waitFor();
  assert.equal(await overview.locator('h2').textContent(),'№3');
  assert.equal(await number.getAttribute('aria-expanded'),'true');
  assert((await overview.getByRole('heading',{level:3}).count())>0);
  const plan=overview.getByRole('textbox',{name:'План вес'});
  assert.equal(await plan.inputValue(),'0','dating the draft loads the oldest queued plan');
  await plan.fill('12');
  await overview.getByRole('button',{name:'Заполнить факт по плану'}).click();
  assert.equal(await overview.getByRole('textbox',{name:'Факт вес'}).inputValue(),'12');
  const resultReps=overview.getByRole('textbox',{name:'Факт повторения'});
  await resultReps.fill('11');
  await resultReps.blur();
  assert(await resultReps.evaluate(el=>el.classList.contains('fact-up')));
  const resultWeight=overview.getByRole('textbox',{name:'Факт вес'});
  await resultWeight.fill('11');
  await resultWeight.blur();
  assert(await resultWeight.evaluate(el=>el.classList.contains('fact-down')));
  assert(await resultReps.evaluate(el=>el.classList.contains('fact-up')));
  assert(await overview.locator('.st-set-done.under').isVisible());
  const targetReps=overview.getByRole('textbox',{name:'План повторения'});
  const oldReps=await targetReps.inputValue();
  await targetReps.fill('');
  await targetReps.blur();
  assert(await overview.locator('.st-grid-set[data-complete] .st-set-done.neutral').isVisible());
  assert(!(await resultReps.evaluate(el=>el.classList.contains('fact-up'))));
  await targetReps.fill(oldReps);
  await resultWeight.fill('12');
  await resultReps.fill('9');
  await overview.getByRole('button',{name:'RPE ',exact:true}).click();
  await page.locator('#st-efforts').getByRole('button',{name:'RPE 8',exact:true}).click();
  await overview.getByRole('button',{name:/Подход 1: рабочий/}).click();
  assert.equal(await overview.locator('.st-progression,.st-clear-exercise-plan,.st-plan-label button,.st-fact-label button').count(),0);
  await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
  const saved=writes.at(-1).session.exercises[0].sets[0];
  assert.equal(writes.at(-1).session.session_number,76,'display numbering preserves the saved order key');
  assert.deepEqual([saved.plan_weight,saved.fact_weight,saved.fact_reps,saved.rpe,saved.role],[12,12,9,8,'warmup']);
  await overview.getByRole('button',{name:'Добавить подход'}).click();
  await plan.nth(1).fill('18');
  assert.equal(await overview.getByRole('button',{name:/^Удалить подход \d+$/}).count(),0);
  await overview.getByRole('button',{name:'Убрать подход',exact:true}).click();
  assert.equal(await plan.inputValue(),'12','the minus control removes the last set');
  await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
  assert.equal(writes.at(-1).session.exercises[0].sets.length,1);
  await page.setViewportSize({width:390,height:770});
  await page.evaluate(()=>{
    const viewport=Object.assign(new EventTarget(),{height:770,offsetTop:0,scale:1});
    Object.defineProperty(window,'visualViewport',{value:viewport,configurable:true});
  });
  await overview.getByRole('button',{name:'Примечание к упражнению',exact:true}).click();
  const note=page.locator('.st-note-modal'),field=note.getByRole('textbox',{name:'Комментарий тренера'});
  const incoming=note.locator('#st-note-text');
  assert.equal(await incoming.isEditable(),false);
  assert.equal(await field.isEditable(),true);
  assert.equal(await note.locator('textarea').first().getAttribute('id'),'st-note-text');
  assert.equal(await incoming.isVisible(),false);
  assert.equal(await field.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)');
  const originalClientNote=await incoming.inputValue();
  const oldHeight=(await field.boundingBox()).height;
  await page.keyboard.press('Shift+Tab');
  assert.equal(await page.evaluate(()=>document.activeElement.textContent),'Сохранить');
  await field.fill('Первая строка\n'.repeat(30));
  await page.waitForFunction(h=>document.querySelector('#st-coach-note-text').offsetHeight>h,oldHeight);
  await page.evaluate(()=>{
    Object.assign(visualViewport,{height:285,offsetTop:25});
    visualViewport.dispatchEvent(new Event('resize'));
  });
  await page.waitForFunction(()=>document.querySelector('.st-note-overlay').style.getPropertyValue('--st-note-height')==='285px');
  const height=await field.evaluate(element=>element.offsetHeight);
  await field.press('End');
  await field.press('x');
  assert((await field.inputValue()).endsWith('x'));
  assert.equal(await field.evaluate(element=>element.offsetHeight),height,'typing only scrolls the textarea');
  assert(await field.evaluate(element=>element.scrollHeight-element.scrollTop-element.clientHeight<parseFloat(getComputedStyle(element).lineHeight)),'the last typed line stays visible inside the textarea');
  const visible=await field.evaluate(element=>{
    const body=element.closest('.st-note-body').getBoundingClientRect();
    const field=element.getBoundingClientRect();
    return field.top>=body.top-1&&field.bottom<=body.bottom+1;
  });
  assert(visible,'the editor stays within the scrollable visible body');
  const saveButton=await note.getByRole('button',{name:'Сохранить',exact:true}).boundingBox();
  assert(saveButton&&saveButton.y+saveButton.height<=310,'save remains above the keyboard');
  const expectedNote=await field.inputValue();
  await note.getByRole('button',{name:'Сохранить',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
  assert.equal(writes.at(-1).session.exercises[0].coach_note,expectedNote);
  assert.equal(writes.at(-1).session.exercises[0].note,originalClientNote);
  await page.evaluate(()=>delete window.visualViewport);
  await page.setViewportSize({width:1440,height:950});
  await page.keyboard.press('Escape');
  await overview.waitFor({state:'hidden'});
  assert.equal(await drafts.count(),2);
  assert.deepEqual(await snapshots(),['','60','12','20','']);
  await page.getByRole('button',{name:'По тренировкам',exact:true}).click();
  const secondNumber=page.locator('.st-date-cell [data-workout-id="second"]');
  await page.getByRole('button',{name:'Удалить тренировку №2',exact:true}).click();
  await page.getByRole('alertdialog',{name:'Удалить тренировку',exact:true}).getByRole('button',{name:'Удалить тренировку',exact:true}).click();
  assert.equal(await secondNumber.locator('.st-workout-number-label').textContent(),'№2','deleting an earlier session closes its display-number gap');
  await page.getByRole('button',{name:'Отменить действие',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('.st-date-cell [data-workout-id="second"] .st-workout-number-label')?.textContent==='№3');
  assert.equal(writes.at(-1).session.session_number,75,'undo restores the stored key of the deleted session');
  await number.click();
  assert.equal(await overview.getByRole('button',{name:/Удалить/}).count(),0,'The workout editor has no delete controls');
  await overview.getByRole('button',{name:'Закрыть',exact:true}).click();
  const index=await number.locator('..').getAttribute('data-session-index');
  const exerciseCard=page.locator('article[data-session-index="'+index+'"][data-exercise-id="bench-press"]');
  await exerciseCard.getByRole('button',{name:/Удалить упражнение из тренировки/}).click();
  const removal=page.getByRole('dialog',{name:'Удалить упражнение'});
  await removal.getByRole('button',{name:'Удалить из тренировки'}).click();
  await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
  assert.deepEqual(writes.at(-1).session.exercises,[]);
  assert.deepEqual(writes.at(-1).session.removed_exercise_ids,['bench-press']);
  assert(!writes.at(-1).session.deleted);
  await secondNumber.locator('..').getByRole('button',{name:'Удалить тренировку',exact:true}).click();
  await page.getByRole('alertdialog',{name:'Удалить тренировку',exact:true}).getByRole('button',{name:'Удалить тренировку',exact:true}).click();
  await overview.waitFor({state:'hidden'});
  await secondNumber.waitFor({state:'detached'});
  assert.equal(writes.at(-1).session.deleted,true);
  const controls=await page.locator('.st-journal-mode-buttons .st-mode-tool').evaluateAll(nodes=>nodes.map(node=>node.getAttribute('aria-label')));
  assert.deepEqual(controls,['По шаблону','По тренировкам']);
  const picker=page.locator('.st-template-select > summary');
  await picker.click();
  const plus=page.locator('.st-template-options .st-template-add-plan');
  assert.equal(await plus.locator('svg').count(),2);
  const [first,second]=await plus.evaluateAll(buttons=>buttons.map(button=>button.getBoundingClientRect().toJSON()));
  assert(second.y-first.bottom>=7,'separate targets for consecutive templates');
  await picker.click();
  mixedStats=true;
  await page.reload();
  await page.goto(origin+'/training?guided_start=0&view=calendar');
  await page.locator('.st-calendar-grid').waitFor();
  await page.reload();
  await page.locator('.st-calendar-grid').waitFor();
  await page.getByRole('button',{name:'Статистика',exact:true}).click();
  await page.locator('.st-volume-stats').waitFor();
  const summary=await page.locator('.st-stats-summary').textContent();
  // 60×8 + 10×8 + 10×8 + 53×10 + 46×12, ignoring both warmups and the plan-only set.
  assert.match(summary,/5 рабочих подходов1 с RPE 8–10RPE указан · 40%1\s?722 кг/);
  await page.getByRole('button',{name:'Анализ · Жим штанги',exact:true}).click();
  const analysis=page.getByRole('dialog',{name:'Анализ',exact:true});
  assert.match(await analysis.locator('.st-rep-records dl').textContent(),/8 повторений60.*10 повторений53.*12 повторений46/);
  const point=analysis.locator('.chart-point').first();
  assert.notEqual(await point.evaluate(el=>getComputedStyle(el).fill),'rgb(255, 255, 255)');
  const tooltip=analysis.locator('.st-chart-tooltip');
  await analysis.locator('.chart-observed').hover();
  await tooltip.waitFor();
  assert.match(await tooltip.textContent(),/60 кг × 8/);
  assert.equal(await tooltip.locator('b.rpe9').textContent(),'9');
  await analysis.locator('.chart-observed').focus();
  await page.keyboard.press('Escape');
  await tooltip.waitFor({state:'hidden'});
  await page.keyboard.press('Enter');
  await tooltip.waitFor();
  await analysis.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.locator('.st-stats-summary').getByRole('button',{name:'Календарь'}).click();
  const calendar=page.getByRole('dialog',{name:'Календарь',exact:true});
  await calendar.locator('[data-calendar-date="2026-12-03"]').click();
  await page.getByRole('dialog',{name:'Тренировка №2'}).getByRole('button',{name:'Закрыть',exact:true}).click();
  await calendar.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.locator('.st-stats-range button').first().click();
  const period=page.getByRole('dialog',{name:'Период статистики',exact:true});
  await period.locator('[aria-current="date"]').click();
  await period.getByRole('button',{name:'Применить',exact:true}).click();
  assert.equal(await page.locator('.st-volume-stats tbody tr').count(),0);
  await page.getByRole('button',{name:'Вернуться к тренировкам',exact:true}).click();
  await page.getByRole('button',{name:'По тренировкам',exact:true}).click();
  await page.locator('.st-date-cell [data-workout-id="done"]').click();
  const completedOverview=page.getByRole('dialog',{name:'Тренировка №2'});
  assert.equal(await completedOverview.getByRole('button',{name:/Изменить дату упражнения/}).count(),0);
  await completedOverview.getByRole('button',{name:'Закрыть',exact:true}).click();

  await page.clock.setFixedTime(new Date('2026-12-03T12:00:00Z'));
  sessions.find(row=>row.session_id==='done').workout_type=1;
  await page.goto(origin+'/training?guided_start=0');
  await page.getByRole('button',{name:'По шаблону',exact:true}).click();
  await page.locator('.st-template-select > summary').click();
  await page.locator('.st-template-options').getByRole('button',{name:'Верх',exact:true}).click();
  const todayDialog=page.getByRole('dialog',{name:'Сегодняшняя тренировка'});
  const writeCount=writes.length;
  await todayDialog.getByRole('button',{name:/Продолжить/}).click();
  const continued=page.getByRole('dialog',{name:/Тренировка №/});
  await continued.locator('[data-exercise-id="bench-press"]').first().waitFor();
  assert.equal(writes.length,writeCount);
  await continued.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.locator('.st-template-select > summary').click();
  await page.getByRole('button',{name:'Добавить тренировку: Верх',exact:true}).click();
  await todayDialog.waitFor();
  await page.keyboard.press('Escape');
  await todayDialog.waitFor({state:'hidden'});
  await page.locator('.st-template-select > summary').click();
  await page.getByRole('button',{name:'Добавить тренировку: Верх',exact:true}).click();
  await todayDialog.getByRole('button',{name:'Новая тренировка',exact:true}).click();
  assert.equal(writes.at(-1).action,'saveSession');
  assert.equal(writes.at(-1).workout_type,1);
  assert.notEqual(writes.at(-1).session.session_id,'done');
  assert.equal(writes.at(-1).session.date,'');
  await page.getByRole('button',{name:'По тренировкам',exact:true}).click();
  const doneHeader=page.locator('.st-date-cell [data-workout-id="done"]');
  await doneHeader.locator('.st-workout-minutes').waitFor();
  const estimatedMinutes=await doneHeader.locator('.st-workout-minutes').textContent();
  const estimatedCalories=await doneHeader.locator('.st-workout-calories').textContent();
  assert.notEqual(estimatedMinutes,'50');
  await doneHeader.click();
  await page.getByRole('button',{name:'Время и расход',exact:true}).click();
  const timePanel=page.locator('.st-workout-timer');
  const energyPanel=page.locator('.st-workout-energy');
  await energyPanel.locator('.st-energy-kcal strong').waitFor();
  const breakdown=await energyPanel.locator('.st-energy-kcal strong,.st-energy-kcal b').allTextContents();
  assert.equal(breakdown.length,3);
  const [energyTotal,energyActive,energyRecovery]=breakdown.map(v=>parseInt(v,10));
  assert.equal(await energyPanel.locator('.st-energy-kcal small').count(),Number(energyTotal!==energyActive+energyRecovery));
  const measured=await energyPanel.locator('[data-energy-estimate] strong').innerText();
  await timePanel.getByRole('button',{name:'Начать тренировку'}).click();
  await page.waitForFunction(()=>document.querySelector('[data-workout-timer]'));
  await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
  assert.equal(writes.at(-1).session.timer_started_at,Date.parse('2026-12-03T12:00:00Z'));
  await page.reload();
  await page.locator('.st-date-cell [data-workout-id="done"]').click();
  await page.getByRole('button',{name:'Время и расход',exact:true}).click();
  await timePanel.getByRole('button',{name:'Завершить тренировку'}).waitFor();
  await page.clock.setFixedTime(new Date('2026-12-03T12:46:00Z'));
  await timePanel.getByRole('button',{name:'Завершить тренировку'}).click();
  assert.equal(await timePanel.getByRole('spinbutton',{name:'Фактически, мин'}).inputValue(),'46');
  await timePanel.getByRole('spinbutton',{name:'Фактически, мин'}).fill('50');
  await timePanel.getByRole('button',{name:'Завершить и сохранить'}).click();
  await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
  assert.equal(writes.at(-1).session.actual_duration_minutes,50);
  assert.equal(await timePanel.locator('.st-recorded-time strong').innerText(),'50 мин');
  assert.equal(await energyPanel.locator('[data-energy-estimate] strong').innerText(),measured);
  assert.equal(writes.at(-1).session.duration_source,'confirmed');
  assert.equal(writes.at(-1).session.timer_finished_at,Date.parse('2026-12-03T12:46:00Z'));
  await page.locator('.st-workout-overview').getByRole('button',{name:'Закрыть',exact:true}).click();
  const assertActualSummary=async()=>{
    await doneHeader.locator('.st-workout-calories').waitFor();
    assert.equal(await doneHeader.locator('.st-workout-minutes').textContent(),'50');
    assert.equal(await doneHeader.locator('.st-workout-calories').textContent(),estimatedCalories);
  };
  await assertActualSummary();
  await page.reload();
  await assertActualSummary();
  await page.getByRole('button',{name:'По шаблону',exact:true}).click();
  await page.locator('.st-template-select > summary').click();
  await page.locator('.st-template-options').getByRole('button',{name:'Верх',exact:true}).click();
  await assertActualSummary();
  energyAvailable=false;
  await Promise.all([
    page.waitForResponse(response=>new URL(response.url()).searchParams.get('action')==='getWorkoutEnergy'&&response.status()===503),
    page.reload(),
  ]);
  await doneHeader.locator('.st-workout-minutes').waitFor();
  assert.equal(await doneHeader.locator('.st-workout-minutes').textContent(),'50');
  assert.equal(await doneHeader.locator('.st-workout-calories').count(),0);
  assert.deepEqual((await reports()).filter(item=>item.action==='app-load'),[{action:'app-load',surface:'strength',status:503,timeout:false,noResponse:false}]);
  await doneHeader.click();
  await page.clock.install({time:new Date('2026-12-03T12:46:00Z')});
  await page.clock.pauseAt(new Date('2026-12-03T12:46:05Z'));
  const saveStatus=page.locator('#st-save-state');
  for(const [failure,minutes,expected] of [
    ['network','51','Если включён VPN, попробуйте выключить его и нажмите «Повторить».'],
    ['timeout','55','Сервер не ответил вовремя. Если включён VPN, попробуйте выключить его и нажмите «Повторить».'],
    ['unavailable','56','Сервер временно недоступен. Попробуйте чуть позже и нажмите «Повторить».'],
    ['INVALID_WORKOUT_TIMER','52','Не удалось сохранить время начала или завершения тренировки. Напишите мне.'],
    ['auth','53','Нужно снова войти в личный кабинет.'],
    ['missing-endpoint','58','Неизвестная ошибка. Напишите мне.'],
    ['STRENGTH_SESSION_NOT_FOUND','59','Тренировка не найдена. Напишите мне.'],
    ['Укажите фактическое время от 1 до 1440 минут','57','Укажите фактическое время от 1 до 1440 минут'],
    ['SYNTHETIC_INTERNAL_ERROR','54','Неизвестная ошибка. Напишите мне.'],
  ]){
    const before=(await reports()).filter(item=>item.action==='app-save').length;
    saveFailure=failure;
    await page.setViewportSize({width:failure==='network'?430:1440,height:950});
    await page.getByRole('button',{name:'Ввести фактическое время'}).click();
    const popup=page.getByRole('dialog',{name:'Фактическое время'});
    await popup.getByRole('spinbutton').fill(minutes);
    const request=page.waitForRequest(r=>r.method()==='POST'&&r.url().endsWith('/api/apps/strength'));
    await popup.getByRole('button',{name:'Сохранить',exact:true}).click();
    await request;
    if(failure==='timeout')await page.clock.fastForward(20001);
    await saveStatus.getByRole('button',{name:'Повторить',exact:true}).waitFor();
    if(failure==='network'){
      const retryRequest=page.waitForRequest(r=>r.method()==='POST'&&r.url().endsWith('/api/apps/strength'));
      await page.clock.fastForward(701);
      await retryRequest;
      await saveStatus.getByRole('button',{name:'Повторить',exact:true}).waitFor();
    }
    const failures=(await reports()).filter(item=>item.action==='app-save').slice(before);
    assert.equal(failures.length,['auth','STRENGTH_SESSION_NOT_FOUND','Укажите фактическое время от 1 до 1440 минут'].includes(failure)?0:1,JSON.stringify(failures));
    if(failures.length){
      assert.equal(failures[0].action,'app-save');
      assert.equal(failures[0].surface,'strength');
      assert.equal(failures[0].noResponse,failure==='network');
      assert.equal(failures[0].timeout,failure==='timeout');
      if(failure==='unavailable')assert.equal(failures[0].status,503);
      if(failure==='missing-endpoint')assert.equal(failures[0].status,404);
    }
    const notice=await saveStatus.textContent();
    assert(notice.includes(expected),notice);
    assert(!notice.includes('SYNTHETIC_INTERNAL_ERROR')&&!notice.includes('INVALID_WORKOUT_TIMER'),notice);
    assert.equal(await page.locator('.st-overview-actual').textContent(),'Факт '+minutes+' мин');
    saveFailure=null;
    await saveStatus.getByRole('button',{name:'Повторить',exact:true}).click();
    await saveStatus.filter({hasText:'Сохранено'}).waitFor();
    assert.equal(sessions.find(row=>row.session_id==='done').actual_duration_minutes,Number(minutes));
    assert.equal((await reports()).filter(item=>item.action==='app-save').length,before+failures.length);
  }
  await page.clock.resume();
  await page.locator('.st-workout-overview').getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.getByRole('button',{name:'Управление шаблонами',exact:true}).click();
  const boardStatus=page.locator('#st-template-board-status');
  const templateName=page.getByRole('textbox',{name:'Название шаблона 1',exact:true});
  await templateName.waitFor();
  const templateReportStart=(await reports()).length;
  saveFailure='SYNTHETIC_INTERNAL_ERROR';
  await templateName.fill('Верх проверка');await templateName.press('Tab');
  await boardStatus.getByRole('button',{name:'Повторить',exact:true}).waitFor();
  assert.match(await boardStatus.textContent(),/Неизвестная ошибка. Напишите мне\./);
  assert.equal(await templateName.inputValue(),'Верх проверка');
  assert.equal((await reports()).slice(templateReportStart).filter(item=>item.action==='app-save').length,1);
  saveFailure=null;
  await boardStatus.getByRole('button',{name:'Повторить',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#st-template-board-status')?.textContent==='Сохранено');
  await page.getByRole('button',{name:'Вернуться к тренировкам'}).click();
  exercise.source='custom';energyAvailable=true;
  await page.reload();
  const doneIndex=await doneHeader.locator('..').getAttribute('data-session-index');
  await page.locator('article[data-session-index="'+doneIndex+'"] .st-exercise-info').first().click();
  const energyForm=page.locator('form.st-energy-fields');
  await energyForm.waitFor();
  const energyStatus=energyForm.getByRole('status');
  for(const [failure,expected] of [['network','нажмите «Сохранить»'],['SYNTHETIC_INTERNAL_ERROR','Неизвестная ошибка. Напишите мне.']]){
    const energyReportStart=(await reports()).length;
    saveFailure=failure;
    await energyForm.getByRole('button',{name:'Сохранить',exact:true}).click();
    await page.waitForFunction(text=>document.querySelector('form.st-energy-fields [role=status]')?.textContent.includes(text),expected);
    assert((await energyStatus.textContent()).includes(expected));
    assert.equal((await reports()).slice(energyReportStart).filter(item=>item.action==='app-save').length,1);
  }
  saveFailure=null;
  await energyForm.getByRole('button',{name:'Сохранить',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('form.st-energy-fields [role=status]')?.textContent==='Сохранено');
  assert.deepEqual(errors,[]);
  console.log('Undated drafts and per-exercise plan queue PASS');
}finally{await browser.close();}
