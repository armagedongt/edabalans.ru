const {test}=require('node:test'),assert=require('node:assert/strict');
const {completion,pastePlan,blankSets,parseRussianDate}=require('../app/static/strength-journal-model.js');
const {journalLayout,hasFact}=require('../app/static/strength-journal-model.js');
const plan={planWeight:60,planReps:8,factWeight:60,factReps:8};
test('completion compares weight before repetitions and leaves partial records neutral',()=>{
  for(const [weight,reps,expected] of [[60,8,'done'],[60,9,'over'],[61,6,'over'],[59,20,'under'],[60,7,'under'],['',8,'neutral'],[60,'','neutral']]){
    assert.equal(completion({...plan,factWeight:weight,factReps:reps}),expected);
  }
  assert.equal(completion({planWeight:0,planReps:10,factWeight:0,factReps:10}),'done');
});
test('paste replaces plan without mutating source or losing fact, effort or notes',()=>{
  const existing=[{planWeight:10,planReps:1,factWeight:20,factReps:5,rpe:9},{planWeight:11,planReps:2,factWeight:'',factReps:'',rpe:''}];
  const before=structuredClone(existing),copied=[{weight:30,reps:8}];
  const result=pastePlan(existing,copied);
  assert.equal(result.length,1);assert.equal(result[0].planWeight,30);assert.equal(result[0].planReps,8);
  assert.equal(result[0].factWeight,20);assert.equal(result[0].factReps,5);assert.equal(result[0].rpe,9);
  assert.deepEqual(existing,before);assert.deepEqual(copied,[{weight:30,reps:8}]);
});
test('paste never deletes already entered facts from extra sets',()=>{
  const result=pastePlan([{factWeight:10,factReps:1},{factWeight:20,factReps:2,rpe:7}], [{weight:30,reps:8}]);
  assert.equal(result.length,2);assert.equal(result[1].factWeight,20);assert.equal(result[1].planWeight,'');
});

test('a blank workout inherits every set role and count but no plan, fact or effort',()=>{
  const source=[{role:'warmup',planWeight:20,factWeight:20,rpe:10},{role:'work',planReps:8},
    {role:'warmup'},{role:'work'},{role:'work'}],before=structuredClone(source);
  const next=blankSets(source);
  assert.equal(next.length,5);assert.deepEqual(next.map(row=>row.role),source.map(row=>row.role));
  for(const [i,row] of next.entries()){
    assert.equal(row.set_number,i+1);assert.equal(row.completed,false);
    for(const key of ['planWeight','planReps','factWeight','factReps','rpe'])assert.equal(row[key],'');
  }
  next[0].role='work';assert.deepEqual(source,before);
  assert.equal(blankSets([]).length,4);assert(blankSets([]).every(row=>row.role==='work'));
  assert.equal(blankSets([{}])[0].role,'work','legacy unmarked sets stay working');
});

test('manual paste overwrites inherited roles with the copied plan and preserves extra facts',()=>{
  const existing=[{role:'warmup',factWeight:30,factReps:8,rpe:8},{role:'work'},
    {role:'warmup',factWeight:20,factReps:12,rpe:7}],before=structuredClone(existing);
  const copied=[{weight:40,reps:10,role:'work'},{weight:20,reps:10,role:'warmup'}],source=structuredClone(copied);
  const result=pastePlan(existing,copied);
  assert.deepEqual(result.map(row=>row.role),['work','warmup','warmup']);
  assert.equal(result[0].planWeight,40);assert.equal(result[0].factWeight,30);assert.equal(result[0].rpe,8);
  assert.equal(result[2].planWeight,'');assert.equal(result[2].factWeight,20);
  assert.deepEqual(existing,before);assert.deepEqual(copied,source);
});

test('Russian date entry preserves a real calendar date and rejects impossible input',()=>{
  assert.equal(parseRussianDate('21.10.2026'),'2026-10-21');
  assert.equal(parseRussianDate('29.02.2024'),'2024-02-29');
  assert.equal(parseRussianDate('  '),'');
  for(const value of ['29.02.2025','31.04.2026','00.10.2026','21.13.2026','21.10.0000','2026-10-21','1.2.2026','01.02.2026<script>'])assert.equal(parseRussianDate(value),null,value);
});

