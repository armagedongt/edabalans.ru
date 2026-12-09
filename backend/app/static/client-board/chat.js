'use strict';
window.BoardChat=(()=>{
 const channelsLabel={telegram:'Telegram',max:'MAX'};
 const date=new Intl.DateTimeFormat('ru-RU',{dateStyle:'long',timeStyle:'short',timeZone:'Europe/Moscow'});
 const mediaLabel={photo:'Изображение',video:'Видео',voice:'Голосовое сообщение'};
 const symbols={
   attach:'<path d="M21 11.5l-8.5 8.5a5 5 0 0 1-7-7L15 3.5a3 3 0 0 1 4.2 4.2l-9 9a1 1 0 0 1-1.4-1.4l8.4-8.4"/>',
   mic:'<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2m-7 9v3m-3 0h6"/>',
   stop:'<rect x="6" y="6" width="12" height="12" rx="2"/>',
   close:'<path d="m6 6 12 12M18 6 6 18"/>',
 };
 const svg=name=>'<svg viewBox="0 0 24 24" aria-hidden="true">'+symbols[name]+'</svg>';
 const drafts=new Map(), selections=new Map(), sending=new Map();
 let active;
 function close(){
   active?.dispose();
   active=null;
 }
 function mount(host,person){
   close();
   const endpoint='/bot-api/users/'+encodeURIComponent(person)+'/chat';
   const requestHeaders={'X-Client-Board-Request':'1'};
   const html=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
   const stamped=value=>value?date.format(new Date(value)):'';
   const session=new AbortController();
   let request, channel, channelState, recorder, stream, recordTimer, recordStarted, acquiring=false, previewUrl;
   let loading=false, alive=true;
   const channelKey=()=>person+'|'+channel;
   const busy=()=>sending.has(channelKey());
   const q=selector=>host.querySelector(selector);
   const defaultDraft={text:'',attachment:null};
   const draft=()=>drafts.get(person+'|'+channel)||defaultDraft;
   const saveDraft=next=>{
     const key=person+'|'+channel;
     if(next.text||next.attachment)drafts.set(key,next);else drafts.delete(key);
   };
   const updateRecording=()=>{
     const button=q('[data-chat-record]');
     const recording=recorder?.state==='recording';
     button.innerHTML=svg(recording?'stop':'mic');
     button.setAttribute('aria-label',recording?'Остановить запись':'Записать голосовое');
     button.title=button.getAttribute('aria-label');
     const locked=acquiring||Boolean(recorder)||busy();
     button.disabled=acquiring||busy()||loading||Boolean(recorder&&!recording)||!channelState?.can_send;
     field.disabled=busy();
     file.disabled=locked||loading;
     q('[data-chat-reload]').disabled=locked||loading;
     for(const option of q('.board-chat-channels').querySelectorAll('button')){
       option.disabled=locked||option.dataset.connected!=='true';
     }
     if(recording){
       const length=Math.floor((Date.now()-recordStarted)/1000);
       q('[data-chat-recording]').hidden=false;
       q('[data-chat-recording] time').textContent=Math.floor(length/60)+':'+String(length%60).padStart(2,'0');
     }else q('[data-chat-recording]').hidden=true;
     q('[data-chat-send]').disabled=locked||loading||!channelState?.can_send||(!draft().text.trim()&&!draft().attachment);
   };
   function releaseRecording(){
     clearInterval(recordTimer);
     stream?.getTracks().forEach(track=>track.stop());
     stream=null;
   }
   function dispose(){
     alive=false;
     session.abort();
     request?.abort();
     if(recorder?.state==='recording')recorder.stop();
     releaseRecording();
     if(previewUrl)URL.revokeObjectURL(previewUrl);
   }
   active={dispose,host,onSendSettled};
   host.innerHTML='<header class="board-chat-head"><div class="tabs board-chat-channels" role="group" aria-label="Мессенджер"></div><button type="button" class="control" data-chat-reload>Обновить</button></header>'+
     '<p class="board-chat-status muted" data-chat-feedback role="status">Загружаю переписку…</p>'+
     '<div class="board-chat-log" aria-label="Сообщения"></div>'+
     '<form class="board-chat-compose" hidden><div data-chat-recording class="board-chat-recording" role="status" hidden><span>Идёт запись</span> <time>0:00</time></div>'+
     '<div class="board-chat-preview" data-chat-preview hidden></div>'+
     '<textarea rows="2" maxlength="4096" aria-label="Сообщение" placeholder="Написать сообщение"></textarea>'+
     '<div class="board-chat-actions"><label class="icon-btn board-chat-attach" role="presentation"><input type="file" accept="image/png,image/jpeg,video/mp4" aria-label="Прикрепить изображение или видео">'+svg('attach')+'</label>'+
     '<span class="board-chat-destination"></span><button type="button" class="icon-btn board-chat-mic" data-chat-record></button><button type="submit" class="primary" data-chat-send>Отправить</button></div></form>';
   const panel=q('.board-chat-log');
   const composer=q('.board-chat-compose');
   const field=composer.querySelector('textarea');
   const file=composer.querySelector('input[type=file]');
   const feedback=q('[data-chat-feedback]');
   const report=message=>{feedback.textContent=message;};
   async function fetchChat(url,options={}){
     const result=await fetch(url,{cache:'no-store',...options,headers:requestHeaders});
     if(!result.ok){
       const body=await result.json().catch(()=>({}));
       throw new Error(typeof body.detail==='string'?body.detail:'Не удалось выполнить действие');
     }
     return result.json();
   }
   function renderPreview(){
     const attachment=draft().attachment;
     const preview=q('[data-chat-preview]');
     if(previewUrl)URL.revokeObjectURL(previewUrl);
     previewUrl=attachment?URL.createObjectURL(attachment):null;
     preview.hidden=!attachment;
     preview.replaceChildren();
     if(!attachment)return;
     const type=attachment.type.split('/')[0];
     const node=document.createElement(type==='image'?'img':type);
     node.src=previewUrl;
     if(type==='image')node.alt='Изображение к сообщению';
     else node.controls=true;
     const remove=document.createElement('button');
     remove.type='button';
     remove.className='icon-btn';
     remove.innerHTML=svg('close');
     remove.setAttribute('aria-label','Убрать вложение');
     remove.addEventListener('click',()=>{if(busy())return;saveDraft({...draft(),attachment:null});renderPreview();updateRecording();});
     preview.append(node,remove);
   }
   function setAttachment(attachment){
     if(!channelState?.can_send||busy()||recorder||!attachment)return;
     if(!['image/png','image/jpeg','video/mp4','audio/mp4','audio/ogg','audio/webm'].includes(attachment.type.split(';')[0])){
       report('Поддерживаются JPG, PNG и видео MP4.');return;
     }
     if(attachment.size>(attachment.type.startsWith('image/')?10:24)*1024*1024){
       report('Файл слишком большой. Изображения до 10 МБ, видео и голосовые до 24 МБ.');return;
     }
     saveDraft({...draft(),attachment});
     report('');
     renderPreview();
     updateRecording();
   }
   function editForm(row,message,trigger){
     const targetChannel=channel;
     const targetContact=channelState.contact_id;
     const form=document.createElement('form');
     form.className='board-chat-edit';
     form.innerHTML='<textarea rows="2" aria-label="Исправленный текст"></textarea><div><button type="button" class="control">Отмена</button><button type="submit" class="primary">Сохранить</button></div>';
     const text=form.querySelector('textarea');
     text.value=message.body||'';
     text.maxLength=targetChannel==='max'?4000:message.attachment?1024:4096;
     trigger.hidden=true;
     row.querySelector('.board-chat-message').replaceWith(form);
     text.focus();
     form.querySelector('button').addEventListener('click',()=>{
       form.replaceWith(messageBubble(message));
       trigger.hidden=false;
       trigger.focus();
     });
     form.addEventListener('submit',async event=>{
       event.preventDefault();
       const submit=form.querySelector('[type=submit]');
       if(submit.disabled)return;
       submit.disabled=true;
       const data=new FormData();
       data.set('body',text.value);
       data.set('contact_id',targetContact);
       try{
         await fetchChat(endpoint+'/'+targetChannel+'/'+encodeURIComponent(message.id),{method:'PATCH',body:data});
         if(alive&&channel===targetChannel)await loadChannel(targetChannel);
       }catch(error){
         if(alive&&channel===targetChannel)report(error.message);
         submit.disabled=false;
       }
     });
   }
   function messageBubble(message){
     const box=document.createElement('div');
     box.className='board-chat-message';
     if(message.attachment&&mediaLabel[message.attachment])box.innerHTML='<strong>'+mediaLabel[message.attachment]+'</strong>';
     if(message.body){
       const body=document.createElement('p');
       body.textContent=message.body;
       box.append(body);
     }
     const meta=document.createElement('small');
     meta.className='muted';
     meta.textContent=[stamped(message.occurred_at),message.edited_at?'Изменено '+stamped(message.edited_at):'',message.status==='failed'?'Отправка не подтверждена':''].filter(Boolean).join(' · ');
     box.append(meta);
     return box;
   }
   function renderMessages(items){
     panel.replaceChildren();
     if(!items.length){panel.innerHTML='<p class="muted">Сообщений пока нет</p>';return;}
     for(const message of items){
       const row=document.createElement('div');
       row.className='board-chat-row'+(message.direction==='outgoing'?' outgoing':'');
       row.append(messageBubble(message));
       if(message.editable){
         const until=message.edit_until;
         const expired=until&&Date.parse(until)<=Date.now();
         const tools=document.createElement('div');
         tools.className='board-chat-edit-tools';
         tools.innerHTML='<small class="muted">'+(expired?'Срок истёк':until?'До '+html(stamped(until)):'Без указанного срока')+'</small>';
         if(!expired&&channelState.can_send){
           const button=document.createElement('button');
           button.type='button';
           button.className='board-chat-edit-link';
           button.textContent='Изменить';
           button.addEventListener('click',()=>{
             if(until&&Date.parse(until)<=Date.now()){button.remove();report('Срок редактирования сообщения истёк');return;}
             if(row.querySelector('.board-chat-message'))editForm(row,message,button);
           });
           tools.prepend(button);
         }
         row.append(tools);
       }
       panel.append(row);
     }
     panel.scrollTop=panel.scrollHeight;
   }
   async function loadChannel(next){
     if(!alive||acquiring||recorder||(busy()&&next!==channel))return;
     channel=next;
     selections.set(person,next);
     request?.abort();
     const current=new AbortController();
     request=current;
     channelState=null;
     loading=true;
     panel.replaceChildren();
     for(const button of q('.board-chat-channels').querySelectorAll('button')){
       button.setAttribute('aria-pressed',String(button.dataset.channel===channel));
     }
     composer.hidden=true;
     updateRecording();
     report('Загружаю переписку…');
     try{
       const data=await fetchChat(endpoint+'/'+next,{signal:current.signal});
       if(!alive||request!==current)return;
       channelState=data;
       renderMessages(data.messages);
       composer.hidden=!data.can_send;
       field.value=draft().text;
       q('.board-chat-destination').textContent='В '+channelsLabel[channel];
       renderPreview();
       report(busy()?'Отправляю…':data.can_send?'':data.contact_id?'Отправка в этот мессенджер недоступна':'Бот не подключён в этом мессенджере');
     }catch(error){
       if(!current.signal.aborted&&alive)report(error.message);
     }finally{
       if(request===current&&alive){loading=false;updateRecording();}
     }
   }
   async function start(){
     try{
       const {channels}=await fetchChat(endpoint,{signal:session.signal});
       if(!alive)return;
       const group=q('.board-chat-channels');
       group.innerHTML=channels.map(item=>'<button type="button" data-channel="'+html(item.platform)+'" data-connected="'+Boolean(item.contact_id)+'" aria-pressed="false"'+(!item.contact_id?' disabled':'')+'>'+html(channelsLabel[item.platform])+'</button>').join('');
       group.onclick=event=>{const target=event.target.closest('button[data-channel]');if(target&&!target.disabled)loadChannel(target.dataset.channel);};
       const saved=selections.get(person);
       const selected=channels.find(item=>item.platform===saved&&item.contact_id)||channels.find(item=>item.preferred&&item.contact_id)||channels.find(item=>item.can_send)||channels.find(item=>item.contact_id);
       if(selected)loadChannel(selected.platform);
       else report('У клиента нет подключённого бота');
     }catch(error){if(alive)report(error.message);}
   }
   field.addEventListener('input',()=>{saveDraft({...draft(),text:field.value});updateRecording();});
   field.addEventListener('paste',event=>{
     const pasted=[...(event.clipboardData?.files||[])].find(item=>item.type.startsWith('image/'));
     if(pasted){event.preventDefault();setAttachment(pasted);}
   });
   file.addEventListener('change',()=>{setAttachment(file.files[0]);file.value='';});
   q('[data-chat-reload]').addEventListener('click',()=>{if(busy())return;if(channel)loadChannel(channel);else start();});
   q('[data-chat-record]').addEventListener('click',async ()=>{
     if(recorder?.state==='recording'){recorder.stop();return;}
     if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){report('Этот браузер не поддерживает запись с микрофона');return;}
     if(acquiring||busy()||loading||recorder)return;
     acquiring=true;updateRecording();
     try{
       const audio=await navigator.mediaDevices.getUserMedia({audio:true});
       if(!alive){audio.getTracks().forEach(track=>track.stop());return;}
       stream=audio;
       const mime=['audio/mp4','audio/ogg;codecs=opus','audio/webm;codecs=opus'].find(type=>MediaRecorder.isTypeSupported(type));
       if(!mime)throw new Error('Unsupported recording');
       const chunks=[];
       recorder=new MediaRecorder(stream,{mimeType:mime});
       const recording=recorder;
       recording.addEventListener('dataavailable',event=>{if(event.data.size)chunks.push(event.data);});
       recording.addEventListener('stop',()=>{
         recorder=null;
         releaseRecording();
         if(!alive)return;
         const type=recording.mimeType.split(';')[0];
         const blob=new Blob(chunks,{type});
         if(blob.size)setAttachment(blob);
         updateRecording();
       });
       recording.addEventListener('error',()=>{
         recorder=null;
         releaseRecording();
         if(alive){report('Не удалось записать голосовое');updateRecording();}
       });
       recording.start(1000);
       recordStarted=Date.now();
       recordTimer=setInterval(()=>{
         if(Date.now()-recordStarted>=600000&&recording.state==='recording')recording.stop();
         updateRecording();
       },1000);
       report('');
     }catch{recorder=null;releaseRecording();if(alive)report('Не удалось включить микрофон. Проверьте доступ в браузере.');}
     finally{acquiring=false;if(alive)updateRecording();}
   });
   composer.addEventListener('submit',async event=>{
     event.preventDefault();
     if(busy()||loading||acquiring||recorder||!channelState?.can_send)return;
     const outgoing=draft();
     const body=outgoing.text.trim();
     if(!body&&!outgoing.attachment)return;
     const target=channel;
     const data=new FormData();
     data.set('body',body);
     data.set('contact_id',channelState.contact_id);
     if(outgoing.attachment)data.set('attachment',outgoing.attachment);
     const key=channelKey();
     const operation=fetchChat(endpoint+'/'+target,{method:'POST',body:data});
     sending.set(key,operation);
     updateRecording();
     report('Отправляю…');
     let error;
     try{
       await operation;
       if(drafts.get(key)===outgoing)drafts.delete(key);
     }catch(failure){error=failure;}
     finally{
       sending.delete(key);
       active?.onSendSettled(key,error);
     }
   });
   function onSendSettled(key,error){
     if(!alive||key!==channelKey())return;
     if(error){report(error.message);updateRecording();}
     else loadChannel(channel);
   }
   start();
 }
 return {mount,close,isMounted:host=>Boolean(host&&host===active?.host)};
})();
