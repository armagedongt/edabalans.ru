import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const clientSource=readFileSync(new URL('../app/static/timeboard/notifications.js',import.meta.url),'utf8');
const workerSource=readFileSync(new URL('../app/static/timeboard/sw.js',import.meta.url),'utf8');

function browser({permission='granted',subscribeFails=false,activating=false,activationFails=false}={}) {
  const nodes=new Map(),calls=[];
  const node=selector=>{
    if(!nodes.has(selector)) nodes.set(selector,{hidden:false,disabled:false,textContent:'',addEventListener(){},showModal(){this.open=true;},close(){this.open=false;}});
    return nodes.get(selector);
  };
  const sub={endpoint:'https://fcm.googleapis.com/test',toJSON(){return {endpoint:this.endpoint,keys:{auth:'a',p256dh:'b'}};},async unsubscribe(){calls.push('unsubscribe');}};
  const listeners=[];
  const installing={state:'installing',addEventListener(name,fn){assert.equal(name,'statechange');listeners.push(fn);}};
  const registration={scope:'https://example.test/timeboard/',active:!activating,installing,pushManager:{async getSubscription(){return null;},async subscribe(options){if(activating)assert.equal(installing.state,'activated');calls.push('browser-subscribe');assert.equal(options.userVisibleOnly,true);assert.ok(options.applicationServerKey.length);return sub;}}};
  const Notification={permission,async requestPermission(){calls.push('permission');return permission;}};
  const navigator={serviceWorker:{async getRegistration(){return null;},async register(url,options){calls.push('worker');assert.equal(url,'/timeboard/sw.js');assert.equal(options.scope,'/timeboard/');if(activating)setImmediate(()=>{installing.state=activationFails?'redundant':'activated';calls.push(installing.state);for(const fn of listeners)fn();});return registration;},addEventListener(){}}};
  const fetch=async(url,options)=>{
    calls.push(url);
    if(options) {assert.equal(options.headers['X-Timeboard-Request'],'1');assert.equal(options.headers['Content-Type'],'application/json');}
    const body=url.endsWith('/key')?{key:Buffer.from('test-key').toString('base64url')}:url.endsWith('/test')?{status:'accepted'}:url.endsWith('/config')?{enabled:true}:{connected:true};
    const failed=subscribeFails && url.endsWith('/subscribe');
    return {ok:!failed,status:failed?500:200,json:async()=>failed?{detail:'Не удалось сохранить подключение.'}:body};
  };
  vm.runInNewContext(clientSource,{document:{querySelector:node},window:{isSecureContext:true,Notification,PushManager:class{}},Notification,navigator,fetch,location:{origin:'https://example.test',assign(){}},URL,Uint8Array,atob,crypto:{randomUUID:()=> '00000000-0000-4000-8000-000000000001'}});
  return {node,calls};
}

test('permission is requested from Connect only, before network; registration auto-tests this device',async()=>{
  const {node,calls}=browser();assert.deepEqual(calls,[]);
  await node('#push-connect').onclick();
  assert.equal(calls[0],'permission');
  assert.deepEqual(calls.slice(1),['api/push/key','worker','browser-subscribe','api/push/subscribe','api/push/test']);
  assert.equal(node('#push-test').hidden,false);
  assert.match(node('#push-status').textContent,/принят службой доставки/);
  await node('#push-disconnect').onclick();assert.ok(calls.includes('unsubscribe'));
  assert.equal(node('#push-connect').hidden,false);
});

test('denied permission or failed registration cannot claim a test was sent',async()=>{
  const denied=browser({permission:'denied'});await denied.node('#push-connect').onclick();
  assert.deepEqual(denied.calls,['permission']);assert.match(denied.node('#push-status').textContent,/Без разрешения/);
  const failed=browser({subscribeFails:true});await failed.node('#push-connect').onclick();
  assert.equal(failed.calls.includes('api/push/test'),false);assert.match(failed.node('#push-status').textContent,/Не удалось сохранить/);
});

test('first installation waits for activation before subscribing and handles install failure',async()=>{
  const first=browser({activating:true});await first.node('#push-connect').onclick();
  assert.ok(first.calls.indexOf('activated')<first.calls.indexOf('browser-subscribe'));
  assert.ok(first.calls.includes('api/push/test'));
  const failed=browser({activating:true,activationFails:true});await failed.node('#push-connect').onclick();
  assert.equal(failed.calls.includes('browser-subscribe'),false);assert.equal(failed.calls.includes('api/push/test'),false);
  assert.match(failed.node('#push-status').textContent,/Не удалось запустить/);
});

function worker() {
  const handlers={},shown=[],opened=[],messages=[];
  const self={location:{origin:'https://example.test'},addEventListener:(name,fn)=>{handlers[name]=fn;},skipWaiting(){},
    registration:{async showNotification(title,options){shown.push({title,options});}},
    clients:{async claim(){},async matchAll(){return [{postMessage:data=>messages.push(data)}];},async openWindow(url){opened.push(url);}}};
  vm.runInNewContext(workerSource,{self,URL});
  async function push(notice){let pending;handlers.push({data:{json:()=>notice},waitUntil:p=>{pending=p;}});await pending;}
  return {handlers,shown,opened,messages,push};
}

