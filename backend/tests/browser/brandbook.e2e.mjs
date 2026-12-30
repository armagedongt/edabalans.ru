import assert from 'node:assert/strict';
import {readFile, mkdir, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';

const playwright = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const {chromium} = playwright.chromium ? playwright : playwright.default;
const staticRoot = fileURLToPath(new URL('../../app/static/', import.meta.url));
const origin = process.env.QA_BASE_URL || 'http://brandbook.test';
const messengersOnly = process.env.QA_FOCUS === 'messengers';
const cardOnly = process.env.QA_FOCUS === 'card-description';
assert.ok(!messengersOnly || process.env.QA_BASE_URL, 'Messenger smoke requires a real FastAPI QA_BASE_URL');
const entry = '/preview/app-visual-catalog/brandbook';
const evidenceRoot = process.env.QA_OUT;
assert(evidenceRoot, 'QA_OUT must name an external evidence directory');
const run = path.join(evidenceRoot, new Date().toISOString().replaceAll(':','-').replaceAll('.','-'));
await mkdir(run, {recursive:true});
// Baseline widths and both sides of the course layout (480) and owner's
// full-screen documents dialog (600) breakpoints. No production services run.
const adminOnly = process.env.QA_FOCUS === 'admin';
const widths = cardOnly ? [360,390,430,768,1440] : messengersOnly ? [360,430,560,561,647,648,649,650,651,768,1440] : adminOnly ? [360,430,679,680,681,768,949,950,951,1440] : [360,430,479,480,481,599,600,601,679,680,681,720,721,768,949,950,951,1440];
const baseline = new Set([360,430,768,1440]);
const results = [];
const brandbook = await readFile(path.join(staticRoot,'app-visual-catalog','brandbook.html'));
const messengerAssets = {
  'manrope-800.ttf':'/intensive/assets/roadmap/manrope-800.ttf',
  'max-full-colored-official.png':'/preview/homepage-mobile/max-full-colored-official.png',
  'max-full-colored-dark-official.png':'/preview/homepage-mobile/max-full-colored-dark-official.png',
};
let messengerFixture = await readFile(path.resolve(staticRoot,'../../../content/design-workflow/templates/social-contact-buttons/index.html'),'utf8');
for(const [name,url] of Object.entries(messengerAssets))messengerFixture=messengerFixture.replaceAll(name,url);
const sourceHashes = {};
for(const name of ['app-visual-catalog/brandbook.html','site-footer.js','content-gallery.js','site-typography.css','admin-workspaces.css','admin-workspaces.js'])sourceHashes[name]=createHash('sha256').update(await readFile(path.join(staticRoot,name))).digest('hex');
const browser = await chromium.launch({headless:true});
const mime = {'.css':'text/css; charset=utf-8','.js':'application/javascript; charset=utf-8','.mjs':'application/javascript; charset=utf-8','.svg':'image/svg+xml','.png':'image/png','.woff2':'font/woff2'};
const legalPage = (offer=false) => '<!doctype html><html lang="ru"><head><meta charset="utf-8"><link rel="stylesheet" href="/assets/site-typography.css"></head><body><main><h1>'+(offer?'Оферта':'Документы')+'</h1>'+(offer?'':'<a href="/legal/offer">Оферта</a>')+'<p>Проверочный текст документа вне области изменений брендбука.</p>'.repeat(45)+'</main></body></html>';
const box = locator => locator.evaluate(el => {
  const r=el.getBoundingClientRect(),s=getComputedStyle(el);
  return {x:r.x,y:r.y,width:r.width,height:r.height,scrollWidth:el.scrollWidth,clientWidth:el.clientWidth,scrollHeight:el.scrollHeight,clientHeight:el.clientHeight,font:s.fontFamily,size:s.fontSize,overflow:s.overflow,background:s.backgroundColor};
});
async function screenshot(page,name,locator=null,fullPage=true){
  if(process.env.QA_NO_SCREENSHOTS === '1')return;
  if(locator)await locator.screenshot({path:path.join(run,name+'.png')});
  else await page.screenshot({path:path.join(run,name+'.png'),fullPage});
}
function inside(child,parent,label){assert.ok(child.x>=parent.x-1&&child.x+child.width<=parent.x+parent.width+1,label+' stays within the horizontal container');}
async function waitClosed(dialog){await dialog.waitFor({state:'hidden'});}
async function waitFocused(locator){await locator.page().waitForFunction(example=>document.activeElement?.dataset.footerExample===example,await locator.getAttribute('data-footer-example'));}
try {
  for(const width of widths){
    const context=await browser.newContext({viewport:{width,height:900},isMobile:width<=600,hasTouch:width<=600,locale:'ru-RU',timezoneId:'Europe/Moscow',reducedMotion:'reduce'});
    const page=await context.newPage(), requests=[],mutations=[],unexpected=[],errors=[];
    page.on('pageerror',error=>errors.push(String(error)));
    await page.route('**/*',async route=>{
      const request=route.request(),url=new URL(request.url());
      requests.push({method:request.method(),path:url.pathname});
      if(!['GET','HEAD'].includes(request.method())){mutations.push({method:request.method(),url:request.url()});return route.abort('blockedbyclient');}
      if(url.origin!==origin){unexpected.push(request.url());return route.abort('blockedbyclient');}
      if(messengersOnly)return route.continue();
      if(url.pathname===entry)return route.fulfill({contentType:'text/html; charset=utf-8',body:brandbook});
      if(url.pathname==='/preview/app-visual-catalog/messengers')return route.fulfill({contentType:'text/html; charset=utf-8',headers:{'Content-Security-Policy':'sandbox'},body:messengerFixture});
      if(Object.values(messengerAssets).includes(url.pathname)){
        const relative=url.pathname.startsWith('/preview/')?'homepage-preview/'+url.pathname.split('/').at(-1):url.pathname.slice(1);
        return route.fulfill({contentType:url.pathname.endsWith('.png')?'image/png':'application/octet-stream',headers:{'Access-Control-Allow-Origin':'*'},body:await readFile(path.join(staticRoot,relative))});
      }
      if(url.pathname==='/api/apps/manager/context')return route.fulfill({json:{can_manage:false}});
      if(url.pathname==='/legal'||url.pathname==='/legal/offer')return route.fulfill({contentType:'text/html; charset=utf-8',body:legalPage(url.pathname.endsWith('/offer'))});
      if(url.pathname==='/favicon.ico')return route.fulfill({status:204,body:''});
      const relative=url.pathname.startsWith('/assets/')?url.pathname.slice('/assets/'.length):url.pathname==='/site-footer.js'?'site-footer.js':null;
      if(relative){
        const filename=path.resolve(staticRoot,relative==='brain-logo.png'?'homepage-preview/favicon-no-outline.png':relative);
        assert.ok(filename.startsWith(path.resolve(staticRoot)+path.sep),'Only real public static files are served');
        try{return await route.fulfill({contentType:mime[path.extname(filename)]||'application/octet-stream',body:await readFile(filename)});}catch(error){unexpected.push(url.pathname+': '+error.message);return route.fulfill({status:404,body:''});}
      }
      unexpected.push(url.pathname);return route.fulfill({status:404,body:''});
    });
    const row={width};
    try{
      await page.goto(origin+entry);
      await page.locator('#brandbook-dialog-footer[data-edabalans-footer-mounted]').waitFor();
      await page.waitForFunction(()=>document.querySelector('#sprite-count')?.textContent.trim());
      await page.evaluate(()=>document.fonts.ready);
      const font=await page.evaluate(()=>({loaded:[...document.fonts].filter(font=>font.family==='Manrope'&&font.status==='loaded').length,available:document.fonts.check('16px Manrope','Сергей Воронцов'),body:getComputedStyle(document.body).fontFamily}));
      assert.ok(font.loaded>0&&font.available&&font.body.includes('Manrope'),'Real local Manrope is loaded before geometry checks');row.font=font;
      const actions=page.locator('[data-tutorial-actions] button');
      assert.deepEqual(await actions.allTextContents(),['Далее','Дальше','Понятно']);
      assert(await actions.evaluateAll(buttons=>buttons.every(button=>
        button.matches('.ed-primary-action')&&getComputedStyle(button).backgroundColor==='rgb(38, 175, 255)'&&
        getComputedStyle(button).color==='rgb(255, 255, 255)')),'Primary tutorial actions use the bright homepage color');
      const initial=await page.evaluate(()=>({body:document.body.scrollWidth,viewport:document.documentElement.clientWidth}));
      assert.ok(initial.body<=initial.viewport+1,'Ordinary examples do not create page-wide horizontal scrolling: '+JSON.stringify(initial));row.page=initial;
      if(!messengersOnly&&!adminOnly){
        const card=page.locator('#card-description article');
        const geometry=await card.evaluate(el=>{
          const [title,status,description]=el.children;
          const rect=node=>{const r=node.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom};};
          const style=getComputedStyle(el),desc=rect(description),range=document.createRange();
          range.selectNodeContents(description);
          return {title:rect(title),status:rect(status),description:desc,card:rect(el),
            inset:parseFloat(style.paddingLeft)+parseFloat(style.borderLeftWidth),
            descriptionFont:getComputedStyle(description).fontSize,bodyFont:getComputedStyle(document.body).fontSize,
            textRight:Math.max(...Array.from(range.getClientRects(),r=>r.right)),
            overflow:description.scrollWidth>description.clientWidth||el.scrollWidth>el.clientWidth};
        });
        const {title,status,description,card:outer,inset}=geometry;
        assert.ok(title.right<=status.left+1&&description.top>=Math.max(title.bottom,status.bottom)-1,'Header and description are separate, non-overlapping rows');
        assert.ok(Math.abs(description.left-outer.left-inset)<=1&&Math.abs(outer.right-inset-description.right)<=1,'Whole-card description spans both columns');
        assert.ok(geometry.textRight>status.left&&!geometry.overflow,'Long text uses space below the status and stays within the card');
        assert.equal(geometry.descriptionFont,geometry.bodyFont,'Description preserves body type size');
        row.cardDescription=geometry;
        if(cardOnly||baseline.has(width))await screenshot(page,width+'-card-description',page.locator('#card-description'));
        if(cardOnly){
          assert.equal(mutations.length,0);assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[]);
          row.status='passed';row.requests=requests;results.push(row);console.log(width+': whole-card description geometry passed');continue;
        }
      }
      if(messengersOnly){
        const section=page.locator('#messengers'),frameElement=section.locator('iframe'),frame=frameElement.contentFrame();
        assert.equal(await frameElement.getAttribute('sandbox'),'','Demo grants no script, popup or navigation privileges');
        await frameElement.scrollIntoViewIfNeeded();
        await frame.getByRole('link').last().waitFor();await frame.locator('body').evaluate(()=>document.fonts.ready);
        assert.equal(await frame.getByRole('link').count(),4,'Both schemes render the same messenger pair');
        assert.equal(await frame.locator('img').evaluateAll(images=>images.every(img=>img.complete&&img.naturalWidth>0)),true);
        assert.equal(await frame.locator('body').evaluate(()=>[...document.fonts].filter(font=>font.family==='Manrope'&&font.status==='loaded').length),1);
        const layout=await frame.locator('body').evaluate(()=>({scroll:document.documentElement.scrollHeight,height:innerHeight,width:innerWidth,content:document.documentElement.scrollWidth}));
        assert.ok(layout.scroll<=layout.height+1,'Both schemes fit without a second vertical scroll: '+JSON.stringify(layout));
        assert.ok(layout.content<=layout.width+1,'Template does not overflow horizontally');
        for(const scheme of ['brand','light']){
          const pair=frame.locator('.eb-social-links--'+scheme),telegram=pair.getByRole('link',{name:'Написать в Telegram',exact:true});
          assert.equal(await pair.getByRole('link',{name:'Написать в MAX',exact:true}).count(),1);
          await telegram.hover();assert.notEqual(await telegram.evaluate(el=>getComputedStyle(el).transform),'none');
          await telegram.focus();assert.equal(await telegram.evaluate(el=>document.activeElement===el),true);
          if(baseline.has(width))await screenshot(page,width+'-messenger-'+scheme+'-focus',pair);
        }
        assert.ok(!requests.some(request=>/client-board|client-diary/.test(request.path)),'Demo loads no protected working screen');
        assert.equal(mutations.length,0);assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[]);
        if(baseline.has(width))await screenshot(page,width+'-messenger-schemes',section);
        row.messengers=layout;row.status='passed';row.requests=requests;results.push(row);console.log(width+': real FastAPI messenger template, font, both schemes and sandbox passed');continue;
      }
      const admin=page.locator('[data-admin-header][aria-label="Пример административной шапки"]'),workspace=admin.locator('.admin-workspaces'),workspaceTrigger=workspace.locator('summary');
      await workspaceTrigger.waitFor();
      assert.equal(await workspace.locator('nav [aria-current="page"]').textContent(),'CRM');
      const adminBox=await box(admin),adminRow=await box(admin.locator('[data-admin-header-row]'));
      inside(adminRow,adminBox,'Administrative header row');inside(await box(workspaceTrigger),adminBox,'Administrative screen switcher');
      const ownerMinHeight=await admin.locator('[data-admin-header-row]').evaluate(el=>parseFloat(getComputedStyle(el).minHeight));
      assert.ok(adminRow.height<=ownerMinHeight+1,'Catalogue spacing does not increase the owning header height');
      assert.ok((await workspaceTrigger.textContent()).includes('CRM'),'Screen identity remains readable');
      assert.equal(await admin.locator('img').evaluate(el=>el.complete&&el.naturalWidth>0),true,'Current project sign loads');
      const brandFont=await admin.locator('[data-admin-brand]').evaluate(el=>getComputedStyle(el).fontFamily);
      assert.ok(brandFont.includes('Unbounded'),'Admin brand uses its owning font');
      await workspaceTrigger.click();assert.equal(await workspace.evaluate(el=>el.open),true);
      const workspaceMenu=await box(workspace.locator('nav'));inside(workspaceMenu,{x:0,width},'Open workspace menu');
      assert.equal(await workspace.locator('nav a').first().getAttribute('href'),'/admin');
      if(baseline.has(width))await screenshot(page,width+'-admin-menu',workspace.locator('nav'));
      await page.keyboard.press('Escape');assert.equal(await workspace.evaluate(el=>el.open),false);assert.equal(await workspaceTrigger.evaluate(el=>el===document.activeElement),true);
      await workspaceTrigger.click();await page.locator('#admin-header h2').click();assert.equal(await workspace.evaluate(el=>el.open),false,'Outside press closes native workspace menu');
      assert.ok((await page.locator('#admin-header').textContent()).includes('Принятый локальный эталон'),'Local approval is separate from the current component');
      assert.equal(await page.locator('#admin-header a[href$="#иконки-при-первом-показе"]').count(),1,'First HTML contract has an owning source');
      row.admin={row:adminRow,font:brandFont,menu:workspaceMenu};
      if(baseline.has(width))await screenshot(page,width+'-admin-header',page.locator('#admin-header'));
      if(adminOnly){
        assert.equal(mutations.length,0);assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[]);
        assert.ok(!requests.some(request=>/client-board|client-diary/.test(request.path)),'Sample does not load a protected working screen');
        row.status='passed';row.requests=requests;results.push(row);console.log(width+': current administrative header, menu, focus and status passed');continue;
      }
      const navigation=page.getByRole('navigation',{name:'Разделы брендбука'});
      const anchors=await navigation.locator('a').evaluateAll(nodes=>nodes.map(el=>el.getAttribute('href')));
      assert.ok(anchors.includes('#headers')&&anchors.includes('#forms')&&anchors.includes('#dialogs')&&anchors.includes('#messengers'),'New samples are directly reachable');
      for(const hash of anchors){
        assert.ok(/^#[a-z][a-z-]*$/.test(hash),'Navigation stays on this brandbook');
        const target=page.locator(hash);assert.equal(await target.count(),1,'One target exists for '+hash);assert.equal(await target.evaluate(el=>el.tagName),'SECTION');
        await navigation.locator('a[href="'+hash+'"]').click();
        await page.waitForURL(url=>url.hash===hash);
        assert.ok(await target.isVisible(),'Navigation opens a ready group');
      }
      const messengerSection=page.locator('#messengers');
      assert.equal(await messengerSection.locator('a[href="/#final-title"]').count(),1,'Messenger entry points to the working public example');
      assert.equal(await messengerSection.locator('a[href$="social-contact-buttons/index.html"]').count(),1,'Both schemes point to their single canonical source');
      assert.equal(await messengerSection.locator('.social-button,.eb-social-link').count(),0,'Parent page does not duplicate the messenger component');
      assert.equal(await messengerSection.locator('iframe[sandbox=""][src="/preview/app-visual-catalog/messengers"]').count(),1,'One restricted frame reads the canonical template');
      if(baseline.has(width))await screenshot(page,width+'-messenger-entry',messengerSection);
      assert.ok(anchors.includes('#galleries'));
      if (baseline.has(width)) {
        const sample=page.locator('#galleries');
        const pictures=sample.locator('.eb-content-gallery__track img');
        for (const mode of ['grid-2','grid-3','grid-4','stories','square','wide']) {
          await sample.locator('[data-mode="'+mode+'"]').click();
          assert.equal(await sample.locator('#gallery-link').getAttribute('href'),'?gallery='+mode+'#galleries');
          assert.equal(await pictures.count(),12);
          const track=sample.locator('.eb-content-gallery__track');
          const cells=await pictures.evaluateAll(images=>images.map(i=>i.getBoundingClientRect().top));
          if (mode.startsWith('grid-')) assert.equal(cells.filter(y=>y===cells[0]).length,Number(mode.slice(-1)));
          else assert.ok(await track.evaluate(el=>el.scrollWidth>el.clientWidth));
          assert.ok(await sample.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        }
        await pictures.first().press('Enter');
        const enlarged=sample.locator('.eb-content-gallery__lightbox.active img');
        await page.keyboard.press('ArrowRight');
        assert.equal(await enlarged.getAttribute('alt'),'Пейзаж 2');
        await page.keyboard.press('Escape');
        assert.equal(await enlarged.count(),0);
        const file=path.join(staticRoot,'homepage-preview','favicon-no-outline.png');
        await sample.locator('#gallery-files').setInputFiles([file,file]);
        await sample.locator('[data-mode="grid-2"]').click();
        assert.equal(await pictures.count(),2);
        assert.ok((await pictures.first().getAttribute('src')).startsWith('blob:'));
        await pictures.first().evaluate(i=>i.decode());
        await sample.locator('#gallery-reset').click();
        assert.equal(await pictures.count(),12);
      }
      const footerSection=page.locator('#footers');
      const currentSamples=footerSection.locator('#footer-current [data-footer-sample]');
      assert.equal(await currentSamples.count(),4);
      assert.equal(await footerSection.locator('#footer-alternatives iframe').count(),0);
      for(const sample of await currentSamples.all()){
        const mode=await sample.getAttribute('data-footer-sample');
        for(const size of [900,360]){
          const preview=sample.locator('iframe[width="'+size+'"]');
          const rendered=preview.contentFrame().locator('[data-edabalans-footer-mounted="'+mode+'"]');
          await rendered.waitFor({state:'visible'});
          await preview.evaluate(frame=>frame.contentDocument.fonts.ready.then(()=>true));
          const geometry=await preview.evaluate(frame=>{
            const viewport=frame.parentElement;
            const footer=frame.contentDocument.querySelector('main');
            return {shown:viewport.clientHeight,expected:footer.scrollHeight*Math.min(1,viewport.clientWidth/Number(frame.width))};
          });
          assert.ok(Math.abs(geometry.shown-geometry.expected)<=2,'Footer preview fits its frame');
        }
      }
      const fullSize=currentSamples.first().locator('.footer-natural-size');
      await fullSize.locator('summary').click();
      await fullSize.getByRole('button',{name:'Контакты',exact:true}).click();
      const sampleContacts=fullSize.locator('.eb-footer__contacts');
      await sampleContacts.waitFor({state:'visible'});
      await page.keyboard.press('Escape');
      await waitClosed(sampleContacts);
      if(baseline.has(width))await screenshot(page,width+'-footers',footerSection);
      await fullSize.locator('summary').click();
      await footerSection.locator('#footer-alternatives > summary').click();
      await footerSection.locator('#footer-alternatives iframe').last().contentFrame().locator('[data-edabalans-footer-mounted="public-mobile-panel"]').waitFor({state:'visible'});
      assert.equal(await footerSection.locator('#footer-alternatives iframe').count(),4);
      if(baseline.has(width))await screenshot(page,width+'-footer-alternatives',footerSection);
      await footerSection.locator('#footer-alternatives > summary').click();
      row.anchors=anchors;
      assert.equal(await page.locator('.runtime-details[open]').count(),0,'Private working screens stay closed');
      assert.equal(await page.locator('.runtime-details iframe').count(),0,'No complete working page mounts by default');
      assert.equal(await page.locator('#brandbook-client-picker').isVisible(),false,'Static samples do not depend on private manager access');
      assert.ok(await page.locator('#palette .swatch').count()>0);assert.ok(await page.locator('#category-swatches .swatch').count()>0);
      const palette=page.locator('#app-colors');
      const fills=await palette.locator('.app-tones>div').evaluateAll(nodes=>nodes.map(el=>getComputedStyle(el).backgroundColor));
      const captions=await palette.locator('.app-tones small').evaluateAll(nodes=>nodes.map(el=>{
        const swatch=document.createElement('span');
        swatch.style.backgroundColor=el.textContent.trim();
        return swatch.style.backgroundColor;
      }));
      assert.deepEqual(fills,captions);
      assert.equal(new Set(fills).size,7);
      assert(!fills.includes('rgba(0, 0, 0, 0)'));
      if(baseline.has(width))await screenshot(page,width+'-app-colors',palette);
      const header=page.locator('#headers .compact-header-demo'),heading=header.locator('strong');
      await header.scrollIntoViewIfNeeded();
      const title=await heading.textContent();await heading.evaluate(el=>{el.textContent='Статистика тренировок за выбранный период';});
      const h=await box(header),titleBox=await box(heading),tools=await header.locator('a.tool').evaluateAll(nodes=>nodes.map(el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};}));
      assert.ok(tools.length===2,'Internal header keeps its two actions');
      inside(titleBox,h,'Long title');assert.ok(titleBox.scrollWidth<=titleBox.clientWidth+1&&titleBox.scrollHeight<=titleBox.clientHeight+1,'Long title remains readable rather than clipped');
      tools.forEach(tool=>inside(tool,h,'Header action'));
      assert.ok(Math.abs(tools[0].width-tools[1].width)<1&&Math.abs(tools[0].height-tools[1].height)<1,'Neighbor header actions retain equal target areas');
      assert.ok(titleBox.x>=tools[0].x+tools[0].width-1&&titleBox.x+titleBox.width<=tools[1].x+1,'Title and actions do not overlap');
      row.header={...h,title:titleBox,tools};
      if(baseline.has(width))await screenshot(page,width+'-header-long',page.locator('#headers'));
      await heading.evaluate((el,text)=>{el.textContent=text;},title);
      const applicationHeader=page.locator('#headers .application-header-demo'),appTrigger=applicationHeader.locator('[data-brandbook-app-title]');
      await appTrigger.locator('.ed-switch-label').waitFor();
      const appBounds=await box(applicationHeader);
      inside(await box(appTrigger),appBounds,'Application title switcher');
      inside(await box(applicationHeader.locator('.header-account-example')),appBounds,'Separate email');
      await appTrigger.click();const appMenu=page.getByRole('navigation',{name:'Пример приложений'});await appMenu.waitFor();
      assert.equal(await appMenu.getByRole('link',{name:'DQS',exact:true}).getAttribute('aria-current'),'page');
      await page.keyboard.press('Escape');await appMenu.waitFor({state:'detached'});assert.equal(await appTrigger.evaluate(el=>el===document.activeElement),true);
      if(baseline.has(width))await screenshot(page,width+'-application-header',page.locator('#headers'));
      const form=page.locator('#brandbook-form'),email=page.getByRole('textbox',{name:'Электронная почта'}),result=page.locator('#brandbook-form-result'),submit=form.getByRole('button',{name:'Проверить адрес'});
      await email.fill('');await submit.click();assert.equal(await result.isVisible(),false,'Required email cannot be skipped');assert.equal(await email.evaluate(el=>el.validity.valueMissing),true);
      await email.fill('не-почта');await submit.click();
      assert.equal(await email.evaluate(el=>el.validity.valid),false);assert.equal(await result.isVisible(),false,'Invalid email cannot produce local success');
      assert.equal(await page.evaluate(()=>document.activeElement?.id),'brandbook-email','Native validation focuses the invalid field');
      if(baseline.has(width))await screenshot(page,width+'-form-invalid',page.locator('#forms'));
      const checks=form.getByRole('checkbox');for(let i=0;i<await checks.count();i++){await checks.nth(i).check();assert.equal(await checks.nth(i).isChecked(),true);}
      await email.fill('sample@example.test');await submit.click();await result.waitFor({state:'visible'});
      assert.equal(await form.evaluate(el=>el.checkValidity()),true);assert.ok((await result.textContent()).includes('ничего не отправлено'),'Valid example is a local check rather than a delivery claim');
      assert.equal(mutations.length,0,'Form example performs no HTTP mutation');
      if(baseline.has(width))await screenshot(page,width+'-form-valid',page.locator('#forms'));
      await email.fill('new@example.test');assert.equal(await result.isVisible(),false,'Editing clears stale local success');
      row.form={email:await box(email),checks:await checks.count(),mutations:mutations.length};
      const contactOpener=page.locator('[data-footer-example="contacts"]'),contacts=page.locator('#brandbook-dialog-footer .eb-footer__contacts');
      const docsOpener=page.locator('[data-footer-example="documents"]'),docs=page.locator('#brandbook-dialog-footer .eb-app-documents');
      await contactOpener.click();await contacts.waitFor({state:'visible'});
      assert.equal(await contacts.evaluate(el=>el.open),true);await contacts.getByRole('heading').click();assert.equal(await contacts.isVisible(),true,'Clicking content keeps contacts open');
      const contactsBox=await box(contacts);inside(contactsBox,{x:0,width},'Contacts dialog');row.contacts=contactsBox;
      if(baseline.has(width))await screenshot(page,width+'-contacts-open',contacts);
      await contacts.getByRole('button',{name:'Закрыть',exact:true}).click();await waitClosed(contacts);await waitFocused(contactOpener);
      await contactOpener.click();await contacts.waitFor({state:'visible'});await page.keyboard.press('Escape');await waitClosed(contacts);await waitFocused(contactOpener);
      await contactOpener.click();await contacts.waitFor({state:'visible'});await page.mouse.click(1,1);await waitClosed(contacts);await waitFocused(contactOpener);
      await docsOpener.click();await docs.waitFor({state:'visible'});const frame=docs.frameLocator('iframe');await frame.getByRole('heading',{name:'Документы',exact:true}).waitFor();
      await docs.getByRole('heading',{name:'Документы',exact:true}).click();assert.equal(await docs.isVisible(),true,'Clicking documents header keeps it open');
      const documentsBox=await box(docs);row.documents=documentsBox;inside(documentsBox,{x:0,width},'Documents dialog');
      if(width<=600){assert.ok(Math.abs(documentsBox.x)<1&&Math.abs(documentsBox.y)<1&&Math.abs(documentsBox.width-width)<1&&Math.abs(documentsBox.height-900)<1,'Long owner dialog fills mobile viewport');}
      const close=await box(docs.getByRole('button',{name:'Закрыть',exact:true}));inside(close,documentsBox,'Document close action');assert.ok(close.y>=documentsBox.y&&close.y+close.height<=documentsBox.y+documentsBox.height,'Cross stays inside the long dialog');
      if(baseline.has(width))await screenshot(page,width+'-documents-open',null,false);
      await frame.getByRole('link',{name:'Оферта',exact:true}).click();await frame.getByRole('heading',{name:'Оферта',exact:true}).waitFor();
      await frame.locator('p').first().click();assert.equal(await docs.isVisible(),true,'Clicking document body keeps the owner dialog open');
      await docs.getByRole('button',{name:'К списку',exact:true}).click();await frame.getByRole('heading',{name:'Документы',exact:true}).waitFor();
      await docs.getByRole('button',{name:'Закрыть',exact:true}).click();await waitClosed(docs);await waitFocused(docsOpener);
      await docsOpener.click();await docs.waitFor({state:'visible'});await frame.getByRole('heading',{name:'Документы',exact:true}).waitFor();await frame.locator('p').first().click();await page.keyboard.press('Escape');await waitClosed(docs);await waitFocused(docsOpener);
      // On phones the long owner dialog intentionally has no outside area.
      if(width>600){await docsOpener.click();await docs.waitFor({state:'visible'});await page.mouse.click(1,1);await waitClosed(docs);await waitFocused(docsOpener);}
      await page.keyboard.press('Tab');assert.equal(await page.evaluate(()=>document.activeElement!==document.body&&!document.activeElement?.closest('dialog:not([open])')),true,'Keyboard navigation resumes outside closed dialogs');
      await page.waitForFunction(()=>!document.querySelector('#brandbook-dialog-footer .eb-app-documents iframe').hasAttribute('src'));
      assert.equal(await docs.locator('iframe').getAttribute('src'),null,'Closing documents releases its selected legal document');
      assert.equal(await page.locator('.runtime-details iframe').count(),0);assert.equal(mutations.length,0);assert.deepEqual(unexpected,[],'All resources and data stay on controlled local boundaries');assert.deepEqual(errors,[],'Real owner scripts initialize without page errors');
      if(baseline.has(width)){await page.goto(origin+entry);await page.locator('#brandbook-dialog-footer[data-edabalans-footer-mounted]').waitFor();await page.evaluate(()=>document.fonts.ready);await screenshot(page,width+'-structure');await screenshot(page,width+'-header',page.locator('#headers'));await screenshot(page,width+'-form',page.locator('#forms'));}
      row.status='passed';row.requests=requests;row.postCount=mutations.length;results.push(row);
      console.log(width+': brandbook navigation, real fonts, header, local form and shared owner dialogs passed');
    }catch(error){row.status='failed';row.error=String(error.stack||error);row.unexpected=unexpected;row.errors=errors;results.push(row);await screenshot(page,width+'-failure',null,false);throw error;}
    finally{await context.close();await writeFile(path.join(run,'results.json'),JSON.stringify({scope:'Selected brandbook samples and navigation; real local assets/owner footer, private manager and legal data boundaries only are fixtures',engine:'Headless Chromium; mobile/touch emulation through 600px, desktop above',sourceHashes,run,results},null,2));}
  }
  console.log('Brandbook selected-area checks passed. Evidence: '+run);
}finally{await browser.close();}
