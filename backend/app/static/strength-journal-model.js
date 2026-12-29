(function(root){
  'use strict';
  function empty(value){ return value === '' || value === null || value === undefined; }
  function completion(set){
    if(empty(set.planReps)||empty(set.factReps))return 'neutral';
    // An explicit check can confirm the prescribed reps without prescribing a weight.
    if(empty(set.planWeight)&&set.completed===true&&Number(set.factReps)===Number(set.planReps))return 'done';
    if(empty(set.planWeight)!==empty(set.factWeight))return 'neutral';
    if(Number(set.factWeight)<Number(set.planWeight)) return 'under';
    if(Number(set.factWeight)>Number(set.planWeight)) return 'over';
    if(Number(set.factReps)<Number(set.planReps)) return 'under';
    return Number(set.factReps)>Number(set.planReps) ? 'over' : 'done';
  }
  function pastePlan(existing, source){
    var length=Math.max(source.length,existing.length);
    return Array.from({length:length},function(_,index){
      var old=existing[index] || {};
      return Object.assign({factWeight:'',factReps:'',rpe:'',completed:false},old,{
        set_number:index+1,planWeight:source[index] ? source[index].weight : '',planReps:source[index] ? source[index].reps : '',
        role:source[index] ? (source[index].role === 'warmup' ? 'warmup' : 'work') : (old.role === 'warmup' ? 'warmup' : 'work')
      });
    }).filter(function(set,index){return index<source.length || !empty(set.factWeight) || !empty(set.factReps) || !empty(set.rpe) || set.completed;});
  }
  function blankSets(source){
    return Array.from({length:source.length || 4},function(_,index){
      return {set_number:index+1,role:source[index] && source[index].role === 'warmup' ? 'warmup' : 'work',
        planWeight:'',planReps:'',factWeight:'',factReps:'',rpe:'',completed:false};
    });
  }
  function parseRussianDate(value){
    value=String(value || '').trim();
    if(!value)return '';
    var parts=/^(\d{2})\.(\d{2})\.(\d{4})$/.exec(value);
    if(!parts || Number(parts[3])<1)return null;
    var iso=parts[3]+'-'+parts[2]+'-'+parts[1],date=new Date(iso+'T00:00:00Z');
    return !Number.isNaN(date.getTime()) && date.toISOString().slice(0,10)===iso ? iso : null;
  }
  function hasFact(exercise){
    return (exercise.sets || []).some(function(set){return ['factWeight','factReps','rpe'].some(function(key){return !empty(set[key]);});});
  }
  function hasRecord(exercise){
    return !!(String(exercise.note || '').trim() || String(exercise.coachNote || '').trim()) || (exercise.sets || []).some(function(set){
      return ['planWeight','planReps','factWeight','factReps','rpe'].some(function(key){return !empty(set[key]);}) || !!set.completed;
    });
  }
  function sessionHasRecord(session){
    return session.exercises.some(hasRecord);
  }
  function performed(set){
    return Number.isFinite(Number(set.factReps))&&Number(set.factReps)>0;
  }
  function exercisePerformed(exercise){return (exercise.sets||[]).some(performed);}
  function exerciseSkipped(exercise){
    var sets=exercise.sets||[];
    return sets.some(function(set){return Number(set.planReps)>0;})&&
      !hasFact(exercise)&&!sets.some(function(set){return set.completed;});
  }
  function workoutLayout(sessions){
    const indices=[],undated=[],queue=[],unknown=[];
    sessions.forEach((day,i)=>{
      if(day.date)indices.push(i);
      else if(day.dateUnknown)unknown.push(i);
      else if(day.number&&!day.queuedPlan)undated.push(i);
      else queue.push(i);
    });
    const byNumber=(a,b)=>compareSessions(sessions[a],sessions[b]);
    indices.sort((a,b)=>sessions[a].date.localeCompare(sessions[b].date)||byNumber(a,b));
    // Only insert between unambiguous numbered neighbours. A date always
    // outranks the number when older records were entered out of order.
    for(const i of undated.sort(byNumber)){
      const n=Number(sessions[i].number);
      const left=indices.findLastIndex(j=>Number(sessions[j].number)<n&&sessions[j].number);
      const right=indices.findIndex(j=>Number(sessions[j].number)>n);
      indices.splice(right>left?right:indices.length,0,i);
    }
    indices.unshift(...unknown.sort(byNumber));
    indices.push(...queue.sort((a,b)=>String(sessions[a].createdAt||'').localeCompare(String(sessions[b].createdAt||''))||byNumber(a,b)));
    return {indices:indices,aligned:true};
  }
  function compareSessions(left,right){
    var a=Number(left.number)||0,b=Number(right.number)||0;
    if(a&&b)return a-b;
    if(a||b)return a?-1:1;
    return String(left.createdAt||'').localeCompare(String(right.createdAt||''));
  }
  function compareTemplateSessions(left,right){
    function timelineDate(session){
      if(session.date)return session.date;
      if(session.dateUnknown||session.exercises.some(exercisePerformed))return '';
      return '9999-12-31';
    }
    return timelineDate(left).localeCompare(timelineDate(right))||compareSessions(left,right);
  }
  function displayNumbers(sessions){
    var saved=Array.from(new Set(sessions.filter(sessionHasRecord).map(function(session){return Number(session.number);}).filter(function(number){
      return Number.isInteger(number)&&number>0;
    }))).sort(function(left,right){return left-right;});
    return new Map(saved.map(function(number,index){return [number,index+1];}));
  }
  // This is a projection only: plans stay in their saved session, never in the catalogue.
  function journalLayout(options){
    var sessions=options.sessions,seen=new Set(),rows=[],focus=sessions.findIndex(function(s){return s.session_id===options.focusId;});
    function add(item,group){
      var id=String(item.exercise_id);
      if(seen.has(id))return;
      seen.add(id);rows.push({item:item,group:group});
    }
    function savedItem(ex){return options.catalogue.find(function(item){return String(item.exercise_id)===String(ex.id);}) || {exercise_id:ex.id,exercise_name:ex.name,source:'history'};}
    if(focus>=0){
      sessions[focus].exercises.forEach(function(ex){add(savedItem(ex),'');});
      if(!options.compact)(sessions[focus].removedExerciseIds||[]).forEach(function(id){add(savedItem({id:id,name:id}),'');});
    }else{
      if(!options.performedOnly)options.templates.forEach(function(template){
        if(template.active===false || (!options.all && Number(template.workout_type)!==Number(options.type)))return;
        (options.catalogues[template.workout_type] || []).slice().sort(function(a,b){return Number(a.sort_order)-Number(b.sort_order);}).forEach(function(item){
          if(item.active!==false && String(item.active)!=='false' && item.catalog_active!==false)add(item,options.all?template.title:'');
        });
      });
      if(options.all)sessions.forEach(function(session){
        session.exercises.forEach(function(ex){
          if(!options.performedOnly||(ex.sets||[]).some(performed))add(savedItem(ex),options.performedOnly?'':'Вне текущих шаблонов');
        });
      });
    }
    var indices=sessions.map(function(_,index){return index;}).sort(function(a,b){return compareSessions(sessions[a],sessions[b]);});
    var allHistory=options.all&&focus<0;
    if(focus<0&&(options.templateOnly||options.compact||allHistory))indices=workoutLayout(sessions).indices;
    if(options.templateOnly&&!options.all&&focus<0){
      indices=indices.filter(index=>Number(sessions[index].workoutType)===Number(options.type));
    }
    if(allHistory)indices=indices.filter(function(index){return sessionHasRecord(sessions[index]);});
    var aligned=options.compact!==true,maxRecords=0;
    rows.forEach(function(row){
      row.indices=indices.filter(function(index){
        var session=sessions[index],id=String(row.item.exercise_id);
        var exercise=session.exercises.find(function(ex){return String(ex.id)===id;});
        if(options.performedOnly)return Boolean(exercise&&(exercise.sets||[]).some(performed));
        if(options.compact&&options.templateOnly===false&&!options.all&&focus<0&&Number(session.workoutType)!==Number(options.type)){
          return Boolean(exercise&&exercisePerformed(exercise));
        }
        if((allHistory&&options.compact)||(!options.all&&focus<0&&Number(session.workoutType)!==Number(options.type))){
          var edited=options.blankEdit;
          return Boolean(exercise&&(hasRecord(exercise)||(!exercise.planCleared&&edited?.sessionId===session.session_id&&edited.exerciseId===id)));
        }
        return Boolean(exercise)||(!options.compact&&(session.removedExerciseIds||[]).includes(id));
      });
    });
    indices=indices.filter(function(index){return (options.compact && index===focus)||rows.some(function(row){return row.indices.indexOf(index)>=0;});});
    // A deliberately removed exercise should not leave a full row of placeholders.
    rows=rows.filter(function(row){
      var id=String(row.item.exercise_id);
      var removed=sessions.some(function(session,index){
        return (focus>=0?index===focus:Number(session.workoutType)===Number(options.type))&&
          (session.removedExerciseIds||[]).includes(id);
      });
      return !removed||row.indices.some(function(index){
        return sessions[index].exercises.some(function(exercise){return String(exercise.id)===id;});
      });
    });
    rows.forEach(function(row){
      if(aligned)row.indices=indices.slice();
      if(!row.indices.length)row.indices=[-1];
      maxRecords=Math.max(maxRecords,row.indices.length);
    });
    var upcoming=indices.filter(function(index){return options.pendingIds.has(sessions[index].session_id) || index===focus;});
    return {rows:rows,indices:indices,upcoming:upcoming,columns:Math.max(1,maxRecords),aligned:aligned};
  }
  var api={completion:completion,pastePlan:pastePlan,blankSets:blankSets,parseRussianDate:parseRussianDate,hasFact:hasFact,hasRecord:hasRecord,sessionHasRecord:sessionHasRecord,performed:performed,compareSessions:compareSessions,compareTemplateSessions:compareTemplateSessions,exercisePerformed:exercisePerformed,exerciseSkipped:exerciseSkipped,workoutLayout:workoutLayout,displayNumbers:displayNumbers,journalLayout:journalLayout};
  if(typeof module!=='undefined' && module.exports) module.exports=api;
  else root.StrengthJournalModel=api;
})(typeof window!=='undefined' ? window : globalThis);
