import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import test from 'node:test';

const window={};
for(const name of ['apps/dqs-category-rules.js','apps/dqs-scoring.js','client-dashboard-data.js'])
  runInNewContext(readFileSync(new URL('../app/static/'+name,import.meta.url),'utf8'),{window});
const build=(source,diary={},strength={})=>window.ClientDashboardData.build(window.EdabalansDqsCategoryRows,source,diary,strength);

const portions=values=>Array.from({length:17},(_,i)=>values[i]??0);
const diversity=indices=>Array.from({length:17},(_,i)=>indices.includes(i));

test('explicit current period anchors all dashboard dates without shifting native inputs',()=>{
 const r=build({start_date:'2026-12-09',days:{1:{p:portions([1]),d:diversity([])}}},{imported:{period_from:'2026-12-09',days:[{date:'2026-12-09',steps:5000}]}},{workouts:[{session_id:'earlier',date:'2026-09-01',status:'filled',exercises:[]},{session_id:'current',date:'2026-12-09',status:'filled',exercises:[]}]});
 assert.equal(r.date(0).toISOString().slice(0,10),'2026-12-09');assert.equal(r.records[0].p[0],1);assert.equal(r.records[0].steps,5000);assert.equal(r.records[0].strengthDisplay.length,1);assert.equal(r.records[0].strengthDisplay[0].id,'current');
});

test('incomplete food preserves source context without becoming a daily total',()=>{
 const r=build(null,{imported:{days:[{date:'2026-11-09',steps:0,kcal:500,protein:20,fat:10,carbs:80,food_complete:false,workouts_complete:false,closed:false,note:'Предварительная запись'}]}}).records[0];
 assert.equal(r.steps,0);assert.equal(r.kcal,null);assert.equal(r.protein,null);assert.equal(r.fat,null);assert.equal(r.carbs,null);
 assert.equal(r.training,null);assert.equal(r.dayClosed,false);assert.equal(r.foodComplete,false);assert.equal(r.workoutsComplete,false);assert.equal(r.note,'Предварительная запись');
 const complete=build(null,{imported:{days:[{date:'2026-11-09',kcal:0,protein:0,fat:0,carbs:0,food_complete:true,closed:true,activity:'Нет'}]}}).records[0];
 assert.equal(complete.kcal,0);assert.equal(complete.protein,0);assert.equal(complete.training,0);
});

test('native DQS uses canonical scores and ignores untouched zero rows',()=>{
  const result=build({start_date:'2026-09-17',days:{
    1:{p:portions([1.5]),d:diversity([0]),updated:123},2:{p:portions([]),d:diversity([]),updated:123},
    3:{p:portions({0:1,12:1}),d:diversity([]),updated:456}
  }});
  assert.equal(result.records[0].total,4);
  assert.equal(result.records[0].scores[0],4);
  assert.equal(result.records[1].total,null);
  assert.equal(result.records[2].total,0);
  assert.equal(result.date(0).toISOString().slice(0,10),'2026-09-17');
});

test('canonical rounding and diversity leaders replace the adapter formula',()=>{
  const result=build({start_date:'2026-09-17',days:{1:{p:portions({0:1.3,4:1,5:1,8:1,9:1,10:1}),d:diversity([4,5,8,9,10])}}});
  assert.equal(result.records[0].scores[0],3,'Native half-portion rounding is used');
  assert.equal(result.records[0].scores[4],3);
  assert.equal(result.records[0].scores[5],2,'Child flag is not an extra bonus');
  assert.equal(result.records[0].div,2,'Each leader group is counted once');
  assert.equal(result.records[0].total,15);
});

test('canonical zero and negative scores survive adapter projection',()=>{
  const result=build({start_date:'2026-09-17',days:{1:{p:portions({0:11,12:7}),d:diversity([])}}});
  assert.equal(result.records[0].scores[0],3,'Last step repeats beyond the score matrix');
  assert.equal(result.records[0].scores[1],0);
  assert.equal(result.records[0].scores[12],-14);
  assert.equal(result.records[0].total,-11);
});

test('unknown portions and applicable diversity stay unknown',()=>{
  const p=portions({0:1.5,4:1});p[1]=null;
  const d=diversity([]);d[4]=null;
  const result=build({start_date:'2026-09-17',days:{1:{p,d}}});
  assert.equal(result.records[0].p[1],null);
  assert.equal(result.records[0].scores[0],3);
  assert.equal(result.records[0].scores[1],null);
  assert.equal(result.records[0].scores[4],null);
  assert.equal(result.records[0].total,null);
  assert.equal(result.records[0].div,null);
  const sparse=build({start_date:'2026-09-17',days:{1:{p:[1.5],d:[true]}}});
  assert.equal(sparse.records[0].scores[0],4);
  assert.equal(sparse.records[0].scores[1],null);
  assert.equal(sparse.records[0].total,null,'Missing flags/portions are not filled with zero');
});

