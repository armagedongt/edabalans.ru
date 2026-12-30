(() => {
 document.body.classList.add('homepage-layout');
 const find = selector => document.querySelector(selector);
 const all = selector => [...document.querySelectorAll(selector)];
 if ('IntersectionObserver' in window && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
   const appear = new IntersectionObserver(entries => {
     for (const {target, isIntersecting} of entries) {
       if (!isIntersecting) continue;
       target.classList.add('is-in-view');
       appear.unobserve(target);
     }
   }, {rootMargin:'0px 0px -96px 0px'});
   all('.edb-pricing-list .edb-pricing-plan').forEach(node => appear.observe(node));
 }
 const mobile = matchMedia('(max-width: 899px)');
 const header = find('.desktop-header');
 const brand = find('.desktop-wordmark');
 const menuButton = find('[data-site-menu-toggle]');
 const marker = find('.cta-marker');
 const thirdCard = find('.homepage-program__list > .homepage-program__card:nth-child(3)');
 const ctaTrigger = thirdCard?.querySelector('.homepage-program__topic-list') || thirdCard || marker;
 const pinned = find('.pinned-action');

 const desktop = matchMedia('(min-width: 900px)');
 const contacts = find('.homepage-header-contacts');
 const topButton = find('.homepage-back-top');
 const contactLinks = find('.homepage-contact-links');
 for (const link of all('#mobile-contact-panel a')) contactLinks.append(link.cloneNode(true));
 document.addEventListener('click', event => {
   if (!contacts.contains(event.target)) contacts.open = false;
 });
 document.addEventListener('keydown', event => {
   if (event.key === 'Escape' && contacts.open) {
     contacts.open = false;
     contacts.querySelector('summary').focus();
   }
 });
 topButton.addEventListener('click', () => {
   window.scrollTo({top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'});
 });

 const cta = marker.querySelector('a');
 pinned.querySelector('.cta-arrow + span').textContent = cta.lastElementChild.textContent;
 const finalActions = find('#after-reviews .reviews-wall-cta__actions');
 const docks = all('[data-floating-vsl],[data-floating-review]');
 const readingAreas = all('.homepage-program__card, .edb-pricing-list');
 const teaser = find('[data-floating-vsl]');
 let previousLift = 0;
 function syncTop(){
   const hidden = menuButton.getAttribute('aria-expanded') === 'true' || window.scrollY < window.innerHeight * .75;
   if (topButton.hidden !== hidden) topButton.hidden = hidden;
   // Keep the last CTA, contact links and legal notices reachable on narrow screens.
   const lift = window.innerWidth < 1100 && finalActions
     ? Math.max(0, Math.ceil(window.innerHeight - finalActions.getBoundingClientRect().top + 12)) : 0;
   // Fade a silent miniature out instead of clipping it under the header.
   for (const dock of docks) {
     const crowded = lift > 0 && window.innerHeight - lift < header.offsetHeight + dock.offsetHeight;
     // Keep a muted preview off step numbers and pricing controls, including when jumping by anchor.
     const reading = dock === teaser && dock.classList.contains('is-visible') && readingAreas.some(area => {
       const box = area.getBoundingClientRect();
       return box.width > 0 && box.left < dock.offsetWidth + 16 &&
         box.top < dock.offsetTop + dock.offsetHeight + 10 && box.bottom > header.offsetHeight;
     });
     dock.classList.toggle('is-crowded', crowded || reading);
   }
   if (lift === previousLift) return;
   previousLift = lift;
   for (const control of [...docks, topButton]) {
     if (!control) continue;
     if (lift) control.style.setProperty('--end-clearance', lift + 'px');
     else control.style.removeProperty('--end-clearance');
   }
 }
 function syncHeader(){
   const fixed=header.classList.contains('is-cta');
   const open=menuButton.getAttribute('aria-expanded')==='true';
   header.inert = open;
   if (open || !desktop.matches) contacts.open = false;
   syncTop();
   brand.inert=fixed||open;
   pinned.inert=!fixed||open;
 }
 const stick = () => {
    const box = ctaTrigger.getBoundingClientRect();
    const fixed = box.top + box.height / 2 <= window.innerHeight / 2;
    syncTop();
    if (header.classList.contains('is-cta') === fixed) return;
    header.classList.toggle('is-cta',fixed);
    syncHeader();
 };
 new MutationObserver(syncHeader).observe(menuButton,{attributes:true,attributeFilter:['aria-expanded']});
 desktop.addEventListener('change', syncHeader);
 window.addEventListener('scroll',stick,{passive:true});
 window.addEventListener('resize',stick);
 const sizes = new ResizeObserver(stick);
 sizes.observe(document.body);
 sizes.observe(ctaTrigger);
 readingAreas.forEach(area => sizes.observe(area));
 docks.forEach(dock => sizes.observe(dock));
 document.fonts?.ready.then(stick);
 stick();
 find('.familiar-advice__figure').before(find('.familiar-advice__title'));
 const title=find('.anya-story__kicker');
 title.parentElement.classList.add('anya-heading-layout');
 const consultation = find('.homepage-consultation');
 consultation.classList.replace('homepage-program','copy-section');
 const inner = document.createElement('div');
 inner.className='copy-section__inner';
 inner.append(...consultation.children);
 consultation.append(inner);
 inner.querySelector('h2').classList.remove('homepage-program__title');
 inner.querySelector('.homepage-program__media').className='consultation-media';
 const consultationCopy=inner.querySelector('.homepage-program__copy');
 consultationCopy.className='consultation-copy';
 const paragraphs=[...consultationCopy.querySelectorAll('p')];
 const splitAt=['Отберу интересные фотографии','Дам конкретные рекомендации','Если вам понравится мой подход'];
 paragraphs.slice(1).forEach((paragraph,index)=>{
   const tail=paragraph.lastChild;
   if(tail?.nodeType!==Node.TEXT_NODE)return;
   const split=tail.textContent.indexOf(splitAt[index]);
   if(split<0)return;
   const next=document.createElement('p');
   next.textContent=tail.textContent.slice(split);
   tail.textContent=tail.textContent.slice(0,split).trimEnd();
   paragraph.after(next);
 });
 for(const label of consultationCopy.querySelectorAll('strong')){
   if(!/^(До|На|После) консультации/.test(label.textContent))continue;
   const hand=document.createElement('span');
   hand.setAttribute('aria-hidden','true');
   hand.textContent='👉 ';
   label.prepend(hand);
 }
 for (const card of all('.homepage-program__card')) {
   const media = card.querySelector('.homepage-program__media');
   const copy = card.querySelector('.homepage-program__copy');
   const topics = card.querySelector('.homepage-program__topic-list');
   if (!topics || !media || !copy) continue;
   const label = card.querySelector('.homepage-program__topics');
   const originalLabel = label.querySelector('strong').textContent;
   const panel = document.createElement('div');
   panel.className = 'topics-panel';
   const layout = () => {
     if (mobile.matches) {
       label.querySelector('strong').textContent = 'Некоторые темы по дням';
       label.before(panel);
       panel.append(label, topics);
     } else {
       label.querySelector('strong').textContent = originalLabel;
       panel.replaceWith(label, topics);
     }
   };
   layout();
   mobile.addEventListener('change',layout);
 }
 const anya = find('.anya-story__player-shell');
 const pricingList = find('.edb-pricing-assurances');
 const priceNote = pricingList.lastElementChild;
 const message = document.createElement('p');
 message.className = 'pricing-plain-note';
 message.append(...priceNote.lastElementChild.childNodes);
 priceNote.remove();
 pricingList.before(message);
 const syncNote = () => {message.hidden=pricingList.hidden;};
 new MutationObserver(syncNote).observe(pricingList,{attributes:true,attributeFilter:['hidden']});
 syncNote();
 const ribbon=find('.edb-pricing-ribbon');
 ribbon.hidden=true;
 const pricingHeader=find('.edb-pricing-intro');
 pricingHeader.hidden=true;
 find('.edb-pricing-phone').removeAttribute('aria-labelledby');
 find('.edb-pricing-phone').setAttribute('aria-label','Тарифы');
 const localNames = {
   'site.masterclass.basic':'Базовый минимум',
   'site.masterclass.recipes':'С ответами на вопросы',
   'site.masterclass.consult':'С консультацией'
 };
 for (const plan of all('.edb-pricing-plan[data-price-code]')) {
   const name=localNames[plan.dataset.priceCode];
   const heading=plan.querySelector('[data-price-field="name"]');
   const updateName=()=>{
     if(!name||!heading.textContent||heading.textContent===name)return;
     heading.textContent=name;
     heading.nextElementSibling?.setAttribute('aria-label','Подробнее о тарифе «'+name+'»');
   };
   new MutationObserver(updateName).observe(heading,{childList:true,characterData:true,subtree:true});
   updateName();
 }
 const counter=find('[data-review-counter]');
 new MutationObserver(()=>{
    if(counter.textContent.includes('/'))counter.textContent=counter.textContent.replace(' / ',' из ');
 }).observe(counter,{childList:true});
 function gallery(root,slides) {
   const box = document.createElement('div');
   box.className='anya-gallery';
   root.before(box);
   const bar = document.createElement('div');
   bar.className='anya-controls';
   const arrow = '<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12h16m-7-7 7 7-7 7"/></svg>';
   bar.innerHTML=`<button type="button" aria-label="Предыдущий слайд">${arrow}</button><span aria-live="polite"></span><button type="button" aria-label="Следующий слайд">${arrow}</button>`;
   box.append(...slides,bar);
   let pos=0;
   function show(i) {
     pos=(i+slides.length)%slides.length;
     slides.forEach((slide,j)=>{
       const frame = slide.querySelector('iframe[data-media-player]');
       if (pos!==j && !slide.hidden && frame?.hasAttribute('src')) {
         frame.contentWindow?.postMessage({type:'edabalans:pause-player'}, location.origin);
       }
       slide.hidden=pos!==j;
     });
     bar.querySelector('span').textContent=(pos+1)+' / '+slides.length;
   }
   show(0);
   bar.firstChild.onclick=()=>show(pos-1);
   bar.lastChild.onclick=()=>show(pos+1);
   let start;
   box.addEventListener('pointerdown',e=>start=[e.clientX,e.clientY]);
   box.addEventListener('pointerup',e=>{
      if(!start) return;
      const dx=e.clientX-start[0],dy=e.clientY-start[1];
      if(Math.abs(dx)>45 && Math.abs(dx)>Math.abs(dy))show(pos-Math.sign(dx));
      start=null;
   });
 }
 function photo(url,alt) {
   const img = document.createElement('img');
   img.src=url; img.alt=alt; img.loading='lazy';
   return img;
 }
 gallery(anya,[anya,photo('/preview/homepage-mobile/anya-before-after.webp','Аня до и после')]);
 all('[data-voice-seek]').forEach(seek=>{
   const widget=seek.closest('[data-voice-widget]');
   const audio=widget.querySelector('[data-voice-audio]');
   const author=widget.querySelector('.voice-widget__author');
   const avatar=widget.querySelector('.voice-widget__avatar');
   const time=author.querySelector('.voice-widget__meta');
   const wave=seek.closest('[data-voice-wave]');
   const footer=document.createElement('div');
   footer.className='voice-caption';
   const avatarPosition=document.createComment('avatar');
   const authorPosition=document.createComment('author');
   avatar.before(avatarPosition);
   author.before(authorPosition);
   let started=false;
   const layout=()=>{
     if(mobile.matches){
       widget.querySelector('.voice-widget__player').append(time);
       footer.append(avatar,author);
       widget.append(footer);
     } else {
       avatarPosition.after(avatar);
       authorPosition.after(author);
       author.append(time);
       footer.remove();
     }
     seek.disabled=mobile.matches && !started;
     seek.style.pointerEvents=mobile.matches ? 'none' : '';
     wave.style.touchAction=mobile.matches ? 'pan-y' : '';
   };
   layout();
   mobile.addEventListener('change',layout);
   audio.addEventListener('playing',()=>{started=true;seek.disabled=false;},{once:true});
   audio.addEventListener('loadedmetadata',()=>{if(mobile.matches&&!started)seek.disabled=true;});
   let start,drag=false;
   wave.addEventListener('pointerdown',e=>{
     if(!mobile.matches || !started)return;
     start=[e.clientX,e.clientY];drag=false;
     wave.setPointerCapture(e.pointerId);
   });
   wave.addEventListener('pointermove',e=>{
     if(!start)return;
     const dx=e.clientX-start[0],dy=e.clientY-start[1];
     if(!drag && Math.abs(dy)>7 && Math.abs(dy)>Math.abs(dx)){start=null;return;}
     if(Math.abs(dx)>9 && Math.abs(dx)>Math.abs(dy))drag=true;
   });
   wave.addEventListener('pointercancel',()=>start=null);
   wave.addEventListener('pointerup',e=>{
     if(!mobile.matches || !started || !start || !drag)return;
     const rect=wave.getBoundingClientRect();
     seek.value=Math.round((e.clientX-rect.left)/rect.width*1000);
     seek.dispatchEvent(new Event('input',{bubbles:true}));
     start=null;
   });

 });
})();
