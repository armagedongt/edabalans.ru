/* Only source records become measurements. Unfilled days remain null. */
window.ClientDashboardData = (() => {
  const grams = [180,120,20,80,130,30,10,10,95,125,215,95,70,375,112.5,90,90];
  const finite = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
  const validDate = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) && new Date(value).toISOString().slice(0,10) === value;
  const empty = () => ({p:null,scores:null,div:null,total:null,weight:null,steps:null,kcal:null,protein:null,fat:null,carbs:null,training:null,trainingName:'',trainingFact:null,note:'',base:null,fixed:null,stepRate:null});
  const isRest = name => /^(?:тренировка:\s*)?(?:нет|отдых|без тренировки)[.!\s]*$/i.test(name);
  const sumKnown=items=>items.every(item=>finite(item.kcal)!==null)?items.reduce((sum,item)=>sum+item.kcal,0):null;
  const strengthType=name=>/силов|strength|weight.?train/i.test(name||'');
  function refreshTrainingFact(r) {
    if(!r.strengthSessions&&['diaryTraining','diaryTrainingName','diaryActivity','diarySessions'].some(key=>key in r))r.strengthSessions=[];
    if(!r.strengthSessions){r.trainingFact=r.training>0?1:r.trainingName?(isRest(r.trainingName)?0:1):r.training===0?0:r.sourceTrainingFact??null;return;}
    const app=r.strengthSessions.map(item=>({...item})),diary=[],seen=new Set();let conflict=false;
    const entries=[];
    for(const entry of r.diarySessions||[]){const key=entry.id?'id:'+entry.id:['legacy',entry.source_url,entry.start,entry.type].join('|');if(!seen.has(key)){seen.add(key);entries.push(entry);}}
    const linked=new Set(entries.map(entry=>entry.strength_session_id).filter(Boolean));
    const unlinkedStrength=entries.filter(entry=>!entry.strength_session_id&&strengthType(entry.type));
    for(const entry of entries){
      let match=entry.strength_session_id?app.find(item=>item.id===entry.strength_session_id):null;
      if(!entry.strength_session_id&&strengthType(entry.type)&&app.length){
        if(app.length===1&&unlinkedStrength.length===1&&!linked.has(app[0].id))match=app[0];
        else if(!app.every(item=>linked.has(item.id)))conflict=true;
      }
      if(match){if(match.kcal===null&&finite(entry.kcal_active)!==null){match.kcal=entry.kcal_active;match.energySource='diary';}continue;}
      diary.push({id:entry.id||['diary',entry.source_url,entry.start,entry.type].join('|'),label:entry.type,kcal:finite(entry.kcal_active),details:[entry.start,entry.details].filter(Boolean).join(' · '),source:'diary',energySource:entry.active_estimated?'estimated':'diary'});
    }
    const extraName=r.diaryTrainingName??r.diaryActivity??'';
    const duplicateName=strengthType(extraName)&&app.length>0;
    const described=extraName&&!isRest(extraName)&&!duplicateName;
    const importedKcal=sumKnown(diary),hasManual=finite(r.diaryTraining)!==null;
    const extraKnown=hasManual?r.diaryTraining:diary.length?importedKcal:described?null:0;
    r.trainingConflict=conflict;r.strengthTotal=app.length?sumKnown(app):0;
    r.diaryTotal=hasManual||diary.length||isRest(extraName)?extraKnown:null;r.strengthDisplay=app;r.diaryDisplay=diary;
    const hasEntries=app.length||diary.length||described||hasManual;
    const total=conflict||r.strengthTotal===null||extraKnown===null?null:r.strengthTotal+extraKnown;
    r.training=finite(r.trainingOverride)!==null?r.trainingOverride:hasEntries?total:isRest(extraName)?0:null;
    r.trainingName=r.trainingNameOverride??[...app.map(item=>item.label),r.diaryTrainingName??(diary.length?diary.map(item=>item.label).join('; '):described?extraName:'')].filter(Boolean).join('; ');
    r.trainingFact=r.training>0?1:r.trainingName?(isRest(r.trainingName)?0:1):r.training===0?0:app.length||diary.length?1:r.sourceTrainingFact??null;
  }
  function build(categories, source, diary, strength, energy={}) {
    const rules = categories.map((c,i) => [c.id,c.icon,c.label,grams[i],c.scores]);
    const scoring = window.EdabalansDqsScoring.create(categories);
    const days = new Map();
    const day = date => { if (!days.has(date)) days.set(date,empty()); return days.get(date); };
    for (const [key, entry] of Object.entries(source?.days || {})) {
      const n = Number(key);
      if (!validDate(source.start_date) || !Number.isInteger(n) || n<1 || n>30 || !Array.isArray(entry?.p)) continue;
      // DQS emptyDay() already has updated; visiting an empty day is not food intake.
      if (!entry.p.some(p=>typeof p==='number'&&Number.isFinite(p)&&p>0) && !entry.d?.some?.(d=>d===true)) continue;
      const date = new Date(Date.parse(source.start_date)+(n-1)*86400000).toISOString().slice(0,10);
      const r = day(date);
      r.p = rules.map((_,j)=>typeof entry.p[j]==='number'&&Number.isFinite(entry.p[j])&&entry.p[j]>=0?entry.p[j]:null);
      const evaluated=scoring.evaluateDay(entry);
      r.scores=evaluated.scores;
      r.div=evaluated.div;
      r.total=evaluated.total;
    }
    for (const session of strength?.workouts || []) {
      if ((session.status==='filled'||session.exercises?.some(exercise=>exercise.sets?.some(set=>Number(set.fact_reps)>0))) && validDate(session.date)) {
        const r=day(session.date);r.trainingFact=1;
        if((session.session_id||session.id)&&r.strengthSessions?.some(item=>item.id===String(session.session_id||session.id)))continue;
        let estimate=null;
        if(window.StrengthEnergy&&energy.snapshot?.rules){
          const workout={exercises:(session.exercises||[]).map(ex=>({id:ex.exercise_id,sets:(ex.sets||[]).map(set=>({...set,factReps:set.fact_reps,planReps:set.plan_reps}))}))};
          estimate=window.StrengthEnergy.estimate(workout,id=>energy.catalog?.find(item=>String(item.exercise_id)===String(id)),energy.snapshot.rules,window.MetabolismBasal?.basalValues(energy.snapshot.basal_profile)?.bmr);
        }
        (r.strengthSessions??=[]).push({id:String(session.session_id||session.id||''),label:'Силовая',kcal:estimate?.fact?finite(estimate.kcal?.total):null,details:(session.exercises||[]).map(ex=>ex.exercise_name||'').filter(Boolean).join('; '),source:'strength',energySource:'strength'});
      }
    }
    for (const row of diary.imported?.days || []) {
      if (!validDate(row.date)) continue;
      const r=day(row.date);
      for (const key of ['weight','steps','kcal','protein','fat','carbs']) r[key]=finite(row[key]);
      r.dayClosed=row.closed??null;r.foodComplete=row.food_complete??null;r.workoutsComplete=row.workouts_complete??null;
      // Partial food totals are source context, not complete daily measurements.
      if(r.foodComplete===false)for(const key of ['kcal','protein','fat','carbs'])r[key]=null;
      if(row.meals&&typeof row.meals==='object'){
        r.meals=Object.fromEntries(['breakfast','lunch','dinner','snacks','reported_total'].map(key=>[key,finite(row.meals[key])!==null&&row.meals[key]>=0?row.meals[key]:null]));
        r.meals.count=Number.isInteger(row.meals.count)&&row.meals.count>=0?row.meals.count:null;
      }
      if (row.steps_qualifier) {r.stepsLowerBound=r.steps;r.stepsQualifier=row.steps_qualifier;r.steps=null;}
      r.diaryActivity=row.activity||'';
      if(row.training_sessions?.length){r.diarySessions=row.training_sessions;r.trainingSessions=row.training_sessions;r.trainingEstimated=row.training_sessions.some(item=>item.active_estimated);}
      r.source=row.source||'';
      r.note=[row.note||'',row.alcohol&&!/^нет[.!\s]*$/i.test(row.alcohol)?'Алкоголь: '+row.alcohol:''].filter(Boolean).join('\n');
    }
    for (const note of [...(diary.notes||[])].reverse()) {
      const match=note.body?.match(/^(\d{4}-\d{2}-\d{2})(?:\s*[:—-]?\s*\n|\s*[:—]\s*)([\s\S]*)$/);
      if (match && validDate(match[1])) day(match[1]).note += (day(match[1]).note?'\n':'')+match[2];
    }
    const edits=diary.training_corrections||[];
    const dates=[...days.keys(),...edits.map(e=>e.date)].filter(validDate).sort();
    const first=validDate(diary.imported?.period_from)?diary.imported.period_from:dates[0]||new Date().toISOString().slice(0,10);
    const date=i=>new Date(Date.parse(first)+i*86400000);
    const index=d=>Math.round((Date.parse(d)-Date.parse(first))/86400000);
    const count=Math.max(50,dates.length?index(dates.at(-1))+1:0);
    const records=Array.from({length:count},(_,i)=>days.get(date(i).toISOString().slice(0,10))||empty());
    records.forEach(r=>{r.strengthSessions??=[];refreshTrainingFact(r);r.sourceTrainingFact=r.trainingFact;});
    const original=records.map(r=>({training:r.training,trainingName:r.trainingName}));
    const history=[];
    for (const e of edits) {
      if (!validDate(e.date) || !['training','trainingName','diaryTraining','diaryTrainingName'].includes(e.key)) continue;
      const i=index(e.date),r=records[i];if(!r)continue;
      history.push({day:i,key:e.key,before:r[e.key],after:e.value,who:e.who,at:e.at});
      if(e.key==='training')r.trainingOverride=e.value;else if(e.key==='trainingName')r.trainingNameOverride=e.value;else r[e.key]=e.value;
      if(e.key==='training')r.trainingEstimated=false;
      refreshTrainingFact(r);
    }
    return {rules,records,date,original,edits:history,
      tableFromIndex:validDate(diary.imported?.table_from)?Math.max(0,index(diary.imported.table_from)):0};
  }
  return {build,refreshTrainingFact};
})();
