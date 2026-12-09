/* Local chart: fixed daily metrics, automatic unit axes, fixed seven-day SMA. */
class ClientDiaryChart {
 constructor(options){
  Object.assign(this,options);this.canvas=this.root.querySelector('#chart');this.ctx=this.canvas.getContext('2d');this.drag=null;this.hover=null;this.hits=[];
  this.metrics={
   weight:{label:'Вес',unit:'кг',digits:2,color:'#246db8',smooth:'#df3e49',line:true,mode:'line',enabled:true,get:r=>r.weight},
   total:{label:'DQS',unit:'баллы',digits:1,color:'#7d44b5',smooth:'#c47b0b',line:true,mode:'line',enabled:false,get:r=>r.total},
   steps:{label:'Шаги',unit:'шаги',digits:0,color:'#168273',mode:'bars',enabled:true,get:r=>r.steps},
   stepKcal:{label:'Расход шагов',unit:'ккал',digits:0,color:'#df7225',mode:'bars',enabled:false,get:r=>Number.isFinite(r.steps)&&Number.isFinite(r.stepRate)?r.steps*r.stepRate:null},
   kcal:{label:'Калории питания',unit:'ккал',digits:0,color:'#ab8912',smooth:'#6b671b',line:true,mode:'bars',enabled:false,get:r=>r.kcal},
   presence:{label:'Факт тренировки',unit:'',digits:0,color:'#34465b',mode:'event',enabled:false,get:r=>r.trainingFact??(Number.isFinite(r.training)?(r.training>0?1:0):null)},
   training:{label:'Расход тренировки',unit:'ккал',digits:0,color:'#b34688',mode:'bars',enabled:false,get:r=>r.training},
   protein:{label:'Белки',unit:'г',digits:1,color:'#4b91b6',smooth:'#235d7e',line:true,mode:'bars',enabled:false,get:r=>r.protein},
   fat:{label:'Жиры',unit:'г',digits:1,color:'#a9744c',smooth:'#715033',line:true,mode:'bars',enabled:false,get:r=>r.fat},
   carbs:{label:'Углеводы',unit:'г',digits:1,color:'#648b38',smooth:'#3f6320',line:true,mode:'bars',enabled:false,get:r=>r.carbs},
   expense:{label:'Общий расход',unit:'ккал',digits:0,color:'#5669a3',smooth:'#354673',line:true,mode:'bars',enabled:false,get:r=>this.expense(r)},
   deficit:{label:'Дефицит',unit:'ккал',digits:0,color:'#b74a36',smooth:'#813024',line:true,mode:'bars',enabled:false,get:r=>this.expense(r)!==null&&Number.isFinite(r.kcal)?this.expense(r)-r.kcal:null}
  };
  this.config=this.defaults();try{const saved=JSON.parse(localStorage.getItem('client-dashboard-chart-v2')||'null');if(saved&&typeof saved==='object'&&!Array.isArray(saved)){for(const key of Object.keys(this.metrics)){const c=saved[key];if(this.valid(key,c))this.config[key]={...this.config[key],...c};}}}catch{}
  this.renderControls();this.bind();this.resize=new ResizeObserver(()=>this.draw());this.resize.observe(this.canvas);
 }
 q(s){return this.root.querySelector(s);}
 defaults(){return Object.fromEntries(Object.entries(this.metrics).map(([key,m])=>[key,{enabled:m.enabled,mode:m.mode,color:m.color,smooth:m.smooth||m.color}]));}
 valid(key,c){const m=this.metrics[key];return c&&typeof c.enabled==='boolean'&&['line','bars','event'].includes(c.mode)&&(c.mode!=='line'||m.line)&&(c.mode!=='event'||key==='presence')&&(key!=='presence'||c.mode==='event')&&/^#[a-f\d]{6}$/i.test(c.color)&&/^#[a-f\d]{6}$/i.test(c.smooth);}
 save(){try{localStorage.setItem('client-dashboard-chart-v2',JSON.stringify(this.config));}catch{}}
 icon(name){return '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="/assets/ui-icons/lucide.svg#'+name+'"></use></svg>';}
 renderControls(){
  const quick={weight:'Вес',total:'DQS',steps:'Шаги',stepKcal:'Шаги, ккал',kcal:'Питание, ккал',presence:'Факт тренировки',training:'Тренировки, ккал'};
  const bar=this.q('[data-chart-quick]');if(bar&&!bar.childElementCount)bar.innerHTML=Object.entries(quick).map(([key,label])=>'<label class="chart-chip"><input type="checkbox" data-chart-key="'+key+'">'+label+'</label>').join('')+'<button type="button" data-chart-settings aria-expanded="false">Настроить</button>';
  this.q('[data-chart-rows]').innerHTML='<table class="chart-settings metric-matrix"><thead><tr><th>Показатель</th><th>График</th><th>Столбцы</th><th>Цвет</th></tr></thead><tbody>'+Object.entries(this.metrics).map(([key,m])=>{
   const c=this.config[key],modeButton=(mode,icon,title,disabled=false)=>'<button type="button" class="plot-toggle" data-mode="'+mode+'" data-chart-key="'+key+'" aria-label="'+m.label+': '+title+'" aria-pressed="'+(c.enabled&&c.mode===mode)+'"'+(disabled?' disabled':'')+' title="'+(disabled?'Активность показывается столбцами':title)+'">'+this.icon(icon)+'</button>';
   return '<tr data-metric-row="'+key+'"><th scope="row"'+(key==='stepKcal'?' title="Шаги × коэффициент из калькулятора. Без коэффициента данные не вычисляются."':'')+'>'+m.label+(m.unit?' <small>'+m.unit+'</small>':'')+'</th>'+(key==='presence'?'<td colspan="2"><button type="button" class="plot-toggle event-toggle" data-mode="event" data-chart-key="presence" aria-label="Отмечать факт тренировки" aria-pressed="'+c.enabled+'">●</button></td>':'<td>'+modeButton('line','chart-no-axes-combined','Точки измерений и линия SMA 7 дней',!m.line)+'</td><td>'+modeButton('bars','chart-column','Дневные значения столбцами')+'</td>')+'<td><input type="color" data-chart-key="'+key+'" data-color="color" value="'+c.color+'" aria-label="Цвет: '+m.label+'">'+(m.line?'<input type="color" data-chart-key="'+key+'" data-color="smooth" value="'+c.smooth+'" aria-label="Цвет SMA 7: '+m.label+'">':'')+'</td></tr>';
  }).join('')+'</tbody></table>';
  this.syncQuick();
 }
 syncQuick(){this.root.querySelectorAll('[data-chart-quick] input[data-chart-key]').forEach(el=>{el.checked=this.config[el.dataset.chartKey].enabled;el.closest('label').classList.toggle('on',el.checked);});}
 bind(){
  this.q('[data-chart-quick]')?.addEventListener('change',e=>{const key=e.target.dataset.chartKey;if(!key)return;this.config[key].enabled=e.target.checked;this.renderControls();this.save();this.draw();});
  this.q('[data-chart-quick]')?.addEventListener('click',e=>{const button=e.target.closest('[data-chart-settings]');if(!button)return;const panel=this.q('.chart-config');panel.hidden=!panel.hidden;button.setAttribute('aria-expanded',String(!panel.hidden));button.textContent=panel.hidden?'Настроить':'Скрыть настройки';});
  this.q('[data-chart-rows]').addEventListener('click',e=>{const button=e.target.closest('[data-mode]');if(!button||button.disabled)return;const c=this.config[button.dataset.chartKey],mode=button.dataset.mode;c.enabled=!(c.enabled&&c.mode===mode);c.mode=mode;this.renderControls();this.save();this.draw();});
  this.q('[data-chart-rows]').addEventListener('change',e=>{const {chartKey,color}=e.target.dataset;if(!chartKey||!color)return;this.config[chartKey][color]=e.target.value;this.save();this.draw();});
  this.q('[data-chart-reset]').onclick=()=>{this.config=this.defaults();this.renderControls();this.save();this.draw();};
  this.canvas.addEventListener('pointerdown',e=>{if(e.button!==0||this.isReadOnly()||!this.model)return;this.drag={first:this.dayAt(e),last:this.dayAt(e)};this.canvas.setPointerCapture(e.pointerId);});
  this.canvas.addEventListener('pointermove',e=>{if(!this.model)return;const box=this.canvas.getBoundingClientRect();this.hover={x:e.clientX-box.left,y:e.clientY-box.top,day:this.dayAt(e)};if(this.drag)this.drag.last=this.hover.day;this.draw();});
  this.canvas.addEventListener('pointerup',()=>{if(!this.drag)return;const {first,last}=this.drag;this.drag=null;this.setRange(first,last);this.draw();});
  this.canvas.addEventListener('pointercancel',()=>{this.drag=null;this.draw();});
  this.canvas.addEventListener('pointerleave',()=>{if(!this.drag){this.hover=null;this.draw();}});
 }
 series(){const rows=[];for(const [key,c] of Object.entries(this.config)){if(!c.enabled)continue;const m=this.metrics[key];rows.push({key,source:'raw',style:c.mode==='line'?'points':c.mode,zone:c.mode==='line'?'top':c.mode==='event'?'event':'bottom',color:c.color,label:m.label});if(c.mode==='line')rows.push({key,source:'sma',style:'line',zone:'top',color:c.smooth,label:m.label+' · SMA 7'});}return rows;}
 caption(){return this.series().map(s=>s.label+(this.metrics[s.key].unit?' ('+this.metrics[s.key].unit+')':'')).join('; ');}
 value(s,i){const m=this.metrics[s.key];if(s.source==='raw')return m.get(this.records[i]);if(i<6)return null;return this.avg(this.records.slice(i-6,i+1).map(m.get).filter(Number.isFinite));}
 dayAt(e){const {start,end}=this.getRange(),box=this.canvas.getBoundingClientRect(),fraction=(e.clientX-box.left-this.model.left)/(this.model.right-this.model.left);return Math.max(start,Math.min(end,start+Math.floor(fraction*(end-start+1))));}
 axisSide(zone,unit){if(zone==='bottom')return unit==='ккал'?'right':'left';return ['ккал','баллы'].includes(unit)?'right':'left';}
 draw(){
  const series=this.series(),{start,end}=this.getRange(),groups=new Map(),normal=series.filter(s=>s.zone!=='event');
  for(const s of normal){const m=this.metrics[s.key],id=s.zone+'|'+m.unit;if(!groups.has(id))groups.set(id,{id,zone:s.zone,unit:m.unit,side:this.axisSide(s.zone,m.unit),color:s.color,values:[],series:[]});const g=groups.get(id);g.series.push(s);for(let i=start;i<=end;i++){const value=this.value(s,i);if(Number.isFinite(value))g.values.push(value);}}
  const gs=[...groups.values()],zones=['top','bottom'].filter(z=>gs.some(g=>g.zone===z)),leftCount=Math.max(0,...zones.map(z=>gs.filter(g=>g.zone===z&&g.side==='left').length)),rightCount=Math.max(0,...zones.map(z=>gs.filter(g=>g.zone===z&&g.side==='right').length));
  this.canvas.style.minWidth=Math.max(640,190+52*(leftCount+rightCount))+'px';const bounds=this.canvas.getBoundingClientRect(),w=bounds.width,h=bounds.height;if(!w||!h)return;
  const ctx=this.ctx,dpr=Math.min(devicePixelRatio||1,2);this.canvas.width=w*dpr;this.canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.font='11px Manrope,Arial';
  const left=14+52*leftCount,right=w-14-52*rightCount,count=end-start+1,cell=(right-left)/count,x=i=>left+(i-start+.5)*cell,rotated=cell<ctx.measureText('28 ноя').width+8,top=24,bottom=h-(rotated?82:50),bands=new Map();
  zones.forEach((zone,j)=>bands.set(zone,zones.length===1?{a:top,b:bottom}:{a:j===0?top:top+(bottom-top)*.62+20,b:j===0?top+(bottom-top)*.62-15:bottom}));
  this.hits=[];let grid=false;
  for(const [zone,band] of bands){const sideSlots={left:0,right:0};grid=false;for(const g of gs.filter(g=>g.zone===zone)){
   let lo=g.values.length?Math.min(...g.values):0,hi=g.values.length?Math.max(...g.values):1;if(zone==='bottom'){lo=Math.min(lo,0);hi=Math.max(hi,0);}const pad=Math.max((hi-lo)*.12,g.unit==='кг'?.15:1);if(zone==='top')lo-=pad;hi+=pad;if(hi<=lo)hi=lo+1;
   g.y=v=>band.b-(v-lo)/(hi-lo)*(band.b-band.a);g.invert=y=>lo+(band.b-y)/(band.b-band.a)*(hi-lo);g.band=band;g.axisX=g.side==='left'?left-52*sideSlots.left++:right+52*sideSlots.right++;
   ctx.fillStyle=g.color;ctx.textAlign=g.side==='left'?'right':'left';const lx=g.axisX+(g.side==='left'?-6:6);ctx.fillText(g.unit,lx,band.a-8);
   if(!g.values.length){ctx.font='9px Manrope,Arial';ctx.fillText('нет данных',lx,band.a+8);ctx.font='11px Manrope,Arial';continue;}
   for(let t=0;t<3;t++){const v=lo+(hi-lo)*t/2,py=g.y(v);if(!grid){ctx.strokeStyle='#e3ebf2';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(left,py);ctx.lineTo(right,py);ctx.stroke();}ctx.fillStyle=g.color;ctx.fillText(this.format(v,['кг','баллы'].includes(g.unit)?1:0),lx,py+4);}grid=true;
  }
   const zoneSeries=normal.filter(s=>s.zone===zone),barSeries=zoneSeries.filter(s=>s.style==='bars'),cluster=cell*.72,barWidth=Math.max(.5,Math.min(14,cluster/Math.max(1,barSeries.length)));
   ctx.save();ctx.beginPath();ctx.rect(left,band.a-3,right-left,band.b-band.a+6);ctx.clip();
   for(const s of zoneSeries){const g=groups.get(zone+'|'+this.metrics[s.key].unit);ctx.fillStyle=s.color;ctx.strokeStyle=s.color;ctx.lineWidth=s.source==='sma'?2.5:1.5;
    if(s.style==='bars'){const slot=barSeries.indexOf(s),offset=(slot-(barSeries.length-1)/2)*barWidth,base=g.y(0);ctx.globalAlpha=.85;for(let i=start;i<=end;i++){const value=this.value(s,i);if(!Number.isFinite(value))continue;const py=g.y(value),px=x(i)+offset;ctx.fillRect(px-barWidth*.44,Math.min(py,base),barWidth*.88,Math.max(1,Math.abs(py-base)));this.hits.push({x:px,y:py,width:barWidth*.88,base,day:i,value,s,g});}ctx.globalAlpha=1;}
    else if(s.style==='points'){for(let i=start;i<=end;i++){const value=this.value(s,i);if(!Number.isFinite(value))continue;const px=x(i),py=g.y(value);ctx.beginPath();ctx.arc(px,py,2.7,0,Math.PI*2);ctx.fill();this.hits.push({x:px,y:py,day:i,value,s,g});}}
    else{ctx.beginPath();let begun=false,segment=[];const singles=[],finish=()=>{if(segment.length===1)singles.push(segment[0]);segment=[];};for(let i=start;i<=end;i++){const value=this.value(s,i);if(!Number.isFinite(value)){finish();begun=false;continue;}const px=x(i),py=g.y(value);segment.push({x:px,y:py});if(!begun){ctx.moveTo(px,py);begun=true;}else ctx.lineTo(px,py);this.hits.push({x:px,y:py,day:i,value,s,g});}finish();ctx.stroke();for(const point of singles){ctx.beginPath();ctx.arc(point.x,point.y,2.7,0,Math.PI*2);ctx.fill();}}
   }ctx.restore();
  }
  const eventSeries=series.find(s=>s.zone==='event');if(eventSeries){ctx.fillStyle=eventSeries.color;for(let i=start;i<=end;i++){if(this.value(eventSeries,i)!==1)continue;const px=x(i),py=bottom+10;ctx.beginPath();ctx.arc(px,py,3.2,0,Math.PI*2);ctx.fill();this.hits.push({x:px,y:py,day:i,value:1,s:eventSeries,g:null});}}
  ctx.fillStyle='#688098';const tickStep=rotated?Math.max(1,Math.ceil(15/cell)):1;for(let i=start;i<=end;i+=tickStep){ctx.save();ctx.translate(x(i),bottom+23);if(rotated){ctx.rotate(-Math.PI/2);ctx.textAlign='right';ctx.fillText(this.dayLabel(i),0,3);}else{ctx.textAlign='center';ctx.fillText(this.dayLabel(i),0,3);}ctx.restore();}ctx.textAlign='left';
  if(this.drag){ctx.fillStyle='#0879b31c';ctx.fillRect(x(Math.min(this.drag.first,this.drag.last))-cell/2,top,(Math.abs(this.drag.last-this.drag.first)+1)*cell,bottom-top);}
  let hoverTarget=null;
  if(this.hover&&!this.isReadOnly()){
   const hx=this.hover.x,hy=this.hover.y;let distance=12;for(const hit of this.hits){const inside=hit.width&&Math.abs(hit.x-hx)<=hit.width/2&&hy>=Math.min(hit.y,hit.base)&&hy<=Math.max(hit.y,hit.base);const d=inside?0:Math.hypot(hit.x-hx,hit.y-hy);if(d<distance){distance=d;hoverTarget=hit;}}
   const px=hoverTarget?hoverTarget.x:x(this.hover.day),py=hoverTarget?hoverTarget.y:hy,day=hoverTarget?hoverTarget.day:this.hover.day;let group=hoverTarget?.g;
   if(!hoverTarget){const zone=[...bands].find(([,b])=>hy>=b.a&&hy<=b.b)?.[0],choices=gs.filter(g=>g.zone===zone&&g.values.length);group=choices.find(g=>g.side===(hx<(left+right)/2?'left':'right'))||choices[0];}
   if(hx>=left&&hx<=right&&hy>=top&&hy<=bottom+17){ctx.strokeStyle='#718da3';ctx.lineWidth=1;ctx.setLineDash([3,3]);ctx.beginPath();ctx.moveTo(px,top);ctx.lineTo(px,bottom+15);if(group){ctx.moveTo(left,py);ctx.lineTo(right,py);}ctx.stroke();ctx.setLineDash([]);
    this.tag(this.dayLabel(day),px,h-15,'center','#0879b3',w,h);
    if(group){const value=hoverTarget?hoverTarget.value:group.invert(py),metric=hoverTarget?this.metrics[hoverTarget.s.key]:null;const label=(hoverTarget?.s.source==='sma'?'SMA 7 · ':'')+this.format(value,metric?.digits??(group.unit==='кг'?2:0))+' '+group.unit;this.tag(label,group.axisX+(group.side==='left'?-4:4),py,group.side==='left'?'right':'left',hoverTarget?.s.color||group.color,w,h);}
    else if(hoverTarget?.s.zone==='event')this.tag(this.records[day].trainingName||'Была тренировка',right+4,py,'left',hoverTarget.s.color,w,h);
   }
  }
  if(!normal.length&&!eventSeries||!this.hits.length){ctx.fillStyle='#6d8193';ctx.font='12px Manrope,Arial';ctx.fillText(!series.length?'Выберите показатели':'Нет записей за выбранный период',left+12,(top+bottom)/2);}
  this.q('.chart-legend').innerHTML=series.map(s=>'<span class="series-key" data-style="'+s.style+'" style="--series-color:'+s.color+'"><i></i>'+s.label+(this.metrics[s.key].unit&&s.key!=='weight'&&s.key!=='total'?' · '+this.metrics[s.key].unit:'')+'</span>').join('');
  const description=hoverTarget?this.dayLabel(hoverTarget.day)+' · '+hoverTarget.s.label+' · '+this.format(hoverTarget.value,this.metrics[hoverTarget.s.key].digits):'';this.canvas.dataset.hover=description;this.canvas.dataset.dateOrientation=rotated?'vertical':'horizontal';this.canvas.setAttribute('aria-label','График: '+series.map(s=>s.label).join(', ')+(description?' · '+description:''));this.model={left,right,top,bottom,count,cell,bands,groups};
 }
 tag(text,x,y,align,color,w,h){const ctx=this.ctx;ctx.font='11px Manrope,Arial';const width=ctx.measureText(text).width+12,height=20;let left=align==='right'?x-width:align==='center'?x-width/2:x;left=Math.max(1,Math.min(w-width-1,left));const top=Math.max(1,Math.min(h-height-1,y-height/2));ctx.fillStyle='#fff';ctx.fillRect(left,top,width,height);ctx.strokeStyle=color;ctx.lineWidth=1;ctx.strokeRect(left,top,width,height);ctx.fillStyle=color;ctx.textAlign='left';ctx.fillText(text,left+6,top+14);}
}