test('known portions do not make missing applicable diversity false',()=>{
  for(const d of [undefined,[],[false]]){
    const result=build({start_date:'2026-09-17',days:{1:{p:portions([1.5]),d}}});
    assert.equal(result.records[0].scores[0],d?.[0]===false?3:null);
    assert.equal(result.records[0].scores[1],null);
    assert.equal(result.records[0].total,null);
    assert.equal(result.records[0].div,null);
  }
});

test('dated source joins preserve missing/zero, step qualifiers, rest and actual training',()=>{
  const result=build(null,{imported:{days:[
    {date:'2026-11-09',steps:0,weight:60,activity:'Тренировка: нет'},
    {date:'2026-11-10',steps:3000,steps_qualifier:'>',activity:'Силовая 60 мин'},
    {date:'2026-11-11',training_sessions:[{type:'Swim',kcal_total:600,kcal_active:500}]}
  ]}});
  assert.equal(result.records[0].steps,0);
  assert.equal(result.records[0].trainingFact,0);
  assert.equal(result.records[0].training,0);
  assert.equal(result.records[0].kcal,null);
  assert.equal(result.records[1].steps,null);
  assert.equal(result.records[1].stepsLowerBound,3000);
  assert.equal(result.records[1].trainingFact,1);
  assert.equal(result.records[1].training,null);
  assert.equal(result.records[2].training,500);
  assert.equal(result.records[2].base,null);
});

test('server history applies chronologically without mutating original values or other clients',()=>{
  const diary={imported:{days:[{date:'2026-11-09',activity:'Walk'}]},training_corrections:[
    {date:'2026-11-09',key:'training',value:150,who:'Coach',at:'2026-12-01T10:00:00Z'},
    {date:'2026-11-09',key:'training',value:null,who:'Coach',at:'2026-12-01T11:00:00Z'}
  ]};
  const result=build(null,diary);
  assert.equal(result.edits[1].before,150);
  assert.equal(result.records[0].training,null);
  assert.equal(result.original[0].training,null);
  assert.equal(build(null,{}).edits.length,0);
});

test('clearing manually entered energy restores the original training fact',()=>{
  for(const activity of ['', 'Тренировка: нет', 'Walk']){
    const result=build(null,{imported:{days:[{date:'2026-11-09',activity}]},training_corrections:[
      {date:'2026-11-09',key:'training',value:150},
      {date:'2026-11-09',key:'training',value:null}
    ]});
    assert.equal(result.records[0].trainingFact,activity==='Walk'?1:activity?0:null);
  }
});

test('table_from hides earlier daily rows without discarding source for SMA',()=>{
  const result=build(null,{imported:{table_from:'2026-11-10',days:[
    {date:'2026-11-09',weight:60},{date:'2026-11-10',weight:61}
  ]}});
  assert.equal(result.tableFromIndex,1);
  assert.equal(result.records[0].weight,60);
});


test('meal projection keeps zero and unknown separate without replacing reported totals',()=>{
 const result=build(null,{imported:{days:[{date:'2026-11-09',kcal:1000,meals:{breakfast:100.4,lunch:500,dinner:null,snacks:0,count:3,reported_total:1000}},{date:'2026-11-10',meals:{breakfast:-1,lunch:'500',count:1.5}}]}});
 assert.equal(result.records[0].meals.breakfast,100.4);assert.equal(result.records[0].meals.snacks,0);assert.equal(result.records[0].meals.dinner,null);assert.equal(result.records[0].meals.reported_total,1000);assert.equal(result.records[0].kcal,1000,'A partial meal breakdown never replaces the daily reported intake');
 assert.equal(result.records[1].meals.breakfast,null);assert.equal(result.records[1].meals.lunch,null);assert.equal(result.records[1].meals.count,null);
});


test('strength facts join by date without requiring an RPE status and plans stay empty',()=>{
 const result=build(null,{}, {workouts:[
  {date:'2026-11-09',status:'planned',exercises:[{sets:[{plan_reps:10,fact_reps:8}]}]},
  {date:'2026-11-10',status:'planned',exercises:[{sets:[{plan_reps:10,fact_reps:''}]}]},
  {date:'2026-11-11',status:'filled',exercises:[]}
 ]});
 assert.equal(result.records[0].trainingName,'Силовая');assert.equal(result.records[0].trainingFact,1);assert.equal(result.records[0].training,null);
 assert.equal(result.records[1].trainingFact,null);assert.equal(result.records[1].trainingName,'');
 assert.equal(result.records[2].trainingFact,1);
});


