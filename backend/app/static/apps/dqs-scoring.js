/* Canonical DQS calculation. UI, identity and persistence belong to callers. */
((root)=>{
  'use strict';
  function create(categories){
    const rules=categories.map(category=>({scores:[...category.scores],diversity:category.diversity}));
    const eligible=rule=>rule.diversity==='self'||rule.diversity==='leader';
    function getPortionStepScore(index,position){const scores=rules[index].scores;return scores[Math.min(position,scores.length)-1];}
    function calcPortionScore(index,portions){
      const value=Math.max(0,Number(portions||0)),whole=Math.floor(value+1e-9),fraction=Math.round((value-whole)*2)/2;
      const scores=rules[index].scores;let sum=0;
      for(let i=1;i<=Math.min(whole,scores.length);i++)sum+=getPortionStepScore(index,i);
      sum+=Math.max(0,whole-scores.length)*scores.at(-1);
      if(fraction>0)sum+=fraction*getPortionStepScore(index,whole+1);
      return sum;
    }
    function calcCategoryTotal(day,index){return calcPortionScore(index,day.p[index])+(eligible(rules[index])&&day.d[index]===true?1:0);}
    function calcDayTotal(day){return rules.reduce((sum,_,index)=>sum+calcCategoryTotal(day,index),0);}
    function evaluateDay(day){
      const validPortion=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0;
      const portionScores=rules.map((_,i)=>validPortion(day?.p?.[i])?calcPortionScore(i,day.p[i]):null);
      const scores=rules.map((rule,i)=>portionScores[i]===null||eligible(rule)&&typeof day?.d?.[i]!=='boolean'?null:calcCategoryTotal(day,i));
      const portionsKnown=Array.isArray(day?.p)&&day.p.length===rules.length&&day.p.every(validPortion);
      const diversityKnown=portionsKnown&&rules.every((rule,i)=>!eligible(rule)||typeof day?.d?.[i]==='boolean');
      return {portionScores,scores,total:scores.every(Number.isFinite)?calcDayTotal(day):null,
        div:diversityKnown?rules.reduce((sum,rule,i)=>sum+(eligible(rule)&&day.d[i]===true?1:0),0):null};
    }
    return Object.freeze({getPortionStepScore,calcPortionScore,calcCategoryTotal,calcDayTotal,evaluateDay});
  }
  root.EdabalansDqsScoring=Object.freeze({version:1,create});
})(typeof window==='undefined'?globalThis:window);