test('push displays system notification while app is closed and opens only the private board date',async()=>{
  const w=worker();
  await w.push({title:'⏳ Таймдоска · проверка',body:'Паспорт и диск',tag:'one',testNonce:'probe-one',url:'/timeboard/?date=2026-12-10'});
  assert.equal(w.shown.length,1);assert.equal(w.shown[0].options.body,'Паспорт и диск');
  assert.equal(w.shown[0].options.silent,false);assert.equal(w.messages[0].testNonce,'probe-one');
  let pending,closed=false;
  w.handlers.notificationclick({notification:{close(){closed=true;},data:w.shown[0].options.data},waitUntil:p=>{pending=p;}});
  await pending;assert.equal(closed,true);assert.deepEqual(w.opened,['https://example.test/timeboard/?date=2026-12-10']);
});

test('worker does not display or navigate cross-origin or another application payloads',async()=>{
  const w=worker();
  for(const url of ['https://evil.test/timeboard/','/admin','/timeboard/sonya/']) {
    await w.push({title:'bad',body:'bad',url});
    w.handlers.notificationclick({notification:{close(){},data:{url}},waitUntil(){assert.fail('unexpected navigation');}});
  }
  assert.equal(w.shown.length,0);assert.equal(w.opened.length,0);
});

test('notification date is expanded and scrolled on board startup, Today still selects today',async()=>{
  const source=readFileSync(new URL('../app/static/timeboard/app.js',import.meta.url),'utf8');
  const nodes=new Map(),scrolled=[],renders=[];
  function node(selector){
    if(!nodes.has(selector))nodes.set(selector,{hidden:false,style:{setProperty(){}},querySelector:node,querySelectorAll:()=>[],addEventListener(){},scrollIntoView(){scrolled.push(selector);}});
    return nodes.get(selector);
  }
  class FixedDate extends Date {constructor(...args){super(...(args.length?args:['2026-12-09T12:00:00Z']));}}
  const context=vm.createContext({document:{querySelector:node,addEventListener(){},fonts:{ready:{then(){}}}},
    location:{search:'?date=2026-12-10'},Date:FixedDate,Intl,URLSearchParams,Set,Map,
    ResizeObserver:class{observe(){}},setInterval(){},renders,
    fetch:async path=>({ok:true,status:200,json:async()=>path.endsWith('session')?{canEdit:true}:{revision:1,categories:{},entries:[]}})});
  vm.runInContext(source,context);
  // Rendering is the I/O boundary here; execute the real bootstrap/scroll logic.
  vm.runInContext('render=()=>renders.push(expanded ? {...expanded} : null)',context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(renders[0].key,'2026-12-10');assert.equal(renders[0].view,'all');
  assert.ok(scrolled.includes('[data-row="2026-12-10"]'));
  node('#today').onclick();assert.equal(scrolled.at(-1),'[data-row="2026-12-09"]');
});

test('day log opens all diary dates newest first, escapes notes and excludes plans',async()=>{
  const source=readFileSync(new URL('../app/static/timeboard/app.js',import.meta.url),'utf8');
  const nodes=new Map();
  function node(selector){
    if(!nodes.has(selector))nodes.set(selector,{hidden:false,style:{setProperty(){}},classList:{add(){}},querySelector:node,querySelectorAll:()=>[],addEventListener(){},scrollIntoView(){},setAttribute(){}});
    return nodes.get(selector);
  }
  const entries=[
    {id:'a'.repeat(32),date:'2026-12-08',cat:'history',title:'Вчера',note:'Отдых'},
    {id:'b'.repeat(32),date:'2026-12-09',cat:'history',title:'Ход дня',note:'17:20–19:40 — работа\n<script>bad()</script>'},
    {id:'c'.repeat(32),date:'2026-12-09',cat:'work',title:'Private planning task',note:'Not part of journal'}
  ];
  const context=vm.createContext({document:{querySelector:node,addEventListener(){},fonts:{ready:{then(){}}}},
    location:{search:'?view=journal'},Date,Intl,URLSearchParams,Set,Map,
    ResizeObserver:class{observe(){}},setInterval(){},
    fetch:async path=>({ok:true,status:200,json:async()=>path.endsWith('session')?{canEdit:true}:{revision:1,categories:{history:'Дневник'},entries}})});
  vm.runInContext(source,context);await new Promise(resolve=>setImmediate(resolve));
  const html=node('.sheet').innerHTML;
  assert.ok(html.indexOf('2026-12-09')<html.indexOf('2026-12-08'));
  assert.ok(html.includes('17:20–19:40 — работа'));
  assert.ok(html.includes('&lt;script&gt;bad()&lt;/script&gt;'));
  assert.equal(html.includes('Private planning task'),false);
  assert.equal(html.includes('data-sonya'),false);
  assert.equal(node('.journal-link').href,'/timeboard/');
  assert.equal(node('[data-filter="all"]').hidden,true);
  assert.equal(node('.journal-title').hidden,false);
});
