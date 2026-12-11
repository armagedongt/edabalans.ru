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
    const {mount}=await import('/assets/app-client-picker.mjs?v=20261211-favorite-stars');
    const picker=mount(root,'dashboard',{
      can_manage:true,selected:validId?{user_id:id}:null,dashboard_url:'/admin/client-diary'
    },location.origin,{
      button:clientButton,maySwitch:mayLeave,appHref,
      navigate:uuid=>location.assign(clientUrl(uuid))
    });
    const switcher=picker.appSwitchButton();
    switcher.querySelector('button').setAttribute('data-apps','');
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
    const source=ClientDashboardData.build(window.EdabalansDqsCategoryRows,dqs.state?.data,diary,strength.state?.data);
    Object.assign(window,source);
    window.avg=a=>a.length?a.reduce((s,n)=>s+n,0)/a.length:null;
    window.f=(v,d=1)=>Number.isFinite(v)?v.toLocaleString('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d}):'';
    const months=['янв','фев','мар','апр','май','июн','июл','авг','сен','окт','ноя','дек'];
    window.dayLabel=i=>source.date(i).getUTCDate()+' '+months[source.date(i).getUTCMonth()];
    const links=root.querySelector('[data-client-links]');
    if(diary.history_available){
      const link=document.createElement('a');link.href='/admin/client-diary/history?user='+encodeURIComponent(id);
      link.textContent=diary.history_outdated?'Исторический дневник (Неактуально)':'Исторический дневник';links.append(link);
    }
    if(/^[A-Za-z0-9_-]{43}$/.test(diary.share_token||'')){
      const link=document.createElement('a');link.href=(document.body.dataset.publicSite||'https://похудение-это-есть.рф')+'/client-diary-share#'+diary.share_token;
      link.textContent='Ссылка для клиента';link.target='_blank';link.rel='noopener noreferrer';links.append(link);
    }
    const summaries=diary.imported?.energy_summaries||[];
    if(summaries.length){
      const section=root.querySelector('#energy-summary-section');section.hidden=false;
      for(const row of summaries){
        const tr=document.createElement('tr');
        for(const value of [row.start+' — '+row.end,window.f(row.active),window.f(row.resting),window.f(row.total)]){
          const td=document.createElement('td');td.textContent=value;tr.append(td);
        }
        section.querySelector('tbody').append(tr);
      }
    }
    window.dashboardSource={...source,saveTraining:(date,key,value)=>api(base+'/diary/training',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({date,key,value})})};
    const name=(card.display_name&&!card.display_name.includes('@')?card.display_name:card.messengers?.find(m=>m.first_name)?.first_name)||card.display_name||'Клиент';
    clientButton.textContent=name;
    document.title=name+' · Дашборд клиента';
    const crm=new URLSearchParams({user:id});
    if(new URLSearchParams(location.search).get('from')==='leads')crm.set('filter','leads');
    root.querySelector('[data-crm-link]').href='/admin/client-board/?'+crm;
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
    calculator.metabolismViewSlot=root.querySelector('[data-metabolism-view-slot]');
    window.EdabalansEmbed?.load(calculator);
    const script=document.createElement('script');
    script.src=document.querySelector('script[data-dashboard-ui]').src;
    script.onerror=()=>{status.hidden=false;status.textContent='Не удалось открыть дашборд. Обновите страницу.';};document.body.append(script);
  } catch(error){status.textContent=error.message;}
})();
