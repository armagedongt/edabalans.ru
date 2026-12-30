import assert from 'node:assert/strict';
import {mkdir, readFile} from 'node:fs/promises';

const {[process.env.QA_BROWSER||'chromium']:chromium} = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright');
const out = process.env.QA_OUT;
assert(out, 'QA_OUT must name a fresh external evidence directory');
await mkdir(out, {recursive: true});

const staticRoot = new URL('../../app/static/', import.meta.url);
const footerJs = await readFile(new URL('site-footer.js', staticRoot), 'utf8');
const siteTokens = (await readFile(new URL('site-typography.css', staticRoot), 'utf8')).replace(/@font-face\s*\{[^}]*\}/g,'');
const accountFragment = await readFile(new URL('apps/account.html', staticRoot), 'utf8');
const lucideSprite = await readFile(new URL('ui-icons/lucide.svg', staticRoot), 'utf8');
const installation = await readFile(new URL('account-install.html', staticRoot), 'utf8');
const discussionCss = await readFile(new URL('masterclass-discussion.css', staticRoot), 'utf8');
const pickerJs = await readFile(new URL('app-client-picker.mjs', staticRoot), 'utf8');
const discussionJs = await readFile(new URL('masterclass-discussion.js', staticRoot), 'utf8');
const accountCss = await readFile(new URL('account-visual.css', staticRoot), 'utf8');
const accountThemeJs = await readFile(new URL('account-theme.js', staticRoot), 'utf8');
const accountThemeCss = await readFile(new URL('account-theme.css', staticRoot), 'utf8');
const masterclassCss = await readFile(new URL('masterclass.css', staticRoot), 'utf8');
const articleTypography = await readFile(new URL('../../../content/article-components/typography.css', import.meta.url), 'utf8');
const articleNote = await readFile(new URL('../../../content/article-components/note.css', import.meta.url), 'utf8');
const programCardCss = await readFile(new URL('public-program-card.css', staticRoot), 'utf8');
const programCardJs = await readFile(new URL('public-program-card.js', staticRoot), 'utf8');
const masterclassJs = await readFile(new URL('masterclass.js', staticRoot), 'utf8');
const manropeFont = (await readFile(new URL('blog/fonts/manrope-cyrillic.woff2', staticRoot))).toString('base64');
const manropeFace = `@font-face{font-family:Manrope;src:url(data:font/woff2;base64,${manropeFont}) format('woff2');font-weight:400 900;font-style:normal;font-display:block}`;

const accountData = {
  email: 'sergey@example.test',
  state: 'ready',
  masterclass_upgrade_available: false,
  account_manager:{can_manage:true,actor:{email:'sergey@example.test'}},
  legal: {required: false, documents: []},
  courses: [
    {code: 'masterclass', title: 'Мастер-класс по изменению питания и пищевых привычек', summary: '20 дней последовательной программы.', tariff: 'С консультацией', app: 'masterclass-course', owned: true, ready: true, state: 'available', maintenance: false},
    {code: 'recordings', title: 'Разборы реальных дневников питания', ready: false, owned: false},
    {code: 'calories', title: 'Мини-курс «Калорийный»', summary: 'Практика энергетического баланса.', app: 'calories-course', owned: false, ready: true, maintenance: false, product_code: 'calories'},
    {code: 'strength', title: 'Тренировки', product_code: 'training', owned: true, ready: true, state: 'masterclass_locked'},
  ],
  applications: [
    {code: 'dqs', title: 'Система оценки качества питания', summary: 'Оценка качества питания.', app: 'dqs', owned: true, ready: true, state: 'available', maintenance: false, can_resend_link: true},
    {code: 'strength', title: 'Дневник силовых тренировок', summary: 'История тренировок.', app: 'strength', owned: true, ready: true},
    {code: 'recipes', title: 'Калькулятор и каталог рецептов', summary: 'Ваши рецепты.', owned: false, ready: true},
    {code: 'metabolism', title: 'Калькулятор метаболизма', summary: 'Расход энергии.', owned: true, ready: true, state: 'masterclass_locked'},
  ],
};

const offerData = {
  expires_at: null,
  owned_products: [
    {code: 'masterclass', name: 'Мастер-класс', purchased: true},
    {code: 'app:dqs', name: 'Баланс категорий', purchased: false},
  ],
  offers: [
    {code: 'single:recipes', composition: 'single', title: 'Система рецептов', description: 'Как научиться собирать здоровые тарелки быстро, просто и вкусно.', long_description: '', items: ['recipes'], details: [], standard_price: 3900, price: 2900, saving: 1000, saving_percent: 26},
    {code: 'single:calories', composition: 'single', title: 'Мини-курс «Калорийный»', description: 'Как разобраться с калориями без вечной бухгалтерии.', long_description: '', items: ['calories'], details: [], standard_price: 3900, price: 2900, saving: 1000, saving_percent: 26},
    {code: 'single:consultation', composition: 'single', title: 'Индивидуальная консультация', description: 'Разбор дневника питания и понятный следующий шаг.', long_description: '', items: ['consultation'], details: [], standard_price: 8900, price: 7900, saving: 1000, saving_percent: 11},
  ],
  product_presentations: {
    recipes: {name: 'Система рецептов', description: '', canonical_html: '<p>Не отдельная «правильная кухня», а понятный способ собирать еду под обычную жизнь.</p><blockquote><p>Подсказка для обычного дня.</p></blockquote><h2>Что будет внутри</h2><h3>Конструктор блюд</h3><p>Разберём продукты, сочетания и удобные заготовки.</p><h3>Готовая еда</h3><p>Научимся выбирать подходящие варианты в магазине и доставке.</p>'},
    calories: {name: 'Мини-курс «Калорийный»', description: 'Практический курс.', features: [], program: []},
    consultation: {name: 'Индивидуальная консультация', description: 'Разбор вашей ситуации.', features: [], program: []},
  },
  product_offer_actions: {
    recipes: [{composition: 'single', offer_code: 'single:recipes', title: 'Система рецептов', standard_price: 3900, price: 2900, saving: 1000, saving_percent: 26}],
    calories: [], consultation: [],
  },
};

