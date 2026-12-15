(async () => {
  'use strict';
  const root=document.getElementById('diary-three-tables'),status=root.querySelector('[data-load-status]');
  const id=new URLSearchParams(location.search).get('user');
  const validId=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(id||'');
  const api=async(path, options={})=>{
    const response=await fetch(path,{credentials:'same-origin',cache:'no-store',...options});
    if(!response.ok)throw new Error(response.status===401?'Войдите в административный аккаунт.':response.status===404?'Клиент или данные не найдены.':'Не удалось загрузить или сохранить данные. Повторите попытку.');
    return response.json();
  };
  const mayLeave=()=>!root.querySelector('dialog[open]')&&root.dashboardCanLeave?.()!==false&&window.EdabalansAppContext?.canSwitchClient?.()!==false&&!root.querySelector('[data-note-form] textarea')?.value.trim();
  const clientButton=root.querySelector('[data-client]');
  const appButton=root.querySelector('[data-apps]');
  const publicSite=document.body.dataset.publicSite||'https://похудение-это-есть.рф';
  const clientUrl=uuid=>'/admin/client-diary?view=apps&user='+encodeURIComponent(uuid);
  function appHref(code,userId){
    const publicPath={account:'/lk',recipes:'/recipes'}[code];
    const url=new URL(publicPath||'/admin/'+code,publicPath?publicSite:location.origin);
    if(userId)url.searchParams.set(publicPath?(code==='account'?'account_user':'app_user'):'user',userId);
    if(!publicPath)url.searchParams.set('view','apps');
    return url.href;
  }
  try {
    const {mount}=await import('/assets/app-client-picker.mjs?v=20261212-app-headers');
    const picker=mount(root,'dashboard',{
      can_manage:true,selected:validId?{user_id:id}:null,dashboard_url:'/admin/client-diary'
    },location.origin,{
      button:clientButton,maySwitch:mayLeave,appHref,
      navigate:uuid=>location.assign(clientUrl(uuid))
    });
    const switcher=picker.appSwitchButton();
    switcher.querySelector('button').setAttribute('data-apps','');
    switcher.querySelector('.ed-switch-label').textContent='Дашборд';
    switcher.querySelector('.ed-switch-icon')?.remove();
    appButton.replaceWith(switcher);
  } catch {
    const showError=()=>{status.hidden=false;status.textContent='Не удалось открыть список. Обновите страницу.';};
    clientButton.onclick=showError;
    appButton.onclick=showError;
  }
  if(!validId){status.textContent='Выберите клиента в шапке.';return;}
  try {
    const base='/admin/api/users/'+id;
    const [card,diary,dqs,strength]=await Promise.all([
      api(base),api(base+'/diary'),api('/admin/api/apps/dqs/users/'+id),api('/admin/api/apps/strength/users/'+id)
    ]);
    let energy={};
    if(strength.state?.data?.workouts?.length){
      const target='&target_user_id='+encodeURIComponent(id);
      const [snapshot,catalog]=await Promise.all([
        api('/api/apps/strength?action=getWorkoutEnergy'+target).catch(()=>null),
        api('/api/apps/strength?action=getWorkout&catalog_only=1'+target).catch(()=>null)
      ]);
      energy={snapshot,catalog:catalog?.workout?.exercise_catalog||[]};
    }
    const source=ClientDashboardData.build(window.EdabalansDqsCategoryRows,dqs.state?.data,diary,strength.state?.data,energy);
    const f=(v,d=1)=>Number.isFinite(v)?v.toLocaleString('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d}):'';
    if(/^[A-Za-z0-9_-]{43}$/.test(diary.share_token||'')){
      const link=root.querySelector('[data-client-share]');
      link.href=publicSite+'/client-diary-share#'+diary.share_token;
      link.hidden=false;
    }

    const mealRows=source.records.flatMap((record,index)=>record.meals&&Object.values(record.meals).some(Number.isFinite)?[{meals:record.meals,index}]:[]);
    if(mealRows.length){
      const body=root.querySelector('#meal-section tbody');body.replaceChildren();
      for(const {meals,index} of mealRows){
        const tr=document.createElement('tr'),date=source.date(index),months=['янв','фев','мар','апр','май','июн','июл','авг','сен','окт','ноя','дек'];
        for(const value of [date.getUTCDate()+' '+months[date.getUTCMonth()],...['count','breakfast','lunch','dinner','snacks','reported_total'].map(key=>f(meals[key],0))]){
          const td=document.createElement('td');td.textContent=value;tr.append(td);
        }
        body.append(tr);
      }
    }
    const summaries=diary.imported?.energy_summaries||[];
    if(summaries.length){
      const section=root.querySelector('#energy-summary-section');section.hidden=false;
      for(const row of summaries){
        const tr=document.createElement('tr');
        for(const value of [row.start+' — '+row.end,f(row.active),f(row.resting),f(row.total)]){
          const td=document.createElement('td');td.textContent=value;tr.append(td);
        }
        section.querySelector('tbody').append(tr);
      }
    }
    root.dashboardSource={...source,saveTraining:(date,key,value)=>api(base+'/diary/training',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({date,key,value})})};
    const name=(card.display_name&&!card.display_name.includes('@')?card.display_name:card.messengers?.find(m=>m.first_name)?.first_name)||card.display_name||'Клиент';
    const email=card.emails?.find(item=>item.primary)?.email||card.emails?.[0]?.email||card.email;
    clientButton.replaceChildren(Object.assign(document.createElement('span'),{textContent:email||name}));clientButton.title=[email,name].filter(Boolean).join(' · ');
    document.title=name+' · Дашборд';
    const crm=new URLSearchParams({user:id});
    if(new URLSearchParams(location.search).get('from')==='leads')crm.set('filter','leads');
    const crmLink=root.querySelector('[data-crm-link]');
    crmLink.href='/admin/client-board/?'+crm;crmLink.removeAttribute('aria-disabled');
    const notes=root.querySelector('[data-notes]');
    function renderNotes(items){notes.replaceChildren();if(!items.length){const empty=document.createElement('p');empty.textContent='Заметок пока нет.';notes.append(empty);}for(const item of items){const details=document.createElement('details'),summary=document.createElement('summary'),body=document.createElement('p');summary.textContent=new Date(item.created_at).toLocaleString('ru-RU')+(item.author?' · '+item.author:'');body.textContent=item.body;details.append(summary,body);notes.append(details);}}
    renderNotes(diary.notes||[]);
    root.querySelector('[data-note-form]').onsubmit=async e=>{
      e.preventDefault();const button=e.target.querySelector('button'),message=root.querySelector('[data-note-status]');button.disabled=true;
      try {await api(base+'/notes',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({body:e.target.elements.note.value})});renderNotes(await api(base+'/notes'));e.target.reset();message.textContent='Сохранено в CRM.';}
      catch(error){message.textContent=error.message;}finally{button.disabled=false;}
    };
    status.hidden=true;root.querySelector('[data-dashboard-content]').hidden=false;
    const calculator=root.querySelector('[data-diary-metabolism]');
    calculator.dataset.edabalansAdminUser=id;
    calculator.dataset.edabalansAccountUrl='/admin/metabolism?user='+encodeURIComponent(id);
    calculator.dataset.edabalansApp='metabolism';
    calculator.metabolismActionsSlot=root.querySelector('[data-metabolism-actions-slot]');
    window.EdabalansEmbed?.load(calculator);
    const script=document.createElement('script');
    script.src=document.querySelector('script[data-dashboard-ui]').src;
    script.onerror=()=>{status.hidden=false;status.textContent='Не удалось открыть дашборд. Обновите страницу.';};document.body.append(script);
  } catch(error){status.textContent=error.message;}
})();
