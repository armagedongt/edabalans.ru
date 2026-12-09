/* Only source records become measurements. Unfilled days remain null. */
window.ClientDashboardData = (() => {
  const grams = [180,120,20,80,130,30,10,10,95,125,215,95,70,375,112.5,90,90];
  const finite = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
  const validDate = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) && new Date(value).toISOString().slice(0,10) === value;
  const empty = () => ({p:null,scores:null,div:null,total:null,weight:null,steps:null,kcal:null,protein:null,fat:null,carbs:null,training:null,trainingName:'',trainingFact:null,note:'',base:null,fixed:null,stepRate:null});
  const isRest = name => /^(?:тренировка:\s*)?(?:нет|отдых|без тренировки)[.!\s]*$/i.test(name);
  function refreshTrainingFact(r) {
    r.trainingFact=r.training>0?1:r.trainingName?(isRest(r.trainingName)?0:1):r.training===0?0:r.sourceTrainingFact??null;
  }
  function build(categories, source, diary, strength) {
    const rules = categories.map((c,i) => [c.id,c.icon,c.label,grams[i],c.scores]);
    const days = new Map();
    const day = date => { if (!days.has(date)) days.set(date,empty()); return days.get(date); };
    for (const [key, entry] of Object.entries(source?.days || {})) {
      const n = Number(key);
      if (!validDate(source.start_date) || !Number.isInteger(n) || n<1 || n>30 || !Array.isArray(entry?.p)) continue;
      // DQS emptyDay() already has updated; visiting an empty day is not food intake.
      if (!entry.p.some(p=>Number(p)>0) && !entry.d?.some?.(d=>d===true)) continue;
      const date = new Date(Date.parse(source.start_date)+(n-1)*86400000).toISOString().slice(0,10);
      const r = day(date);
      r.p = rules.map((_,j)=>Math.max(0,Number(entry.p[j])||0));
      r.scores = rules.map((rule,j)=>{
        const whole = Math.floor(r.p[j]), scores=rule[4];
        let score=0;
        for(let i=0;i<Math.min(whole,scores.length);i++) score+=scores[i];
        score+=Math.max(0,whole-scores.length)*scores.at(-1);
        score+=(r.p[j]-whole)*scores[Math.min(whole,scores.length-1)];
        return score+([0,1,2,3,4,8].includes(j)&&entry.d?.[j]===true?1:0);
      });
      r.div=(entry.d||[]).filter(v=>v===true).length;
      r.total=r.scores.reduce((a,b)=>a+b,0);
    }
    for (const session of strength?.workouts || []) {
      if (session.status==='filled' && validDate(session.date)) {
        const r=day(session.date);r.trainingFact=1;r.trainingName='Силовая';
      }
    }
    for (const row of diary.imported?.days || []) {
      if (!validDate(row.date)) continue;
      const r=day(row.date);
      for (const key of ['weight','steps','kcal','protein','fat','carbs']) r[key]=finite(row[key]);
      if (row.steps_qualifier) {r.stepsLowerBound=r.steps;r.stepsQualifier=row.steps_qualifier;r.steps=null;}
      r.trainingName=row.activity||r.trainingName;
      if (isRest(r.trainingName)) {r.trainingFact=0;r.training=0;}
      else if (r.trainingName) r.trainingFact=1;
      const sessions=row.training_sessions;
      if (sessions?.length) {
        r.trainingSessions=sessions;
        r.trainingEstimated=sessions.some(s=>s.active_estimated);
        r.trainingName=sessions.map(s=>s.type).join(', ');r.trainingFact=1;
        r.training=sessions.every(s=>finite(s.kcal_active)!==null)?sessions.reduce((sum,s)=>sum+s.kcal_active,0):null;
      }
      r.source=row.source||'';
      r.note=row.alcohol&&!/^нет[.!\s]*$/i.test(row.alcohol)?'Алкоголь: '+row.alcohol:'';
    }
    for (const note of [...(diary.notes||[])].reverse()) {
      const match=note.body?.match(/^(\d{4}-\d{2}-\d{2})(?:\s*[:—-]?\s*\n|\s*[:—]\s*)([\s\S]*)$/);
      if (match && validDate(match[1])) day(match[1]).note += (day(match[1]).note?'\n':'')+match[2];
    }
    const edits=diary.training_corrections||[];
    const dates=[...days.keys(),...edits.map(e=>e.date)].filter(validDate).sort();
    const first=dates[0]||new Date().toISOString().slice(0,10);
    const date=i=>new Date(Date.parse(first)+i*86400000);
    const index=d=>Math.round((Date.parse(d)-Date.parse(first))/86400000);
    const count=Math.max(50,dates.length?index(dates.at(-1))+1:0);
    const records=Array.from({length:count},(_,i)=>days.get(date(i).toISOString().slice(0,10))||empty());
    records.forEach(r=>r.sourceTrainingFact=r.trainingFact);
    const original=records.map(r=>({training:r.training,trainingName:r.trainingName}));
    const history=[];
    for (const e of edits) {
      if (!validDate(e.date) || !['training','trainingName'].includes(e.key)) continue;
      const i=index(e.date),r=records[i];if(!r)continue;
      history.push({day:i,key:e.key,before:r[e.key],after:e.value,who:e.who,at:e.at});
      r[e.key]=e.value;
      if(e.key==='training')r.trainingEstimated=false;
      refreshTrainingFact(r);
    }
    return {rules,records,date,original,edits:history,
      tableFromIndex:validDate(diary.imported?.table_from)?Math.max(0,index(diary.imported.table_from)):0};
  }
  return {build,refreshTrainingFact};
})();
