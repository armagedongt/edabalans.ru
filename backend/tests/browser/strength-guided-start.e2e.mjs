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
const queueAudit=process.env.STRENGTH_QUEUE_AUDIT;
const queueScenario={
  label:'edited upper takes pull plan from lower before date confirmation',width:390,
  expected:'upper-mixed',exerciseQueue:true,drafts:[
    {...draft('upper-mixed',null),queued_plan:true,created_at:today+'T10:00:00Z',
      perExercise:{pull:{weight:'',reps:''}}},
    {...draft('lower-planned',null),workout_type:2,exercises:['pull'],queued_plan:true,
      created_at:today+'T11:00:00Z',plan:9,weight:77},
  ]
};
const fillScenario={...queueScenario,label:'only missing exercise is calculated in the existing plan',
  exerciseQueue:false,fillMissing:true,drafts:[queueScenario.drafts[0]]};
const editorScenario={...queueScenario,width:390,editor:true};
const concurrentScenario={label:'plan input during creation survives canonical queue response',width:1440,concurrent:true};
const scenarios=queueAudit?[queueAudit==='editor'?editorScenario:queueAudit==='fill'?fillScenario:queueAudit==='concurrent'?concurrentScenario:queueScenario]:[
  {label:'empty finish reopens the same queued plan',width:390,emptyFinish:true,expected:'prepared',drafts:[
    {...draft('prepared',null),queued_plan:true},
  ]},
  {label:'future date resolves a prepared session instead of duplicating',width:390,resolveDate:true,expected:'tomorrow',date:'2026-12-17',
    drafts:[{...draft('sooner',35,tomorrow,14),weight:75,queued_plan:true,created_at:today+'T08:00:00Z'},
    {...draft('tomorrow',36,'2026-12-17',17),weight:92,queued_plan:true,created_at:today+'T09:00:00Z'}]},
  {label:'fill missing reps without changing manual weight',width:390,partial:true,expected:'partial-plan',
    drafts:[{...draft('partial-plan',36,'',''),weight:77,queued_plan:true}]},
  {label:'progression fills only missing cells',width:390,partial:true,progress:true,expected:'partial-plan',
    drafts:[{...draft('partial-plan',36,'',''),weight:77,queued_plan:true}]},
  {label:'legacy rating without weight',width:390,oldRating:true},
  {label:'draft recovery client',width:390,recovery:true},
  {label:'draft recovery coach',width:1440,manager:true,recovery:true},
  {label:'an open effort picker survives the start response',width:390,slowStart:true,rateDuringStart:true,expected:'slow',drafts:[
    {...draft('slow',null),queued_plan:true}
  ]},
  {label:'slow start cannot overwrite a quick return to queue',width:390,slowStart:true,expected:'slow',drafts:[
    {...draft('slow',null),queued_plan:true}
  ]},
  {label:'clear and blank warmup remain blank',width:390,cleared:true,expected:'cleared',drafts:[
    {...draft('cleared',null,'',''),queued_plan:true},
    {...draft('regular',null,'',9),exercises:['bench'],queued_plan:true,created_at:today+'T13:00:00Z'}
  ]},
  {label:'incomplete',width:320, expected:null, active:'incomplete', legacy:true},
  {label:'reuse',width:1440, expected:'valid', drafts:[draft('valid',7)]},
  {label:'an unfinished opening keeps its chosen date after midnight',width:390, expected:'overnight', overnight:true, drafts:[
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
  {label:'switch',width:390,expected:null,active:'other',weightOnly:true},
  {label:'play loads the other template for subsequent journal use',width:390,type:2,expected:'ready-second',drafts:[
    {...draft('ready-second',12),workout_type:2,exercises:catalogue[2],queued_plan:true,created_at:today+'T10:00:00Z'},
  ]},
  {label:'legacy server and catalogue unavailable',width:350,type:3,expected:null},
  {label:'catalogue unavailable before first workout',width:350,type:4,expected:null},
  queueScenario,fillScenario,concurrentScenario,editorScenario,
];
async function assertFinishActions(page,width){
  const actions=page.locator('.st-workout-time-finish .st-modal-actions button');
  await actions.first().waitFor();
  const bounds=await actions.evaluateAll(buttons=>buttons.map(button=>button.getBoundingClientRect().toJSON()));
  assert.equal(bounds.length,3);
  for(const [index,box] of bounds.entries()){
    assert(box.height>=44&&box.x===bounds[0].x&&box.width===bounds[0].width,JSON.stringify(bounds));
    if(index)assert(box.y-bounds[index-1].bottom>=12,'separate finish and cancellation targets');
  }
  if(evidence)await page.screenshot({path:path.join(evidence,'finish-'+width+'.png')});
}
const browser=await chromium.launch();
try{
  for(const scenario of scenarios){
    if(scenario.editor){catalogue[1]=['bench'];catalogue[2]=['squat','press','pull'];}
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
    if(scenario.editor)rows.find(day=>day.session_id==='upper-mixed').exercises=['bench'];
    const mobile=scenario.width<900;
    const page=await browser.newPage({viewport:{width:scenario.width,height:900},timezoneId:'Europe/Moscow',deviceScaleFactor:2,
      isMobile:mobile,hasTouch:mobile});
    const writes=[],errors=[];
    let energyReads=0,releaseCreation,switched=false;
    const creationGate=new Promise(resolve=>{releaseCreation=resolve;});
    const workoutPayload=(type,initial,version)=>({selected_type:type,version,workout_types:templates,
      ...(initial&&scenario.type!==3?{template_catalog_ids:catalogue}:{}),
      exercise_catalog:[...new Set(Object.values(catalogue).flat())].map(id=>({...exercise(id),active:catalogue[type].includes(id)})),
      sessions:rows.map(({exercises,fact,plan,weight,perExercise,...day})=>({source:'app',...day,guided_opened_at:day.guided_opened_at??(day.session_id===scenario.active?opened:null)})),
      session_exercises:rows.flatMap(day=>day.exercises.map((id,i)=>({...exercise(id),session_id:day.session_id,sort_order:i+1,plan_cleared:scenario.cleared&&day.session_id==='cleared'&&id==='bench'}))),
      sets:rows.flatMap(day=>day.exercises.map(id=>({session_id:day.session_id,exercise_id:id,set_number:1,role:scenario.cleared&&id==='pull'?'warmup':'work',
        plan_weight:day.perExercise?.[id]?.weight??day.weight??(day.plan===''?'':30),plan_reps:day.perExercise?.[id]?.reps??day.plan??8,
        ...(scenario.oldRating&&day.session_id==='partial'&&id==='bench'?{rpe:7,completed:true}:{}),
        fact_weight:scenario.oldRating&&day.session_id==='partial'?'':scenario.weightOnly&&day.session_id==='other'?50:day.fact&&id==='bench'?32:'',fact_reps:day.fact&&id==='bench'?(day.session_id==='example'?25:9):''})))});
    page.on('pageerror',error=>errors.push(error.message));
    await page.clock.setFixedTime(new Date(today+'T12:00:00Z'));
    await page.route(origin+'/**',async route=>{
      const url=new URL(route.request().url());
      if(url.pathname==='/training')return route.fulfill({contentType:'text/html; charset=utf-8',body:
        '<meta name="viewport" content="width=device-width,initial-scale=1"><script>window.EdabalansIdentity={source:"native",email:"guided@example.test"};window.EdabalansAppContext='+JSON.stringify({nativeManager:!!scenario.manager,...(scenario.recovery&&scenario.manager?{mode:'admin',targetUserId:user.user_id}:{})})+';</script>'+html});
      if(url.pathname==='/api/apps/strength'){
        const request=route.request();
        if(request.method()==='POST'){
          const body=request.postDataJSON();
          if(body.action==='calculateProgression'){
            if(scenario.legacy||scenario.type===4)return route.abort();
            if(scenario.type===3)return;
            return route.fulfill({json:{ok:true,version:body.version,plans:scenario.progress?{
              bench:{application:{rows:[{w:88,r:13}]},result:{changed:[0]},request:{evidence:[]}}
            }:{}}});
          }
          writes.push(body);
          if(scenario.slowStart&&body.action==='saveSession'&&writes.length===1){
            await creationGate;
            const source=rows.find(row=>row.session_id==='slow');
            Object.assign(source,{date:today,session_number:36,guided_opened_at:body.session.guided_opened_at});
            return route.fulfill({json:{ok:true,version:2,session:{...body.session,session_number:36},workout:workoutPayload(1,true,2)}});
          }
          if(scenario.concurrent&&body.action==='saveSession'&&writes.length===1){
            await creationGate;
            rows.push({...body.session,workout_type:body.workout_type,exercises:body.session.exercises.map(item=>item.exercise_id),
              perExercise:{bench:{weight:44,reps:8},pull:{weight:77,reps:9}}});
            return route.fulfill({json:{ok:true,version:writes.length+1,session:body.session,
              workout:workoutPayload(1,true,writes.length+1)}});
          }
          if(scenario.exerciseQueue&&!scenario.editor&&body.action==='saveSession'){
            const chosen=rows.find(day=>day.session_id===body.session.session_id);
            const donor=rows.find(day=>day.session_id==='lower-planned');
            if(chosen&&donor){
              chosen.date=body.session.date;
              chosen.session_number=body.session.session_number;
              chosen.guided_opened_at=body.session.guided_opened_at;
              chosen.perExercise=Object.fromEntries(body.session.exercises.map(item=>[
                item.exercise_id,{weight:item.sets[0].plan_weight,reps:item.sets[0].plan_reps}
              ]));
              donor.perExercise={pull:{weight:'',reps:''}};
              return route.fulfill({json:{ok:true,version:writes.length+1,session:body.session,
                workout:workoutPayload(1,true,writes.length+1)}});
            }
          }
          if(scenario.editor&&body.action==='saveWorkoutTypes'){
            for(const item of body.template_exercises)catalogue[item.workout_type]=item.exercise_ids;
            const target=rows.find(day=>day.session_id==='upper-mixed');
            target.exercises=[...catalogue[1]];
            target.perExercise.pull={weight:77,reps:9};
            return route.fulfill({json:{ok:true,version:writes.length+1,workout:workoutPayload(1,true,writes.length+1)}});
          }
          return route.fulfill({json:{ok:true,version:writes.length+1,session:body.session}});
        }
        const action=url.searchParams.get('action');
        if(action==='openUser')return route.fulfill({json:{ok:true,user:{...user,can_coach:!!scenario.manager,can_calculate_progression:!!scenario.manager}}});
        if(action==='getWorkoutEnergy'){energyReads++;return route.fulfill({json:{ok:true}});}
        const type=Number(url.searchParams.get('type'))||1;
        if(scenario.type===type&&type>=3)return route.fulfill({status:503,json:{ok:false,error:'Тестовый сбой каталога'}});
        const workout=workoutPayload(type,url.searchParams.has('initial'),writes.length+1);
        return route.fulfill({json:{ok:true,user:switched?{...user,user_id:'second-client'}:user,workout}});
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
    if(scenario.oldRating){
      const index=await page.locator('.st-session-number[data-workout-id="partial"]').first().locator('..').getAttribute('data-session-index');
      const row=page.locator('article[data-session-index="'+index+'"][data-exercise-id="bench"] .st-grid-set').first();
      const score=row.locator('.st-rpe-button');
      assert.equal(await score.textContent(),'7');
      await row.locator('[data-field="factReps"]').fill('11');
      await row.locator('[data-field="factReps"]').blur();
      assert.equal(await score.textContent(),'7');
      await score.click();await page.getByRole('button',{name:'RPE 8',exact:true}).click();
      assert.equal(await score.textContent(),'7');
      await score.click();
      assert.equal(await page.locator('#st-efforts button').count(),7);
      assert.equal(await page.locator('#st-efforts').getByText('—',{exact:true}).count(),0);
      await page.mouse.click(2,2);
      assert.equal(await score.textContent(),'7');
      await score.click();await page.getByRole('button',{name:'Снять оценку RPE',exact:true}).click();
      assert.equal(await score.textContent(),'—');
      assert.deepEqual(errors,[]);await page.close();continue;
    }
    if(scenario.recovery){
      const sessionIndex=Number(await page.locator('.st-session-number[data-workout-id="partial"]').first().locator('..').getAttribute('data-session-index'));
      assert.equal(await page.locator('.st-plan-label[title]').count()>0,!!scenario.manager);

      if(!scenario.manager)await page.locator('#strength-app').dispatchEvent('edabalans:client-picker-mounted');

      const key=await page.evaluate(index=>{
        ST.changeField(index,'bench',0,'planWeight',77);
        ST.completeSet(index,'bench',0);
        ST.completeSet(index,'bench',0);
        const button=document.querySelector('article[data-session-index="'+index+'"][data-exercise-id="bench"] .st-rpe-button');
        button.click();
        document.querySelector('#st-efforts [aria-label="RPE 8"]').click();
        return Object.keys(localStorage).find(k=>k.startsWith('edabalans-strength-sets-v1:'));
      },sessionIndex);
      assert(key.includes((scenario.manager?'managed:':'self:')+'guided-fixture:'));
      await page.evaluate(key=>{
        const draft=JSON.parse(localStorage.getItem(key));
        if(draft.expires-Date.now()!==48*3600000)throw new Error('Expected two days of local recovery');
        localStorage.setItem(key.replace('guided-fixture','expired-client'),JSON.stringify({...draft,expires:Date.now()-1}));
        localStorage.setItem(key.replace('guided-fixture','second-client'),localStorage.getItem(key));
        localStorage.removeItem(key);
      },key);
      await page.reload();await toolbar.waitFor();
      assert.equal(await page.evaluate(k=>localStorage.getItem(k.replace('guided-fixture','expired-client')),key),null);
      const restore=page.getByRole('alertdialog',{name:'Восстановить несохранённые подходы?'});
      assert.equal(await restore.count(),0,'another account never offers this draft');
      await page.evaluate(key=>{
        localStorage.setItem(key,localStorage.getItem(key.replace('guided-fixture','second-client')));
      },key);
      const idle=rows.find(row=>row.session_id==='partial');
      if(!scenario.manager)Object.assign(idle,{guided_opened_at:opened,timer_started_at:opened,guided_last_fact_at:opened+60000});
      await page.reload();await restore.waitFor();
      if(!scenario.manager){
        assert.equal(writes.length,0,"idle auto-finish must wait for the recovery decision");
        delete idle.guided_opened_at;delete idle.timer_started_at;delete idle.guided_last_fact_at;
      }
      assert.equal(writes.length,0);
      const saved=page.waitForResponse(r=>r.request().method()==='POST');
      await restore.getByRole('button',{name:'Восстановить',exact:true}).click();
      const restored=(await saved).request().postDataJSON();
      assert.equal(restored.target_user_id,scenario.manager?user.user_id:undefined);
      assert.equal(restored.expected_user_id,user.user_id);
      assert.equal(restored.session.exercises.find(ex=>ex.exercise_id==='bench').sets[0].plan_weight,77);
      const set=restored.session.exercises.find(ex=>ex.exercise_id==='bench').sets[0];
      assert.deepEqual([set.fact_weight,set.fact_reps,set.rpe,set.completed],[77,8,8,true]);
      if(!scenario.manager)assert.equal(restored.session.guided_last_fact_at,opened+60000);
      await page.waitForFunction(k=>!localStorage.getItem(k),key);
      await page.evaluate(k=>localStorage.setItem(k,localStorage.getItem(k.replace('guided-fixture','second-client'))),key);
      await page.reload();await toolbar.waitFor();
      assert.equal(await restore.count(),0);
      await page.getByText(/Журнал изменился.*77/).waitFor();
      switched=true;
      await page.evaluate(()=>ST.reloadCurrent());
      await page.getByText(/Аккаунт изменился в другой вкладке/).waitFor();
      assert.equal(await toolbar.count(),0);
      assert.equal(writes.length,1);
      assert.deepEqual(errors,[]);await page.close();continue;
    }
    if(scenario.concurrent){
      await toolbar.locator('.st-template-select > summary').click();
      await page.getByRole('button',{name:'Добавить тренировку: Верх',exact:true}).click();
      const todayDialog=page.getByRole('dialog',{name:'Сегодняшняя тренировка'});
      if(await todayDialog.isVisible())await todayDialog.getByRole('button',{name:'Новая тренировка',exact:true}).click();
      await page.waitForFunction(()=>document.querySelector('.st-date-cell [data-workout-id]'));
      for(let i=0;i<80&&writes.length===0;i++)await page.waitForTimeout(25);
      assert.equal(writes.length,1);
      const created=writes[0].session.session_id;
      const header=page.locator('[data-workout-id="'+created+'"]');
      const index=await header.locator('..').getAttribute('data-session-index');
      const bench=page.locator('article[data-session-index="'+index+'"][data-exercise-id="bench"]');
      const reps=bench.locator('input[data-field="planReps"]').first();
      await reps.fill('15');await reps.press('Tab');await page.waitForTimeout(500);
      releaseCreation();
      for(let i=0;i<80&&writes.length<2;i++)await page.waitForTimeout(25);
      assert.equal(writes.length,2);
      const saved=writes[1].session.exercises.find(item=>item.exercise_id==='bench').sets[0];
      assert.equal(saved.plan_weight,44,'the canonical weight survives the rebased save');
      assert.equal(Number(saved.plan_reps),15,'the trainer input is preserved');
      await page.waitForFunction(()=>document.querySelector('#st-save-state')?.textContent.includes('Сохранено'));
      assert(await toolbar.getByRole('button',{name:'Отменить действие',exact:true}).isDisabled(),'old undo snapshots cannot restore transferred plans');
      assert.deepEqual(errors,[]);
      await page.close();
      continue;
    }
    if(scenario.editor){
      await toolbar.locator('.st-template-select > summary').click();
      await toolbar.getByRole('button',{name:'Редактировать',exact:true}).click();
      const upper=page.locator('[data-board-column="1"]');
      await upper.getByRole('button',{name:'Добавить упражнение',exact:false}).click();
      await upper.locator('[data-board-search]').fill('pull');
      await upper.locator('[data-board-add-id="pull"]').click();
      await page.waitForFunction(()=>document.querySelector('#st-template-board-status')?.textContent==='Сохранено');
      const reordered=page.waitForResponse(response=>response.request().method()==='POST'&&response.request().postDataJSON().action==='saveWorkoutTypes');
      await upper.locator('[data-board-exercise="pull"] [data-board-handle]').press('ArrowUp');
      await reordered;
      await page.waitForFunction(()=>document.querySelector('#st-template-board-status')?.textContent==='Сохранено');
      await page.getByRole('button',{name:'Вернуться к тренировкам'}).click();
      await page.locator('[data-workout-id="upper-mixed"]').click();
      const pull=page.locator('.st-workout-overview article[data-exercise-id="pull"]');
      assert.equal(await pull.locator('input[data-field="planWeight"]').inputValue(),'77','the saved plan appears immediately, without reloading');
      assert.equal(await pull.locator('input[data-field="planReps"]').inputValue(),'9');
      assert.deepEqual(await page.locator('.st-workout-overview article').evaluateAll(cards=>cards.map(card=>card.dataset.exerciseId)),['pull','bench']);
      assert(writes.every(write=>(write.workout_exercise_additions||[]).every(row=>!['partial','other'].includes(row.session_id))));
      assert.deepEqual(errors,[]);
      await page.close();
      continue;
    }
    assert.equal(await page.locator('#strength-app').getAttribute('data-journal-mode'),'training');
    assert.equal(await page.locator('[data-journal-mode-choice="exercise"]').count(),scenario.manager?1:0);
    assert.equal(await page.locator('.st-journal-settings-actions .st-progression-toggle').count(),scenario.manager?1:0);
    if(scenario.manager)assert.equal(await page.locator('.st-journal-account [data-mobile-journal-mode]').count(),3);
    assert.equal(await page.locator('#strength-app').getAttribute('data-journal-header'),mobile?'mobile':'desktop');
    assert.equal(await toolbar.locator(':scope > .st-history-controls').isVisible(),!mobile);
    assert.equal(await toolbar.locator('.st-template-edit').isVisible(),!mobile);
    if(mobile){
      assert.deepEqual(await page.locator('.st-date-cell').first().evaluate(node=>{
        const style=getComputedStyle(node);
        return [style.borderTopLeftRadius,style.borderTopRightRadius,style.borderBottomLeftRadius,style.borderBottomRightRadius];
      }),Array(4).fill('11px'));
      const tools=await toolbar.evaluate(node=>{
        const bounds=selector=>node.querySelector(selector).getBoundingClientRect();
        const play=node.querySelector('.st-guided-entry');
        return {
          play:play.getBoundingClientRect().right,toolbar:node.getBoundingClientRect().right,
          playColor:getComputedStyle(play).backgroundColor,
          active:play.hasAttribute('data-workout-active'),
          squares:['.st-help','.ed-app-account-link','.st-journal-mode-mobile > summary','.st-guided-entry']
            .map(selector=>[bounds(selector).width,bounds(selector).height]),
          numberLabelsFit:[...node.parentElement.querySelectorAll('.st-workout-number-label')].every(label=>label.scrollWidth<=label.clientWidth+1),
          icon:play.querySelector('svg').getBoundingClientRect().width};
      });
      assert(tools.play<=tools.toolbar+1&&tools.play>=tools.toolbar-8,JSON.stringify(tools));
      assert.equal(await toolbar.locator('.st-toolbar-add').count(),0);
      assert.equal(tools.active,scenario.label==='switch');
      assert.equal(tools.playColor,tools.active?'rgb(186, 49, 70)':'rgb(218, 244, 229)');
      assert.deepEqual(tools.squares,Array.from({length:4},()=>[44,44]));
      assert(tools.numberLabelsFit);
      const dateGap=await page.locator('.st-date-track > .st-date-cell').evaluateAll(cells=>
        cells.length<2?null:cells[1].getBoundingClientRect().left-cells[0].getBoundingClientRect().right);
      if(dateGap!==null)assert(dateGap>=3.4,'each date card has a visible horizontal gap');
      assert(tools.icon>=18);
    }
    const type=scenario.type||1;
    const savedDraft=scenario.drafts?.find(day=>day.session_id===scenario.expected);
    const exercises=savedDraft?.exercises||catalogue[type];
    const template=page.locator('[data-guided-type="'+type+'"]');
    if(scenario.label==='switch'){
      await page.getByRole('button',{name:'Продолжить тренировку',exact:true}).click();
      await page.locator('.st-guided-workout .st-overview-template-caption').getByText('Ноги',{exact:true}).waitFor();
      if(scenario.weightOnly)assert.equal(await page.locator('.st-guided-workout [data-field="factWeight"]').first().inputValue(),'50');
      assert.equal(await template.count(),0);
      assert.equal(writes.length,0);
      assert.deepEqual(errors,[]);
      await page.close();
      continue;
    }
    assert.equal(await page.getByRole('dialog',{name:'Выберите шаблон'}).count(),0);
    assert.equal(await page.getByRole('dialog',{name:'Начать новую тренировку?'}).count(),0);
    await page.getByRole('button',{name:'Начать новую тренировку',exact:true}).click();
    await template.waitFor();
    await template.click();
    const preview=page.locator('[data-guided-preview]');
    await preview.waitFor();
    assert.equal(writes.length,0);
    assert.equal(await page.locator('.st-date-modal').count(),0);
    if(scenario.fillMissing){
      const bench=preview.locator('article[data-exercise-id="bench"]');
      const pull=preview.locator('article[data-exercise-id="pull"]');
      assert.equal(await bench.locator('input[data-field="planWeight"]').inputValue(),'30');
      assert.equal(await bench.locator('input[data-field="planReps"]').inputValue(),'12');
      assert(Number(await pull.locator('input[data-field="planReps"]').inputValue())>0);
      assert.equal(writes.length,0);
    }
    if(scenario.exerciseQueue){
      const pull=preview.locator('article[data-exercise-id="pull"]');
      assert.equal(await pull.locator('input[data-field="planWeight"]').inputValue(),'77','the next exercise plan is visible before a date is chosen');
      assert.equal(await pull.locator('input[data-field="planReps"]').inputValue(),'9');
      assert.equal(writes.length,0,'preview does not consume any plan');
    }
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
    if(scenario.rateDuringStart){
      const row=page.locator('.st-guided-workout .st-grid-set').first();
      await row.locator('.st-set-done').click();
      await row.locator('.st-rpe-button').click();
      const choice=page.locator('#st-efforts [aria-label="RPE 8"]');
      await choice.waitFor();
      const updated=page.waitForRequest(r=>r.method()==='POST'&&r.postDataJSON().session?.exercises.some(e=>e.sets[0]?.fact_reps>0));
      releaseCreation();assert((await saved).ok());
      await updated;
      const rated=page.waitForRequest(r=>r.method()==='POST'&&r.postDataJSON().session?.exercises.some(e=>e.sets[0]?.rpe===8));
      await choice.click();
      assert.equal(await row.locator('.st-rpe-button').textContent(),'8');
      const before=(await rated).postDataJSON().session;
      assert.equal(before.session_id,'slow');
      const ratedSet=before.exercises[0].sets[0];
      const cleared=page.waitForResponse(r=>r.request().method()==='POST'&&r.request().postDataJSON().session?.session_id===before.session_id&&r.request().postDataJSON().session.exercises[0].sets[0].rpe==='');
      await row.locator('.st-rpe-button').click();
      await page.getByRole('button',{name:'Снять оценку RPE'}).click();
      const after=(await cleared).request().postDataJSON().session.exercises[0].sets[0];
      assert.equal(after.rpe,'');
      assert.deepEqual([after.fact_weight,after.fact_reps],[ratedSet.fact_weight,ratedSet.fact_reps]);
      const count=writes.length;
      await row.locator('.st-rpe-button').click();
      await page.locator('#st-efforts button:last-child').click();
      assert.equal(await row.locator('.st-rpe-button').textContent(),'—');
      await page.waitForTimeout(600); // One full 450 ms save debounce after dismissing an empty picker.
      assert.equal(writes.length,count);
      assert.deepEqual(errors,[]);await page.close();continue;
    }
    if(scenario.slowStart){
      await page.locator('.st-guided-finish').click();
      await page.locator('.st-time-skip').click();
      await page.locator('.st-guided-workout').waitFor({state:'detached'});
      const reset=page.waitForRequest(r=>r.method()==='POST'&&r.postDataJSON().session?.guided_opened_at===null);
      releaseCreation();assert((await saved).ok());
      const returned=(await reset).postDataJSON().session;
      assert.equal(returned.date,'');assert.equal(returned.session_number,null);
      assert.equal(returned.session_id,'slow');
      assert.deepEqual(errors,[]);await page.close();continue;
    }
    assert((await saved).ok());
    await page.locator('.st-guided-workout').waitFor();
    assert.equal(await page.locator('.st-guided-workout .st-overview-template-caption').textContent(),templates[type-1].title);
    assert.equal(await page.locator('.st-guided-workout article').count(),exercises.length);
    const sizes=await page.locator('.st-guided-workout .st-grid-set').first().evaluate(row=>{
      const width=selector=>row.querySelector(selector).getBoundingClientRect().width;
      const label=row.parentElement.querySelector('.st-grid-labels > span:last-child').getBoundingClientRect();
      const button=row.querySelector('.st-rpe-button').getBoundingClientRect();
      return {plan:width('[data-field="planWeight"]'),fact:width('[data-field="factWeight"]'),
        rpe:width('.st-rpe-button'),row:row.getBoundingClientRect().width,
        aligned:Math.abs(label.left-button.left)<0.5&&Math.abs(label.right-button.right)<0.5};
    });
    assert(sizes.aligned&&sizes.rpe>=43&&sizes.rpe<=53.5&&sizes.plan>=37.5,JSON.stringify(sizes));
    assert(Math.abs(sizes.fact-(sizes.row-104)/4)<0.5,'enlarging RPE preserves the fact columns');
    assert.deepEqual(await page.locator('.st-guided-workout input[data-field="planReps"]').evaluateAll(
      fields=>fields.map(field=>field.value)),scenario.resolveDate?['17','17']:previewPlan);
    const start=writes[0];
    assert.equal(start.workout_type,type);
    assert.equal(start.session.date,scenario.date||today);
    assert.deepEqual(start.session.exercises.map(item=>item.exercise_id),exercises);
    if(scenario.cleared){
      assert.equal(start.session.session_id,'cleared');
      assert.equal(start.session.exercises[0].plan_cleared,true);
      assert(start.session.exercises.every(ex=>ex.sets[0].plan_reps===''));
      assert.deepEqual(errors,[]);await page.close();continue;
    }
    if(scenario.partial){
      assert.deepEqual(start.session.exercises.map(ex=>ex.sets[0].plan_reps),scenario.progress?[13,8]:[9,8]);
      assert.equal(start.session.session_id,'partial-plan');
      assert(start.session.exercises.every(ex=>ex.sets[0].plan_weight===77));
      await page.locator('.st-guided-workout .learn').click();
      const tour=page.locator('#st-walk');
      for(let step=0;step<4;step++)await tour.locator('.ed-primary-action').click();
      assert.match(await tour.locator('p').innerText(),/Завершить.*Без времени/);
      await tour.locator('.x').click();
      const first=page.locator('.st-guided-workout .st-grid-set').first();
      await first.locator('.st-rpe-button').click();
      await page.locator('.st-effort-hint').getByRole('button',{name:'Заполнить'}).click();
      assert.equal(await page.locator('.st-rpe-floating').count(),0);
      assert(await first.locator('[data-field="factReps"]').evaluate(el=>document.activeElement===el));
      const kg=first.locator('[data-field="factWeight"]'),reps=first.locator('[data-field="factReps"]');
      await kg.fill('0');await kg.blur();
      for(const count of ['','0']){
        await reps.fill(count);await reps.blur();
        await first.locator('.st-rpe-button').click();
      await page.locator('.st-effort-hint').getByRole('button',{name:'Заполнить'}).click();
        assert.equal(await page.locator('.st-rpe-floating').count(),0);
        assert(await reps.evaluate(el=>document.activeElement===el));
      }
      await kg.fill('');await kg.blur();
      await reps.fill('8');await reps.blur();
      await first.locator('.st-rpe-button').click();
      await page.locator('.st-effort-hint').getByRole('button',{name:'Заполнить'}).click();
      assert.equal(await page.locator('.st-rpe-floating').count(),0);
      assert(await kg.evaluate(el=>document.activeElement===el));
      await kg.fill(' ');await kg.blur();
      await first.locator('.st-rpe-button').click();
      await page.locator('.st-effort-hint').getByRole('button',{name:'Заполнить'}).click();
      assert.equal(await page.locator('.st-rpe-floating').count(),0);
      await kg.fill('0');await kg.blur();
      await first.locator('.st-rpe-button').click();
      await page.locator('.st-rpe-floating').getByRole('button',{name:'RPE 8',exact:true}).click();
      assert.equal(await first.locator('.st-rpe-button').textContent(),'8');
      const planKg=first.locator('[data-field="planWeight"]');
      await planKg.fill('');await planKg.blur();
      await first.locator('.st-set-done').click();
      assert.equal(await kg.inputValue(),'0');
      assert.equal(await first.locator('.st-rpe-button').textContent(),'8');
      const tick=first.locator('.st-set-done');
      assert.equal(await tick.getAttribute('aria-label'),'Выполнено');
      assert(await tick.evaluate(el=>el.classList.contains('done')));
      await tick.click();
      assert.equal(await kg.inputValue(),'');
      assert.equal(await reps.inputValue(),'');
      assert.equal(await first.locator('.st-rpe-button').textContent(),'—');
      assert.equal(await tick.getAttribute('aria-label'),'Заполнить факт по плану');
      await kg.fill('0');await kg.blur();await tick.click();
      await first.locator('.st-rpe-button').click();
      await page.locator('.st-rpe-floating').getByRole('button',{name:'RPE 8',exact:true}).click();
      await planKg.fill('77');await planKg.blur();
      await reps.fill('8');await reps.blur();
      await kg.fill('');await kg.blur();
      assert.equal(await first.locator('.st-rpe-button').textContent(),'—');
      assert.equal(await reps.inputValue(),'8');
      await reps.fill('');await reps.blur();
      await first.locator('.st-set-done').click();
      await first.locator('.st-rpe-button').click();
      await page.locator('.st-rpe-floating').waitFor();
      for(const unset of ['check','manual']){
        await page.locator('.st-rpe-floating').getByRole('button',{name:'RPE 8',exact:true}).click();
        assert.equal(await first.locator('.st-rpe-button').textContent(),'8');
        if(unset==='check')await first.locator('.st-set-done').click();
        else {
          await first.locator('[data-field="factReps"]').fill('');
          await first.locator('[data-field="factReps"]').blur();
        }
        assert.equal(await first.locator('.st-rpe-button').textContent(),'—');
        if(unset==='check'){
          await first.locator('.st-set-done').click();
          await first.locator('.st-rpe-button').click();
        }
      }
      assert.deepEqual(errors,[]);await page.close();continue;
    }
    if(scenario.emptyFinish){
      await page.locator('.st-guided-finish').click();
      const reset=page.waitForRequest(r=>r.method()==='POST'&&r.postDataJSON().session?.guided_opened_at===null);
      await page.locator('.st-time-skip').click();
      const returned=(await reset).postDataJSON().session;
      assert.equal(returned.date,'');assert.equal(returned.guided_finished_at,null);
      assert.deepEqual(returned.exercises,start.session.exercises);
      await page.locator('.st-guided-entry').click();await template.click();
      await preview.locator('[data-field="factReps"]').first().click();
      const again=page.waitForRequest(r=>r.method()==='POST'&&r.postDataJSON().session?.guided_opened_at!=null);
      await page.getByRole('button',{name:'Выбрать сегодня',exact:true}).click();
      assert.equal((await again).postDataJSON().session.session_id,'prepared');
      assert.deepEqual(errors,[]);await page.close();continue;
    }
    if(scenario.expected){
      assert.equal(start.session.session_id,scenario.expected);
      if(scenario.exerciseQueue){
        const pull=start.session.exercises.find(item=>item.exercise_id==='pull');
        assert.equal(pull.sets[0].plan_weight,77);
        assert.equal(pull.sets[0].plan_reps,9);
      }else if(scenario.fillMissing){
        const bench=start.session.exercises.find(item=>item.exercise_id==='bench');
        const pull=start.session.exercises.find(item=>item.exercise_id==='pull');
        assert.equal(bench.sets[0].plan_weight,30);
        assert.equal(bench.sets[0].plan_reps,12);
        assert(pull.sets.some(set=>Number(set.plan_reps)>0));
      }else if(savedDraft.plan)assert(start.session.exercises.every(item=>item.sets[0].plan_reps===savedDraft.plan));
      if(savedDraft.weight)assert(start.session.exercises.every(item=>item.sets[0].plan_weight===savedDraft.weight));
    }
    else assert(!rows.some(day=>day.session_id===start.session.session_id));
    if(scenario.legacy||type===3)assert(start.session.exercises.every(item=>item.sets.some(set=>set.plan_reps>0)));
    if(scenario.legacy)assert.deepEqual(start.session.exercises.map(item=>item.sets[0].plan_reps),[9,8]);
    if(type===3)assert.deepEqual(start.session.exercises.map(item=>item.sets[0].plan_reps),[8,8]);
    if(type===4)assert(start.session.exercises.every(item=>item.sets.every(set=>set.plan_reps===10&&!set.fact_reps)));
    assert.equal(writes.filter(item=>item.session.guided_opened_at!=null).length,1);
    if(type===2){
      await page.getByRole('button',{name:'Свернуть тренировку',exact:true}).click();
      await page.waitForFunction(()=>!document.querySelector('.st-template-add-plan')?.disabled);
      await toolbar.locator('.st-journal-mode-mobile summary').click();
      await toolbar.locator('.st-journal-mode-mobile [data-journal-mode-choice="training"]').click();
      await page.locator('.st-history-row > article').first().waitFor({state:'attached'});
    }
    if(scenario.exerciseQueue){
      await page.getByRole('button',{name:'Завершить',exact:true}).click();
      const cancelled=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.guided_opened_at===null);
      await page.getByRole('button',{name:'Отменить тренировку',exact:true}).click();
      await cancelled;
      await page.locator('.st-guided-workout').waitFor({state:'detached'});
      await page.locator('[data-workout-id="upper-mixed"]').click();
      const pull=page.locator('.st-workout-overview article[data-exercise-id="pull"]');
      assert.equal(await pull.locator('input[data-field="planWeight"]').inputValue(),'77');
      assert.equal(await pull.locator('input[data-field="planReps"]').inputValue(),'9');
      assert.equal(rows.find(day=>day.session_id==='lower-planned').perExercise.pull.weight,'');
      await page.locator('.st-workout-overview').getByRole('button',{name:'Закрыть',exact:true}).click();
    }
    if(scenario.overnight){
      await page.getByRole('button',{name:'Свернуть тренировку',exact:true}).click();
      await page.clock.setFixedTime(new Date(tomorrow+'T12:00:00Z'));
      await page.getByRole('button',{name:'Продолжить тренировку',exact:true}).click();
      await page.locator('.st-guided-workout').waitFor();
      assert.equal(await template.count(),0);
      assert.equal(writes.length,1,'continuing after midnight reuses the saved workout without a new write');
      assert.equal(await page.locator('.st-guided-workout .st-journal-date-text').inputValue(),'15 дек / Вт');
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
      await assertFinishActions(page,scenario.width);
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
      for(const mode of ['exercise','training']){
        const modeButton=page.locator('.st-journal-account [data-mobile-journal-mode="'+mode+'"]');
        await modeButton.click();
        assert.equal(await modeButton.getAttribute('aria-pressed'),'true');
        assert.equal(await page.locator('#strength-app').getAttribute('data-journal-mode'),mode);
      }
      await page.locator('.st-journal-account [data-mobile-journal-mode="workouts"]').click();
      assert.equal(await page.locator('#strength-app').getAttribute('data-journal-mode'),'workouts');
      const created=page.waitForResponse(response=>response.request().method()==='POST'&&response.request().postDataJSON().session.session_id!==start.session.session_id);
      await toolbar.locator('.st-template-select > summary').click();
      await toolbar.getByRole('button',{name:'Добавить тренировку: Ноги',exact:true}).click();
      const addedBody=(await created).request().postDataJSON();
      const added=addedBody.session;
      assert.equal(added.queued_plan,true);
      assert.equal(addedBody.workout_type,2);
      assert.deepEqual(added.exercises.map(item=>item.exercise_id),catalogue[2]);
      await page.locator('.st-date-track [data-workout-id="'+added.session_id+'"]').waitFor({state:'attached'});
      await page.locator('.st-journal-account [data-mobile-journal-mode="training"]').click();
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
      await page.evaluate(()=>ST.setScale(150));
      const enlarged=await measureOverview();
      assert.deepEqual(enlarged,normal,'the open workout keeps its size when journal scale changes');
      assert(await page.locator('.st-guided-workout .st-grid-set input').evaluateAll(fields=>{
        const measure=document.createElement('canvas').getContext('2d');
        return fields.every(field=>{
          const style=getComputedStyle(field);
          measure.font=style.font;
          return measure.measureText(field.value).width<=field.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)+1;
        });
      }),'saved values fit their fields at fixed workout scale');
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
      assert.equal(await toolbar.locator('.st-journal-mode-mobile').getAttribute('open'),null,'outside tap closes settings');
      assert.notEqual(await toolbar.locator('.st-template-select').getAttribute('open'),null,'the same tap opens the template selector');
      await toolbar.getByRole('button',{name:'Редактировать',exact:true}).waitFor();
      if(evidence)await page.screenshot({path:path.join(evidence,'mobile-templates.png')});
    }
    if(scenario.label==='reuse'){
      await page.locator('.st-guided-workout .st-inline-add-exercise').click();
      const added=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session?.exercises.some(item=>item.exercise_id==='squat'));
      await page.locator('.st-session-exercise-result[data-exercise-id="squat"]').click();
      const addedSession=(await added).request().postDataJSON().session;
      assert.equal(addedSession.session_id,start.session.session_id);
      assert.equal(addedSession.exercises.length,start.session.exercises.length+1);
      assert(writes.every(item=>item.session),'adding an exercise should only write the workout');
      const fact=page.locator('.st-guided-workout input[data-field="factReps"]').first();
      const savedFact=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.exercises.some(item=>item.sets.some(set=>Number(set.fact_reps)===11)));
      await fact.fill('11');
      await fact.press('Tab');
      await savedFact;
      await page.getByRole('button',{name:'Завершить',exact:true}).click();
      await assertFinishActions(page,scenario.width);
      const finished=page.waitForResponse(response=>response.request().method()==='POST'&&
        response.request().postDataJSON().session.guided_finished_at!=null);
      await page.getByRole('button',{name:'Без времени',exact:true}).click();
      const session=(await finished).request().postDataJSON().session;
      assert.equal(session.actual_duration_minutes,null);
      assert.equal(session.session_id,start.session.session_id);
      assert.equal(session.date,today);
      assert(session.exercises.some(item=>item.sets.some(set=>Number(set.fact_reps)===11)));
    }
    assert.deepEqual(errors,[]);
    await page.close();
  }
  console.log('Guided start rejects past dates, skips incomplete records, reuses complete drafts and falls back when templates or formulas are unavailable.');
}finally{await browser.close();}
