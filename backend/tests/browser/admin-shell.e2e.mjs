import assert from "node:assert/strict";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const modulesRoot = process.env.CODEX_NODE_MODULES;
const { chromium } = modulesRoot ? require(path.join(modulesRoot, "playwright")) : await import("playwright");
const testRoot = path.dirname(fileURLToPath(import.meta.url));
const repositoryRoot = path.resolve(testRoot, "../../..");
const staticRoot = path.join(repositoryRoot, "backend/app/static");
const modulesToml = readFileSync(path.join(repositoryRoot, "docs/modules.toml"), "utf8");
const projectMap = { modules: modulesToml.split(/\r?\n(?=\[\[modules\]\])/).map((block) => {
  const id = block.match(/^id\s*=\s*"([^"]+)"/m)?.[1];
  const catalog = block.match(/^admin_catalog\s*=\s*\[([^\]]*)\]\s*$/m)?.[1] || "";
  const admin_catalog = [...catalog.matchAll(/\{([^{}]+)\}/g)].map((entry) => {
    const item = {};
    for (const field of entry[1].matchAll(/(category|order|url|label|description|icon|hub_section|hub_label|hub_category|hub_url|guide)\s*=\s*(?:"((?:\\.|[^"])*)"|(\d+))/g)) {
      item[field[1]] = field[3] == null ? JSON.parse(`"${field[2]}"`) : Number(field[3]);
    }
    if (item.guide) item.wiki_url = "/admin/knowledge-base?view=documents#" + encodeURIComponent(item.guide);
    return item;
  });
  return { id, admin_catalog };
}).filter((module) => module.id && module.admin_catalog.length) };
const userQueries = [];
const userAccessFilters = [];
const userAccompanimentFilters = [];
const paymentOffsets = [];
const paymentSnapshots = [];
const paymentQueries = [];
let failNextPaymentRequest = false;
let errorAttempts = 0;
let libraryErrorAttempts = 0;
const sampleUser = { id:"u1", display_name:"Анна", email:"anna@example.com", telegram:"anna", purchase_count:2, ltv_rub:12000, estimated_ltv_rub:0, first_seen_at:"2026-08-01T12:00:00Z", first_purchase_at:"2026-08-02T12:00:00Z", last_purchase_at:"2026-09-18T12:00:00Z", first_source:"telegram", accompaniment_status:"active", initial_tariff:"Стандарт", accesses:["ACCESS_MASTERCLASS", "ACCESS_DQS"], note_count:1, messengers:[{platform:"telegram",platform_user_id:"101",username:"anna",first_seen_at:"2026-08-01T12:00:00Z",main_scenario_seen_at:"2026-08-01T12:00:00Z",subscription_status:"subscribed"},{platform:"max",platform_user_id:"max-202",username:"maxanna",first_seen_at:"2026-08-04T12:00:00Z",main_scenario_seen_at:"2026-08-04T12:00:00Z",subscription_status:"active"}] };
const sampleUsers = [
  sampleUser,
  { id:"u2", display_name:"Ирина Лебедева", email:"irina.lebedeva@example.org", purchase_count:1, ltv_rub:8900, estimated_ltv_rub:0, first_seen_at:"2026-08-11T12:00:00Z", first_purchase_at:"2026-08-14T12:00:00Z", first_source:"pikabu", initial_tariff:"Минимальный", accesses:["ACCESS_MASTERCLASS"], note_count:0, messengers:[{platform:"telegram",platform_user_id:"102",username:"irina_example",first_seen_at:"2026-08-11T12:00:00Z",main_scenario_seen_at:"2026-08-11T12:00:00Z",subscription_status:"subscribed"}] },
  { id:"u3", display_name:"Дмитрий", email:"dmitry.sokolov.long-mailbox@example.net", purchase_count:0, ltv_rub:0, estimated_ltv_rub:0, first_seen_at:"2026-09-02T12:00:00Z", first_source:"yandex_direct", initial_tariff:null, accesses:[], note_count:2, messengers:[{platform:"max",platform_user_id:"max-303",username:"",first_seen_at:"2026-09-02T12:00:00Z",main_scenario_seen_at:null,subscription_status:"unknown"}] },
  { id:"u4", display_name:"Николай Сергеевич Петров", email:"nikolay@example.ru", purchase_count:1, ltv_rub:19900, estimated_ltv_rub:0, first_seen_at:"2026-07-03T12:00:00Z", first_purchase_at:"2026-07-20T12:00:00Z", first_source:"website", accompaniment_status:"active", initial_tariff:"Основной", accesses:["ACCESS_COACHING"], note_count:4, messengers:[{platform:"telegram",platform_user_id:"104",username:"nikolay_example",first_seen_at:"2026-07-03T12:00:00Z",main_scenario_seen_at:"2026-07-04T12:00:00Z",subscription_status:"active"},{platform:"max",platform_user_id:"max-404",username:"",first_seen_at:"2026-07-05T12:00:00Z",main_scenario_seen_at:"2026-07-05T12:00:00Z",subscription_status:"active"}] },
  { id:"u5", display_name:"", email:"maria@example.com", purchase_count:0, ltv_rub:0, estimated_ltv_rub:0, first_seen_at:"2026-09-10T12:00:00Z", first_source:"telegram", initial_tariff:null, accesses:[], note_count:0, messengers:[] },
  { id:"u6", display_name:"Ольга В.", email:"olga.v@example.com", purchase_count:1, ltv_rub:3000, estimated_ltv_rub:0, first_seen_at:"2026-06-01T12:00:00Z", first_purchase_at:"2026-06-04T12:00:00Z", first_source:"tilda", initial_tariff:"Дополнение", accesses:["ACCESS_DQS"], note_count:1, messengers:[{platform:"telegram",platform_user_id:"106",username:"olga_example",first_seen_at:"2026-06-01T12:00:00Z",main_scenario_seen_at:null,subscription_status:"unsubscribed"}] }
];
const sampleUserDetail = {
  id:"u1", display_name:"Анна", status:"active", data_origin:"native", accompaniment_status:"active", first_seen_at:"2026-08-01T12:00:00Z",
  access_review_status:"not_required", access_review_note:"", tilda_access_status:"not_required", tilda_membership:null,
  emails:[{email:"anna@example.com",primary:true,verification_status:"verified"}],
  credential:{exists:false,password_available:false,password_version:null,issued_via:null,updated_at:null},
  messengers:[{platform:"telegram",platform_user_id:"101",username:"anna",first_name:"Анна",subscription_status:"active",main_scenario_seen_at:null},{platform:"max",platform_user_id:"max-202",username:"maxanna",first_name:"Анна",subscription_status:"active",main_scenario_seen_at:"2026-08-04T12:00:00Z"}], phones:[],
  purchase_count:2, ltv_rub:12000, estimated_ltv_rub:0, total_ltv_rub:12000,
  payments:[
    {id:"p2",product_code:"DQS",product_name:"Система оценки качества питания",product_name_raw:"DQS",tariff:"Дополнение",amount:3000,amount_is_estimated:false,currency:"RUB",status:"paid",review_status:"ok",source:"robokassa",payment_system:"Robokassa",external_order_id:"2",paid_at:"2026-09-18T12:00:00Z",source_event_at:"2026-09-18T12:00:00Z"},
    {id:"p1",product_code:"MASTERCLASS_STANDARD",product_name:"Мастер-класс",product_name_raw:"Мастер-класс",tariff:"Стандарт",amount:9000,amount_is_estimated:false,currency:"RUB",status:"paid",review_status:"ok",source:"robokassa",payment_system:"Robokassa",external_order_id:"1",paid_at:"2026-08-02T12:00:00Z",source_event_at:"2026-08-02T12:00:00Z"}
  ],
  purchased_products:[
    {product_code:"DQS",product_name:"Система оценки качества питания",tariff:"Дополнение",purchased_at:"2026-09-18T12:00:00Z"},
    {product_code:"MASTERCLASS_STANDARD",product_name:"Мастер-класс",tariff:"Стандарт",purchased_at:"2026-08-02T12:00:00Z"}
  ],
  accesses:[
    {code:"ACCESS_MASTERCLASS",name:"Мастер-класс",granted_at:"2026-08-02T12:00:00Z",expires_at:null,revoked_at:null,paused_at:null},
    {code:"ACCESS_DQS",name:"Система оценки качества питания",granted_at:"2026-09-18T12:00:00Z",expires_at:null,revoked_at:null,paused_at:null}
  ],
  attribution:[{event_type:"first_seen",source:"telegram",utm_source:null,utm_campaign:null,landing_url:null,occurred_at:"2026-08-01T12:00:00Z"}],
  product_progress:[
    {code:"masterclass",name:"Мастер-класс",completed:12,total:20,percent:60,legacy_assumed_complete:false},
    {code:"dqs",name:"Система оценки качества питания",completed:8,total:30,percent:27,legacy_assumed_complete:false}
  ],
  tags:[{id:"t1",name:"Мастер-класс",category:"purchase"}], notes:[{body:"Обсудить следующий этап",author:"Сергей",created_at:"2026-09-19T12:00:00Z"}],
  masterclass:{questionnaires:[],events:[],offers:[]}
};
const sampleModules = {
  dqs:{exists:true,has_access:true,has_direct_access:true,entitled:true,start_open:true,manual_start_open:false},
  strength:{exists:false,has_access:false,has_direct_access:false,entitled:false,start_open:false,manual_start_open:false},
  metabolism:{exists:false,has_access:false,has_direct_access:false,entitled:false,start_open:false,manual_start_open:false},
  telegram:{exists:true,has_access:true}
};

function json(response, payload, status = 200) {
  response.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  response.end(JSON.stringify(payload));
}

async function assertDesktopGeometry(page, expectedOffset) {
  const padding = await page.locator("body").evaluate((node) => Number.parseFloat(getComputedStyle(node).paddingLeft));
  assert.ok(Math.abs(padding - expectedOffset) <= 1, JSON.stringify({ padding, expectedOffset }));
  const main = page.locator("main:visible").first();
  if (await main.count()) {
    const box = await main.boundingBox();
    if (box) assert.ok(box.x >= expectedOffset - 1, JSON.stringify({ box, expectedOffset }));
  }
}