const browser = await chromium.launch({headless: true, executablePath: process.env.QA_CHROMIUM_EXECUTABLE || undefined});
const context = await browser.newContext({viewport: {width: 1440, height: 1000}, reducedMotion: 'reduce'});

async function checkAvailabilityOrder(page) {
  const cards = grid => page.locator(grid).evaluate(el=>Array.from(el.children,card=>card.dataset.courseCode||card.dataset.applicationCode));
  assert.deepEqual(await cards('.account-grid'),['masterclass','calories','recordings','strength']);
  assert.deepEqual(await cards('.application-grid'),['dqs','strength','recipes','metabolism']);
}

async function captureAccount() {
  const page = await context.newPage();
  await page.route('http://fixture.test/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if(path==='/lk/install')return route.fulfill({contentType:'text/html',body:installation});
    if(path==='/assets/ui-icons/lucide.svg')return route.fulfill({contentType:'image/svg+xml',body:lucideSprite});
    if(path==='/assets/app-client-picker.mjs')return route.fulfill({contentType:'text/javascript',body:pickerJs});
    if(path==='/assets/masterclass-discussion.js')return route.fulfill({contentType:'text/javascript',body:discussionJs});
    if(path.startsWith('/assets/')&&path.endsWith('.css')){
      const css=await readFile(new URL(path.slice('/assets/'.length),staticRoot),'utf8').catch(()=> '');
      return route.fulfill({contentType:'text/css',body:css});
    }
    return route.fulfill({contentType:'text/html',body:'<!doctype html>'});
  });
  await page.goto('http://fixture.test/lk?layout=full');
  const setup = `<script>
    window.EdabalansIdentity={email:'sergey@example.test',source:'native'};
    window.EdabalansAccountPayload=${JSON.stringify(accountData)};
    window.EdabalansAppHost='http://fixture.test';
    window.EdabalansEmbed={waitUntilReady:function(){},load:function(){return Promise.resolve();},loadDiscussionSettingsAssets:function(){return Promise.resolve(window.EdabalansMasterclassDiscussion);}};
    window.fetch=function(url,options){
      var path=String(url), body=options&&options.body?(options.body instanceof FormData?Object.fromEntries(options.body):JSON.parse(options.body)):{};
      var payload={};
      if(path.indexOf('/messengers?')>=0) payload={linked:{telegram:{linked:true,preferred:true},max:{linked:false,preferred:false}},preferred_platform:'telegram'};
      else if(path.indexOf('/messenger-links')>=0) payload={platform:body.platform,deep_link:'https://example.test/'+body.platform};
      else if(path.endsWith('/discussion/day-01/thread')) payload={profile:{name:'Сергей',about:'Старое описание',avatar:null}};
      else if(path.endsWith('/discussion/day-01/profile')) {
        if(options.method!=='PUT')return Promise.resolve(new Response('{}',{status:405}));
        window.savedDiscussionProfile=body;payload={avatar:null};
      }
      else if(path.indexOf('/account-offers')>=0) payload={staged_upsells:true,offers:[{code:'single:recipes'}],focusable_product_codes:['calories','recipes']};
      return Promise.resolve(new Response(JSON.stringify(payload),{status:200,headers:{'Content-Type':'application/json'}}));
    };
  </script>`;
  const renderAccount=fixture=>page.setContent(`<!doctype html><meta charset="utf-8"><style>${siteTokens}${manropeFace}${accountCss}</style><style>${accountThemeCss}</style><style>${discussionCss}</style>${fixture}<script>${accountThemeJs}</script><script>${discussionJs}</script>${accountFragment.replace(/<link\b[^>]*>/g, '').replace(/<script\b[^>]*\bsrc=[^>]*><\/script>/g, '')}<div data-edabalans-footer="private"></div><script>${footerJs}</script>`, {waitUntil: 'domcontentloaded'});
  await renderAccount(setup);
  await page.getByRole('heading',{name:'Личный кабинет'}).waitFor();
  await page.locator('[data-application-code="recipes"] .purchase').waitFor();
  await page.evaluate(() => document.fonts.ready);
  assert(await page.evaluate(() => document.fonts.check('16px Manrope')), 'Manrope fixture font is unavailable');
  for (const width of [360, 430, 431, 720, 760, 761, 768, 900, 901, 1440]) {
    await page.setViewportSize({width, height: 1000});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `account overflow at ${width}`);
    const header=page.locator('.account-head');
    const before=await header.boundingBox(),beforeEmail=await page.locator('.account-session-email').boundingBox();
    await page.locator('button[data-account-layout]').click();
    assert.deepEqual(await header.boundingBox(),before,'switching layouts keeps the header in place');
    assert.equal((await page.locator('.account-session-email').boundingBox()).x,beforeEmail.x,'email stays aligned');
    if([360,430,768,1440].includes(width))await page.screenshot({path:`${out}/account-compact-${width}.png`,fullPage:true});
    assert(await page.locator('.application-card').first().evaluate(card=>Math.abs(card.getBoundingClientRect().width-card.parentNode.getBoundingClientRect().width)<1));
    const recordings=page.locator('[data-course-code="recordings"]');
    const plannedCourse=recordings.locator('.account-full-soon');
    assert.equal(await plannedCourse.textContent(),'Скоро');
    assert(await plannedCourse.isEnabled());
    assert.equal(await page.locator('.account-course-state-icon').count(),0);
    const trainingAction=page.locator('[data-application-code="strength"] .account-open');
    assert.equal(await trainingAction.evaluate(button=>getComputedStyle(button).opacity),'1');
    assert(await trainingAction.locator('svg').isVisible());
    const waitingApp=page.locator('[data-application-code="metabolism"]');
    const waitingStatus=waitingApp.locator('.account-full-soon');
    assert(await waitingStatus.isVisible());
    const waitingTitle=(await waitingApp.getByRole('heading').boundingBox());
    assert.deepEqual(await waitingApp.locator('.account-card-copy').evaluate(copy=>[...copy.children].map(element=>[element.tagName,element.textContent])),[['H3','Калькулятор метаболизма'],['P','Расход энергии.']]);
    assert((await waitingStatus.boundingBox()).x>=waitingTitle.x+waitingTitle.width);
    assert.equal(await page.locator('[data-application-code="dqs"] h3').textContent(),'Система оценки качества питания');
    const appOpen=page.locator('[data-application-code="dqs"] .account-open');
    const appBuy=page.locator('[data-application-code="recipes"] .purchase');
    assert.equal(await appBuy.textContent(),'Хочу');
    assert.equal(await appBuy.evaluate(el=>getComputedStyle(el).opacity),'1');
    assert.equal(await appBuy.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 104, 46)');
    assert.equal(await appOpen.locator('use').getAttribute('href'),'/assets/ui-icons/lucide.svg#arrow-right');
    assert.equal(await waitingStatus.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 212, 125)');
    await checkAvailabilityOrder(page);
    if(width===360){
      await page.evaluate(()=>{ document.documentElement.dataset.accountTheme='dark'; });
      assert.equal(await waitingStatus.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 212, 125)');
      assert.equal(await plannedCourse.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 212, 125)');
      await page.evaluate(()=>{ document.documentElement.dataset.accountTheme='light'; });
    }
    const footer=page.locator('.eb-footer');
    const [above,below]=await footer.evaluate(el=>[getComputedStyle(el).paddingTop,getComputedStyle(el.querySelector('.eb-footer__inner')).paddingTop]);
    assert.equal(await footer.locator('.eb-private-footer__links').count(),1);
    assert.equal(await footer.locator('.eb-private-footer__owner').count(),1);
    assert.equal(above,'8px');
    assert.equal(above,below);
    const lastCard = page.locator('.application-card').last();
    const cardBounds=await lastCard.boundingBox();
    const beforeFooter=(await footer.boundingBox()).y-cardBounds.y-cardBounds.height;
    assert(Math.abs(beforeFooter)<1,`content gap before footer at ${width}px: ${beforeFooter}px`);
    const upgrade = page.locator('[data-tier-upgrades]');
    const sectionTitle = page.getByRole('heading', {name: 'Курсы и программы'});
    const titleSize = await sectionTitle.evaluate(el => getComputedStyle(el).fontSize);
    const upgradeSize = await upgrade.evaluate(el => getComputedStyle(el).fontSize);
    assert.equal(upgradeSize, width >= 901 ? '19px' : titleSize);
    assert.equal(await upgrade.locator('svg:visible').count(),1);
    await page.mouse.move(1,1);
    const upgradeColor=await upgrade.evaluate(el=>getComputedStyle(el).backgroundColor);
    assert.equal(upgradeColor,'rgb(38, 175, 255)');
    await upgrade.hover();
    await page.waitForFunction(el=>getComputedStyle(el).backgroundColor==='rgb(30, 159, 229)',await upgrade.elementHandle());
    const grid = page.locator('.account-grid');
    assert(Math.abs((await upgrade.boundingBox()).width-(await grid.boundingBox()).width)<1);
    assert(Math.abs((await upgrade.boundingBox()).x-(await grid.boundingBox()).x)<1);
    const purchase=page.locator('[data-product-sale="calories"]');
    assert.equal(await purchase.textContent(),'Хочу');
    const masterclass=page.locator('[data-course-code="masterclass"]');
    const openCourse=masterclass.getByRole('button',{name:/Открыть Мастер-класс/});
    assert(await openCourse.locator('svg').isVisible());
    assert.equal(await openCourse.innerText(),'');
    assert.equal(await masterclass.getByRole('heading').innerText(),'Мастер-класс по изменению питания и пищевых привычек');
    await page.mouse.move(1,1);
    await page.waitForFunction(el=>getComputedStyle(el).backgroundColor==='rgb(237, 248, 255)',await masterclass.elementHandle());
    assert.equal(await purchase.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 104, 46)');
    assert(await purchase.evaluate(el=>el.offsetLeft>el.parentElement.querySelector('h3').offsetLeft));
    assert.deepEqual(await header.locator('.account-head-tools button').evaluateAll(buttons=>buttons.map(button=>button.className)),[
      'account-settings-toggle','account-view-toggle','account-theme-toggle',
    ]);
    await page.locator('button[data-account-layout]').click();
    assert.equal(await masterclass.getByRole('heading').innerText(),'Мастер-класс по изменению питания и пищевых привычек');
    assert.deepEqual(await waitingApp.locator('.account-card-copy').evaluate(copy=>[...copy.children].map(element=>[element.tagName,element.textContent])),[['H3','Калькулятор метаболизма'],['P','Расход энергии.']]);
    assert.equal(await upgrade.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(38, 175, 255)');
    assert.equal(await purchase.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 104, 46)');
    assert.equal(await waitingStatus.textContent(),'Скоро');
    assert.equal(await waitingStatus.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 212, 125)');
    assert.equal(await appBuy.evaluate(el=>getComputedStyle(el).height),await waitingStatus.evaluate(el=>getComputedStyle(el).height));
    for (const card of [recordings,purchase.locator('..'),waitingApp,appBuy.locator('..')]) {
      assert.equal(await card.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(241, 243, 245)');
    }
    await checkAvailabilityOrder(page);
    assert(await appOpen.locator('svg').isVisible());
    assert.equal(await appOpen.innerText(),'');
    assert(await waitingStatus.isEnabled());
    if(width===360){
      await page.locator('[data-course-code="strength"] .account-full-soon').click();
      const dialog=page.locator('dialog.account-soon-dialog');
      assert(await dialog.getByText('Откроется после завершения Мастер-класса.').isVisible());
      await page.keyboard.press('Escape');
    }
    assert(await page.locator('.account-grid>.account-card').evaluateAll(cards=>cards.every(card=>{
      const bounds=card.getBoundingClientRect();
      return [...card.querySelectorAll('h3,.account-open')].every(element=>{
        const area=element.getBoundingClientRect();
        return area.right<=bounds.right&&area.bottom<=bounds.bottom;
      });
    })), `course content fits inside its card at ${width}`);
    const switcher=page.getByRole('button',{name:'Выбрать приложение'});
    await switcher.waitFor();
    assert.equal(await switcher.locator('.ed-switch-label').textContent(),'Личный кабинет');
    assert(await switcher.locator('.ed-switch-label').evaluate(label=>label.clientWidth>=label.scrollWidth), `application selector label fits at ${width}px`);
    if(width<=900){
      const [controls,headerRow]=await Promise.all([page.locator('.ed-app-switch-bar').boundingBox(),page.locator('.account-identity-row').boundingBox()]);
      assert(Math.abs(controls.width-headerRow.width)<1,`mobile selectors fill their row at ${width}`);
    }
    await switcher.click();
    const currentApp=page.getByRole('navigation',{name:'Приложения'}).locator('[aria-current="page"]');
    assert(await currentApp.isVisible());
    await currentApp.focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('.ed-app-switch-inline').count(),0);
    assert(await switcher.evaluate(button=>document.activeElement===button));
    const [titleBox, sessionBox] = await Promise.all([
      page.locator('.account-title-row h1').boundingBox(),
      page.locator('.account-session').boundingBox(),
    ]);
    assert(titleBox && sessionBox);
    if(width<=900)assert(sessionBox.y >= titleBox.y + titleBox.height, `account session must stay below title at ${width}`);
    else{
      const toolsBox=await page.locator('.account-head-tools').boundingBox();
      assert(sessionBox.x>=titleBox.x+titleBox.width&&sessionBox.x+sessionBox.width<=toolsBox.x+1,`account session belongs between title and tools at ${width}`);
    }
    assert(sessionBox.x >= titleBox.x-1, `account session must remain within the header at ${width}`);
    if (width === 768) {
      const columns = await page.locator('.application-grid').evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').filter(Boolean).length);
      assert.equal(columns, 1, 'application cards must use one readable column at 768px');
    }
    if([360,430,768,1440].includes(width))await page.screenshot({path: `${out}/account-${width}.png`, fullPage: true});
  }
  await page.setViewportSize({width: 360, height: 1000});
  await page.getByRole('button',{name:'Настройки',exact:true}).click();
  await page.locator('.messenger-editor').waitFor();
  const notices=page.locator('[data-account-notifications]');
  await notices.locator('.day-discussion-push').waitFor({timeout:5000}).catch(async error=>{throw new Error(await notices.innerText(),{cause:error})});
  assert(await notices.getByRole('checkbox',{name:'Ответы на мои вопросы',exact:true}).isVisible());
  assert((await notices.getByRole('switch').boundingBox()).height>=44);
  assert.equal(await notices.getByRole('heading').count(),0);
  assert(await page.locator('.account-install-hint').isVisible());
  const settings=page.locator('.account-settings-dialog');
  assert.equal(await settings.locator('.account-messenger-row').count(),2);
  assert.equal(await settings.getByText('Подключён',{exact:false}).count(),1);
  const description=settings.getByLabel('О себе',{exact:true});
  await description.waitFor();
  assert.equal(await description.inputValue(),'Старое описание');
  await description.fill('Новое описание');
  await settings.getByLabel('Фотография',{exact:true}).setInputFiles({
    name:'avatar.png',mimeType:'image/png',
    buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGNgAAIAAAUAAen63NgAAAAASUVORK5CYII=','base64'),
  });
  await settings.getByRole('button',{name:'Сохранить',exact:true}).click();
  await settings.getByText('Сохранено.',{exact:true}).waitFor();
  assert.equal(await page.evaluate(()=>window.savedDiscussionProfile.about),'Новое описание');
  assert.equal(await page.evaluate(()=>window.savedDiscussionProfile.photo?.name),'avatar.png');
  assert.equal(await page.evaluate(()=>window.savedDiscussionProfile.visible),'true');
  await page.getByRole('button',{name:'Инструкция для iPhone и Android',exact:true}).click();
  const frame=page.frameLocator('.account-settings-dialog iframe');
  await frame.getByRole('heading',{name:'Как установить личный кабинет',exact:true}).waitFor();
  await frame.getByRole('link',{name:'Android',exact:true}).click();
  assert.equal(await frame.getByRole('heading',{name:'Android',exact:true}).evaluate(()=>location.hash),'');
  await page.screenshot({path:`${out}/account-install-360.png`});
  await page.getByRole('button',{name:'Назад',exact:true}).click();
  await page.getByRole('heading',{name:'Настройки',exact:true}).waitFor();

  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({path: `${out}/account-messengers-open-360.png`, fullPage: true});
  await page.evaluate(() => { document.documentElement.dataset.accountTheme = 'dark'; });
  await page.screenshot({path: `${out}/account-messengers-open-dark-360.png`, fullPage: true});
  await page.keyboard.press('Escape');
  await settings.waitFor({state:'hidden'});
  for (const [followup,width,expected] of [
    ['paid',1440,'Первая консультация у вас уже оплачена.'],
    ['completed',360,'Мы уже провели первую консультацию.'],
    [null,390,null],
  ]){
    const consultation={
      code:'consultation',product_code:'consultation',title:'Индивидуальная консультация',
      owned:followup==='paid',ready:!followup,state:followup==='paid'?'preparing':'not_owned',
      consultation_followup:followup,
    };
    const fixture={...accountData,courses:[...accountData.courses,consultation]};
    await page.setViewportSize({width,height:900});
    await renderAccount(setup.replace(JSON.stringify(accountData),JSON.stringify(fixture))
      .replace("['calories','recipes']","['calories','recipes','consultation']"));
    await page.locator('[data-application-code="recipes"] .purchase').waitFor();
    const card=page.locator('[data-course-code="consultation"]');
    const button=card.getByRole('button',{name:'Хочу',exact:true});
    await button.waitFor();
    if(!followup){
      assert.equal(await button.getAttribute('data-offer-product'),'consultation');
      assert.equal(await button.getAttribute('data-consultation-followup'),null);
      continue;
    }
    assert.equal(await button.getAttribute('data-consultation-followup'),followup);
    assert.equal(await button.getAttribute('data-offer-product'),null);
    await button.click();
    const dialog=page.getByRole('dialog',{name:'Индивидуальная консультация'});
    await dialog.getByText(expected,{exact:false}).waitFor();
    assert.match(await dialog.locator('p').textContent(),/повторная консультация.*сопровождение.*напишите мне в личные сообщения/);
    assert(await dialog.getByRole('link',{name:'Написать в Telegram'}).isVisible());
    assert(await dialog.getByRole('link',{name:'Написать в MAX'}).isVisible());
    const rect=await dialog.boundingBox();
    assert(rect.x>=0&&rect.x+rect.width<=width,'Consultation dialog fits the viewport');
    await dialog.screenshot({path:`${out}/account-consultation-${followup}-${width}.png`});
    await page.keyboard.press('Escape');
    await dialog.waitFor({state:'hidden'});
    assert(await button.evaluate(element=>element===document.activeElement));
  }
  const pendingDocuments = {
    ...accountData,
    legal:{required:true,documents:[
      {code:'educational_disclaimer',title:'Образовательный дисклеймер',accepted:false,url:'/disclaimer'},
      {code:'personal_data_consent',title:'Согласие на обработку персональных данных',accepted:true,url:'/consent'},
    ]},
  };
  await renderAccount(setup.replace(JSON.stringify(accountData),JSON.stringify(pendingDocuments)));
  const courseHelp=page.locator('[data-course-code="masterclass"]').getByRole('button',{name:'Доступ закрыт'});
  const appHelp=page.locator('[data-application-code="dqs"]').getByRole('button',{name:'Доступ закрыт'});
  const lockedCourse=page.locator('[data-course-code="strength"]');
  assert.equal(await lockedCourse.getByRole('button',{name:'Доступ закрыт'}).count(),0);
  assert(await page.locator('[data-legal="educational_disclaimer"]').isVisible());
  for(const [width,help] of [[360,courseHelp],[430,appHelp],[768,courseHelp],[1440,appHelp]]){
    await page.setViewportSize({width,height:900});
    await help.locator('..').screenshot({path:out+'/account-legal-card-'+width+'.png'});
    await help.click();
    const dialog=page.getByRole('dialog',{name:'Подтвердите документы'});
    await dialog.getByText('Образовательный дисклеймер',{exact:true}).waitFor();
    assert.equal(await dialog.getByText('Согласие на обработку персональных данных',{exact:true}).count(),0);
    const rect=await dialog.boundingBox();
    assert(rect.x>=0&&rect.x+rect.width<=width,'Document hint fits the viewport');
    await dialog.screenshot({path:out+'/account-legal-help-'+width+'.png'});
    await dialog.getByRole('button',{name:'К документам'}).click();
    await dialog.waitFor({state:'hidden'});
    await page.waitForFunction(()=>document.activeElement?.dataset.legal==='educational_disclaimer');
    assert(await page.getByRole('button',{name:'Принять и продолжить'}).isDisabled());
  }
  await renderAccount(setup.replace("offers:[{code:'single:recipes'}]", "offers:[]"));
  await page.waitForFunction(() => window.__accountOfferContext?.staged_upsells && window.__accountOfferContext.offers.length === 0);
  assert.equal(await page.locator('[data-tier-upgrades]').isVisible(), false);
  const activeLoyalty = {...accountData,personal_loyalty:{status:'active',expires_at:new Date(Date.now()+72*3600000).toISOString()}};
  await renderAccount(setup.replace(JSON.stringify(accountData),JSON.stringify(activeLoyalty)));
  await page.getByRole('button',{name:'Ваши персональные предложения'}).waitFor();
  await page.close();
}

