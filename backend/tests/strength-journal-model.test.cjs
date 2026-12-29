const {test}=require('node:test'),assert=require('node:assert/strict');
const {completion,pastePlan,blankSets,parseRussianDate}=require('../app/static/strength-journal-model.js');
const {journalLayout,hasFact,displayNumbers,workoutLayout,exerciseSkipped}=require('../app/static/strength-journal-model.js');
const plan={planWeight:60,planReps:8,factWeight:60,factReps:8};
test('completion compares weight before repetitions and leaves partial records neutral',()=>{
  for(const [weight,reps,expected] of [[60,8,'done'],[60,9,'over'],[61,6,'over'],[59,20,'under'],[60,7,'under'],['',8,'neutral'],[60,'','neutral']]){
    assert.equal(completion({...plan,factWeight:weight,factReps:reps}),expected);
  }
  assert.equal(completion({planWeight:0,planReps:10,factWeight:0,factReps:10}),'done');
  assert.equal(completion({planWeight:'',planReps:10,factWeight:'',factReps:10}),'done');
  for(const factWeight of [0,15]){
    const partial={planWeight:'',planReps:10,factWeight,factReps:10};
    assert.equal(completion(partial),'neutral');
    assert.equal(completion({...partial,completed:true}),'done');
    assert.equal(completion({...partial,completed:true,factReps:9}),'neutral');
  }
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
  catalogue:['press','curl','legs','retired'].map((id,i)=>item(id,i)),type:1,all:false,compact:true,pendingIds:new Set(['unperformed','upper-next','other-next']),selectedIndex:3,today:'2026-12-02'};
}
test('template rows pack global exercise records including empty cards and two independent future plans',()=>{
  const input=journalFixture(),before=structuredClone(input),layout=journalLayout(input);
  assert.deepEqual(layout.rows.map(r=>r.item.exercise_id),['press','curl']);
  assert.deepEqual(layout.rows.find(r=>r.item.exercise_id==='curl').indices,[0,1,3,4]);
  assert.deepEqual(layout.rows.find(r=>r.item.exercise_id==='press').indices,[0,2,3]);
  assert.equal(layout.aligned,false);
  assert.equal(input.sessions[3].exercises[1].sets[0].planWeight,14);
  assert.equal(input.sessions[4].exercises[0].sets[0].planWeight,0);
  assert.deepEqual(input,before,'layout never rewrites saved workouts or templates');
});

test('a template filters exercises across every workout, while compact only removes gaps',()=>{
 const input=journalFixture();input.compact=false;
 input.sessions.forEach((s,i)=>{s.number=i+1;s.date='2026-12-03';});
 input.sessions.push({session_id:'unrelated-legs',number:6,workoutType:2,exercises:[{id:'legs',sets:[{factWeight:50,factReps:10}]}]});
 input.sessions.push({session_id:'empty-after-move',number:7,date:'',workoutType:1,exercises:[]});input.pendingIds.add('empty-after-move');
 const before=structuredClone(input),normal=journalLayout(input);
 assert.deepEqual(normal.rows.map(r=>r.item.exercise_id),['press','curl']);
 assert.deepEqual(normal.indices,[0,1,2,3,4],'foreign one-off and future plans included; unrelated/empty workouts excluded');
 assert(normal.rows.every(row=>JSON.stringify(row.indices)==='[0,1,2,3,4]'));
 input.compact=true;const compact=journalLayout(input);
 assert.deepEqual(compact.indices,normal.indices,'the switch never changes selected workout identities');
 for(const row of compact.rows){
  const id=row.item.exercise_id;
  assert.deepEqual(row.indices.filter(i=>i>=0&&input.sessions[i].exercises.some(e=>e.id===id)),normal.indices.filter(i=>input.sessions[i].exercises.some(e=>e.id===id)));
 }
 assert.deepEqual(compact.rows.find(r=>r.item.exercise_id==='press').indices,[0,2,3]);
 assert.deepEqual(compact.rows.find(r=>r.item.exercise_id==='curl').indices,[0,1,3,4]);
 input.compact=false;assert.deepEqual(input,before,'neither view changes plans, facts, dates or template membership');
});