let rejectLegacyManualWrite=false;
const legacyManualWrites=[];
const server = createServer(async (request, response) => {
  const url = new URL(request.url, "http://127.0.0.1");
  if (url.pathname === "/admin") {
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return response.end(readFileSync(path.join(staticRoot, "admin-hub.html")));
  }
  if (url.pathname === "/favicon.png") {
    response.writeHead(200, { "Content-Type": "image/png" });
    return response.end(readFileSync(path.join(staticRoot, "brand/favicon.png")));
  }
  if (url.pathname === "/admin/api/finance/plans") return json(response, { plans: [] });
  if (url.pathname === "/admin/api/marketing/overview") return json(response, {
    period: {from: "2025-12-01", to: "2026-12-15"},
    filters: {sources: ["pikabu"], campaigns: [], creatives: [], selected: Object.fromEntries(url.searchParams)},
    totals: {matching_rows: 0, rows: 0},
  });
  const channelDestinations = {destination:"https://t.me/fixture",max_destination:"https://max.ru/fixture"};
  if (url.pathname === "/admin/api/channel-links/post-link" && request.method === "PUT") {
    let raw = "";
    for await (const chunk of request) raw += chunk;
    return json(response, {...JSON.parse(raw), version:2});
  }
  if (url.pathname === "/admin/api/channel-links/permissions/pikabu" && request.method === "PUT") {
    let raw = "";
    for await (const chunk of request) raw += chunk;
    const body = JSON.parse(raw);
    if (body.expected_version !== 0 || body.mode !== "ask") return json(response, {detail:"Ошибка сохранения"}, 409);
    return json(response, {mode:"ask", version:1});
  }
  if (url.pathname === "/admin/api/channel-links" && request.method === "POST") return json(response, {code:"new1"});
  if (url.pathname === "/admin/api/channel-links") return json(response, {
    platforms: {pikabu: "Пикабу",yandex:"Яндекс.Директ"}, defaults: channelDestinations, permissions:{},
    links: [{...channelDestinations,id:"post-link", name:"Тестовый пост", code:"post-test", version:1,
      platform:"pikabu",permission_mode:"ab",url:"https://example.test/c?p=post-test",max_url:"https://example.test/c?p=post-test&m=max"}],
  });
  if (url.pathname === "/admin/api/channel-links/report") return json(response, {platforms:[], links:[], visits:[{
    at:"2026-12-20T08:00:00Z", platform:"yandex", placement:"Реклама", messenger:"max",
    user_id:"00000000-0000-4000-8000-000000000101", utm_campaign:"rsya_article_202612", utm_content:"123456",
    order:"channel_then_bot", automatic_message_sent:null, article_message_at:null,
    article_read_percent:80, homepage_opened_at:null, homepage_read_percent:null,
  }]});
  if (url.pathname === "/finance") {
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return response.end(readFileSync(path.join(staticRoot, "eda-finance.html")));
  }
  const pages = {
    "/crm": "crm.html",
    "/admin/pricing": "admin-pricing.html",
    "/admin/marketing": "admin-marketing.html",
    "/admin/content": "content-catalog.html",
    "/admin/library": "knowledge-library.html",
    "/admin/knowledge-base": "knowledge-base.html",
    "/admin/courses": "course-editors.html",
    "/admin/courses/masterclass-21/structure": "course-structure-editor.html",
    "/admin/courses/masterclass-21/materials/day-01-article-02/editor": "course-material-editor.html",
    "/admin/products": "admin-pricing.html",
  };
  if (pages[url.pathname]) {
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return response.end(readFileSync(path.join(staticRoot, pages[url.pathname])));
  }
  const assets = {
    "/admin/static/admin.css": "admin.css",
    "/admin/static/admin-hub.css": "admin-hub.css",
    "/admin/static/admin-workspaces.css": "admin-workspaces.css",
    "/admin/static/admin-workspaces.js": "admin-workspaces.js",
    "/admin/static/finance-facts.js": "finance-facts.js",
    "/admin/static/finance-facts.css": "finance-facts.css",
    "/admin/static/admin-hub.js": "admin-hub.js",
    "/admin/static/admin-shell.css": "admin-shell.css",
    "/admin/static/admin-shell.js": "admin-shell.js",
    "/admin/static/admin.js": "admin.js",
    "/admin/static/marketing.css": "marketing.css",
    "/admin/static/admin-session.css": "admin-session.css",
    "/admin/static/content-catalog.css": "content-catalog.css",
    "/admin/static/content-catalog.js": "content-catalog.js",
    "/admin/static/knowledge-library.css": "knowledge-library.css",
    "/admin/static/knowledge-library.js": "knowledge-library.js",
    "/admin/static/knowledge-base.css": "knowledge-base.css",
    "/admin/static/knowledge-base.js": "knowledge-base.js",
    "/admin/static/course-structure-editor.css": "course-structure-editor.css",
    "/admin/static/course-structure-editor.js": "course-structure-editor.js",
    "/admin/static/course-material-editor.css": "course-material-editor.css",
    "/admin/static/course-material-editor.js": "course-material-editor.js",
    "/admin/static/product-catalog-editor.js": "product-catalog-editor.js",
    "/admin/static/product-catalog-editor.css": "product-catalog-editor.css",
    "/crm/crm.css": "crm.css",
    "/crm/crm.js": "crm.js",
    "/assets/max-logo.png": "max-logo.png",
    "/assets/public-program-card.css": "public-program-card.css",
  };
  if (assets[url.pathname]) {
    const name = assets[url.pathname];
    response.writeHead(200, { "Content-Type": name.endsWith(".css") ? "text/css" : name.endsWith(".png") ? "image/png" : "text/javascript" });
    return response.end(readFileSync(path.join(staticRoot, name)));
  }
  if (["/assets/article-typography.css", "/assets/article-note.css", "/assets/course-visual.css", "/course-assets/masterclass/article-components.css"].includes(url.pathname)) {
    response.writeHead(200, { "Content-Type": "text/css" });
    return response.end("");
  }
  if (url.pathname === "/course-assets/masterclass/article-components.js") {
    response.writeHead(200, { "Content-Type": "text/javascript" });
    return response.end("");
  }
  if (url.pathname === "/embed.js") {
    response.writeHead(200, { "Content-Type": "text/javascript" });
    return response.end("");
  }
  if (url.pathname === "/admin/api/navigation") return json(response, {
    ...projectMap,
    without_workspace: [{title: "Служебное резервирование", summary: "Копии и восстановление", reason: "Внутренняя эксплуатация"}],
  });
  if (url.pathname === "/admin/api/pricing") return json(response, {
    live_consumption_enabled: true, staged_upsells: true, offer_stage_hours: { early: 72 },
    versions: [{ id: "active", version_number: 1, name: "Каталог цен", status: "active", entries: [
      { code: "site.masterclass.basic", section: "site_tariffs", name: "Базовый тариф", regular_amount: 9000, sale_amount: 4000, enabled: true },
      { code: "upsell.early.staged.recipes_discussion", section: "offer_stages", name: "Рецепты и обсуждения", stage_code: "early", sale_amount: 3500, enabled: true },
    ] }],
  });
  if (url.pathname === "/admin/api/summary") return json(response, { users: 321, buyers: 87, paid_payments: 112, revenue_rub: 950000, access_reviews: 4 });
  if (url.pathname === "/admin/api/payment-products" || url.pathname === "/admin/api/tags") return json(response, []);
  if (url.pathname === "/admin/api/users") {
    const q = url.searchParams.get("q") || "";
    userQueries.push(q);
    userAccessFilters.push(url.searchParams.get("masterclass_access"));
    userAccompanimentFilters.push(url.searchParams.get("accompaniment_status"));
    if (q === "error" && errorAttempts++ === 0) { response.writeHead(500, { "Content-Type": "application/json" }); return response.end(JSON.stringify({detail:"test error"})); }
    const delay = q === "a" ? 600 : q === "anna" ? 20 : 0;
    const users = q === "a"
      ? [{...sampleUser, display_name:"Устаревший ответ"}]
      : q === "anna" ? [sampleUser] : sampleUsers;
    return setTimeout(() => json(response, users), delay);
  }
  if (url.pathname === "/admin/api/users/u1") return json(response, sampleUserDetail);
  if (url.pathname === "/admin/api/users/u1/course-accesses") return json(response, {courses: [
    {resource_code:"ACCESS_MASTERCLASS",name:"Мастер-класс",entitled:true,start_open:true,all_lessons_open:false,available:true},
    {resource_code:"ACCESS_CALORIES",name:"Курс о калориях",entitled:false,start_open:false,all_lessons_open:false,available:true}
  ]});
  if (url.pathname === "/admin/api/resources") return json(response, [
    {code:"ACCESS_MASTERCLASS",name:"Мастер-класс"},
    {code:"ACCESS_DQS",name:"Система оценки качества питания"},
    {code:"ACCESS_RECIPES",name:"Рецепты"},
    {code:"ACCESS_CALORIES",name:"Курс о калориях"},
    {code:"ACCESS_STRENGTH",name:"Приложение тренировок"},
    {code:"ACCESS_CONSULTATION",name:"Консультация"},
    {code:"ACCESS_COACHING",name:"Сопровождение"}
  ]);
  if (url.pathname.startsWith("/admin/api/users/u1/app-accesses/") && request.method === "PUT") {
    const code = url.pathname.split("/").at(-1);
    const chunks=[];for await(const chunk of request)chunks.push(chunk);
    const body=JSON.parse(Buffer.concat(chunks).toString());
    assert.deepEqual(Object.keys(body),["start_open"]);assert.equal(typeof body.start_open,"boolean");
    legacyManualWrites.push({code,open:body.start_open});
    if(rejectLegacyManualWrite){
      rejectLegacyManualWrite=false;
      response.writeHead(409,{"Content-Type":"application/json"});
      return response.end(JSON.stringify({detail:"Не удалось сохранить настройку"}));
    }
    const state=sampleModules[code];
    state.entitled=state.entitled||body.start_open;
    state.has_direct_access=state.entitled;
    state.has_access=state.entitled;
    state.manual_start_open=body.start_open;
    state.start_open=code==="dqs"||body.start_open;
    return json(response, {start_open:state.start_open,entitled:state.entitled});
  }
  if (url.pathname === "/admin/api/users/u1/modules") return json(response, {modules:sampleModules});
  if (url.pathname === "/admin/api/users/u1/personal-access-links") return json(response, {links:[]});
  if (url.pathname === "/admin/api/payments") {
    paymentQueries.push(new URLSearchParams(url.searchParams));
    if (failNextPaymentRequest) {
      failNextPaymentRequest = false;
      response.writeHead(500, { "Content-Type": "application/json" });
      return response.end(JSON.stringify({detail:"test payment error"}));
    }
    const offset = Number(url.searchParams.get("offset") || 0);
    paymentOffsets.push(offset);
    paymentSnapshots.push(url.searchParams.get("snapshot_at"));
    const count = offset === 0 ? 100 : 1;
    return json(response, Array.from({length:count}, (_, index) => ({ id:`p${offset + index}`, user_id:"u1", display_name:offset === 0 ? `Первая оплата ${index + 1}` : "Оплата 101", email:"anna@example.com", product_name:"Мастер-класс", status:"paid", source:"robokassa", payment_system:"Robokassa", external_order_id:String(offset + index + 1), amount:12000, amount_is_estimated:false, paid_at:"2026-09-18T12:00:00Z", snapshot_at:"2026-09-19T12:00:00Z" })));
  }
  if (url.pathname === "/admin/api/access-reviews") return json(response, []);
  if (url.pathname === "/admin/api/content/authoring/summary") return json(response, { manifestations: 24, families: 18, candidate_groups: 2 });
  if (url.pathname === "/admin/api/content/authoring/groups") return json(response, { total: 0, groups: [] });
  if (url.pathname === "/admin/api/library/summary") return json(response, { library_resources: 42, published_manifestations: 17, repo_documents: 63, pending_reviews: 0 });
  if (url.pathname === "/admin/api/library/reviews") return json(response, []);
  if (url.pathname === "/admin/api/library/search") {
    if (url.searchParams.get("q") === "error" && libraryErrorAttempts++ === 0) { response.writeHead(500, { "Content-Type": "application/json" }); return response.end(JSON.stringify({detail:"test library error"})); }
    return json(response, { results: [] });
  }
  if (url.pathname === "/admin/api/courses") return json(response, { courses: [{ name: "Мастер-класс", units: 21, unit_name: "день", version: 7, materials_total: 42, materials_published: 42, ready: true, editor_url: "/admin/courses/masterclass-21/structure" }] });
  if (url.pathname === "/admin/api/courses/masterclass-21/structure") return json(response, { course: { name: "Мастер-класс", unit_name: "день" }, active: { version: 7, created_at: "2026-09-19T12:00:00Z", manifest: { days: [{ number: 1, title: "Начало работы", tocSummary: "Первый день", lead: "", videoId: "", image: "", timings: [], intro: "", afterLead: "", afterTitle: "", afterText: "", steps: [], checks: [] }] } }, history: [] });
  if (url.pathname === "/admin/api/editorial/masterclass/materials/day-01-article-02" && request.method === "GET") return json(response, { ok:true, step_id:"day-01-article-02", day:1, title:"Как вести дневник питания", path:"content/masterclass/editorial/materials/01-02.md", connected:true, main:{sha:"a".repeat(40),content:"# Как вести дневник питания\n\n## Зачем нужен дневник?\n\nТекст материала.\n"}, draft:null, draft_base_main_sha:null });
  if (url.pathname === "/admin/api/editorial/masterclass/materials/day-01-article-02/preview") return json(response, { ok:true, html:"<h2>Зачем нужен дневник?</h2><p>Текст материала.</p>", diff:"Изменений нет" });
  if (url.pathname === "/admin/api/editorial/masterclass/materials/day-01-article-02/history") return json(response, { ok:true, history:[{sha:"a".repeat(40),message:"content: source",author:"Admin",date:"2026-09-19T12:00:00Z",active:true}] });
  if (url.pathname === "/admin/api/public-site/content/program") return json(response, { active: { html: "<p>Основная программа мастер-класса</p>", markdown: "Основная программа мастер-класса", version: 3 } });
  if (url.pathname === "/admin/api/product-catalog") return json(response, { active: { version: 3, manifest: { products: [{ code: "masterclass", shortName: "Мастер-класс", fullName: "Мастер-класс по похудению", descriptor: "Как выстроить питание", status: "active", marketing: "" }, { code: "discussion", shortName: "Обсуждения", fullName: "Раздел обсуждений", descriptor: "Общий текст", accountDescriptor: "Текст для кабинета", status: "active", marketing: "" }], tariffs: [] } }, history: [] });
  if (url.pathname === "/admin/api/logout") return json(response, { ok: true });
  response.writeHead(404);
  response.end("not found");
});