async function checkOfferDescriptionWidth(card, description, width) {
  const bounds = await card.evaluate((element, text) => {
    const name = element.querySelector('.mc-offer-name').getBoundingClientRect();
    const price = element.querySelector('.mc-offer-pricing').getBoundingClientRect();
    const paragraph = [...element.querySelectorAll('.mc-offer-details p')].find(item => item.textContent === text);
    if (!paragraph) return null;
    const copy = paragraph.getBoundingClientRect();
    return {nameLeft: name.left, nameBottom: name.bottom, priceRight: price.right,
      priceBottom: price.bottom, copyLeft: copy.left, copyRight: copy.right, copyTop: copy.top};
  }, description);
  assert(bounds, `Missing full-width description at ${width}px`);
  assert(Math.abs(bounds.copyLeft - bounds.nameLeft) < 2, `Description left edge at ${width}px`);
  assert(Math.abs(bounds.copyRight - bounds.priceRight) < 2, `Description should span both columns at ${width}px`);
  assert(bounds.copyTop >= Math.max(bounds.nameBottom, bounds.priceBottom) - 1, `Description overlaps header at ${width}px`);
}

async function captureOffers() {
  const page = await context.newPage();
  const setup = `<script>
    window.EdabalansAppContext={app:'masterclass-offers',accountOffer:true,accountUrl:'/lk'};
    window.EdabalansIdentity={email:'sergey@example.test',source:'native'};
    window.fetch=function(){return Promise.resolve(new Response(${JSON.stringify(JSON.stringify(offerData))},{status:200,headers:{'Content-Type':'application/json'}}));};
  </script>`;
  await page.setContent(`<!doctype html><meta charset="utf-8"><style>${manropeFace}</style><style id="edabalans-masterclass-css">${masterclassCss}</style><style>${articleTypography}${articleNote}${programCardCss.replace(/^@import[^;]+;/gm, '')}</style><style>${accountThemeCss}</style><div id="masterclass-offers-app"></div>${setup}<script>${programCardJs}</script><script>${masterclassJs}</script>`, {waitUntil: 'domcontentloaded'});
  await page.locator('.mc-offer-card').first().waitFor();
  assert.deepEqual(await page.locator('[data-offer]').allTextContents(),offerData.offers.map(()=> 'Хочу'));
  const tags = page.locator('.mc-owned-tags');
  assert.deepEqual(await tags.getByRole('listitem').allTextContents(), ['Мастер-класс', 'Приложение: Баланс категорий']);
  assert.equal(await tags.getByRole('listitem').first().getAttribute('title'), 'Куплено');
  assert.equal(await tags.getByRole('listitem').first().evaluate(el => getComputedStyle(el, '::before').content), 'none');
  assert.equal(await page.getByRole('heading', {name: 'Отдельно', exact: true}).count(), 0);
  const contact = page.locator('.mc-offer-contact');
  assert.equal(await contact.getByRole('link', {name: 'Telegram', exact: true}).getAttribute('href'), 'https://t.me/FitnessSergey');
  assert.equal(await contact.getByRole('link', {name: 'MAX', exact: true}).getAttribute('href'), 'https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw');
  assert(await contact.evaluate(element => element === element.parentElement.lastElementChild));
  await page.evaluate(() => document.fonts.ready);
  assert(await page.evaluate(() => document.fonts.check('16px Manrope')), 'Manrope fixture font is unavailable');
  for (const width of [360, 430, 768, 1440]) {
    await page.setViewportSize({width, height: 1000});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `offers overflow at ${width}`);
    assert((await page.locator('.mc-offer-card').first().evaluate(el => getComputedStyle(el).fontFamily)).startsWith('Manrope'));
    await checkOfferDescriptionWidth(page.locator('.mc-offer-card').first(), offerData.offers[0].description, width);
    await page.screenshot({path: `${out}/offers-${width}.png`, fullPage: true});
  }
  await page.evaluate(() => { document.documentElement.dataset.accountTheme = 'dark'; });
  await page.setViewportSize({width: 360, height: 1000});
  assert.equal(await page.locator('.mc-sale-dialog .mc-sale-header>h1').evaluate(el => getComputedStyle(el).color), 'rgb(237, 241, 245)');
  await page.screenshot({path: `${out}/offers-dark-360.png`, fullPage: true});
  await page.evaluate(() => { document.documentElement.dataset.accountTheme = 'light'; });
  await page.locator('[data-product-info="recipes"]').click();
  await page.locator('.edb-program-card h3').first().waitFor();
  assert.match(await page.locator('[data-product-buy]').first().textContent(),/^Купить · /);
  const details = page.locator('dialog.mc-sale-dialog--product[open]');
  assert.equal(await details.locator('.mc-offer-contact').getByRole('link').count(), 2);
  assert.equal(await page.locator('.edb-program-card').evaluate(el => el.innerHTML), offerData.product_presentations.recipes.canonical_html, 'product content and order must remain unchanged');
  for (const width of [360, 1440]) {
    await page.setViewportSize({width, height: 1000});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `offer details overflow at ${width}`);
    await page.screenshot({path: `${out}/offer-recipes-${width}.png`, fullPage: true});
  }
  await page.evaluate(() => { document.documentElement.dataset.accountTheme = 'dark'; });
  await page.setViewportSize({width: 360, height: 1000});
  assert.equal(await page.locator('.edb-program-card>blockquote').evaluate(el => getComputedStyle(el).backgroundColor), 'rgba(0, 0, 0, 0)');
  assert.equal(await page.locator('.edb-program-card>blockquote p').evaluate(el => getComputedStyle(el).color), 'rgb(237, 241, 245)');
  await page.screenshot({path: `${out}/offer-recipes-dark-360.png`, fullPage: true});

  const homepage = await readFile(new URL('homepage-preview/release-candidate.html', staticRoot), 'utf8');
  const homeLayout = await readFile(new URL('homepage-preview/homepage-layout.css', staticRoot), 'utf8');
  const ownerHeader = homepage.match(/<header class="edb-pricing-owner-note">[\s\S]*?<\/header>/)[0];
  const homepageStyles = [...homepage.matchAll(/<style\b[^>]*>[\s\S]*?<\/style>/gi)].map(match => match[0]).join('');
  await page.setContent(`<!doctype html><meta charset="utf-8">${homepageStyles}<style>${homeLayout}</style><style id="edabalans-masterclass-css">${masterclassCss}</style>
    <body class="homepage-layout"><section id="pricing"><div id="edb-pricing-neurozeh-v1"><section class="edb-pricing-owned-offers">${ownerHeader}<div id="masterclass-offers-app"></div></section></div></section>
    ${setup}<script>${masterclassJs}</script>`, {waitUntil: 'domcontentloaded'});
  const pricing = page.locator('#pricing');
  await pricing.getByText('У вас уже есть:', {exact: true}).waitFor();
  assert.equal(await pricing.getByRole('dialog').count(), 0);
  assert.equal(await pricing.locator('.mc-owned').getByRole('link').count(), 0);
  const ownedOffers = pricing.locator('.edb-pricing-owned-offers');
  assert.equal(await ownedOffers.evaluate(node => getComputedStyle(node).rowGap), '12px');
  const firstOffer = ownedOffers.locator('.mc-offer-card').first();
  const offerDescription = firstOffer.locator('.mc-offer-details').getByText(offerData.offers[0].description, {exact: true});
  assert(await offerDescription.isVisible(), 'The offer summary should be below the two columns');
  for (const width of [320, 390, 950]) {
    await page.setViewportSize({width, height: 900});
    await pricing.screenshot({path: `${out}/homepage-owned-${width}.png`});
    if (width < 460) {
      assert(await ownedOffers.locator('.mc-offer-card').evaluateAll(cards => cards.every(card =>
        card.querySelector('.mc-offer-name').getBoundingClientRect().bottom <=
        card.querySelector('.mc-offer-pricing').getBoundingClientRect().top)));
    }
    assert(await firstOffer.locator('.mc-offer-buy').evaluate(el => el.offsetHeight >= 44));
    assert(await ownedOffers.locator('.edb-pricing-owner-note h3').evaluate(el =>
      parseFloat(getComputedStyle(el).fontSize) <= 28 && el.scrollWidth <= el.clientWidth));
    await checkOfferDescriptionWidth(firstOffer, offerData.offers[0].description, width);
    const tags = pricing.locator('.mc-owned-tags [data-owned-product]');
    assert.deepEqual(await tags.evaluateAll(items => items.map(item => getComputedStyle(item).display)), ['block', 'block']);
    assert.equal(await tags.first().evaluate(item => item.getBoundingClientRect().height < 40), true);
    const layout = await tags.evaluateAll(items => items.map(item => ({
      left: item.getBoundingClientRect().left,
      top: item.getBoundingClientRect().top,
      width: item.getBoundingClientRect().width,
      listWidth: item.parentElement.getBoundingClientRect().width,
    })));
    assert(layout[0].width < layout[0].listWidth, `Owned tag stretches across its row at ${width}px`);
    if (width === 950) {
      assert.equal(layout[0].top, layout[1].top, 'Two owned tags should fit in the same row');
      assert(layout[0].left < layout[1].left);
    }
  }
  assert.equal(await pricing.getByRole('heading', {name: 'Вы можете приобрести дополнительно:'}).count(), 1);
  assert.equal(await pricing.locator('.mc-offer-contact').getByRole('link').count(), 2);
  const lifetimeNote='Доступ к разделу «Обсуждения» по этому предложению — бессрочный (обычный срок — 30 дней).';
  await page.evaluate(({source,note})=>{
    const offer={...source.offers[0],code:'loyalty:test:discussion',items:['discussion'],title:'Раздел «Обсуждения»',access_note:note};
    const bundle={...offer,code:'loyalty:test:recipes+discussion',composition:'bundle',items:['recipes','discussion'],title:'Набор',details:[{code:'recipes',name:'Система рецептов'},{code:'discussion',name:offer.title}],price:2499};
    const action={offer_code:bundle.code,composition:'bundle',price:2499,saving:4301,standard_price:6800,saving_percent:63,title:bundle.title};
    const data={...source,offers:[offer,bundle],product_presentations:{...source.product_presentations,discussion:{name:offer.title,canonical_html:'<p>С подключения у вас будет 30 дней, чтобы читать обсуждения и задавать вопросы.</p>',access_note:note}},product_offer_actions:{discussion:[{offer_code:offer.code,composition:'single',price:1499,saving:1401,standard_price:2900,saving_percent:48,title:offer.title}],recipes:[action]}};
    const view=window.EdabalansMasterclassOfferView, container=document.createElement('div');container.id='lifetime-check';
    container.innerHTML=view.markup(data)+view.productPresentationMarkup(data,'discussion',false)+view.productPresentationMarkup(data,'recipes',false);document.body.appendChild(container);
  },{source:offerData,note:lifetimeNote});
  assert.equal(await page.locator('#lifetime-check').getByText(lifetimeNote,{exact:true}).count(),4);
  await page.close();
}