test('changing the filter composition selects existing history without rewriting old workouts',()=>{
 const input=journalFixture();input.compact=false;const sessions=structuredClone(input.sessions);
 input.catalogues[1]=[input.catalogues[2][0]];
 const layout=journalLayout(input);
 assert.deepEqual(layout.rows.map(row=>row.item.exercise_id),['legs']);assert.deepEqual(layout.indices,[4]);
 assert.deepEqual(input.sessions,sessions);
});
test('All groups current template rows in order once, followed by exercises absent from all templates',()=>{
  const input=journalFixture();input.all=true;input.compact=false;
  const rows=journalLayout(input).rows;
  assert.deepEqual(rows.map(r=>[r.item.exercise_id,r.group]),[['press','Верх'],['curl','Верх'],['legs','Низ'],['retired','Вне текущих шаблонов']]);
  input.catalogues[1]=input.catalogues[1].filter(i=>i.exercise_id!=='curl');
  const moved=journalLayout(input).rows;
  assert.deepEqual(moved.map(r=>r.item.exercise_id),['press','legs','curl','retired']);
  assert.deepEqual(moved.find(r=>r.item.exercise_id==='curl').indices,[0,1,3,4]);
  assert(rows.every(row=>row.indices.length===4),'All aligns the columns of workouts with content');
});
test('foreign workouts require a matching exercise with actual content in both views',()=>{
  const input=journalFixture();
  input.sessions.push({session_id:'legs-with-removed-upper-exercise',number:37,workoutType:2,
    exercises:[{id:'legs',sets:[{factReps:10}]}],removedExerciseIds:['curl']});
  input.sessions.push({session_id:'legs-with-blank-upper-exercise',workoutType:2,
    exercises:[{id:'curl',sets:[{}]},{id:'legs',sets:[{planReps:12}]}]});
  input.sessions.push({session_id:'foreign-note',workoutType:2,exercises:[{id:'curl',sets:[],note:'Note'}]});
  input.sessions.push({session_id:'foreign-done',workoutType:2,exercises:[{id:'curl',sets:[{completed:true}]}]});
  const before=structuredClone(input.sessions);
  for(const compact of [false,true]){
    input.compact=compact;
    const layout=journalLayout(input);
    assert(!layout.indices.includes(5),'a deletion in another template must not create a column');
    assert(!layout.indices.includes(6),'a blank matching card in another template must not reserve space');
    assert(layout.indices.includes(1),'recorded facts in another template remain visible');
    assert(layout.indices.includes(4),'a matching plan without a date remains visible');
    assert(layout.indices.includes(7),'a matching note remains visible');
    assert(layout.indices.includes(8),'a matching completion mark remains visible');
    input.blankEdit={sessionId:input.sessions[6].session_id,exerciseId:'curl'};
    assert(journalLayout(input).indices.includes(6),'a card just added by the user stays available for entry');
    input.blankEdit=null;
  }
  assert.deepEqual(input.sessions,before);
});

test('entering facts preserves card order and does not change the stored plan identities',()=>{
  const input=journalFixture();
  const before=journalLayout(input).rows.map(r=>r.indices);
  input.sessions[3].exercises[0].sets[0].factWeight=45;
  assert(hasFact(input.sessions[3].exercises[0]));
  const layout=journalLayout(input);
  assert.deepEqual(layout.rows.map(r=>r.indices),before);
});
test('a nonselected future session survives either a zero-weight-only or a reps-only plan',()=>{
  for(const partial of [{planWeight:0,planReps:''},{planWeight:'',planReps:12}]){
    const input=journalFixture();input.sessions[4].exercises=input.sessions[4].exercises.slice(0,1);
    Object.assign(input.sessions[4].exercises[0].sets[0],partial);
    assert(journalLayout(input).rows.find(r=>r.item.exercise_id==='curl').indices.includes(4),JSON.stringify(partial));
    Object.assign(input.sessions[4].exercises[0].sets[0],{planWeight:'',planReps:''});
    assert(!journalLayout(input).rows.find(r=>r.item.exercise_id==='curl').indices.includes(4),'clearing a foreign plan hides the now-empty card');
    input.sessions[4].workoutType=input.type;
    assert(journalLayout(input).rows.find(r=>r.item.exercise_id==='curl').indices.includes(4),'an empty card in its own template stays editable');
  }
});
test('an explicitly removed card leaves room for the empty cell and the add action',()=>{
  const input=journalFixture();input.selectedIndex=2;input.compact=false;
  assert(journalLayout(input).rows.find(r=>r.item.exercise_id==='press').indices.includes(2));
  input.sessions[4].workoutType=input.type;
  input.selectedIndex=3;input.sessions[4].exercises[0].sets[0].planWeight='';input.sessions[4].exercises[0].sets[0].planReps='';
  input.sessions[4].exercises[1].sets[0].planWeight='';input.sessions[4].exercises[1].sets[0].planReps='';
  assert(journalLayout(input).rows.find(r=>r.item.exercise_id==='curl').indices.includes(4));
  input.sessions[4].exercises=[];
  input.sessions[4].removedExerciseIds=['curl'];
  assert(journalLayout(input).rows.find(r=>r.item.exercise_id==='curl').indices.includes(4),'explicit removal remains restorable even after the last exercise is removed');
  input.focusId=input.sessions[4].session_id;
  assert(journalLayout(input).indices.includes(4),'the lower add action stays available when the calendar focuses the emptied workout');
});

