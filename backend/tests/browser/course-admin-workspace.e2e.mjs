import assert from "node:assert/strict";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = process.env.CODEX_NODE_MODULES
  ? require(path.join(process.env.CODEX_NODE_MODULES, "playwright")) : await import("playwright");
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const staticRoot = path.join(root, "backend/app/static");
const evidence = process.env.COURSE_ADMIN_EVIDENCE;
if (evidence) mkdirSync(evidence, { recursive: true });
const codes = ["masterclass-21", "calories"];
const names = {"masterclass-21":"Мастер-класс", calories:"Калорийный курс"};
const manifests = Object.fromEntries(codes.map(code => [code, JSON.parse(readFileSync(path.join(root,
  `content/${code === "calories" ? "calories" : "masterclass"}/course/course.json`), "utf8"))]));
const requests = [];
const structure = code => ({course:{name:names[code],unit_name:code === "calories" ? "этап" : "день"},active:{version:7,created_at:"2026-12-01T10:00:00Z",manifest:manifests[code]},history:[{version:6,created_at:"2026-11-01T10:00:00Z",created_by:"fixture"}]});
const material = {connected:true,title:"Как вести дневник питания",day:1,step_id:"day-01-article-02",path:"content/masterclass/editorial/materials/01-02.md",main:{sha:"a".repeat(40),content:"# Дневник питания\n\nТекст примера."},draft:null};
const pages = {"/admin/courses":"course-editors.html","/admin/courses/masterclass-21/structure":"course-structure-editor.html","/admin/courses/calories/structure":"course-structure-editor.html","/admin/courses/masterclass-21/materials/day-01-article-02/editor":"course-material-editor.html"};
const server = createServer(async (req,res) => {
  const url = new URL(req.url,"http://localhost");
  const json = data => {res.writeHead(200,{"content-type":"application/json"});res.end(JSON.stringify(data));};
  let body = "";for await (const chunk of req) body+=chunk;
  if (req.method !== "GET") requests.push({method:req.method,url:url.pathname,body:JSON.parse(body||"{}")});
  if (url.pathname === "/admin") {res.writeHead(200,{"content-type":"text/html"});return res.end("<h1>Login fixture</h1>");}
  if (url.pathname === "/admin/api/navigation") return json({modules:[]});
  if (url.pathname === "/admin/api/courses") return json({courses:codes.map(code=>({name:names[code],units:code === "calories"?3:20,unit_name:code === "calories"?"этапа":"дней",version:7,editor_url:`/admin/courses/${code}/structure`,...(code === "calories"?{materials_total:5,materials_published:4,launch_ready:false,ready:false}:{})}))});
  const courseMatch=url.pathname.match(/^\/admin\/api\/courses\/([^/]+)\/structure(?:\/versions\/6\/restore)?$/);
  if (courseMatch) return json(structure(courseMatch[1]));
  if (url.pathname.endsWith("/materials/day-01-article-02")) return json(material);
  if (url.pathname.endsWith("/preview")) return json({html:"<h2>Дневник питания</h2><p>Текст примера.</p>",diff:"Изменений нет"});
  if (url.pathname.endsWith("/history")) return json({history:[{sha:"b".repeat(40),date:"2026-11-01",message:"Прежняя редакция",author:"fixture"}]});
  if (url.pathname.endsWith("/draft")) return json({draft:true,sha:"c".repeat(40),main_sha:material.main.sha});
  let file=pages[url.pathname] || url.pathname.replace(/^\/(admin\/static|assets)\//, "");
  if (file === "brain-logo.png") file="homepage-preview/favicon-no-outline.png";
  if (url.pathname.startsWith("/course-assets/")) {res.writeHead(200,{"content-type":url.pathname.endsWith(".css")?"text/css":"application/javascript"});return res.end("");}
  try {const data=readFileSync(path.join(staticRoot,file));const type={".html":"text/html; charset=utf-8",".css":"text/css",".js":"application/javascript",".png":"image/png",".woff2":"font/woff2",".svg":"image/svg+xml"}[path.extname(file)]||"application/octet-stream";res.writeHead(200,{"content-type":type});res.end(data);}
  catch {res.writeHead(404);res.end();}
});
await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
const browser=await chromium.launch({headless:true,...(process.env.COURSE_ADMIN_CHROME?{executablePath:process.env.COURSE_ADMIN_CHROME}:{})});
const base=`http://127.0.0.1:${server.address().port}`;
const query="?user=fixture-id&from=course";
async function shell(page) {
  await page.locator("[data-admin-header] .admin-workspaces").waitFor();
  assert.equal(await page.locator(".admin-sidebar").count(),0);
  assert.equal(await page.locator("[data-admin-header]").count(),1);
  await page.locator(".admin-workspaces summary").click();
  const crm = page.getByRole("link",{name:"CRM",exact:true});
  await crm.waitFor();
  assert.equal(await page.getByRole("link",{name:"Личный кабинет"}).getAttribute("href"),"/lk");
  assert(await page.getByRole("button",{name:"Выйти"}).isVisible());
  assert.equal(new URL(await crm.getAttribute("href"),page.url()).searchParams.get("user"),"fixture-id");
  assert.equal(new URL(await page.locator("[data-admin-brand]").getAttribute("href"),page.url()).searchParams.get("user"),"fixture-id");
  if(evidence && [360,1440].includes(page.viewportSize().width)) await page.screenshot({path:path.join(evidence,`menu-${page.viewportSize().width}.png`)});
  await page.keyboard.press("Escape");
  assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),`horizontal overflow at ${page.url()}`);
}
try {
  for (const width of [360,430,720,721,760,761,768,900,901,1440]) {
    const page=await browser.newPage({viewport:{width,height:900}});
    page.on("dialog",dialog=>dialog.accept());
    const errors=[];page.on("pageerror",error=>errors.push(error.message));
    await page.goto(base+"/admin/courses"+query);await page.locator(".course-card").last().waitFor();await shell(page);
    assert.match(await page.locator("#course-list").innerText(),/опубликовано 4 из 5/);
    if(evidence)await page.screenshot({path:path.join(evidence,`list-${width}.png`)});
    for (const code of codes) {
      await page.locator(`a[href*="/admin/courses/${code}/structure"]`).click();
      await page.locator("#days .day").first().waitFor();await shell(page);
      assert.equal(new URL(page.url()).search,query);
      assert.equal(await page.locator("#launch-control").isVisible(),code==="calories");
      assert.equal(await page.locator("#save").isDisabled(),true);
      if(evidence) {
        await page.screenshot({path:path.join(evidence,`${code}-${width}.png`)});
        if ([360,430,768,1440].includes(width)) {
          await page.locator(".material").first().scrollIntoViewIfNeeded();
          await page.screenshot({path:path.join(evidence,`${code}-material-${width}.png`)});
          await page.locator(".history summary").click();
          await page.locator(".history").scrollIntoViewIfNeeded();
          await page.screenshot({path:path.join(evidence,`${code}-history-${width}.png`)});
          await page.locator(".history summary").click();
        }
      }
      if (width===360||width===1440) {
        await page.locator('[data-day-field="0"][data-field="title"]').fill("Проверка изменения");
        assert.equal(await page.locator("#save").isEnabled(),true);
        await page.locator("#save").click();await page.locator("#save:disabled").waitFor();
        assert.equal(requests.at(-1).body.expected_version,7);
        await page.locator(".history summary").click();
        await Promise.all([page.waitForResponse(r=>r.url().endsWith("/versions/6/restore")), page.locator("[data-restore='6']").click()]);
        assert(requests.some(r=>r.url===`/admin/api/courses/${code}/structure/versions/6/restore`));
      }
      if (code==="masterclass-21") {
        await page.locator(".material-editor-link").click();await page.locator("#article h2").waitFor();await shell(page);
        assert.equal(new URL(page.url()).search,query);assert.match(page.url(),/day-01-article-02\/editor/);
        if(evidence) {
          await page.screenshot({path:path.join(evidence,`material-${width}.png`)});
          if ([360,430,768,1440].includes(width)) {
            await page.locator(".tabs").scrollIntoViewIfNeeded();
            await page.getByRole("tab",{name:"Что изменилось"}).click();
            await page.screenshot({path:path.join(evidence,`material-diff-${width}.png`)});
            await page.getByRole("tab",{name:"Как на сайте"}).click();
          }
        }
        if(width===360||width===1440){await page.locator("#source").fill("# Проверка\n\nНовый текст");await page.locator("#save-draft").click();await page.locator("#publish:enabled").waitFor();assert(requests.some(r=>r.url.endsWith("/draft")&&r.body.expected_main_sha===material.main.sha));}
        await page.locator("[data-course-return]").click();await page.locator("#days .day").first().waitFor();assert.equal(new URL(page.url()).search,query);
      }
      await page.locator("[data-course-return]").click();await page.locator(".course-card").last().waitFor();
    }
    assert.deepEqual(errors,[]);await page.close();console.log(`PASS ${width}px`);
  }
  for (const route of Object.keys(pages)) {
    const page=await browser.newPage({viewport:{width:430,height:900}});
    await page.route("**/admin/api/**", async interception=>{
      if(interception.request().url().endsWith("/navigation")) return interception.continue();
      await interception.fulfill({status:401,json:{detail:"admin authentication required"}});
    });
    await page.goto(base+route+query);
    await page.waitForURL(url=>url.pathname==="/admin"&&url.searchParams.get("next")===route+query);
    await page.close();
  }
  console.log("PASS expired-session return for all four routes");
} finally {await browser.close();await new Promise(resolve=>server.close(resolve));}