async function checkCourseOfferCheckout() {
  const page = await context.newPage();
  const setup = `<script>
    window.EdabalansAppContext={app:'masterclass-offers',accountOffer:false,placement:'day-1-offer',placementToken:'signed-course-placement-token'};
    window.EdabalansIdentity={email:'sergey@example.test',source:'native'};
    window.__checkoutRequests=[];
    HTMLFormElement.prototype.submit=function(){window.__submittedPayment={action:this.action,fields:Object.fromEntries(new FormData(this))};};
    window.fetch=function(url,options){
      if(options&&options.method==='POST'){
        window.__checkoutRequests.push({url:String(url),body:JSON.parse(options.body)});
        return Promise.resolve(new Response(JSON.stringify({payment_form:{action:'https://auth.robokassa.ru/Merchant/Index.aspx',method:'POST',fields:{MerchantLogin:'test',InvId:'123'}}}),{status:200,headers:{'Content-Type':'application/json'}}));
      }
      return Promise.resolve(new Response(${JSON.stringify(JSON.stringify(offerData))},{status:200,headers:{'Content-Type':'application/json'}}));
    };
  </script>`;
  await page.setContent(`<!doctype html><meta charset="utf-8"><style id="edabalans-masterclass-css">${masterclassCss}</style><div id="masterclass-offers-app"></div>${setup}<script>${masterclassJs}</script>`, {waitUntil: 'domcontentloaded'});
  await page.locator('[data-offer="single:recipes"]').click();
  await page.locator('.mc-native-checkout__dialog').waitFor();
  await page.locator('.mc-native-checkout__dialog [name="accept_offer"]').check();
  await page.locator('.mc-native-checkout__dialog [name="data_consent"]').check();
  await page.locator('.mc-native-checkout__submit').click();
  await page.waitForFunction(() => Boolean(window.__submittedPayment));
  const result = await page.evaluate(() => ({requests:window.__checkoutRequests,payment:window.__submittedPayment}));
  assert.equal(result.requests.length, 1);
  assert(result.requests[0].url.endsWith('/api/payments/robokassa/course-offers/checkout'));
  assert.deepEqual(result.requests[0].body, {
    offer_code:'single:recipes',placement:'day-1-offer',placement_token:'signed-course-placement-token',
    accept_offer:true,data_consent:true,
  });
  assert.equal(result.payment.fields.InvId, '123');
  await page.close();
}