const requestedPort = Number(process.env.ADMIN_SHELL_PREVIEW_PORT || 0);
await new Promise((resolve) => server.listen(requestedPort, "127.0.0.1", resolve));
const { port } = server.address();
if (process.env.ADMIN_SHELL_PREVIEW_ONLY === "1") {
  console.log(`admin shell preview: http://127.0.0.1:${port}/crm`);
  await new Promise(() => {});
}
const browser = await chromium.launch({ headless: true });
const evidence = process.env.ADMIN_SHELL_EVIDENCE_DIR;

for (const [width, listColumns] of [[390, 1], [768, 2], [1024, 3], [1440, 4], [1920, 5]]) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  await page.goto(`http://127.0.0.1:${port}/admin`);
  const catalog = page.getByRole("tabpanel");
  const header = page.locator("header.hub-header");
  const listMode = header.getByRole("button", { name: "Список", exact: true });
  const cardsMode = header.getByRole("button", { name: "Таблица карточек", exact: true });
  const row = header.locator("[data-admin-header-row]");
  const geometry = await row.evaluate(element => ({
    height: element.getBoundingClientRect().height,
    fits: element.scrollWidth <= element.clientWidth,
  }));
  assert.ok(geometry.height <= 48 && geometry.fits,
    "The catalog header fits on one row");

  const favorites = header.locator("#hub-tab-favorites");
  async function selectCatalogSection(name) {
    const toggle = header.locator("[data-admin-sections] > summary");
    if (await toggle.isVisible()) await toggle.click();
    await header.getByRole("tab", { name, exact: true }).click();
  }

  assert.equal(await favorites.getAttribute("aria-selected"), "true");
  await catalog.getByRole("link", { name: /^CRM / }).waitFor();
  const crmGuide = catalog.getByRole("link", { name: "Документация: CRM", exact: true });
  assert.equal(await crmGuide.getAttribute("href"), "/admin/knowledge-base?view=documents#docs%2FCRM_CLIENT_BOARD.md");
  assert.ok(await crmGuide.isVisible());
  assert.deepEqual(await catalog.locator(".hub-card strong").allTextContents(),
    ["Силовые тренировки", "DQS", "Личный кабинет", "CRM"]);
  if (width === 390) {
    await catalog.getByRole("button", { name: "Избранное: CRM" }).click();
    assert.equal(await catalog.getByRole("link", { name: /^CRM / }).count(), 0);
    await page.reload();
    await catalog.getByRole("link", { name: /^Силовые тренировки / }).waitFor();
    assert.equal(await catalog.getByRole("link", { name: /^CRM / }).count(), 0);
  }
  await selectCatalogSection("Проект похудения");
  if (evidence) await page.screenshot({path: path.join(evidence, `hub-project-${width}.png`)});
  if (width === 390) {
    await catalog.getByRole("button", { name: "Избранное: CRM" }).click();
    await selectCatalogSection("Избранное");
    await page.reload();
    await catalog.getByRole("link", { name: /^CRM / }).waitFor();
    await selectCatalogSection("Проект похудения");
  }
  const crm = catalog.getByRole("link", { name: /^CRM / });
  assert.equal(new URL(await crm.getAttribute("href")).pathname, "/admin/client-board/");
  const appGroup = catalog.getByRole("heading", { name: "Приложения", exact: true }).locator("..");
  const apps = await appGroup.locator(".hub-card").evaluateAll(cards =>
    cards.map(card => [card.querySelector("strong").textContent, new URL(card.href).pathname, card.target]));
  assert.deepEqual(apps, [
    ["Личный кабинет", "/lk", "_blank"],
    ["DQS", "/admin/dqs", ""],
    ["Силовые тренировки", "/admin/strength", ""],
    ["Метаболизм и калории", "/admin/metabolism", ""],
    ["Система рецептов", "/recipes", "_blank"],
  ]);
  assert.deepEqual(await catalog.locator(".hub-group h2").allTextContents(),
    ["Клиенты", "Курсы и публикации", "Приложения", "Продукты и оплата", "Контент и привлечение", "Документация и инструменты"]);
  const marketing = catalog.getByRole("heading", { name: "Контент и привлечение" }).locator("..");
  assert.equal(await marketing.getByRole("link", { name: /^Боты Telegram и MAX / }).count(), 1);
  const postEditor = marketing.getByRole("link", { name: /^Посты для ботов / });
  assert.equal(new URL(await postEditor.getAttribute("href")).pathname, "/admin/messaging/editor");
  assert.equal(await marketing.getByRole("link", { name: "Документация: Посты для ботов" }).getAttribute("href"),
    "/admin/knowledge-base?view=documents#docs%2Fknowledge-base%2Fmodules%2Ftelegram%2FMESSAGE_CONTENT_AUTHORING.md");
  assert.equal(await catalog.getByRole("link", { name: /^Аудио и видео / }).count(), 0);
  assert.equal(await catalog.getByRole("link", { name: /^Как устроены курсы / }).count(), 0);
  const blog = catalog.getByRole("heading", {name: "Курсы и публикации"}).locator("..").getByRole("link", {name: /^Блог /});
  assert.equal(new URL(await blog.getAttribute("href")).hostname, new URL("https://похудение-это-есть.рф").hostname);
  assert.equal(new URL(await blog.getAttribute("href")).pathname, "/blog");
  assert.equal(await catalog.locator(".hub-card-chevron").count(), 0);
  assert.equal(await crmGuide.textContent(), "?");
  const workspaceSwitch = header.locator(".admin-workspaces");
  await workspaceSwitch.locator("summary").click();
  assert.equal(await workspaceSwitch.getByRole("link", { name: "CRM" }).getAttribute("href"), "/admin/client-board/");
  assert.equal(await workspaceSwitch.getByRole("link", { name: "Боты" }).getAttribute("href"), "/admin/messaging");
  assert.equal(await workspaceSwitch.getByRole("link").first().innerText(), "Админка");
  assert.equal(await workspaceSwitch.getByRole("link", { name: "Админка" }).getAttribute("aria-current"), "page");
  await page.keyboard.press("Escape");
  assert.equal(await workspaceSwitch.getAttribute("open"), null);
  assert.equal(await catalog.getByRole("link", { name: /^Брендбук / }).count(), 1);
  assert.equal(await catalog.getByRole("link", { name: /^Библиотекарь / }).count(), 1);
  assert.equal(await cardsMode.getAttribute("aria-pressed"), "true");
  await listMode.click();
  assert.equal(await catalog.getAttribute("data-layout"), "list");
  assert.equal(await catalog.locator(".hub-grid").first().evaluate(node => getComputedStyle(node).display), "block");
  const groupColumns = await catalog.locator(".hub-group").evaluateAll(groups =>
    new Set(groups.map(group => Math.round(group.getBoundingClientRect().left))).size);
  assert.equal(await catalog.evaluate(panel => Number(getComputedStyle(panel).columnCount)), listColumns);
  assert.ok(groupColumns >= Math.min(listColumns, 3) && groupColumns <= listColumns,
    "Unbroken groups occupy the available columns without overflowing");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await selectCatalogSection("Личное");
  await catalog.getByRole("link", { name: /^Путешествие / }).waitFor();
  const externalProjects = catalog.getByRole("heading", { name: "Сторонние проекты" }).locator("..");
  await externalProjects.getByRole("link", { name: /^Сайт Щербаковой / }).waitFor();
  assert.equal(await crm.count(), 0);
  assert.equal(await catalog.getByRole("link", { name: /^Тайм-доска / }).count(), 1);
  assert.equal(await catalog.getByRole("link", { name: /^Фильмотека / }).count(), 1);
  await selectCatalogSection("Wiki");
  await page.waitForURL(/\/admin\/knowledge-base\?view=guide/);
  await page.goto(`http://127.0.0.1:${port}/admin?section=technical&view=modules`);
  await page.waitForURL(/\/admin\/knowledge-base\?view=map/);
  await page.close();
}