test('training sources add distinct activities and match a linked strength session once',()=>{
 const strength={workouts:[{session_id:'s1',date:'2026-11-09',status:'filled',exercises:[]}]};
 const result=build(null,{imported:{days:[{date:'2026-11-09',training_sessions:[{strength_session_id:'s1',type:'Силовая',kcal_active:200,source_url:'https://example.test/a',start:'10:00'},{type:'Танцы',kcal_active:100,source_url:'https://example.test/b',start:'18:00'},{type:'Танцы',kcal_active:100,source_url:'https://example.test/b',start:'18:00'}]}]}},strength);
 assert.equal(result.records[0].training,300);assert.equal(result.records[0].strengthDisplay[0].energySource,'diary');assert.equal(result.records[0].strengthTotal,200);assert.equal(result.records[0].diaryTotal,100);
});
test('ambiguous strength match is unknown and explicit diary correction is additive',()=>{
 const strength={workouts:['a','b'].map(session_id=>({session_id,date:'2026-11-09',status:'filled',exercises:[]}))};
 const result=build(null,{imported:{days:[{date:'2026-11-09',training_sessions:[{type:'Силовая',kcal_active:200,source_url:'https://example.test/a',start:'10:00'}]}]}},strength);
 assert.equal(result.records[0].training,null);assert.equal(result.records[0].trainingConflict,true);
 const corrected=build(null,{imported:{days:[{date:'2026-11-09',activity:'Отдых'}]},training_corrections:[{date:'2026-11-09',key:'diaryTraining',value:100},{date:'2026-11-09',key:'diaryTrainingName',value:'Танцы'}]});
 assert.equal(corrected.records[0].training,100);assert.equal(corrected.records[0].trainingName,'Танцы');
});


test('manual extra energy remains additive to a known app workout',()=>{
 const diary={imported:{days:[{date:'2026-11-09',training_sessions:[{strength_session_id:'a',type:'Силовая',kcal_active:200,source_url:'https://example.test/a',start:'10:00'}]}]},training_corrections:[{date:'2026-11-09',key:'diaryTraining',value:150},{date:'2026-11-09',key:'diaryTrainingName',value:'Танцы'}]};
 const result=build(null,diary,{workouts:[{session_id:'a',date:'2026-11-09',status:'filled',exercises:[]}]});
 assert.equal(result.records[0].strengthTotal,200);assert.equal(result.records[0].diaryTotal,150);assert.equal(result.records[0].training,350);
});


test('two unlinked diary strength sessions are not silently collapsed to one app session',()=>{
 const result=build(null,{imported:{days:[{date:'2026-11-09',training_sessions:[{type:'Силовая',kcal_active:200,source_url:'https://example.test/a',start:'10:00'},{type:'Силовая',kcal_active:100,source_url:'https://example.test/b',start:'18:00'}]}]}},{workouts:[{session_id:'a',date:'2026-11-09',status:'filled',exercises:[]}]});
 assert.equal(result.records[0].training,null);assert.equal(result.records[0].trainingConflict,true);assert.equal(result.records[0].diaryDisplay.length,2);
});


test('newly extended empty days accept manual diary activity without an import',()=>{
 const row={training:null,trainingName:'',diaryTraining:150,diaryTrainingName:'Танцы'};
 window.ClientDashboardData.refreshTrainingFact(row);
 assert.equal(row.training,150);assert.equal(row.trainingName,'Танцы');assert.equal(row.trainingFact,1);
});


test('legacy name corrections still control presence and preserve baseline when cleared',()=>{
 for(const [activity,value,want] of [['','Танцы',1],['Walk','Тренировка: нет',0],['Walk','',1]]){
  const result=build(null,{imported:{days:[{date:'2026-11-09',activity}]},training_corrections:[{date:'2026-11-09',key:'trainingName',value}]});
  assert.equal(result.records[0].trainingFact,want,activity+' → '+value);
 }
});


test('session tags preserve manual additions, distinct identity and safe text', async()=>{
 const {workoutItems,workoutTags}=await import('../app/static/client-dashboard-workout-tags.mjs');
 const r={trainingFact:1,strengthDisplay:[{id:'s1',label:'Силовая',kcal:100,source:'strength'}],diaryDisplay:[],diaryTrainingName:'Плавание',diaryTraining:200,training:300};
 const before=JSON.stringify(r),items=workoutItems(r);
 assert.equal(items.length,2);assert.equal(items[1].kcal,200);assert.equal(items[0].id,'s1');assert.equal(JSON.stringify(r),before);
 const sameType=workoutItems({...r,diaryTrainingName:'Силовая'});assert.equal(sameType.length,2,'Explicit diary energy remains a separate activity even with the same type');assert.equal(sameType[1].kcal,200);
 const restored=workoutItems({trainingFact:1,workouts:items});assert.deepEqual(restored,items);
 const unsafe=workoutTags({trainingFact:1,workouts:[{id:'"onclick="bad',label:'<img src=x>',details:'<script>bad</script>'}]},0);
 assert.ok(!unsafe.includes('<img'));assert.ok(!unsafe.includes('"onclick="bad'));
 assert.equal(workoutTags({...r,trainingFact:0},0),'');
});


test('explicit session identities survive equal legacy source/time/type and retries deduplicate',()=>{
 const one={id:'session-one',start:'08:00',type:'Плавание',source_url:'https://example.test/diary',kcal_active:100};
 const two={...one,id:'session-two',kcal_active:200};
 const result=build(null,{imported:{days:[{date:'2026-11-09',training_sessions:[one,two,one]}]}});
 assert.equal(result.records[0].diaryDisplay.length,2);
 assert.equal(result.records[0].training,300);
 assert.deepEqual(Array.from(result.records[0].diaryDisplay,x=>x.id),['session-one','session-two']);
});