async function checkLoyaltyPortalEntry() {
  const page = await context.newPage();
  const portal = await readFile(new URL('account-portal.html', staticRoot), 'utf8');
  let starts = 0;
  const pending = {...accountData, personal_loyalty:{status:'pending',expires_at:null}};
  const active = {...accountData, personal_loyalty:{status:'active',expires_at:new Date(Date.now()+72*3600000).toISOString()}};
  await page.route('http://fixture.test/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname;
    if(path==='/lk')return route.fulfill({contentType:'text/html',body:portal});
    if(path==='/embed.js')return route.fulfill({contentType:'text/javascript',body:`window.EdabalansEmbed={beginLoading(){},prefetch(){},finishLoading(){},failLoading(){},load(el){el.textContent=window.EdabalansAccountPayload.personal_loyalty.status;return Promise.resolve()}}`});
    if(path==='/api/account-auth/account')return route.fulfill({json:pending});
    if(path==='/api/account-auth/account-entry'){
      assert.equal(request.method(),'POST');
      assert.equal(request.headers()['x-account-entry'],'1');
      starts++;
      return route.fulfill({json:active});
    }
    if(path==='/destination')return route.fulfill({contentType:'text/html',body:'Destination'});
    return route.fulfill({body:''});
  });
  await page.goto('http://fixture.test/lk?next=/destination');
  await page.waitForURL('**/destination');
  await page.getByText('Destination').waitFor();
  assert.equal(starts,0);
  await page.goto('http://fixture.test/lk');
  try { await page.getByText('active',{exact:true}).waitFor({timeout:5000}); } catch(error) { console.log('loyalty portal diagnostic',page.url(),starts,await page.evaluate(()=>({status:window.EdabalansAccountPayload?.personal_loyalty,html:document.querySelector('#portal')?.innerHTML}))); throw error; }
  assert.equal(starts,1);
  await page.close();
}

await checkLoyaltyPortalEntry();
await captureAccount();
await captureOffers();
await checkCourseOfferCheckout();
await browser.close();