{
  const page = await browser.newPage();
  const client = "00000000-0000-4000-8000-000000000001";
  const catalog = page.locator("#hub-panel");
  await page.goto(`http://127.0.0.1:${port}/admin?section=project&layout=list&applications=managed`);
  await catalog.waitFor();
  for (const pathname of ["/admin/dqs", "/admin/strength", "/admin/metabolism"]) {
    assert.equal(await catalog.locator(`a[href$="${pathname}"]`).count(), 1, pathname);
  }
  await page.goto(`http://127.0.0.1:${port}/admin?section=project&layout=list&user=${client}`);
  await catalog.waitFor();
  for (const pathname of ["/admin/client-board/", "/admin/client-diary", "/admin/dqs", "/admin/strength", "/admin/metabolism", "/admin/marketing"]) {
    const link = catalog.locator(`a[href*="${pathname}"][href*="user=${client}"]`);
    assert.equal(await link.count(), 1, pathname);
  }
  assert.equal(await catalog.locator('a[href*="/admin/messaging"][href*="user="]').count(), 0);
  assert.equal(await catalog.locator('a[href*="/lk"][href*="user="]').count(), 0);
  await page.goto(`http://127.0.0.1:${port}/admin?section=project&user=invalid-client`);
  await catalog.waitFor();
  const dqs = catalog.getByRole("link", {name: /^DQS/});
  assert.equal(await dqs.getAttribute("href"), new URL("/admin/dqs",page.url()).href);
  assert.equal(await catalog.locator('a[href*="user=invalid-client"]').count(), 0);
  await page.close();
}

for (const width of [360, 430, 759, 761, 768, 1440]) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  await page.goto(`http://127.0.0.1:${port}/crm`);
  await page.getByRole("link", { name: "Финансовая модель" }).waitFor();
  assert.ok(await page.locator(".admin-brand img").evaluate((node) => node.complete && node.naturalWidth > 0));
  assert.equal(await page.getByText("Служебное", { exact: true }).count(), 1);
  assert.equal(await page.getByText("База знаний", { exact: true }).count(), 1);
  for (const category of ["Клиенты", "Приложения", "Маркетинг", "Курсы", "Коммерция", "Служебное", "База знаний"]) {
    assert.equal(await page.locator(".admin-nav > span").filter({ hasText: new RegExp(`^${category}$`) }).count(), 1, category);
  }
  assert.equal(await page.locator('.admin-nav-disabled:has-text("Telegram-бот")').count(), 1);
  assert.equal(await page.locator('.admin-nav-disabled:has-text("Telegram-бот")').getAttribute("href"), null);
  assert.ok(await page.locator("body").evaluate((node) => node.scrollWidth <= node.clientWidth));
  assert.equal(await page.getByRole("link", { name: "Доска клиентов", exact: true }).locator(".admin-nav-icon").textContent(), "☷");
  assert.equal(await page.getByRole("link", { name: "DQS", exact: true }).locator(".admin-nav-icon").textContent(), "🥑");
  assert.equal(await page.getByRole("link", { name: "Силовые", exact: true }).locator(".admin-nav-icon").textContent(), "💪");
  assert.equal(await page.getByRole("link", { name: "Метаболизм", exact: true }).locator(".admin-nav-icon").textContent(), "🔥");
  assert.equal(await page.getByRole("link", { name: "Определитель допродаж" }).count(), 0);
  const pricingLink = page.getByRole("link", { name: "Продукты и цены", exact: true });
  assert.equal(await pricingLink.getAttribute("href"), "/admin/products");
  const offerCategory = await pricingLink.evaluate((node) => { let current = node.previousElementSibling; while (current && current.tagName !== "SPAN") current = current.previousElementSibling; return current?.textContent.trim(); });
  const contentCategory = await page.getByRole("link", { name: "Каталог материалов" }).evaluate((node) => { let current = node.previousElementSibling; while (current && current.tagName !== "SPAN") current = current.previousElementSibling; return current?.textContent.trim(); });
  assert.equal(offerCategory, "Коммерция");
  if (width === 360 || width === 1440) {
    const pricing = await browser.newPage({ viewport: { width, height: 900 } });
    await pricing.goto(new URL("/admin/products", page.url()).href);
    const header = pricing.locator("[data-admin-header]");
    const sectionMenu = header.locator("[data-admin-sections]");
    const tab = header.getByRole("tab", { name: "Цены и допродажи", exact: true });
    if (width <= 950) await sectionMenu.locator("summary").click();
    await tab.click();
    assert.equal(await sectionMenu.getAttribute("open"), width <= 950 ? null : "");
    assert(await header.evaluate(node => {
      const row = node.querySelector("[data-admin-header-row]");
      return node.children.length === 1 && node.getBoundingClientRect().height <= row.getBoundingClientRect().height + 1;
    }), "Pricing navigation stays inside the single shared header row");
    await pricing.getByRole("columnheader", { name: "Старт", exact: true }).waitFor();
    assert.equal(await pricing.getByText("Рецепты и обсуждения", { exact: true }).count(), 1);
    assert.equal(await pricing.getByLabel("Скидка", { exact: true }).first().textContent(), "Без скидки");
    assert.equal(await pricing.locator('[data-price-code="site.masterclass.basic"] input[data-field="sale_amount"]').isDisabled(), true);
    await pricing.close();
  }
  assert.equal(contentCategory, "Маркетинг");

  if (width <= 760) {
    const burger = page.getByRole("button", { name: "Открыть меню" });
    await burger.click();
    assert.equal(await page.locator("body").evaluate((node) => node.classList.contains("admin-shell-mobile-opened")), true);
    await page.waitForTimeout(220);
    const openBurgerBox = await burger.boundingBox();
    const brandBox = await page.locator(".admin-brand").boundingBox();
    if (openBurgerBox && brandBox) assert.ok(openBurgerBox.x >= brandBox.x + brandBox.width || brandBox.x >= openBurgerBox.x + openBurgerBox.width);
    if (evidence && [360, 430].includes(width)) await page.screenshot({ path: path.join(evidence, `admin-shell-open-${width}.png`), fullPage: false });
    await page.locator(".admin-shell-backdrop").click({ position: { x: width - 5, y: 400 } });
    assert.equal(await page.locator("body").evaluate((node) => node.classList.contains("admin-shell-mobile-opened")), false);
    await page.waitForTimeout(220);
    const sidebarBox = await page.locator(".admin-sidebar").boundingBox();
    assert.ok(sidebarBox.x + sidebarBox.width <= 1, JSON.stringify(sidebarBox));
  } else {
    await page.waitForTimeout(220);
    await assertDesktopGeometry(page, 270);
    await page.getByRole("button", { name: "Свернуть меню" }).click();
    assert.equal(await page.locator("body").evaluate((node) => node.classList.contains("admin-shell-collapsed")), true);
    await page.waitForTimeout(220);
    await assertDesktopGeometry(page, 74);
    const compactLabels = await page.locator(".admin-shell-nav .admin-nav-icon").allTextContents();
    assert.equal(new Set(compactLabels).size, compactLabels.length);
    assert.equal(await page.locator(".admin-shell-logout .admin-nav-icon").isVisible(), true);
    if (evidence && [768, 1440].includes(width)) await page.screenshot({ path: path.join(evidence, `admin-shell-collapsed-${width}.png`), fullPage: false });
    await page.getByRole("button", { name: "Раскрыть меню" }).click();
    assert.equal(await page.locator("body").evaluate((node) => node.classList.contains("admin-shell-collapsed")), false);
    await page.locator('[data-action="hide"]').click();
    assert.equal(await page.locator("body").evaluate((node) => node.classList.contains("admin-shell-hidden")), true);
    await page.waitForTimeout(220);
    await assertDesktopGeometry(page, 0);
    if (evidence && [768, 1440].includes(width)) await page.screenshot({ path: path.join(evidence, `admin-shell-hidden-${width}.png`), fullPage: false });
    await page.getByRole("button", { name: "Показать меню" }).click();
    assert.equal(await page.locator("body").evaluate((node) => node.classList.contains("admin-shell-hidden")), false);
    await page.waitForTimeout(220);
    await assertDesktopGeometry(page, 270);
  }
  if (evidence && [360, 430, 768, 1440].includes(width)) {
    await page.screenshot({ path: path.join(evidence, `admin-shell-${width}.png`), fullPage: true });
  }
  await page.close();
}

