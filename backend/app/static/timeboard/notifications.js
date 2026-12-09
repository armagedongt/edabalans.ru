const settings = document.querySelector('#push-settings');
const output = document.querySelector('#push-status');
const connect = document.querySelector('#push-connect');
const test = document.querySelector('#push-test');
const disconnect = document.querySelector('#push-disconnect');
let subscription = null, busy = false, unavailable = false, testNonce = null, testShown = false;

async function api(path, body) {
  const response = await fetch('api/push/'+path, body===undefined ? {} : {
    method:'POST', headers:{'Content-Type':'application/json','X-Timeboard-Request':'1'}, body:JSON.stringify(body),
  });
  if (response.status===401) {location.assign('/admin?next=/timeboard/'); throw Error('Войдите в доску снова.');}
  const data = await response.json().catch(()=>null);
  if (!response.ok || !data) throw Error(typeof data?.detail==='string'?data.detail:'Не удалось связаться с сервером.');
  return data;
}
function supported() {return window.isSecureContext && 'Notification' in window && 'serviceWorker' in navigator && 'PushManager' in window;}
function connected(value, configured=value) {
  connect.hidden=value; test.hidden=!value; disconnect.hidden=!configured;
}
async function inspect() {
  if (!supported()) {unavailable=true; output.textContent='Открой доску по HTTPS в обычном Chrome.'; return;}
  const config=await api('config');
  if (!config.enabled) {unavailable=true; output.textContent='Отправка на сервере выключена.'; return;}
  unavailable=false;
  const registration=await navigator.serviceWorker.getRegistration('/timeboard/');
  // A worker for another section must not be used to subscribe to private plans.
  subscription=registration?.scope===new URL('/timeboard/',location.origin).href ? await registration.pushManager.getSubscription() : null;
  const status=subscription ? await api('status',{endpoint:subscription.endpoint}) : {connected:false};
  connected(status.connected && Notification.permission==='granted',status.connected);
  output.textContent=Notification.permission==='denied' ? 'Уведомления заблокированы. Разреши их для сайта в настройках Chrome, затем подключи снова.' : status.connected ? status.verified ? 'Это устройство подключено.' : 'Подключение сохранено. Нажми «Отправить тест», чтобы включить доставку.' : 'Нажми «Включить уведомления» и разреши их в запросе Chrome.';
}
async function run(action) {
  if (busy) return;
  busy=true;
  for (const control of [connect,test,disconnect]) control.disabled=true;
  try {await action();} catch(error) {output.textContent=error.message;}
  finally {busy=false; for (const control of [connect,test,disconnect]) control.disabled=false; connect.disabled=unavailable;}
}
async function sendTest() {
  if (!subscription) throw Error('Сначала подключи уведомления.');
  output.textContent='Отправляю тест…';
  testNonce=crypto.randomUUID(); testShown=false;
  const result=await api('test',{endpoint:subscription.endpoint,nonce:testNonce});
  if (!testShown) output.textContent=result.status==='accepted' ? 'Тест принят службой доставки. Проверь уведомление на этом устройстве.' : result.status==='expired' ? 'Подключение устарело. Отключи его и включи заново.' : result.status==='retry' ? 'Служба доставки просит подождать. Повтори тест через две минуты.' : 'Подтверждения доставки нет. Автоматически повторять тест не буду.';
}
document.querySelector('[data-notifications]').onclick=()=>run(async()=>{
  document.querySelector('.tools-menu').open=false;
  settings.showModal(); output.textContent='Проверяю подключение…'; await inspect();
});
connect.onclick=()=>run(async()=>{
  if (!supported()) throw Error('Этот браузер не поддерживает уведомления.');
  output.textContent=Notification.permission==='granted' ? 'Подключаю устройство…' : 'Ожидаю разрешения Chrome. Подтверди запрос браузера.';
  // Request directly from the user gesture, before asynchronous network work.
  const permission=await Notification.requestPermission();
  if (permission!=='granted') throw Error('Без разрешения Chrome уведомления не подключатся.');
  output.textContent='Подключаю устройство…';
  const key=await api('key',{});
  const registration=await navigator.serviceWorker.register('/timeboard/sw.js',{scope:'/timeboard/'});
  if (!registration.active) await new Promise((resolve,reject)=>{
    const worker=registration.installing || registration.waiting;
    if (!worker) {reject(Error('Не удалось запустить уведомления. Открой доску заново.')); return;}
    worker.addEventListener('statechange',()=>{
      if(worker.state==='activated') resolve();
      else if(worker.state==='redundant') reject(Error('Не удалось запустить уведомления. Попробуй снова.'));
    });
  });
  const raw=atob(key.key.replace(/-/g,'+').replace(/_/g,'/'));
  subscription=await registration.pushManager.getSubscription() || await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:Uint8Array.from(raw,char=>char.charCodeAt(0))});
  const value=subscription.toJSON();
  await api('subscribe',{endpoint:value.endpoint,keys:value.keys});
  connected(true);
  await sendTest();
});
test.onclick=()=>run(sendTest);
disconnect.onclick=()=>run(async()=>{
  if(subscription) {
    await api('unsubscribe',{endpoint:subscription.endpoint});
    await subscription.unsubscribe(); subscription=null;
  }
  connected(false); output.textContent='На этом устройстве уведомления отключены. Ежедневные сводки Telegram автоматически не включаются.';
});
function close() {if(!busy) settings.close();}
document.querySelector('[data-push-close]').onclick=close;
settings.addEventListener('cancel',event=>{if(busy) event.preventDefault();});
settings.addEventListener('click',event=>{
  if(event.target!==settings) return;
  const box=settings.getBoundingClientRect();
  if(event.clientX<box.left || event.clientX>box.right || event.clientY<box.top || event.clientY>box.bottom) close();
});
if ('serviceWorker' in navigator) navigator.serviceWorker.addEventListener('message',event=>{
  if(event.data?.type==='timeboard-push-shown' && event.data?.testNonce===testNonce && testNonce) {
    testShown=true; output.textContent='Тестовое уведомление показано на этом устройстве.';
  }
});
