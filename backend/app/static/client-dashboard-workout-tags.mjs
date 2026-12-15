/** Presentation adapter: stable source identities stay with their own sessions. */
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const shortLabel=value=>({swim:'Плавание',run:'Бег',ride:'Велосипед',strength:'Силовая',pilates:'Пилатес',dance:'Танцы'})[String(value).toLowerCase()]||String(value||'Занятие').replace(/^\s*тренировк[аи]\s*:\s*/i,'');
export function workoutItems(record){
 if(record.trainingFact===0)return [];
 if(record.workouts?.length)return record.workouts.map(item=>({...item,label:shortLabel(item.label)}));
 const items=[...(record.strengthDisplay||[]),...(record.diaryDisplay||[])].map(item=>({...item,label:shortLabel(item.label)}));
 const manual=record.diaryTrainingName??record.diaryActivity??'';
 const name=manual||(!items.length?record.trainingName:'')||'';
 const rest=/^(?:тренировка:\s*)?(?:нет|отдых|без тренировки)[.!\s]*$/i.test(name);
 const duplicate=!Number.isFinite(record.diaryTraining)&&(items.some(item=>item.label.toLowerCase()===shortLabel(name).toLowerCase())||(/силов|strength/i.test(name)&&items.some(item=>item.source==='strength')));
 if(name&&!rest&&!duplicate&&(!items.length||!(record.diaryDisplay||[]).length))items.push({id:'day-description',label:shortLabel(name),details:name,kcal:items.length?(record.diaryTraining??record.diaryTotal??null):(record.training??null),source:'diary'});
 return items;
}
export function workoutTags(record,row){
 const items=workoutItems(record);return items.length?'<span class="workout-tags">'+items.map((item,i)=>'<button type="button" class="workout-tag" data-workout-day="'+row+'" data-workout-id="'+esc(item.id||('legacy:'+item.source+':'+item.label+':'+i))+'" data-workout-index="'+i+'" title="'+esc([item.label,Number.isFinite(item.kcal)?Math.round(item.kcal)+' ккал':'Расход неизвестен',item.details].filter(Boolean).join(' · '))+'">'+esc(item.label)+'</button>').join('')+'</span>':'';
}