for (const [width, expectedParameterColumns] of [[360, 1], [430, 1], [760, 2], [768, 1], [1100, 1], [1101, 2], [1279, 2], [1280, 4], [1440, 4]]) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  await page.goto(`http://127.0.0.1:${port}/finance`);
  const financeHeader = page.locator("header[data-admin-header]");
  const workspace = financeHeader.locator(".admin-workspaces");
  await workspace.locator("summary").click();
  assert.equal(await workspace.getByRole("link", { name: "Финансовая модель", exact: true }).getAttribute("aria-current"), "page");
  assert.equal(await workspace.getByRole("link", { name: "Финансовая модель", exact: true }).getAttribute("href"), "/finance");
  await page.keyboard.press("Escape");
  assert.equal(await workspace.getAttribute("open"), null);
  await page.getByRole("heading", { name: "Параметры" }).waitFor();
  assert.equal(await page.locator(".ed-admin-shell, .finance-modebar").count(), 0);
  const dimensions = await page.locator("body").evaluate((node) => ({scrollWidth:node.scrollWidth,clientWidth:node.clientWidth}));
  const columns = await page.locator("main > .grid").evaluate((node) => getComputedStyle(node).gridTemplateColumns.split(" ").filter(Boolean).length);
  assert.equal(columns, 1, JSON.stringify({width,columns}));
  const parameterColumns = await page.locator(".parameters-grid").evaluate(node => getComputedStyle(node).gridTemplateColumns.split(" ").filter(Boolean).length);
  assert.equal(parameterColumns, expectedParameterColumns, `Parameter panels at ${width}px`);
  assert.equal(await page.locator(".finance-mode-note").count(), 0);
  assert.equal(await page.locator(".finance-summary .metric").count(), 6);
  await page.evaluate(() => window.scrollTo(0, 500));
  const headerBottom = await financeHeader.evaluate(node => Math.round(node.getBoundingClientRect().bottom));
  assert.equal(await page.locator(".finance-summary").evaluate(node => Math.round(node.getBoundingClientRect().top)), headerBottom);
  await page.evaluate(() => window.scrollTo(0, 0));
  const modes = financeHeader.locator("[data-admin-sections]");
  if (width <= 950) await modes.locator("summary").click();
  await modes.getByRole("tab", { name: "Факт · месяц" }).click();
  assert.equal(await modes.locator('[data-finance-mode="month"]').getAttribute("aria-selected"), "true");
  assert.ok(await page.locator("#fact-month").isVisible());
  if (width <= 950) await modes.locator("summary").click();
  await modes.getByRole("tab", { name: "Факт · месяц" }).press("ArrowRight");
  assert.equal(await modes.getByRole("tab", { name: "Факт · всё время" }).getAttribute("aria-selected"), "true");
  assert.equal(await page.locator("#fact-month").isVisible(), false);
  await modes.getByRole("tab", { name: "План" }).click();
  await page.getByRole("heading", { name: "Параметры" }).waitFor();
  if (evidence) await page.screenshot({ path: path.join(evidence, `admin-finance-${width}.png`), fullPage: true });
  assert.ok(dimensions.scrollWidth <= dimensions.clientWidth, JSON.stringify({width,dimensions}));
  await page.close();
}

for (const width of [360, 430, 768, 1440]) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  const client = "00000000-0000-4000-8000-000000000101";
  await page.goto(`http://127.0.0.1:${port}/admin/marketing?source=pikabu&user=${client}`);
  const header = page.locator("header[data-admin-header]");
  const sections = header.locator("[data-admin-sections]");
  await page.locator("#marketing-filters").waitFor();
  assert.equal(await page.locator('#marketing-filters select[name="source"]').inputValue(), "pikabu");
  assert.equal(await page.locator(".admin-sidebar").count(), 0);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.ok(await header.getByRole("button", { name: "Выйти" }).isVisible());
  await header.locator(".admin-workspaces summary").click();
  assert.equal(await header.getByRole("link", { name: "CRM", exact: true }).getAttribute("href"), `/admin/client-board/?user=${client}`);
  await page.keyboard.press("Escape");
  if (width <= 950) await sections.locator("summary").click();
  await sections.getByRole("tab", { name: "Ссылки на канал" }).click();
  await page.getByRole("button", { name: "Создать ссылку" }).waitFor();
  const ask = page.locator('[data-permission=pikabu][value=ask]');
  const skip = page.locator('[data-permission=pikabu][value=skip]');
  assert.ok(await skip.isChecked());
  await page.locator('#channel-link-form [name=name]').fill("Название для проверки");
  await ask.check();
  await page.getByText("Настройка сохранена для Пикабу.").waitFor();
  assert.equal(await page.locator('#channel-link-form [name=name]').inputValue(), "Название для проверки");
  assert.equal(await page.locator('[data-mode-platform=pikabu]').textContent(), "Запрашивать");
  await skip.check();
  await page.getByText("Ошибка сохранения").waitFor();
  assert.ok(await ask.isChecked());
  assert.ok(await page.locator('[data-permission=yandex][value=skip]').isChecked());
  const advertisingRow = page.getByRole("row").filter({hasText:"rsya_article_202612"});
  assert.ok(await advertisingRow.getByText("Объявление: 123456").isVisible());
  assert.equal(await advertisingRow.getByRole("link",{name:"CRM",exact:true}).getAttribute("href"),`/admin/client-board/?user=${client}`);
  assert.equal(new URL(page.url()).searchParams.get("view"), "links");
  const edit = page.getByRole("button", { name: "Настроить адреса: Тестовый пост" });
  await edit.click();
  const dialog = page.getByRole("dialog", { name: "Куда ведёт ссылка" });
  assert.equal(await dialog.getByLabel("Куда в Telegram").inputValue(), "https://t.me/fixture");
  if (evidence) await dialog.screenshot({path: path.join(evidence, `links-edit-${width}.png`)});
  await dialog.getByLabel("Назначение в Telegram").selectOption("bot");
  await dialog.getByLabel("Назначение в MAX").selectOption("article");
  assert.ok(await dialog.getByLabel("Куда в Telegram").isHidden());
  assert.ok(await dialog.getByLabel("Куда в MAX").isHidden());
  assert.ok(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth));
  if (evidence) await dialog.screenshot({path: path.join(evidence, `links-modes-${width}.png`)});
  const saving = page.waitForRequest(r => r.method() === 'PUT' && r.url().endsWith('/channel-links/post-link'));
  await dialog.getByRole("button", {name:"Сохранить"}).click();
  const sent = (await saving).postDataJSON();
  assert.equal(sent.telegram_target, 'bot');
  assert.equal(sent.max_target, 'article');
  assert.equal(sent.expected_version, 1);
  assert.equal(sent.destination, "https://t.me/fixture");
  assert.equal(sent.max_destination, "https://max.ru/fixture");
  await dialog.waitFor({state:"hidden"});
  await edit.click();
  assert.equal(await dialog.getByLabel("Назначение в MAX").inputValue(), "article");
  await dialog.getByLabel("Назначение в MAX").selectOption("channel");
  assert.equal(await dialog.getByLabel("Куда в MAX").inputValue(), "https://max.ru/fixture");
  assert.equal(await dialog.getByLabel("Назначение в Telegram").inputValue(), "bot");
  await dialog.getByRole("button", { name: "Закрыть" }).click();
  const creation = page.locator('#channel-link-form');
  await creation.getByLabel("Назначение в MAX").selectOption("article");
  assert.equal(await creation.getByLabel("Назначение в Telegram").inputValue(), "channel");
  if (evidence) await creation.screenshot({path: path.join(evidence, `links-create-${width}.png`)});
  await creation.locator('[name=platform]').selectOption('pikabu');
  await creation.locator('[name=post_id]').fill('12345');
  await creation.locator('[name=name]').fill('Тест');
  await creation.getByLabel("Назначение в Telegram").selectOption("bot");
  const creating = page.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/channel-links'));
  await creation.getByRole('button', {name:'Создать ссылку'}).click();
  const created = (await creating).postDataJSON();
  assert.equal(created.telegram_target, 'bot');
  assert.equal(created.max_target, 'article');
  assert.equal(created.destination, undefined);
  assert.equal(created.max_destination, undefined);
  await page.locator('#channel-form-status').filter({hasText:'Создана ссылка new1'}).waitFor();
  await page.locator('#channel-report-form select[name="platform"]').selectOption("pikabu");
  const filtered = page.waitForResponse(response => response.url().includes("/channel-links/report?") && new URL(response.url()).searchParams.get("platform") === "pikabu");
  await page.locator("#channel-report-form").getByRole("button", { name: "Показать" }).click();
  assert.equal((await filtered).status(), 200);
  assert.equal(new URL(page.url()).searchParams.get("view"), "links");
  assert.equal(new URL(page.url()).searchParams.get("user"), client);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (width <= 950) await sections.locator("summary").click();
  await sections.getByRole("tab", { name: "Аналитика", exact: true }).click();
  await page.locator("#marketing-filters").waitFor();
  assert.equal(await page.locator("#marketing-filters [name=user]").inputValue(), client);
  await page.close();
}

