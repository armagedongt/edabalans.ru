import {readFile} from 'node:fs/promises';
import assert from 'node:assert/strict';

const {chromium}=await import(process.env.PLAYWRIGHT_MODULE_URL||'playwright');
const assets=new URL('../../app/static/',import.meta.url);
const html=await readFile(new URL('apps/strength.html',assets),'utf8');
const origin='http://127.0.0.1:8823';
const workoutTypes=[{workout_type:1,title:'Верх',active:true},{workout_type:2,title:'Низ',active:true}];
const exercise={exercise_id:'bench-press',exercise_name:'Жим штанги',source:'base',active:true,sort_order:1};
const user={user_id:'fixture',email:'future@example.test',can_coach:true,can_calculate_progression:true};
let version=1,writes=[];
let sessions=[
  {session_id:'done',workout_type:1,session_number:75,date:'2026-12-03',source:'app',weight:60},
  {session_id:'first',workout_type:1,session_number:null,date:'',source:'app',created_at:'2026-12-04T10:00:00Z',weight:0},
  {session_id:'second',workout_type:2,session_number:null,date:'',source:'app',created_at:'2026-12-04T11:00:00Z',weight:20},
];
function workout(type,catalogOnly=false) {
  const rows=catalogOnly?[]:sessions;
  return {version,selected_type:type,workout_types:workoutTypes,exercise_catalog:[exercise],sessions:rows,
    session_exercises:rows.map(row=>({session_id:row.session_id,...exercise})),
    sets:rows.map(row=>({session_id:row.session_id,exercise_id:exercise.exercise_id,
      set_number:1,role:'work',plan_weight:row.weight,plan_reps:8}))};
}
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:1440,height:950}});
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.clock.setFixedTime(new Date('2026-12-05T12:00:00Z'));
  await page.route(origin+'/**',async route=>{
    const url=new URL(route.request().url()),request=route.request();
    if(url.pathname==='/training')return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><script>window.EdabalansIdentity={source:"native",email:"future@example.test"};</script>'+html});
    if(url.pathname==='/api/apps/strength'){
      if(request.method()==='GET')return route.fulfill({json:{ok:true,user,workout:workout(Number(url.searchParams.get('type'))||1,url.searchParams.has('catalog_only'))}});
      const body=request.postDataJSON();
      writes.push(body);
      version++;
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
      const [done,first,second,created]=sessions;
      const session={...second,session_number:76,date:body.session.date,weight:first.weight};
      sessions=[done,session,{...second,session_id:'remaining'},created];
      return route.fulfill({json:{ok:true,version,session,workout:workout(2)}});
    }
    const asset=new URL(url.pathname.replace(/^\/(assets\/)?/,''),assets);
    try{
      const extension=asset.pathname.split('.').at(-1);
      return route.fulfill({contentType:({js:'text/javascript',mjs:'text/javascript',css:'text/css',svg:'image/svg+xml',woff2:'font/woff2'})[extension]||'application/octet-stream',body:await readFile(asset)});
    }catch{return route.abort();}
  });
  await page.goto(origin+'/training');
  await page.getByRole('button',{name:'Низ',exact:true}).click();
  const snapshots=()=>page.locator('article[data-exercise-id="bench-press"] [data-field="planWeight"]').evaluateAll(fields=>fields.map(field=>field.value));
  assert.deepEqual(await snapshots(),['60','0','20']);
  const drafts=page.getByRole('button',{name:'Выбрать черновик',exact:true});
  assert.equal(await drafts.count(),2);
  assert.deepEqual(await drafts.allTextContents(),['','']);
  await page.getByRole('button',{name:'Новая тренировка',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('[aria-label="Выбрать черновик"]').length===3);
  assert(!writes[0].start_from_queue);
  await page.getByRole('button',{name:'Календарь тренировки',exact:true}).nth(1).click();
  await page.getByRole('button',{name:'Выбрать сегодня',exact:true}).click();
  await page.getByRole('button',{name:'Выбрать тренировку №76',exact:true}).waitFor();
  assert.equal(await drafts.count(),2);
  assert.deepEqual(await snapshots(),['60','0','20','']);
  const number=page.getByRole('button',{name:'Выбрать тренировку №76',exact:true});
  await number.click();
  const overview=page.getByRole('dialog',{name:'Тренировка №76'});
  await overview.waitFor();
  assert.equal(await number.getAttribute('aria-expanded'),'true');
  assert((await overview.getByRole('heading',{level:3}).count())>0);
  assert.equal(await overview.getByRole('columnheader',{name:'Факт',exact:true}).count(),0);
  await page.keyboard.press('Escape');
  await overview.waitFor({state:'hidden'});
  const controls=await page.locator('.st-progression-toggle,.st-view-toggle,.st-toolbar-add').evaluateAll(nodes=>nodes.map(node=>node.className));
  assert.deepEqual(controls,['st-progression-toggle','st-view-toggle','st-toolbar-add']);
  assert.equal(await page.locator('.st-toolbar-add svg').count(),1);
  assert.deepEqual(errors,[]);
  console.log('Undated drafts and per-exercise plan queue PASS');
}finally{await browser.close();}
