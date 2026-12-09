import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import test from 'node:test';

const window={};
for(const name of ['apps/dqs-category-rules.js','client-dashboard-data.js'])
  runInNewContext(readFileSync(new URL('../app/static/'+name,import.meta.url),'utf8'),{window});
const build=(source,diary={},strength={})=>window.ClientDashboardData.build(window.EdabalansDqsCategoryRows,source,diary,strength);

test('native DQS uses canonical fractional scores and ignores untouched zero rows',()=>{
  const result=build({start_date:'2026-09-17',days:{
    1:{p:[1.5],d:[true],updated:123},2:{p:Array(17).fill(0),d:[],updated:123},
    3:{p:[1,0,0,0,0,0,0,0,0,0,0,0,1],updated:456}
  }});
  assert.equal(result.records[0].total,4);
  assert.equal(result.records[0].scores[0],4);
  assert.equal(result.records[1].total,null);
  assert.equal(result.records[2].total,0);
  assert.equal(result.date(0).toISOString().slice(0,10),'2026-09-17');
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