test('a completely empty saved workout creates no phantom template placeholders beside the next workout',()=>{
 for(const date of ['', '2026-12-01', '2026-12-02', '2026-12-04']){
  const input=journalFixture();
  input.sessions.push({session_id:'empty-after-move',number:34,date,workoutType:1,exercises:[]});
  input.pendingIds.add('empty-after-move');input.selectedIndex=5;
  const before=structuredClone(input.sessions),layout=journalLayout(input);
  assert(layout.rows.every(row=>!row.indices.includes(5)),'empty workout must not reserve a place in '+date);
  assert(layout.rows.find(row=>row.item.exercise_id==='press').indices.includes(2),'saved blank exercise cards remain visible');
  assert.deepEqual(input.sessions,before,'projection does not delete or renumber the empty stored workout');
 }
});
test('calendar focuses the saved composition while comparison still follows exercise identity',()=>{
  const input=journalFixture();input.focusId='one-off';
  const layout=journalLayout(input);
  assert.deepEqual(layout.rows.map(r=>r.item.exercise_id),['curl']);
  assert(layout.rows[0].indices.includes(0));
  assert(layout.rows[0].indices.includes(1));
});
test('All sorts separate workouts by globally assigned number regardless of missing or repeated dates',()=>{
 const input=journalFixture();input.all=true;input.compact=false;
 input.sessions.forEach((s,i)=>{s.number=[9,2,5,7,3][i];s.date=i%2?'':'2026-12-03';});
 assert.deepEqual(journalLayout(input).indices,[1,4,3,0]);
 assert(journalLayout(input).rows.every(row=>JSON.stringify(row.indices)==='[1,4,3,0]'));
});
test('template views order dated sessions by date and keep matching record identities',()=>{
 const input=journalFixture();
 input.templateOnly=true;
 input.sessions[0].number=15;
 input.sessions[0].date='2026-10-29';
 input.sessions[2].number=35;
 input.sessions[2].date='2026-12-09';
 input.sessions[3].number=51;
 input.sessions[3].date='2026-11-02';
 for(const compact of [false,true]){
  const layout=journalLayout({...input,compact});
  assert.deepEqual(layout.indices,[0,3,2]);
  assert.deepEqual(layout.rows.find(row=>row.item.exercise_id==='press').indices,[0,3,2]);
  assert.deepEqual(layout.rows.find(row=>row.item.exercise_id==='curl').indices,compact?[0,3]:[0,3,2]);
 }
});
test('display numbering skips empty workouts and closes deleted positions without changing saved identities',()=>{
 const first={session_id:'upper',number:90,workoutType:1,date:'2026-12-03',exercises:[{sets:[{planReps:10}]}]};
 const removed={session_id:'removed',number:91,workoutType:1,date:'2026-12-04',exercises:[{note:'Сделал'}]};
 const datedEmpty={session_id:'dated-empty',number:92,date:'2026-12-04',exercises:[]};
 const undatedEmpty={session_id:'undated-empty',number:93,date:'',exercises:[{sets:[{}]}]};
 const last={session_id:'lower',number:94,workoutType:2,date:'',exercises:[{sets:[{factWeight:0,factReps:10}]}]};
 const draft={session_id:'plan',number:null,workoutType:2,date:'',exercises:[{sets:[{planReps:10}]}]};
 const sessions=[last,undatedEmpty,draft,first,datedEmpty];
 const before=structuredClone(sessions);
 assert.deepEqual([...displayNumbers(sessions)],[[90,1],[94,2]]);
 assert.deepEqual([...displayNumbers([...sessions,removed])],[[90,1],[91,2],[94,3]]);
 assert.deepEqual(sessions,before);
 datedEmpty.exercises.push({sets:[{planWeight:0}]});
 assert.deepEqual([...displayNumbers(sessions)],[[90,1],[92,2],[94,3]]);
});
test('All hides empty workouts in both views and keeps plans, fact and notes',()=>{
 const input=journalFixture();input.all=true;input.compact=false;
 input.sessions[0].exercises.push({id:'legs',sets:[]});
 input.sessions.push({session_id:'empty-after-cleanup',number:29,date:'2026-11-30',workoutType:1,exercises:[],removedExerciseIds:['curl']});
 input.sessions.push({session_id:'note-only',workoutType:1,exercises:[{id:'press',sets:[],coachNote:'Проверить технику'}]});
 input.sessions.push({session_id:'fact-only',workoutType:2,exercises:[{id:'legs',sets:[{factWeight:0,factReps:10}]}]});
 const before=structuredClone(input.sessions);
 assert.deepEqual(journalLayout(input).indices,[0,1,3,4,6,7]);
 input.compact=true;
 const layout=journalLayout(input);
 assert.deepEqual(layout.indices,[0,1,3,4,6,7]);
 assert.deepEqual(layout.rows.find(row=>row.item.exercise_id==='legs').indices,[4,7]);
 assert.deepEqual(layout.rows.find(row=>row.item.exercise_id==='press').indices,[0,3,6]);
 assert.deepEqual(layout.rows.find(row=>row.item.exercise_id==='curl').indices,[0,1,3,4]);
 assert.deepEqual(input.sessions,before,'hiding empty cards never changes the stored workouts');
});

