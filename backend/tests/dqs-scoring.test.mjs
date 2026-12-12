import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import test from 'node:test';

const window={};
for(const name of ['dqs-category-rules.js','dqs-scoring.js'])
  runInNewContext(readFileSync(new URL('../app/static/apps/'+name,import.meta.url),'utf8'),{window});
const categories=window.EdabalansDqsCategoryRows;
const scoring=window.EdabalansDqsScoring.create(categories);
const blank=()=>({p:Array(17).fill(0),d:categories.map(c=>['self','leader'].includes(c.diversity)?false:null)});

test('half portions, marginal penalties and portions beyond the matrix match DQS rules',()=>{
  assert.equal(scoring.calcPortionScore(0,3.5),6.5);
  assert.equal(scoring.calcPortionScore(4,4.5),4.5);
  assert.equal(scoring.calcPortionScore(3,8.5),-1);
  assert.equal(scoring.calcPortionScore(6,3),1);
  assert.equal(scoring.calcPortionScore(12,5.5),-11);
  assert.equal(scoring.calcPortionScore(16,100),-200);
  assert.equal(scoring.calcPortionScore(0,0),0);
  assert.equal(scoring.calcPortionScore(0,-1),0);
});

test('native fraction rounding remains stable at the half step',()=>{
  assert.equal(scoring.calcPortionScore(0,.25),1);
  assert.equal(scoring.calcPortionScore(0,1.25),3);
  assert.equal(scoring.calcPortionScore(0,1.00000000001),2);
});

test('shared dairy/garnish diversity counts their leaders once, never their children',()=>{
  const day=blank();day.p[4]=4.5;day.p[5]=3;day.p[8]=1.5;
  day.d[4]=day.d[5]=day.d[8]=day.d[9]=true;
  const result=scoring.evaluateDay(day);
  assert.equal(result.scores[4],5.5);
  assert.equal(result.scores[5],1);
  assert.equal(result.scores[8],4);
  assert.equal(result.scores[9],0);
  assert.equal(result.div,2);
  assert.equal(result.total,10.5);
});

test('known zero is a measurement; absent portions and unknown diversity stay unknown',()=>{
  const empty=scoring.evaluateDay(blank());assert.equal(empty.total,0);assert.equal(empty.div,0);assert.equal(empty.scores[0],0);
  const absent=scoring.evaluateDay(null);assert(absent.scores.every(v=>v===null));assert.equal(absent.total,null);assert.equal(absent.div,null);
  const day=blank();day.p[0]=1;day.d[0]=null;
  const result=scoring.evaluateDay(day);
  assert.equal(result.portionScores[0],2);assert.equal(result.scores[0],null);
  assert.equal(result.scores[6],0);assert.equal(result.total,null);assert.equal(result.div,null);
  day.d[0]=false;assert.equal(scoring.evaluateDay(day).total,2);
  day.p[0]=null;assert.equal(scoring.evaluateDay(day).scores[0],null);
});

test('calculation preserves its input and does not inherit caller mutations of the rule table',()=>{
  const day=blank(),before=JSON.stringify(day);scoring.evaluateDay(day);assert.equal(JSON.stringify(day),before);
  const rows=structuredClone(categories),engine=window.EdabalansDqsScoring.create(rows);
  rows[0].scores[0]=99;assert.equal(engine.calcPortionScore(0,1),2);
});

test('the native application delegates all four existing calculation entry points to the common engine',()=>{
  const html=readFileSync(new URL('../app/static/apps/dqs.html',import.meta.url),'utf8');
  const code=html.slice(html.indexOf('function getPortionStepScore('),html.indexOf('function calcGroupTotal('));
  const calls=[],methods=['getPortionStepScore','calcPortionScore','calcCategoryTotal','calcDayTotal'];
  const context={APP_CONTEXT:{},DQS_SCORING:Object.fromEntries(methods.map((name,i)=>[name,(...args)=>{calls.push([name,args]);return 100+i;}]))};
  runInNewContext(code,context);const day=blank();
  assert.equal(context.getPortionStepScore(2,3),100);
  assert.equal(context.calcPortionScore(4,1.5),101);
  assert.equal(context.calcCategoryTotal(day,4),102);
  assert.equal(context.calcDayTotal(day),103);
  assert.deepEqual(calls.map(c=>c[0]),methods);
  assert.equal(calls[2][1][0],day);
});

test('native loader does not reuse the previous cached rules without diversity metadata',()=>{
  const html=readFileSync(new URL('../app/static/apps/dqs.html',import.meta.url),'utf8');
  const scripts=[...html.matchAll(/<script src="([^"]+)"/g)].map(m=>m[1]);
  const urls=['dqs-category-rules.js','dqs-scoring.js'].map(name=>scripts.find(url=>url.includes('/apps/'+name)));
  assert(urls.every(Boolean));
  const versions=urls.map(url=>new URL(url,'https://example.test').searchParams.get('v'));
  assert(versions[0]&&versions[0]===versions[1]);
  assert.notEqual(urls[0],'/apps/dqs-category-rules.js');
  const day=blank();day.p[0]=1.5;day.d[0]=true;
  assert.equal(scoring.evaluateDay(day).total,4);
  assert.equal(scoring.evaluateDay(day).div,1);
});