function journalFixture(){
  const ex=(id,plan='',fact='')=>({id,name:id,sets:[{planWeight:plan,planReps:plan===''?'':10,factWeight:fact,factReps:fact===''?'':10,rpe:''}]});
  const item=(id,order)=>({exercise_id:id,exercise_name:id,sort_order:order,active:true});
  return {sessions:[
    {session_id:'old-upper',workoutType:1,exercises:[ex('press',40,40),ex('curl',10,10),ex('retired',5,5)]},
    {session_id:'one-off',workoutType:3,exercises:[ex('curl',12,12)]},
    {session_id:'unperformed',workoutType:1,exercises:[ex('press')]},
    {session_id:'upper-next',workoutType:1,exercises:[ex('press',45),ex('curl',14)]},
    {session_id:'other-next',workoutType:2,exercises:[ex('curl',0),ex('legs',30)]},
  ],templates:[{workout_type:1,title:'Верх'},{workout_type:2,title:'Низ'},{workout_type:3,title:'Разовая',active:false}],
  catalogues:{1:[item('press',1),item('curl',2)],2:[item('legs',1),item('curl',2)]},
  catalogue:['press','curl','legs','retired'].map((id,i)=>item(id,i)),type:1,all:false,pendingIds:new Set(['unperformed','upper-next','other-next']),selectedIndex:3};
}
test('one exercise shares dense history across templates but its future plans keep their session identities',()=>{
  const input=journalFixture(),before=structuredClone(input),layout=journalLayout(input);
  assert.deepEqual(layout.upcoming,[3,4]);
  assert.deepEqual(layout.rows.find(r=>r.item.exercise_id==='curl').history,[0,1]);
  assert.deepEqual(layout.rows.find(r=>r.item.exercise_id==='press').history,[0]);
  assert.equal(layout.historyColumns,2);
  assert.equal(input.sessions[3].exercises[1].sets[0].planWeight,14);
  assert.equal(input.sessions[4].exercises[0].sets[0].planWeight,0);
  assert.deepEqual(input,before,'layout never rewrites saved workouts or templates');
});
test('All groups current template rows in order once, followed by exercises absent from all templates',()=>{
  const input=journalFixture();input.all=true;
  const rows=journalLayout(input).rows;
  assert.deepEqual(rows.map(r=>[r.item.exercise_id,r.group]),[['press','Верх'],['curl','Верх'],['legs','Низ'],['retired','Вне текущих шаблонов']]);
  input.catalogues[1]=input.catalogues[1].filter(i=>i.exercise_id!=='curl');
  const moved=journalLayout(input).rows;
  assert.deepEqual(moved.map(r=>r.item.exercise_id),['press','legs','curl','retired']);
  assert.deepEqual(moved.find(r=>r.item.exercise_id==='curl').history,[0,1]);
});
test('an unfinished current workout remains in its future column after facts start arriving',()=>{
  const input=journalFixture();
  input.sessions[3].exercises[0].sets[0].factWeight=45;
  assert(hasFact(input.sessions[3].exercises[0]));
  const layout=journalLayout(input);
  assert.deepEqual(layout.upcoming,[3,4]);
  assert(!layout.rows.some(r=>r.history.includes(3)));
});
test('a nonselected future session survives either a zero-weight-only or a reps-only plan',()=>{
  for(const partial of [{planWeight:0,planReps:''},{planWeight:'',planReps:12}]){
    const input=journalFixture();input.sessions[4].exercises=input.sessions[4].exercises.slice(0,1);
    Object.assign(input.sessions[4].exercises[0].sets[0],partial);
    assert.deepEqual(journalLayout(input).upcoming,[3,4],JSON.stringify(partial));
    Object.assign(input.sessions[4].exercises[0].sets[0],{planWeight:'',planReps:''});
    assert.deepEqual(journalLayout(input).upcoming,[3],'fully cleared nonselected plan stops occupying a column');
  }
});
test('new empty draft is visible, cleared unselected drafts do not occupy columns',()=>{
  const input=journalFixture();input.selectedIndex=2;
  assert.deepEqual(journalLayout(input).upcoming,[2,3,4]);
  input.selectedIndex=3;input.sessions[4].exercises[0].sets[0].planWeight='';input.sessions[4].exercises[0].sets[0].planReps='';
  input.sessions[4].exercises[1].sets[0].planWeight='';input.sessions[4].exercises[1].sets[0].planReps='';
  assert.deepEqual(journalLayout(input).upcoming,[3]);
});
test('calendar focuses the actual saved workout composition with only earlier exercise records for comparison',()=>{
  const input=journalFixture();input.focusId='one-off';
  const layout=journalLayout(input);
  assert.deepEqual(layout.rows.map(r=>r.item.exercise_id),['curl']);
  assert.deepEqual(layout.rows[0].history,[0]);
  assert.deepEqual(layout.upcoming,[1,3,4]);
});