test('performed history contains only exercises and cards with actual repetitions',()=>{
 const input=journalFixture();
 Object.assign(input,{all:true,performedOnly:true,compact:true});
 const layout=journalLayout(input);
 assert.deepEqual(layout.rows.map(row=>row.item.exercise_id),['press','curl','retired']);
 assert.deepEqual(layout.indices,[0,1]);
 assert.deepEqual(layout.rows.find(row=>row.item.exercise_id==='curl').indices,[0,1]);
});

test('All hides a cleared workout while a focused workout can still restore removed exercises',()=>{
 const input=journalFixture();input.all=true;input.compact=true;
 input.sessions[4].exercises=[];
 input.sessions[4].removedExerciseIds=['curl'];
 const selected=input.sessions[3].exercises.find(exercise=>exercise.id==='curl');
 selected.planCleared=true;
 selected.sets=[];
 const row=journalLayout(input).rows.find(item=>item.item.exercise_id==='curl');
 assert.deepEqual(row.indices,[0,1]);
 input.compact=false;
 assert(!journalLayout(input).indices.includes(4));
 input.focusId=input.sessions[4].session_id;
 assert(journalLayout(input).indices.includes(4));
});

test('a blank card just added in compact All stays available for entry',()=>{
 const input=journalFixture();input.all=true;input.compact=true;
 input.sessions[0].exercises.push({id:'legs',sets:[]});
 input.blankEdit={sessionId:'old-upper',exerciseId:'legs'};
 assert.deepEqual(journalLayout(input).rows.find(row=>row.item.exercise_id==='legs').indices,[0,4]);
 input.sessions[0].exercises.find(exercise=>exercise.id==='legs').planCleared=true;
 assert.deepEqual(journalLayout(input).rows.find(row=>row.item.exercise_id==='legs').indices,[4]);
 input.sessions[0].exercises.find(exercise=>exercise.id==='legs').planCleared=false;
 input.blankEdit=null;
 assert.deepEqual(journalLayout(input).rows.find(row=>row.item.exercise_id==='legs').indices,[4]);
});

