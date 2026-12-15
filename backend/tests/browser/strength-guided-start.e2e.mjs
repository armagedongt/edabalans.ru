import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

const {chromium}=await import(process.env.PLAYWRIGHT_MODULE_URL||'playwright');
const root=new URL('../../app/static/',import.meta.url);
const html=await readFile(new URL('apps/strength.html',root),'utf8');
const origin='http://127.0.0.1:8897';
const today='2026-12-15', yesterday='2026-12-14';
const tomorrow='2026-12-16';
const opened=Date.parse(today+'T10:00:00Z');
const user={user_id:'guided-fixture',email:'guided@example.test',can_coach:true,can_calculate_progression:true};
const templates=['Верх','Ноги','Старая версия','Без истории'].map((title,i)=>({workout_type:i+1,title,active:true,sort_order:i+1}));
const catalogue={1:['bench','pull'],2:['squat','press'],3:['first','second'],4:['fresh-second','fresh-first']};
const exercise=id=>({exercise_id:id,exercise_name:id,active:true,source:'base',energy_category:'light',
  energy_unit:'reps',training:{rep_range:[10,12]}});
const draft=(session_id,session_number,date='',plan=12)=>({
  session_id,session_number,date,plan,workout_type:1,exercises:catalogue[1],
});
const scenarios=[
  {label:'incomplete',width:350, expected:null, active:'incomplete', legacy:true},
  {label:'reuse',width:1440, expected:'valid', drafts:[draft('valid',7)]},
  {label:'first plan after the last fact',width:350, expected:'next-plan', active:'old-active', drafts:[
    draft('old-active',3,today),draft('different-date',7,tomorrow),draft('earlier-blank',8,today,''),
    {...draft('next-plan',9,'',''),weight:42},draft('later-plan',10,today),draft('latest-plan',12),
  ]},
  {label:'confirmed future date',width:350, expected:'next-day-plan', date:tomorrow, drafts:[
    draft('today-plan',7,today),draft('next-day-plan',8,tomorrow),
  ]},
  {label:'unnumbered plan with an extra exercise',width:350, expected:'fresh-undated', drafts:[
    {...draft('fresh-undated',null),created_at:today+'T11:00:00Z',exercises:[...catalogue[1],'press']},
  ]},
  {label:'newest blank draft when no plan is scheduled',width:350, expected:'latest-blank', drafts:[
    draft('older-blank',7,today,''),draft('latest-blank',8,today,''),
  ]},
  {label:'switch',width:350, expected:null, active:'other'},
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
    const page=await browser.newPage({viewport:{width:scenario.width,height:900},timezoneId:'Europe/Moscow'});
    const writes=[],errors=[];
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
        if(action==='openUser')return route.fulfill({json:{ok:true,user}});
        if(action==='getWorkoutEnergy')return route.fulfill({json:{ok:true}});
        const type=Number(url.searchParams.get('type'))||1;
        if(scenario.type===type)return route.fulfill({status:503,json:{ok:false,error:'Тестовый сбой каталога'}});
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
    await template.click();
    assert.equal(await page.locator('.st-date-days [aria-pressed=true]').getAttribute('data-workout-date'),today);
    assert(await page.locator('.st-date-days [data-workout-date="'+yesterday+'"]').isDisabled());
    await page.locator('#st-session-date-text').fill('14.12.2026');
    await page.locator('#st-session-date-text').press('Enter');
    await page.getByRole('alert').filter({hasText:'Выберите сегодня или более позднюю дату.'}).waitFor();
    assert.equal(writes.length,0);
    if(scenario.legacy||type===4)await page.route('**/assets/strength-progression-model.mjs*',route=>route.abort());
    if(type===3)await page.route('**/assets/strength-progression-model.mjs*',()=>{});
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
    assert.deepEqual(errors,[]);
    await page.close();
  }
  console.log('Guided start rejects past dates, skips incomplete records, reuses complete drafts and falls back when templates or formulas are unavailable.');
}finally{await browser.close();}