const integratedPages = {
  crm: "/crm",
  content: "/admin/content",
  library: "/admin/library",
};
for (const [name, route] of Object.entries(integratedPages)) {
  for (const width of [360, 430, 768, 1440]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await page.goto(`http://127.0.0.1:${port}${route}`);
    if (name === "content") {
      const header = page.locator("[data-admin-header]");
      await header.locator(".admin-workspaces").waitFor();
      await header.getByRole("heading", { name: "Библиотекарь" }).waitFor();
      await header.getByRole("button", { name: "Поиск", exact: true }).click();
      await page.locator("#filters #search").waitFor();
      assert.equal(await page.locator(".admin-shell-nav").count(), 0);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await page.close();
      continue;
    }
    await page.locator(".admin-shell-nav").getByRole("link", { name: "Доска клиентов", exact: true }).waitFor();
    if (name === "crm" && width === 1440) {
      await page.locator(".crm-people-table tbody tr[data-user-id='u3']").waitFor();
      assert.equal(await page.locator(".crm-people-table tbody tr[data-user-id='u3'] .crm-table-messenger-slot--telegram .crm-contact-button").count(), 0);
      assert.equal(await page.locator(".crm-people-table tbody tr[data-user-id='u3'] .crm-table-messenger-slot--max .crm-contact-button--max").count(), 1);
      assert.match(await page.locator(".crm-people-table tbody tr[data-user-id='u5'] .crm-person-name").textContent(), /maria@example\.com/);
      const search = page.locator("#crm-search");
      await search.click();
      await search.fill("a");
      await page.waitForTimeout(330);
      await search.fill("anna");
      await page.waitForTimeout(380);
      assert.equal(await search.evaluate((node) => document.activeElement === node), true);
      assert.match(await page.locator("#crm-user-results").textContent(), /Анна/);
      assert.doesNotMatch(await page.locator("#crm-user-results").textContent(), /Устаревший ответ/);
      assert.equal(await page.locator(".crm-head > .crm-tabs").count(), 1);
      assert.deepEqual(await page.locator(".crm-people-table th").allTextContents(), ["Имя", "Мессенджеры", "Источник", "Тариф", "Итого", "Статус", "В боте", "Подписка"]);
      assert.equal(await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-contact-cell .crm-contact-button").count(), 2);
      assert.equal(await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-table-messenger-slot").count(), 2);
      await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-preview-trigger.email").hover();
      await page.getByText("Нажмите значок копирования справа от имени, чтобы скопировать адрес.").waitFor();
      assert.match(await page.locator(".crm-popover:visible").textContent(), /anna@example\.com/);
      assert.equal(await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-copy-email").count(), 1);
      await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-copy-email").click();
      await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-copy-email[aria-label='Email скопирован']").waitFor();
      assert.equal(await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-copy-email").getAttribute("aria-label"), "Email скопирован");
      assert.equal(await page.locator(".crm-table-wrap").evaluate((node) => node.scrollWidth > node.clientWidth), true);
      await page.locator(".crm-table-wrap").hover();
      await page.mouse.wheel(500, 0);
      await page.waitForFunction(() => document.querySelector(".crm-table-wrap").scrollLeft > 0);
      await page.mouse.wheel(-500, 0);
      await page.waitForFunction(() => document.querySelector(".crm-table-wrap").scrollLeft === 0);
      assert.match(await page.locator(".crm-people-table tbody").textContent(), /с 01\.08\.2026.*первая покупка 02\.08\.2026.*Подписан/s);
      await page.getByRole("button", { name:"Показать тариф и доступы: Анна" }).hover();
      await page.getByText("Доступно", { exact:true }).waitFor();
      assert.match(await page.locator(".crm-popover:visible").textContent(), /Мастер-класс.*Стандарт.*02\.08\.2026.*Доступно.*Система оценки качества питания.*Прогресс курсов.*12 из 20/s);
      assert.doesNotMatch(await page.locator(".crm-popover:visible").textContent(), /Позже куплено/);
      await page.getByRole("button", { name:"Показать оплаты: Анна" }).hover();
      await page.locator(".crm-popover:visible .crm-popover-title", { hasText:"Оплаты" }).waitFor();
      assert.match(await page.locator(".crm-popover:visible").textContent(), /3\s000 ₽.*Система оценки качества питания.*9\s000 ₽.*Мастер-класс.*Прогресс курсов.*12 из 20/s);
      assert.doesNotMatch(await page.locator(".crm-popover:visible").textContent(), /Robokassa/);
      await page.getByRole("button", { name:"Показать статус и прогресс: Анна" }).hover();
      await page.getByText(/Покупатель · прогресс/).waitFor();
      assert.match(await page.locator(".crm-popover:visible").textContent(), /Мастер-класс.*12 из 20/s);
      assert.ok(userQueries.includes("a") && userQueries.includes("anna"));
      await search.fill("error");
      await page.waitForTimeout(380);
      assert.equal(await page.locator(".admin-shell-nav").getByRole("link", {name: "Доска клиентов", exact: true}).count(), 1);
      assert.match(await page.locator("#crm-user-results").textContent(), /Люди не загрузились/);
      assert.equal(await search.inputValue(), "error");
      assert.equal(await search.evaluate((node) => document.activeElement === node), true);
      await page.getByRole("button", { name:"Повторить" }).click();
      await page.locator("#crm-user-results tbody tr[data-user-id]").first().waitFor();
      assert.equal(userQueries.filter((query) => query === "error").length, 2);
      await page.getByRole("button", { name:"Лиды", exact:true }).click();
      await page.locator("#crm-user-results tbody tr[data-user-id]").first().waitFor();
      assert.deepEqual(await page.locator(".crm-people-table th").allTextContents(), ["Имя", "Мессенджеры", "Источник", "В боте", "Подписка", "Статус", "Заметки"]);
      assert.match(await page.locator(".crm-people-table tbody").textContent(), /Подписан/);
      await page.getByRole("button", { name:"Есть МК" }).click();
      await page.locator("#crm-user-results tbody tr[data-user-id]").first().waitFor();
      assert.equal(userAccessFilters.at(-1), "true");
      await page.getByRole("button", { name:"Сопровождение", exact:true }).click();
      await page.locator("#crm-user-results tbody tr[data-user-id]").first().waitFor();
      assert.equal(userAccompanimentFilters.at(-1), "active");
      assert.deepEqual(await page.locator(".crm-people-table th").allTextContents(), ["Имя", "Мессенджеры", "Источник", "Итого", "Подписка", "Статус", "Заметки"]);
      await page.locator(".crm-filters summary").click();
      assert.match(await page.locator(".crm-filter-help").textContent(), /Тег.*не подтверждает оплату/s);
      assert.match(await page.locator(".crm-filter-help").textContent(), /Проблемы доступа.*очередь/s);
      await page.getByRole("button", { name:"Показать оплаты: Анна" }).hover();
      await page.locator(".crm-popover:visible .crm-popover-title", { hasText:"Оплаты" }).waitFor();
      assert.match(await page.locator(".crm-popover:visible").textContent(), /Мастер-класс/);
      await page.locator(".crm-people-table tbody tr[data-user-id='u1'] .crm-person-name").click();
      await page.locator(".crm-profile-head").waitFor();
      assert.match(await page.locator(".crm-profile-head").textContent(), /Анна/);
      assert.equal(await page.getByText("Курсы и доступы", { exact:true }).count(), 1);
      assert.equal(new URL(page.url()).searchParams.get("user"), "u1");
      assert.equal(await page.getByText("Купленные продукты и тарифы", { exact:true }).count(), 0);
      assert.equal(await page.getByText("История покупок", { exact:true }).count(), 1);
      assert.equal(await page.locator(".crm-purchase-item").count(), 2);
      assert.equal(await page.locator(".crm-profile-contacts").count(), 0);
      assert.equal(await page.locator(".crm-profile-messengers .crm-contact-button--telegram").count(), 1);
      assert.equal(await page.locator(".crm-profile-messengers .crm-contact-button--max").count(), 1);
      assert.equal(await page.locator(".crm-profile-messengers a.crm-contact-button--telegram[href='https://t.me/anna']").count(), 1);
      assert.equal(await page.locator(".crm-profile-messengers a.crm-contact-button--max").count(), 0);
      assert.match(await page.locator(".crm-note-card").textContent(), /Обсудить следующий этап/);
      assert.ok((await page.locator(".crm-apps-card").boundingBox()).y < (await page.locator(".crm-note-card").boundingBox()).y);
      assert.equal(await page.locator(".crm-foot").count(), 0);
      assert.equal(await page.getByText("Tilda Members Area", { exact:true }).count(), 0);
      assert.equal(await page.locator("#review-form").count(), 0);
      assert.equal(await page.locator("#course-access-preview [data-course-code='ACCESS_CALORIES']").count(), 1);
      assert.equal(await page.locator("#course-access-preview [data-course-code='ACCESS_MASTERCLASS'] .is-right").count(), 1);
      assert.equal(await page.locator("#course-access-preview [data-course-setting]").count(), 0);
      await page.getByRole("button", { name:"Настроить доступ к курсу Курс о калориях" }).click();
      assert.equal(await page.getByRole("button", { name:"Скрыть доступ к курсу Курс о калориях" }).getAttribute("aria-expanded"), "true");
      assert.equal(await page.locator("#course-access-preview [data-course-code='ACCESS_CALORIES'] [data-course-setting='start-open']").isDisabled(), true);
      assert.equal(await page.locator(".crm-access-applications", { hasText:"Дневник силовых тренировок" }).count(), 1);
      assert.equal(await page.getByRole("checkbox", { name:"Открыть сейчас: DQS" }).isChecked(), false);
      const accessSaved = page.waitForResponse((response) =>
        new URL(response.url()).pathname === "/admin/api/users/u1/app-accesses/strength"
        && response.request().method() === "PUT"
      );
      await page.getByRole("checkbox", { name:"Открыть сейчас: Дневник силовых тренировок" }).check();
      assert.equal((await accessSaved).ok(), true);
      // Saving disables the old input; only the completed profile refresh
      // creates an enabled replacement. Attached alone can match the old DOM.
      await page.locator('[data-app-access="strength"]:not([disabled])').waitFor();
      const legacyStrength=page.getByRole("checkbox",{name:"Открыть сейчас: Дневник силовых тренировок"});
      const legacyDqs=page.getByRole("checkbox",{name:"Открыть сейчас: DQS"});
      assert.equal(await legacyStrength.isChecked(),true);
      assert.deepEqual(legacyManualWrites.at(-1),{code:"strength",open:true});
      const writes=legacyManualWrites.length;
      await legacyStrength.check();assert.equal(legacyManualWrites.length,writes);
      await legacyStrength.uncheck();
      await page.locator('[data-app-access="strength"]:not([disabled])').waitFor();
      assert.equal(await legacyStrength.isChecked(),false);
      assert.equal(sampleModules.strength.entitled,true);assert.equal(sampleModules.strength.start_open,false);
      rejectLegacyManualWrite=true;
      let errorMessage="";
      page.once("dialog",async dialog=>{errorMessage=dialog.message();await dialog.accept();});
      await legacyStrength.check();
      await page.locator('[data-app-access="strength"]:not([disabled])').waitFor();
      assert.equal(errorMessage,"Не удалось сохранить настройку");assert.equal(await legacyStrength.isChecked(),false);
      await legacyStrength.check();
      await page.locator('[data-app-access="strength"]:not([disabled])').waitFor();
      assert.equal(await legacyStrength.isChecked(),true);
      await legacyDqs.check();
      await page.locator('[data-app-access="dqs"]:not([disabled])').waitFor();
      assert.equal(await legacyDqs.isChecked(),true);
      assert.equal(sampleModules.dqs.start_open,true);
      await legacyDqs.uncheck();
      await page.locator('[data-app-access="dqs"]:not([disabled])').waitFor();
      assert.equal(await legacyDqs.isChecked(),false);assert.equal(sampleModules.dqs.start_open,true);
      assert.equal(await page.locator(".crm-card-title", { hasText:"Этапы рассылки" }).count(), 1);
      assert.equal(await page.locator(".crm-avatar").count(), 0);
      assert.match(await page.locator(".crm-profile-summary").textContent(), /Первая оплата.*02\.08\.2026.*через 1 дн\. после старта бота/s);
      assert.equal(await page.locator(".crm-course-access-card").count(), 1);
      assert.equal(await page.locator(".crm-course-progress-card").count(), 0);
      assert.equal(await page.locator(".crm-purchases-card .crm-inline-personal").count(), 1);
      assert.equal(await page.locator(".crm-purchases-card .crm-inline-personal").getAttribute("open"), null);
      assert.doesNotMatch(await page.locator("body").textContent(), /Просмотр и смена записываются в журнал админки/);
      await page.getByRole("button", { name:"Показать прогресс: Система оценки качества питания" }).hover();
      await page.getByText(/Покупатель · прогресс/).waitFor();
      assert.match(await page.locator(".crm-popover:visible").textContent(), /Мастер-класс.*12 из 20/s);
      if (evidence) await page.screenshot({ path: path.join(evidence, "admin-crm-profile-1440.png"), fullPage:true });
      await page.getByRole("button", { name:"← Назад" }).click();
      await page.locator("#crm-user-results tbody tr[data-user-id]").first().waitFor();
      assert.equal(new URL(page.url()).searchParams.has("user"), false);
      failNextPaymentRequest = true;
      await page.getByRole("button", { name:"Оплаты", exact:true }).click();
      await page.getByText("CRM не загрузилась", { exact:true }).waitFor();
      assert.match(await page.locator(".crm-error").textContent(), /test payment error/);
      await page.getByRole("button", { name:"Повторить" }).click();
      await page.locator("#payment-next:not([disabled])").waitFor();
      assert.equal(paymentQueries.at(-1).has("date_from"), false);
      assert.equal(paymentQueries.at(-1).has("date_to"), false);
      assert.equal(paymentQueries.at(-1).has("product_code"), false);
      assert.equal(paymentQueries.at(-1).get("amount_kind"), "all");
      assert.match(await page.locator(".crm-table tbody").textContent(), /Первая оплата 1/);
      assert.deepEqual(await page.locator(".crm-table th").allTextContents(), ["Дата", "Человек", "Что куплено", "Сумма"]);
      assert.doesNotMatch(await page.locator(".crm-table tbody").textContent(), /Robokassa/);
      await page.locator("#payment-next").click();
      await page.waitForTimeout(80);
      assert.deepEqual(paymentOffsets.slice(-2), [0, 100]);
      assert.deepEqual(paymentSnapshots.slice(-2), [null, "2026-09-19T12:00:00Z"]);
      assert.match(await page.locator(".crm-table tbody").textContent(), /Оплата 101/);
      assert.doesNotMatch(await page.locator(".crm-table tbody").textContent(), /Первая оплата/);
      await page.getByRole("button", { name:"Люди" }).click();
      await page.locator("#crm-search").fill("");
      await page.locator("#crm-user-results tbody tr[data-user-id]").first().waitFor();
    }
    if (name === "library" && width === 1440) {
      assert.match(await page.locator("#results").textContent(), /Счётчик сверху показывает объём карты/);
      assert.match(await page.locator("#reviews").textContent(), /Очередь решений пуста/);
      await page.locator("#query").fill("ничего");
      await page.getByRole("button", { name:"Найти" }).click();
      await page.getByText("Ничего не найдено", { exact:true }).waitFor();
      await page.locator("#query").fill("error");
      await page.getByRole("button", { name:"Найти" }).click();
      await page.getByText("Поиск не загрузился", { exact:true }).waitFor();
      await page.getByRole("button", { name:"Повторить" }).click();
      await page.getByText("Ничего не найдено", { exact:true }).waitFor();
    }
    if (name === "products" && width === 1440) {
      await page.getByRole("heading", { name:"Продукты и цены" }).waitFor();
      assert.equal(await page.locator('[data-product="0"][data-field="shortName"]').evaluate((node) => node.tagName), "INPUT");
      assert.equal(await page.locator('[data-product="0"][data-field="marketing"]').evaluate((node) => node.tagName), "TEXTAREA");
      assert.match(await page.locator(".product-editor-item summary").first().textContent(), /Мастер-класс · active/);
    }
    if (width > 760) {
      await page.waitForTimeout(220);
      await assertDesktopGeometry(page, 270);
    }
    if (width <= 760) {
      const burgerBox = await page.getByRole("button", { name: "Открыть меню" }).boundingBox();
      const protectedContent = await page.locator("body > :not(.admin-sidebar):not(.admin-shell-backdrop):not(.admin-shell-open):not(.admin-shell-mobile-open)").first().boundingBox();
      if (burgerBox && protectedContent) {
        const separated = protectedContent.y >= burgerBox.y + burgerBox.height;
        assert.ok(separated, JSON.stringify({name,width,burgerBox,protectedContent}));
      }
      const heading = page.locator("h1:visible").first();
      if (burgerBox && await heading.count()) {
        const headingBox = await heading.boundingBox();
        if (headingBox) assert.ok(headingBox.y >= burgerBox.y + burgerBox.height, JSON.stringify({name,width,burgerBox,headingBox}));
      }
    }
    if (evidence) await page.screenshot({ path: path.join(evidence, `admin-${name}-${width}.png`), fullPage: false });
    await page.close();
  }
}

{
  const overview = "docs/knowledge-base/README.md";
  const workAreas = "docs/knowledge-base/WORK_AREAS.md";
  for (const width of [360, 430, 480, 481, 680, 681, 768, 950, 951, 1440, 1904]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    let catalogReady = false;
    await page.route(/\/assets\/(?:brain-logo\.png|site-typography\.css(?:\?.*)?|fonts\/(?:manrope|unbounded)[^/?]+\.woff2)$/, route => {
      const pathName = new URL(route.request().url()).pathname.slice("/assets/".length);
      const filename = pathName === "brain-logo.png" ? "homepage-preview/favicon-no-outline.png" : pathName;
      const contentType = filename.endsWith(".woff2") ? "font/woff2" : filename.endsWith(".png") ? "image/png" : "text/css";
      return route.fulfill({ path: path.join(staticRoot, filename), contentType });
    });
    await page.route("**/admin/api/knowledge-base**", async route => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/skills-catalog")) {
        return route.fulfill(catalogReady ? { status: 200, contentType: "text/html; charset=utf-8", body: "<h1>Проверочный каталог навыков</h1>", headers: {"content-security-policy": "sandbox allow-scripts; default-src 'none'; frame-ancestors 'self'", "x-frame-options": "SAMEORIGIN"} } : { status: 503, contentType: "text/plain", body: "Каталог навыков ещё не загружен." });
      }
      if (url.pathname.endsWith("/document")) {
        const path = url.searchParams.get("path");
        const heading = path === overview ? "База знаний проекта" : "Что делает каждый раздел";
        return route.fulfill({ json: { path, title: heading,
          html: `<h1>${heading}</h1><p>Руководства, архитектура, рабочие правила и инструкции по выпуску.</p>` } });
      }
      const query = url.searchParams.get("q");
      const documents = [
        { path: overview, title: "База знаний проекта", parts: ["README.md"], status: "current" },
        { path: workAreas, title: "Рабочие направления", parts: ["WORK_AREAS.md"], status: "current" },
      ];
      return route.fulfill({ json: { query, all_paths: [overview, workAreas],
        sections: [{ code: "start", title: "С чего начать", documents: query ? documents.slice(1) : documents }] } });
    });
    await page.goto(`http://127.0.0.1:${port}/admin/knowledge-base?view=documents#${encodeURIComponent(workAreas)}`);
    await page.getByRole("heading", { name: "Что делает каждый раздел" }).waitFor();
    const header = page.locator("[data-admin-header]");
    const row = header.locator("[data-admin-header-row]");
    const modes = header.locator("[data-admin-sections]");
    assert.equal(await page.locator(".admin-sidebar").count(), 0);
    assert.equal(await header.getByRole("link", { name: "Админка" }).getAttribute("href"), "/admin");
    await page.waitForFunction(() => document.querySelector("[data-admin-brand] img").naturalWidth > 0);
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await header.locator("#wiki-mode-skills").count(), 1);
    const switcher = header.locator(".admin-workspaces");
    await switcher.locator("summary").click();
    assert.equal(await switcher.getByRole("link", {name: "Wiki", exact: true}).getAttribute("aria-current"), "page");
    assert.equal(await switcher.getByRole("link", {name: "Боты"}).getAttribute("href"), "/admin/messaging");
    assert.equal(await switcher.getByRole("link", {name: "Редактура"}).getAttribute("href"), "/admin/editorial");
    const menuBox = await switcher.getByRole("navigation").boundingBox();
    assert.ok(menuBox && menuBox.x >= 0 && menuBox.x + menuBox.width <= width);
    await page.keyboard.press("Escape");
    assert.equal(await switcher.getAttribute("open"), null);
    assert.ok(await row.evaluate(node => node.scrollWidth <= node.clientWidth && node.offsetHeight <= 48));
    assert.ok(await row.evaluate(node =>
      Math.abs(node.getBoundingClientRect().left - document.querySelector(".wiki-layout").getBoundingClientRect().left) <= 1));
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    if (width <= 950) {
      await modes.locator("summary", { hasText: "Документы" }).click();
      const tabs = header.getByRole("tab");
      assert.equal(await tabs.count(), 6);
      for (const tab of await tabs.all()) assert.ok(await tab.isVisible());
      const choices = await modes.getByRole("tablist").boundingBox();
      assert.ok(choices && choices.x >= 0 && choices.x + choices.width <= width);
      if (evidence) await page.screenshot({ path: path.join(evidence, `wiki-modes-${width}.png`) });
    }
    await header.getByRole("tab", { name: "Как работать" }).click();
    await page.getByRole("heading", { name: "База знаний проекта" }).waitFor();
    const search = page.locator("#wiki-search");
    if (width <= 950) {
      const toggle = header.getByRole("button", { name: "Дерево документов" });
      assert.equal(await modes.getAttribute("open"), null);
      assert.equal(await modes.locator("summary").textContent(), "Как работать");
      assert.ok(await search.isVisible());
      await toggle.click();
      await page.waitForFunction(() => document.activeElement?.id === "wiki-search");
      assert.equal(await toggle.getAttribute("aria-expanded"), "true");
      await page.waitForFunction(() => document.querySelector("#wiki-sidebar").getBoundingClientRect().left >= -0.5);
      if (evidence) await page.screenshot({ path: path.join(evidence, `wiki-search-${width}.png`) });
      await page.keyboard.press("Escape");
      assert.equal(await toggle.getAttribute("aria-expanded"), "false");
      await toggle.click();
    } else {
      assert.ok(await search.isVisible());
    }
    await search.fill("рабочие");
    await page.locator("#wiki-count[title=\"Найдено: 1\"]").waitFor();
    await page.locator("#wiki-tree").getByRole("link", { name: /Рабочие направления/ }).click();
    await page.getByRole("heading", { name: "Что делает каждый раздел" }).waitFor();
    if (evidence) await page.screenshot({ path: path.join(evidence, `wiki-${width}.png`) });
    if (width <= 950) await modes.locator("summary").click();
    await header.getByRole("tab", {name: "Навыки"}).click();
    await page.getByText("Каталог навыков ещё не загружен.").waitFor();
    assert.equal(await page.locator("#wiki-skills-frame").getAttribute("sandbox"), "allow-scripts");
    assert.ok(!await search.isVisible());
    catalogReady = true;
    await page.locator("#wiki-skills-retry").click();
    await page.frameLocator("#wiki-skills-frame").getByRole("heading", {name: "Проверочный каталог навыков"}).waitFor();
    if (evidence && [360,430,768,1440].includes(width)) await page.screenshot({path: path.join(evidence, `wiki-skills-${width}.png`)});
    await page.close();
  }
}

{
  const page = await browser.newPage({ viewport: { width: 430, height: 900 } });
  const stylesheet = page.waitForResponse((response) => response.url().endsWith("/assets/public-program-card.css"));
  await page.goto(`http://127.0.0.1:${port}/admin/products`);
  assert.ok((await stylesheet).ok());
  await page.getByRole("heading", { name: "Продукты и цены" }).waitFor();
  await page.locator("[data-admin-header] .admin-workspaces").waitFor();
  const row = page.locator(".product-row").first();
  assert.equal(await row.getByLabel("Краткое описание").inputValue(), "Как выстроить питание");
  assert.equal(await page.locator('[data-code="discussion"]').getByLabel("Краткое описание").inputValue(), "Текст для кабинета");
  assert.equal(await row.getByLabel("Полное название", { exact: true }).inputValue(), "Мастер-класс по похудению");
  await row.getByLabel("Полное название", { exact: true }).fill("Новая версия названия");
  await row.getByLabel("Краткое название", { exact: true }).fill("МК");
  assert.ok(await row.getByRole("checkbox", { name: "Активен в каталоге" }).isChecked());
  await row.getByRole("checkbox", { name: "Активен в каталоге" }).uncheck();
  await row.getByRole("button", { name: "Полное описание" }).click();
  await page.getByRole("dialog").getByText("Основная программа мастер-класса").waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("dialog").count(), 0);
  await row.getByRole("button", { name: "Контент для ИИ" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Редактировать" }).click();
  await page.getByRole("dialog").getByLabel("Контент для ИИ").fill("Тестовый контекст");
  await page.getByRole("dialog").getByRole("button", { name: "Применить к черновику" }).click();
  await page.getByRole("dialog").getByText("Тестовый контекст", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  const catalogWrite = page.waitForRequest((request) =>
    request.method() === "PUT" && request.url().endsWith("/admin/api/product-catalog"));
  await page.locator("[data-admin-header] #workspace-apply").click();
  const editedProduct = (await catalogWrite).postDataJSON().payload.products[0];
  assert.equal(editedProduct.marketing, "Тестовый контекст");
  assert.equal(editedProduct.fullName, "Новая версия названия");
  assert.equal(editedProduct.shortName, "МК");
  assert.equal(editedProduct.status, "planned");
  await page.close();
}

{
  const page = await browser.newPage({ viewport: { width: 1440, height: 560 } });
  await page.goto(`http://127.0.0.1:${port}/crm?user=u1`);
  await page.locator(".admin-shell-nav").getByRole("link", { name: "DQS", exact: true }).waitFor();
  assert.equal(await page.locator(".admin-shell-nav").getByRole("link", { name: "Доска клиентов", exact: true }).getAttribute("href"), "/admin/client-board/?user=u1");
  assert.equal(await page.locator(".admin-shell-nav").getByRole("link", { name: "Посты для ботов", exact: true }).getAttribute("href"), "/admin/messaging/editor");
  assert.equal(await page.locator(".admin-shell-nav").getByRole("link", { name: "DQS", exact: true }).getAttribute("href"), "/admin/dqs?user=u1");
  assert.equal(await page.locator(".admin-shell-nav").getByRole("link", { name: "Силовые", exact: true }).getAttribute("href"), "/admin/strength?user=u1");
  assert.equal(await page.locator(".admin-shell-nav").getByRole("link", { name: "Метаболизм", exact: true }).getAttribute("href"), "/admin/metabolism?user=u1");
  assert.equal(await page.locator(".admin-shell-nav").getByRole("link", { name: "Продукты и цены", exact: true }).getAttribute("href"), "/admin/products?user=u1");
  assert.equal(await page.locator(".admin-shell-footer").getByRole("link", { name: "Личный кабинет" }).getAttribute("href"), "/lk");
  await page.close();
}

{
  const page = await browser.newPage({viewport:{width:430,height:900}});
  let revealCount = 0;
  let sentText = null;
  let failSending = true;
  let connected = false;
  let changedRights = false;
  let emailedText = null;
  await page.route("**/admin/api/users/u1/messages/email", route => {
    emailedText = route.request().postDataJSON().text;
    return route.fulfill({json:{status:"queued",email:"anna@example.com"}});
  });
  await page.route("**/admin/api/users/u1/course-accesses", route => route.fulfill({json:{courses:changedRights
    ? [{resource_code:"ACCESS_RECIPES",name:"Система рецептов",entitled:true,start_open:true,all_lessons_open:true,available:true}, {resource_code:"ACCESS_CALORIES",name:"Курс о калориях",entitled:false,start_open:false,all_lessons_open:false,available:true}]
    : [{resource_code:"ACCESS_MASTERCLASS",name:"Мастер-класс",entitled:true,start_open:true,all_lessons_open:false,available:true}, {resource_code:"ACCESS_CALORIES",name:"Курс о калориях",entitled:false,start_open:false,all_lessons_open:false,available:true}]}}));
  await page.route("**/admin/api/users/u1", route => route.fulfill({json:{...sampleUserDetail,credential:{exists:true,password_available:true}}}));
  await page.route("**/admin/api/users/u1/credential/reveal", route => {
    revealCount += 1;
    return route.fulfill({json:{password:"SamplePassword123"}});
  });
  await page.route("**/bot-api/users/u1", route => route.fulfill(connected
    ? {json:{run_status:"active",sent:0,total:0}}
    : {status:404,json:{detail:"Telegram contact not found"}}));
  await page.route("**/bot-api/users/u1/messages", route => {
    sentText = route.request().postDataJSON().text;
    return route.fulfill(failSending ? {status:502,json:{detail:"Delivery failed"}} : {json:{status:"sent"}});
  });
  await page.goto(`http://127.0.0.1:${port}/crm?user=u1`);
  await page.locator("#prepare-account-message").waitFor();
  assert.equal(revealCount,0);
  assert.equal(await page.locator("#send-account-message").isDisabled(),true);
  changedRights = true;
  await page.locator("#prepare-account-message").click();
  await page.waitForFunction(() => document.querySelector("#telegram-message").value.includes("SamplePassword123"));
  const prepared = await page.locator("#telegram-message").inputValue();
  assert.match(prepared,/anna@example\.com/);
  assert.match(prepared,/Система рецептов.*материалы открыты сразу/);
  assert.doesNotMatch(prepared,/• Мастер-класс/);
  assert.match(prepared,/Quality Score \(DQS\)/);
  assert.doesNotMatch(prepared,/• Курс о калориях/);
  assert.equal(sentText,null);
  const edited = prepared + "\nМоя личная приписка.";
  await page.locator("#telegram-message").fill(edited);
  await page.evaluate(() => {window.copiedMessage=null;Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async text => {window.copiedMessage=text;}}});});
  await page.locator("#copy-account-message").click();
  await page.waitForFunction(() => window.copiedMessage !== null);
  assert.equal(await page.evaluate(() => window.copiedMessage),edited);
  await page.evaluate(() => {
    Object.defineProperty(navigator,"clipboard",{configurable:true,value:{writeText:async () => {throw new Error("Clipboard unavailable");}}});
    document.execCommand=() => false;
  });
  await page.locator("#copy-account-message").click();
  await page.locator("#account-message-status",{hasText:"Не удалось скопировать"}).waitFor();
  assert.equal(await page.locator("#telegram-message").inputValue(),edited);
  await page.locator("#send-account-email").click();
  await page.locator("#account-message-status",{hasText:"Письмо поставлено в очередь"}).waitFor();
  assert.equal(emailedText,edited);
  assert.equal(await page.locator("#telegram-message").inputValue(),edited);
  connected = true;
  await page.reload();
  await page.locator("#telegram-message").fill(edited);
  await page.locator("#send-account-message").click();
  await page.locator("#account-message-status",{hasText:"Delivery failed"}).waitFor();
  assert.equal(await page.locator("#telegram-message").inputValue(),edited);
  assert.equal(await page.locator("#send-account-message").isEnabled(),true);
  failSending = false;
  await page.locator("#send-account-message").click();
  await page.locator("#account-message-status",{hasText:"Сообщение отправлено"}).waitFor();
  assert.equal(sentText,edited);
  await page.close();
}

await browser.close();
await new Promise((resolve) => server.close(resolve));
console.log("admin shell e2e: ok");