test('compacting a workout drops a deleted slot and keeps its restore marker in storage',()=>{
  const input=journalFixture();
  const day=input.sessions[3];
  day.exercises=day.exercises.filter(exercise=>exercise.id!=='curl');
  day.removedExerciseIds=['curl'];
  input.compact=true;
  const layout=journalLayout(input);
  assert(!layout.rows.find(row=>row.item.exercise_id==='curl').indices.includes(3));
  assert(layout.indices.includes(3),'the remaining workout still appears');
  assert.deepEqual(day.removedExerciseIds,['curl']);
  day.exercises=[];
  assert(!journalLayout(input).indices.includes(3),'an emptied workout reserves no history column');
  input.focusId=day.session_id;
  assert(journalLayout(input).indices.includes(3),'focused empty workout can still add or restore exercises');
});

test('a removed exercise leaves no placeholder row when no workout displays it',()=>{
  const input=journalFixture();
  input.sessions=input.sessions.filter(day=>day.workoutType===1);
  for(const day of input.sessions)day.exercises=day.exercises.filter(exercise=>exercise.id!=='curl');
  input.sessions[0].removedExerciseIds=['curl'];
  for(const compact of [false,true]){
    input.compact=compact;
    const layout=journalLayout(input);
    assert.deepEqual(layout.rows.map(row=>row.item.exercise_id),['press']);
    assert(layout.indices.includes(0),'the workout can still be opened');
  }
});

test('workout columns include drafts, with newer dates on the right and distinct sessions on the same day',()=>{
  const input=journalFixture();
  input.sessions.forEach((day,index)=>{day.number=index+1;day.date=index===1?'2026-12-10':'2026-12-09';});
  input.sessions.push({...input.sessions[0],session_id:'same-day-later',number:6});
  input.sessions.push({...input.sessions[0],session_id:'undated-fact',number:7,date:''});
  input.sessions.push({session_id:'empty-undated',number:null,date:'',exercises:[]});
  input.sessions.push({session_id:'legacy-unknown',number:8,date:'',dateUnknown:true,exercises:[]});
  assert.deepEqual(workoutLayout(input.sessions).indices,[8,0,2,3,4,5,1,6,7]);
  input.sessions[6].exercises=[{sets:[{planReps:8}]}];
  input.sessions[7].exercises=[{sets:[{factReps:8}]}];
  assert.deepEqual(workoutLayout(input.sessions).indices,[8,0,2,3,4,5,1,6,7],
    'changing only fact on undated workouts does not move their columns');
  input.compact=false;
  input.templateOnly=true;
  assert(journalLayout(input).indices.every(index=>input.sessions[index].workoutType===input.type));
  assert.equal(exerciseSkipped({sets:[{planReps:10},{planReps:8,factReps:4}]}),false);
  assert.equal(exerciseSkipped({sets:[{planReps:10},{planReps:8}]}),true);
  assert.equal(exerciseSkipped({sets:[{planReps:10,completed:true}]}),false);
});

test('compact template rows include actuals from other templates, including older numbers on newer dates',()=>{
  const input=journalFixture();
  input.templateOnly=false;
  input.sessions.forEach((session,index)=>{
    session.number=index+1;
    session.date=String(index+10).padStart(2,'0');
    session.date='2026-12-'+session.date;
  });
  input.sessions[0].date='2026-12-20';
  const compact=journalLayout(input);
  assert.deepEqual(compact.rows.map(row=>row.item.exercise_id),['press','curl']);
  assert.deepEqual(compact.rows.find(row=>row.item.exercise_id==='curl').indices,[1,3,0]);
  assert(!compact.indices.includes(4),'A plan for another template does not appear as a performance');
});

test('a missing date between two numbered days stays in place in all views when only reps change',()=>{
 const input=journalFixture();
 input.sessions=[35,36,37].map((number,i)=>({number,session_id:String(number),workoutType:1,
   date:i===1?'':'2026-12-'+(10+i),exercises:[{id:'press',sets:[{planReps:8}]}]}));
 for(const reps of [8,'',8]){
   input.sessions[1].exercises[0].sets[0].factReps=reps;
   assert.deepEqual(workoutLayout(input.sessions).indices,[0,1,2]);
   for(const compact of [false,true])assert.deepEqual(journalLayout({...input,templateOnly:!compact,compact}).indices,[0,1,2]);
 }
});
