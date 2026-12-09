// No fetch handler or private cache: this worker only displays notifications.
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('push',event=>{
  if(!event.data) return;
  const notice=event.data.json();
  const url=new URL(notice.url || '/timeboard/',self.location.origin);
  if(url.origin!==self.location.origin || url.pathname!=='/timeboard/') return;
  event.waitUntil((async()=>{
    await self.registration.showNotification(notice.title,{
      body:notice.body,tag:notice.tag,icon:'/assets/account-pwa-512.png',
      data:{url:url.href},silent:false,
    });
    const windows=await self.clients.matchAll({type:'window',includeUncontrolled:true});
    if(notice.testNonce) for(const client of windows) client.postMessage({type:'timeboard-push-shown',testNonce:notice.testNonce});
  })());
});
self.addEventListener('notificationclick',event=>{
  event.notification.close();
  const url=new URL(event.notification.data?.url || '/timeboard/',self.location.origin);
  if(url.origin!==self.location.origin || url.pathname!=='/timeboard/') return;
  event.waitUntil(self.clients.openWindow(url.href));
});
