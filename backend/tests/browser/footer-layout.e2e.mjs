import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const footer = await readFile(new URL('../../app/static/site-footer.js', import.meta.url), 'utf8');
const embed = await readFile(new URL('../../app/static/embed.js', import.meta.url), 'utf8');
const origin = 'http://footer.test';
const browser = await chromium.launch({headless:true});
try {
  const reading = await browser.newPage();
  for (const surface of ['data-homepage-block="footer"', 'data-edabalans-footer="public-adaptive"']) {
    await reading.setContent(`<div data-edabalans-site-footer ${surface}></div>`);
    await reading.addScriptTag({content: footer});
    const group = reading.locator('.eb-reading');
    await group.waitFor();
    assert.equal(await group.locator('a').count(), 7);
    for (const width of [320,390,595,596,1024,1440]) {
      await reading.setViewportSize({width,height:800});
      const result = await group.evaluate(root => {
        const [contacts,owner,offer,docs,rights] = root.children;
        const top = node => node.getBoundingClientRect().top;
        return [root.offsetWidth >= 540, owner.innerText.includes('Сергеевич'),
          top(contacts.children[0]) === top(contacts.children[2]),
          top(owner) === top(offer), top(offer) === top(rights), top(docs) < top(rights),
          root.scrollWidth <= root.clientWidth];
      });
      const wide = width >= 596;
      assert.deepEqual(result,[wide,wide,wide,wide,!wide,true,true],surface + ' at ' + width);
    }
  }
  await reading.close();
  for (const width of [320,360,430,700,701,768,1440]) {
    for (const code of ['dqs','recipes','strength','metabolism','account','masterclass-course','calories-course','personal-access','public']) {
      const page = await browser.newPage({viewport:{width,height:900}});
      await page.route(origin+'/**', async route => {
        const path = new URL(route.request().url()).pathname;
        if (path === '/' && code === 'public') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<div data-edabalans-site-footer></div><script src="/site-footer.js"></script>'});
        if (path === '/') return route.fulfill({contentType:'text/html; charset=utf-8',body:`<style>body{margin:0;background:#f5f5f7}.card{background:white;border:1px solid #ccc;padding:12px}.eb-footer__row{letter-spacing:normal}</style><main data-edabalans-app="${code}"></main><script src="/embed.js"></script>`});
        if (path === '/embed.js') return route.fulfill({contentType:'application/javascript; charset=utf-8',body:embed});
        if (path === '/site-footer.js') return route.fulfill({contentType:'application/javascript; charset=utf-8',body:footer});
        if (path.startsWith('/api/')) return route.fulfill({json:{authenticated:true,email:'footer@example.test',ok:true,legal:{required:false},can_manage:false}});
        if (path.startsWith('/apps/')) {
          const nested = code === 'account' ? '<div id="dqs-app" class="account-course" data-edabalans-app="dqs"><div class="card dqs-body-card">Application</div></div>' : '<div class="card dqs-body-card recipe-shell">Application</div>';
          return route.fulfill({contentType:'text/html; charset=utf-8',body:`<div id="${code}-app"${code.endsWith('-course')?' class="course-shell"':''}>${code.endsWith('-course')?'<div class="main">'+nested+'</div>':nested}</div>`});
        }
        if (path === '/legal') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<main><h1>Документы</h1><a href="/legal/offer">Оферта</a></main>'});
        if (path === '/legal/offer') return route.fulfill({contentType:'text/html; charset=utf-8',body:'<main><h1>Оферта</h1></main>'});
        return route.fulfill({body:''});
      });
      await page.goto(origin);
      const inline = ['dqs','recipes','strength','metabolism','account'].includes(code);
      const publicMode = code === 'public';
      const root = page.locator('[data-edabalans-footer-mounted]');
      await root.waitFor();
      assert.equal(await root.count(),1);
      assert.equal(await root.getAttribute('data-edabalans-footer-mounted'),inline?'private-app-inline':publicMode?'public':code==='personal-access'?'private':'private-two-line');
      assert.equal(await root.evaluate(el=>Boolean(el.closest('.card,.dqs-body-card,.recipe-shell'))),false,'Footer must be outside application cards');
      const row = root.locator(inline?'.eb-app-legal__row':publicMode?'.eb-footer__row:visible,.eb-footer__mobile-preview:visible':'.eb-private-footer__links');
      const styles = await row.evaluate(el=>[...el.children].map(node=>{const s=getComputedStyle(node);return {family:s.fontFamily,size:s.fontSize,weight:s.fontWeight,color:s.color,accent:node.classList.contains('eb-footer__contacts-trigger'),top:node.getBoundingClientRect().top};}));
      for(const actual of styles){assert.equal(actual.family,styles[0].family);assert.equal(actual.size,styles[0].size);assert.equal(actual.weight,'400');assert.equal(actual.color,actual.accent?'rgb(8, 121, 179)':'rgb(89, 101, 116)');if(!publicMode)assert.ok(Math.abs(actual.top-styles[0].top)<1,'One row must remain one row');}
      assert.ok(await row.evaluate(el=>el.scrollWidth<=el.clientWidth+1),JSON.stringify({code,width,geometry:await row.evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth,text:el.innerText,font:getComputedStyle(el).fontSize}))}));
      if(publicMode){for(const link of await row.locator('a').evaluateAll(nodes=>nodes.map(el=>{const s=getComputedStyle(el);return {size:s.fontSize,weight:s.fontWeight,color:s.color,underline:s.textDecorationColor,contact:Boolean(el.closest('.eb-footer__contact-pair'))}}))){assert.equal(link.size,styles[0].size);assert.equal(link.weight,'400');assert.equal(link.color,link.contact?'rgb(8, 121, 179)':'rgb(89, 101, 116)');assert.equal(link.underline,link.color);}}
      if(!inline&&!publicMode){const other=await root.locator('.eb-private-footer__owner').evaluate(el=>({font:getComputedStyle(el).fontSize,weight:getComputedStyle(el).fontWeight}));assert.equal(other.font,styles[0].size);assert.equal(other.weight,'400');}
      if(width===360&&['dqs','personal-access'].includes(code)){
        await root.getByRole('button',{name:'Контакты',exact:true}).click();
        const dialog=root.locator('.eb-footer__contacts');assert.equal(await dialog.locator('a').count(),4);
        await dialog.getByRole('button',{name:'Закрыть',exact:true}).click();assert.equal(await dialog.isVisible(),false);
        await root.getByRole('button',{name:'Контакты',exact:true}).click();await page.mouse.click(1,1);assert.equal(await dialog.isVisible(),false);
        await root.getByRole('button',{name:'Документы',exact:true}).click();
        const docs=root.locator('.eb-app-documents');await docs.frameLocator('iframe').getByRole('link',{name:'Оферта'}).click();await docs.frameLocator('iframe').getByRole('heading',{name:'Оферта'}).waitFor();await docs.getByRole('button',{name:'К списку'}).click();await docs.frameLocator('iframe').getByRole('heading',{name:'Документы'}).waitFor();await docs.getByRole('button',{name:'Закрыть',exact:true}).click();
      }
      await page.close();
    }
  }
  console.log('Footer modes, outer placement, uniform typography, responsive rows and dialogs passed');
} finally { await browser.close(); }
