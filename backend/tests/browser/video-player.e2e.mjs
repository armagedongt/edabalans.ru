import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE_URL || 'playwright')
const staticRoot = new URL('../../app/static/', import.meta.url)
const standard = await readFile(new URL('video-player-development/player-standard-with-contents.html', staticRoot), 'utf8')
const publicPlayer = await readFile(new URL('homepage-preview/vsl-player.html', staticRoot), 'utf8')
const coordinator = await readFile(new URL('homepage-preview/media-coordinator.js', staticRoot), 'utf8')
const homepage = await readFile(new URL('homepage-preview/release-candidate.html', staticRoot), 'utf8')
const layout = await readFile(new URL('homepage-preview/homepage-layout.js', staticRoot), 'utf8')
const gallery = layout.slice(layout.indexOf('function gallery('), layout.indexOf('function photo('))
const floatingStyles = homepage.slice(homepage.indexOf('.floating-vsl-slot{'), homepage.indexOf('@keyframes floating-vsl-enter'))
const floatingController = [...homepage.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .find(([, source]) => source.includes("querySelector('[data-floating-vsl]')"))[1]
const origin = 'https://player.test'
const trustedParent = 'https://xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai'
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_EXECUTABLE_PATH || undefined })
let checks = 0

// Network/media decoding are outside these player-control integration tests.
// The DOM, inline player scripts, listeners, focus and postMessage are real.
async function fixture(storage = 'normal', hasTouch = false) {
  const page = await browser.newPage({ viewport: { width: 430, height: 800 }, hasTouch })
  const errors = []
  const payloads = []
  page.on('pageerror', error => errors.push(error.message))
  await page.addInitScript(({ storage }) => {
    const states = new WeakMap()
    function state(media) {
      if (!states.has(media)) states.set(media, { time: 0, paused: true, ended: false })
      return states.get(media)
    }
    Object.defineProperties(HTMLMediaElement.prototype, {
      paused: { get() { return state(this).paused } },
      ended: { get() { return state(this).ended } },
      readyState: { get() { return this.getAttribute('src') ? 4 : 0 } },
      duration: { get() { return this.getAttribute('src') ? (this.getAttribute('src').includes('vsl-preview-') || this.getAttribute('src').includes('anya-preview-') ? 8 : 100) : NaN } },
      currentTime: {
        get() { return state(this).time },
        set(value) { state(this).time = value; state(this).ended = false; queueMicrotask(() => this.dispatchEvent(new Event('seeked'))) }
      }
    })
    HTMLMediaElement.prototype.play = function () {
      state(this).paused = false
      state(this).ended = false
      this.dispatchEvent(new Event('play'))
      if (location.search.includes('managed=1')) this.dispatchEvent(new Event('playing'))
      return Promise.resolve()
    }
    HTMLMediaElement.prototype.pause = function () {
      state(this).paused = true
      this.dispatchEvent(new Event('pause'))
    }
    HTMLMediaElement.prototype.load = function () { state(this).time = 0; state(this).paused = true }
    if (storage === 'ios-volume') {
      Object.defineProperty(HTMLMediaElement.prototype, 'volume', { get() { return 1 }, set() {} })
    }
    window.finishMedia = media => {
      state(media).ended = true
      state(media).paused = true
      media.dispatchEvent(new Event('ended'))
    }
    if (storage === 'read-blocked') Storage.prototype.getItem = () => { throw new DOMException('Storage disabled', 'SecurityError') }
    if (storage === 'write-blocked') Storage.prototype.setItem = () => { throw new DOMException('Quota exceeded', 'QuotaExceededError') }
    if (storage === 'corrupt') localStorage.setItem('mvp_analytics_v1:viewer_id', 'not-a-uuid')
  }, { storage })
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === trustedParent && url.pathname === '/parent') {
      return route.fulfill({ contentType: 'text/html; charset=utf-8', body: `<script>window.received=[];addEventListener('message',e=>received.push({origin:e.origin,data:e.data}))</script><iframe src="${origin}/public?context=homepage-vsl&parent_origin=${encodeURIComponent(trustedParent)}" allow="autoplay"></iframe>` })
    }
    if (url.origin !== origin) return route.abort()
    if (url.pathname === '/api/public/video-analytics') {
      payloads.push(route.request().postDataJSON())
      return route.fulfill({ json: { ok: true } })
    }
    let html
    if (url.pathname === '/standard') html = standard
    else if (url.pathname === '/public') html = publicPlayer
    else if (url.pathname === '/floating') html = `
      <style>${floatingStyles}</style>
      <div class="desktop-header" style="height:52px"></div>
      <div style="height:400px"><aside class="floating-vsl" data-floating-vsl><button class="floating-vsl__close" data-floating-vsl-close>×</button>
        <iframe src="/public?preview=1" allow="autoplay"></iframe>
      </aside></div>
      <section class="edb-product-overlay" aria-hidden="true"></section>
      <div class="method-overlay" hidden></div>
      <div style="height:2000px"></div>
      <script>window.addEventListener('load', () => { ${floatingController} })</script>`
    else if (url.pathname === '/handoff') html = `
      <style>${floatingStyles} .floating-vsl iframe{width:100%;height:100%;border:0}</style><div class="desktop-header" style="height:52px"></div>
      <div style="height:400px"><aside class="floating-vsl" data-floating-vsl>
        <button data-floating-vsl-close>×</button><iframe data-media-player src="/public?preview=1"></iframe>
      </aside></div>
      <div style="height:1300px"></div>
      <div class="anya-gallery"><div class="anya-story__player-shell" style="height:500px">
        <aside class="floating-vsl" data-floating-review><button data-floating-vsl-close>×</button>
          <iframe data-media-player data-media-context="anya-review" src="/public?context=anya-review&managed=1&preview=1"></iframe>
        </aside>
      </div></div><div style="height:1400px"></div>
      <audio id="voice"></audio>
      <script>${coordinator}</script>
      <script>window.addEventListener('load', () => { ${floatingController} })</script>`
    else if (url.pathname === '/gallery') html = `
      <div id="review"><iframe data-media-player src="/public?preview=1&context=anya-review"></iframe></div>
      <div id="photo"></div>
      <script>${gallery}
        const review = document.getElementById('review')
        gallery(review, [review, document.getElementById('photo')])
      </script>`
    else if (url.pathname === '/peer') html = '<script>window.commands=[];addEventListener("message",e=>commands.push(e.data))</script>'
    else if (url.pathname === '/coordinator') html = `<video id="circle" muted></video><audio id="voice"></audio><iframe data-media-player src="${origin}/peer"></iframe><iframe data-media-player src="${origin}/peer"></iframe><script>${coordinator}</script>`
    else return route.fulfill({ status: 404, body: '' })
    return route.fulfill({ contentType: 'text/html; charset=utf-8', body: html })
  })
  return { page, payloads, errors, async close() { assert.deepEqual(errors, []); await page.close(); checks++ } }
}

try {
  const lesson = await fixture()
  const title = '<img src=x onerror="window.chapterInjected=true"> & "test"'
  const query = new URLSearchParams({ src: 'https://media.test/lesson.mp4', poster: 'https://media.test/poster.jpg', chapters: JSON.stringify([['00:00', title], ['00:42', 'Практика']]) })
  await lesson.page.goto(`${origin}/standard?${query}`)
  assert.equal(await lesson.page.locator('.mvp__chapter-title').first().textContent(), title)
  assert.equal(await lesson.page.locator('.mvp__chapters img').count(), 0)
  assert.equal(await lesson.page.evaluate(() => window.chapterInjected), undefined)
  assert.equal(await lesson.page.locator('video').evaluate(video => video.paused), true)
  assert.equal(await lesson.page.locator('video').getAttribute('poster'), 'https://media.test/poster.jpg')
  assert.equal(await lesson.page.locator('.mvp__drawer').evaluate(drawer => drawer.inert), true)
  await lesson.page.getByRole('button', { name: 'Содержание' }).click()
  assert.equal(await lesson.page.getByRole('button', { name: 'Содержание' }).getAttribute('aria-expanded'), 'true')
  assert.equal(await lesson.page.locator('.mvp__close').evaluate(button => document.activeElement === button), true)
  await lesson.page.getByRole('button', { name: '0:42 Практика' }).click()
  assert.equal(await lesson.page.locator('video').evaluate(video => video.currentTime), 42)
  assert.equal(await lesson.page.locator('.mvp__drawer').evaluate(drawer => drawer.inert), true)
  assert.equal(await lesson.page.locator('.mvp__contents-btn').evaluate(button => document.activeElement === button), true)
  await lesson.page.getByRole('button', { name: 'Содержание' }).click()
  await lesson.page.keyboard.press('Escape')
  assert.equal(await lesson.page.getByRole('button', { name: 'Содержание' }).getAttribute('aria-expanded'), 'false')
  assert.equal(await lesson.page.locator('.mvp__contents-btn').evaluate(button => document.activeElement === button), true)
  for (const rate of [1.25, 1.5, 1.75, 2, 1]) {
    await lesson.page.getByRole('button', { name: 'Скорость', exact: true }).click()
    await lesson.page.getByRole('button', { name: `x ${rate}`, exact: true }).last().click()
    assert.equal(await lesson.page.locator('video').evaluate(video => video.playbackRate), rate)
  }
  assert.deepEqual(lesson.payloads, [])
  await lesson.close()

  const empty = await fixture()
  await empty.page.goto(`${origin}/standard?src=https://media.test/lesson.mp4`)
  assert.equal(await empty.page.locator('.mvp__contents-btn').isVisible(), false)
  await empty.close()

  for (const context of ['unknown', 'toString']) {
    const bad = await fixture()
    await bad.page.goto(`${origin}/public?context=${context}`)
    assert.equal(await bad.page.getByRole('alert').textContent(), 'Неизвестный профиль видео')
    assert.equal(await bad.page.locator('video[src]').count(), 0)
    assert.deepEqual(bad.payloads, [])
    await bad.close()
  }

  for (const storage of ['read-blocked', 'write-blocked', 'corrupt']) {
    const playback = await fixture(storage)
    await playback.page.goto(`${origin}/public?context=homepage-vsl`)
    assert.equal(await playback.page.locator('video').count(), 1)
    assert.match(await playback.page.locator('video').getAttribute('src'), /vsl-preview-/)
    assert.deepEqual(playback.payloads, [])
    const engagedResponse = playback.page.waitForResponse(response => response.url().endsWith('/api/public/video-analytics'))
    await playback.page.getByRole('button', { name: 'Включить звук' }).click()
    await playback.page.waitForFunction(() => !document.querySelector('.mvp__video--preview').muted)
    await engagedResponse
    assert.equal(playback.payloads[0].event, 'video_engaged')
    assert.match(playback.payloads[0].viewer_id, /^[0-9a-f-]{36}$/i)
    assert.match(playback.payloads[0].session_id, /^[0-9a-f-]{36}$/i)
    assert.equal(playback.payloads[0].page_path, '/public')
    const session = playback.payloads[0].session_id
    assert.match(await playback.page.locator('video').getAttribute('src'), /vsl-full-/)
    assert.equal(await playback.page.locator('video').evaluate(video => video.currentTime), 0)
    const exitResponse = playback.page.waitForResponse(response => response.request().postDataJSON()?.event === 'video_exit')
    await playback.page.evaluate(() => dispatchEvent(new Event('pagehide')))
    await exitResponse
    assert.equal(playback.payloads.length, 2)
    assert.ok(playback.payloads.every(payload => payload.session_id === session && payload.viewer_id === playback.payloads[0].viewer_id))
    await playback.close()
  }

  // The media stub is already playing when the page controller is attached.
  // The only way to discover it is the real query-playback / preview-active handshake.
  for (const selector of ['.method-overlay', '.edb-product-overlay', '[data-floating-vsl-close]']) {
    const dock = await fixture()
    await dock.page.goto(`${origin}/floating`)
    await dock.page.evaluate(() => scrollTo(0, 550))
    await dock.page.locator('[data-floating-vsl].is-visible').waitFor({timeout:3000})
    const frame = dock.page.frameLocator('iframe')
    await frame.locator('.mvp--floating').waitFor()
    assert.equal(await frame.locator('video').evaluate(v => v.paused), false)
    if (selector === '[data-floating-vsl-close]') {
      await dock.page.locator(selector).click({ timeout: 3000 })
    } else await dock.page.locator(selector).evaluate(node => {
      if (node.hidden) node.hidden = false
      else node.classList.add('is-open')
    })
    await dock.page.locator('[data-floating-vsl].is-visible').waitFor({state:'detached', timeout:3000})
    assert.equal(await frame.locator('video').evaluate(v => v.paused && !v.autoplay), true)
    for (const top of [0, 600]) {
      await dock.page.evaluate(y => new Promise(resolve => {
        addEventListener('scroll', () => requestAnimationFrame(() => resolve()), {once: true})
        scrollTo(0, y)
      }), top)
    }
    assert.equal(await dock.page.locator('[data-floating-vsl].is-visible').count(), 0)
    assert.deepEqual(dock.payloads, [])
    await dock.close()
  }

  const handoff = await fixture()
  await handoff.page.goto(`${origin}/handoff`)
  const pair = handoff.page.frames().filter(frame => frame.url().includes('/public?'))
  assert.equal(pair.length, 2)
  const playingOnly = async index => {
    await handoff.page.waitForFunction(expected => [...document.querySelectorAll('iframe')].every((frame, i) =>
      frame.contentDocument.querySelector('video').paused === (i !== expected)), index, {timeout:3000})
  }
  await handoff.page.evaluate(() => scrollTo(0, 550))
  await handoff.page.locator('[data-floating-vsl].is-visible').waitFor({timeout:3000})
  await playingOnly(0)
  await handoff.page.evaluate(() => scrollTo(0, 1450))
  await playingOnly(1)
  await handoff.page.evaluate(() => scrollTo(0, 2350))
  await handoff.page.locator('[data-floating-review].is-visible').waitFor({timeout:3000})
  await playingOnly(1)
  assert.equal(handoff.payloads.length, 0)
  await handoff.page.evaluate(() => scrollTo(0, 550))
  await playingOnly(0)
  await pair[0].locator('.mvp--floating .mvp__sound-card').waitFor({state:'visible', timeout:3000})
  assert.equal(await pair[0].locator('.mvp__sound-text').isVisible(), false)
  await pair[0].locator('.mvp__sound-card').click()
  await pair[0].waitForFunction(() => !document.querySelector('video').muted)
  await handoff.page.evaluate(() => scrollTo(0, 550))
  await handoff.page.locator('[data-floating-vsl].is-visible').waitFor({timeout:3000})
  await pair[0].locator('.mvp--floating').waitFor({timeout:3000})
  // Pausing in the corner must keep the controls available. Pausing inline
  // must not create a new mini-player on the next scroll.
  await pair[0].evaluate(() => document.querySelector('video').pause())
  await playingOnly(-1)
  await handoff.page.evaluate(() => scrollTo(0, 600))
  await pair[0].waitForFunction(() => document.querySelector('.mvp--floating'), null, {timeout:3000})
  await handoff.page.evaluate(() => scrollTo(0, 0))
  await pair[0].waitForFunction(() => !document.querySelector('.mvp--floating'), null, {timeout:3000})
  await handoff.page.evaluate(() => scrollTo(0, 550))
  await handoff.page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  assert.equal(await handoff.page.locator('[data-floating-vsl].is-visible').count(), 0)
  await pair[0].evaluate(() => document.querySelector('video').play())
  await playingOnly(0)
  await handoff.page.evaluate(() => scrollTo(0, 2350))
  await playingOnly(1)
  await handoff.page.evaluate(() => scrollTo(0, 550))
  await playingOnly(-1)
  await pair[0].waitForFunction(() => !document.querySelector('.mvp--floating'))
  await handoff.page.evaluate(() => document.querySelector('audio').play())
  await pair[1].evaluate(() => {
    window.starts = 0
    document.querySelector('video').addEventListener('play', () => window.starts++)
  })
  await handoff.page.evaluate(() => new Promise(resolve => {
    addEventListener('scroll', () => {
      const review = document.querySelector('[data-floating-review] iframe').contentWindow
      review.addEventListener('message', e => { if (e.data === 'checked') resolve() })
      review.postMessage('checked', location.origin)
    }, {once:true})
    scrollTo(0, 2350)
  }))
  assert.equal(await pair[1].evaluate(() => window.starts), 0)
  assert.equal(await handoff.page.locator('audio').evaluate(audio => audio.paused), false)
  await playingOnly(-1)
  await handoff.page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value:true, configurable:true })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  assert.equal(await handoff.page.locator('audio').evaluate(audio => audio.paused), true)
  await playingOnly(-1)
  await handoff.close()

  // A mouse in a narrow window must still pause in one click.
  const mouse = await fixture()
  await mouse.page.goto(`${origin}/public?preview=1`)
  await mouse.page.locator('.mvp__sound-card').click()
  await mouse.page.evaluate(() => window.postMessage({
    type:'edabalans:set-player-presentation', floating:true
  }, location.origin))
  await mouse.page.locator('.mvp--floating.mvp--controls-hidden').waitFor({timeout:3000})
  const mouseVideo = mouse.page.locator('video')
  await mouseVideo.hover({position:{x:50,y:90}})
  const pause = mouse.page.locator('.mvp__big-play')
  await pause.waitFor({state:'visible', timeout:2000})
  assert.equal(await pause.getAttribute('aria-label'), 'Пауза')
  await pause.click({timeout:3000})
  assert.equal(await mouseVideo.evaluate(v=>v.paused), true)
  await mouse.close()

  const preview = await fixture('normal', true)
  await preview.page.goto(`${origin}/public?preview=1`)
  const hero = preview.page.locator('video')
  const advance = time => hero.evaluate((video, position) => {
    video.currentTime = position
    video.dispatchEvent(new Event('timeupdate'))
  }, time)
  const float = async floating => {
    await preview.page.evaluate(value => window.postMessage({
      type: 'edabalans:set-player-presentation', floating: value
    }, location.origin), floating)
    await preview.page.waitForFunction(value =>
      document.querySelector('.mvp').classList.contains('mvp--floating') === value, floating)
  }
  const previewCard = preview.page.locator('.mvp__sound-card')
  assert.equal(await previewCard.isVisible(), true)
  assert.equal(await preview.page.locator('.mvp__big-play').isVisible(), false)
  assert.equal(await hero.getAttribute('poster'), 'vsl-poster.webp')
  assert.match(await hero.getAttribute('src'), /vsl-preview-/)
  assert.equal(await hero.evaluate(video => video.muted && video.loop && !video.paused), true)
  await advance(3)
  await float(true)
  assert.equal(await previewCard.isVisible(), true)
  await float(false)
  assert.equal(await previewCard.isVisible(), true)
  await float(true)
  assert.equal(await preview.page.locator('.mvp__mini-track').isVisible(), false)
  assert.equal(await preview.page.locator('.mvp__play').isVisible(), false)
  assert.deepEqual(preview.payloads, [], 'Autoplay is not a view')
  await previewCard.click()
  await preview.page.waitForFunction(() => document.querySelector('.mvp__play').ariaLabel === 'Пауза')
  assert.equal(await preview.page.locator('.mvp__mini-track').isVisible(), true)
  assert.equal(await hero.evaluate(video => video.volume), 1)
  assert.match(await hero.getAttribute('src'), /vsl-full-521d85c5bbeb\.mp4$/)
  await preview.page.locator('.mvp__volume').evaluate(input => {
    input.value = '0.37'
    input.dispatchEvent(new Event('input'))
  })
  assert.equal(await hero.evaluate(video => video.currentTime), 0)
  assert.match(await hero.getAttribute('src'), /vsl-full-/)
  await advance(0.75)
  await hero.evaluate(video => {
    video.currentTime = 1
    video.dispatchEvent(new Event('webkitbeginfullscreen'))
  })
  await advance(1.5)
  await hero.evaluate(video => {
    video.currentTime = 2
    video.dispatchEvent(new Event('webkitendfullscreen'))
  })
  await hero.tap({position:{x:60,y:120}})
  await preview.page.evaluate(() => {
    window.fullscreenReady = new Promise(resolve =>
      document.addEventListener('fullscreenchange', () => resolve(Boolean(document.fullscreenElement)), {once:true}))
  })
  const rateButton = preview.page.locator('.mvp__speed-inline')
  assert.equal(await rateButton.isVisible(), false, 'Miniature stays compact')
  await preview.page.locator('.mvp__fullscreen').click({timeout:3000})
  assert.equal(await preview.page.evaluate(() => window.fullscreenReady), true)
  assert(await rateButton.isVisible(), 'Fullscreen from a miniature has speed controls')
  await rateButton.click({timeout:3000})
  await preview.page.locator('[data-speed="1.5"]').click({timeout:3000})
  assert.equal(await hero.evaluate(video => video.playbackRate), 1.5)
  await advance(2.25)
  await preview.page.evaluate(() => document.exitFullscreen())
  assert.equal(await rateButton.isVisible(), false)
  assert.equal(await hero.evaluate(video => video.volume), 0.37)
  assert.equal(await hero.evaluate(video => video.playbackRate), 1.5)
  await preview.page.waitForFunction(() => document.querySelector('.mvp').classList.contains('mvp--controls-hidden'))
  await float(false)
  await advance(2.5)
  await float(true)
  await advance(3)
  await preview.page.evaluate(() => {
    const video = document.querySelector('video')
    const visibility = hidden => {
      Object.defineProperty(document, 'hidden', { value: hidden, configurable: true })
      document.dispatchEvent(new Event('visibilitychange'))
    }
    video.currentTime = 3.125
    visibility(true)
    video.currentTime = 3.5
    video.dispatchEvent(new Event('timeupdate'))
    video.currentTime = 4.125
    visibility(false)
  })
  await advance(4.5)
  // The visual scale is shared. The media clock and event times below stay real.
  const scales = await preview.page.evaluate(() => ({
    inline: document.querySelector('.mvp__progress .mvp__progress-fill').style.width,
    mini: document.querySelector('.mvp__mini-track .mvp__progress-fill').style.width,
  }))
  assert.equal(scales.mini, scales.inline)
  assert.ok(Math.abs(parseFloat(scales.mini) - 5.77208) < 0.0001)
  assert.equal(await hero.evaluate(video => video.currentTime), 4.5)
  await hero.tap({position:{x:60,y:120}})
  assert.equal(await hero.evaluate(video => video.paused), false)
  const lastProgress = preview.page.waitForResponse(response => {
    if (!response.url().endsWith('/api/public/video-analytics')) return false
    const body = response.request().postDataJSON()
    return body.mini_ms === 2000 && body.inline_ms === 1500
  }, {timeout: 3000})
  await preview.page.locator('.mvp__big-play').tap()
  assert.equal(await hero.evaluate(video => video.paused), true)
  await lastProgress
  assert.equal(preview.payloads.at(-1).inline_ms, 1500)
  assert.equal(preview.payloads.at(-1).mini_ms, 2000)
  assert.equal(preview.payloads.filter(body => body.event === 'video_engaged').length, 1)
  assert.equal(new Set(preview.payloads.map(body => body.session_id)).size, 1)
  // A paused timeupdate precedes the final pause event in Chromium.
  await preview.page.locator('.mvp__play').click()
  const pausedProgress = preview.page.waitForResponse(response =>
    response.url().endsWith('/api/public/video-analytics') &&
    response.request().postDataJSON().mini_ms === 2200, {timeout:3000})
  await hero.evaluate(video => {
    video.currentTime = 4.7
    video.addEventListener('pause', () => video.dispatchEvent(new Event('timeupdate')), {once:true, capture:true})
    video.pause()
  })
  await pausedProgress
  const pausedSeek = preview.page.waitForResponse(response =>
    response.url().endsWith('/api/public/video-analytics') &&
    response.request().postDataJSON().event === 'video_exit', {timeout:3000})
  await hero.evaluate(video => {
    video.currentTime = 6
    video.dispatchEvent(new Event('seeking'))
    video.dispatchEvent(new Event('timeupdate'))
    video.dispatchEvent(new Event('seeked'))
    dispatchEvent(new Event('pagehide'))
  })
  await pausedSeek
  assert.equal(preview.payloads.at(-1).mini_ms, 2200)
  assert.deepEqual(preview.payloads.at(-1).watched_buckets_5s, [0])
  await preview.page.locator('.mvp__play').click()
  const endResponse = preview.page.waitForResponse(response =>
    response.url().endsWith('/api/public/video-analytics') &&
    response.request().postDataJSON().event === 'video_exit', {timeout:3000})
  await hero.evaluate(video => {
    Object.defineProperty(document, 'hidden', { value:true, configurable:true })
    document.dispatchEvent(new Event('visibilitychange'))
    video.currentTime = 96
    video.dispatchEvent(new Event('timeupdate'))
    Object.defineProperty(document, 'hidden', { value:false, configurable:true })
    document.dispatchEvent(new Event('visibilitychange'))
    video.currentTime = 96.1
    video.dispatchEvent(new Event('timeupdate'))
    dispatchEvent(new Event('pagehide'))
  })
  await endResponse
  assert.equal(preview.payloads.some(p => p.event === 'video_complete'), false)
  assert.equal(preview.payloads.at(-1).mini_ms, 2300)
  await preview.close()

  const signal = await fixture()
  await signal.page.goto(`${origin}/public?preview=1`)
  const feedback = signal.page.locator('.mvp__feedback')
  const center = signal.page.locator('.mvp__big-play')
  assert.equal(await feedback.evaluate(el => el.getAnimations().length), 0, 'Silent preview')
  for (const mini of [false, true]) {
    if (mini) {
      await signal.page.evaluate(() => window.postMessage({
        type: 'edabalans:set-player-presentation', floating: true
      }, location.origin))
      await signal.page.locator('.mvp--floating').waitFor()
    }
    const actions = await signal.page.evaluate(async () => {
      const video = document.querySelector('video')
      const center = document.querySelector('.mvp__big-play')
      const feedback = document.querySelector('.mvp__feedback')
      const sample = () => {
        const active = [feedback, center].flatMap(el => el.getAnimations().filter(a => !('transitionProperty' in a)))
        return {
          count: active.length,
          target: active[0]?.effect.target === center ? 'button' : 'flash',
          moves: active.some(a => a.effect.getKeyframes().some(k => k.transform)),
          label: center.getAttribute('aria-label')
        }
      }
      const soundCard = document.querySelector('.mvp__sound-card')
      const start = soundCard.hidden ? center : soundCard
      start.click()
      await Promise.resolve()
      const playing = sample()
      video.dispatchEvent(new Event('waiting'))
      const buffering = sample().count
      // Deliver pause after the tap, as a browser would.
      video.addEventListener('pause', e => e.stopImmediatePropagation(), {capture:true, once:true})
      video.click()
      await Promise.resolve()
      video.dispatchEvent(new Event('pause'))
      const paused = sample()
      center.click()
      await Promise.resolve()
      return { playing, buffering, paused, resumed: sample() }
    })
    const playSignal = { count: 1, target: mini ? 'button' : 'flash', moves: false, label: mini ? 'Пауза' : 'Воспроизвести' }
    assert.deepEqual(actions, {
      playing: playSignal, buffering: 0,
      paused: { count: 1, target: 'button', moves: false, label: 'Воспроизвести' }, resumed: playSignal
    }, mini ? 'Mini feedback' : 'Inline feedback')
    await signal.page.evaluate(() => Promise.all(document.getAnimations().filter(a =>
      a.effect.target.matches('.mvp__feedback,.mvp__big-play')).map(a => a.finished)))
    assert.equal(await feedback.evaluate(el => getComputedStyle(el).opacity), '0')
    await signal.page.emulateMedia({ reducedMotion: 'reduce' })
    await signal.page.locator('.mvp__play').click()
    assert.equal(await feedback.evaluate(el => el.getAnimations().length), 0)
    assert.equal(await center.isVisible(), true)
    await signal.page.emulateMedia({ reducedMotion: 'no-preference' })
    await center.hover()
    const style = await center.evaluate(el => {
      const css = getComputedStyle(el)
      const glyph = getComputedStyle(el, '::before')
      return [new DOMMatrix(css.transform).a, css.borderTopWidth, glyph.content !== 'none', glyph.display !== 'none']
    })
    assert.deepEqual(style, [1, '0px', true, true])
  }
  await signal.close()

  const manual = await fixture()
  await manual.page.goto(`${origin}/public?context=homepage-vsl&manual=1`)
  const play = manual.page.locator('.mvp__play')
  const clip = manual.page.locator('video')
  assert.equal(await clip.getAttribute('src'), null)
  await manual.page.evaluate(() => {
    const video = document.querySelector('video')
    const play = video.play.bind(video)
    video.play = () => {
      video.play = play
      return Promise.reject(new DOMException('Blocked', 'NotAllowedError'))
    }
  })
  await play.click()
  await manual.page.locator('.mvp__retry').waitFor()
  assert.deepEqual(manual.payloads, [])
  await manual.page.locator('.mvp__retry').click()
  await manual.page.waitForFunction(() => document.querySelector('.mvp__play').ariaLabel === 'Пауза')
  assert.equal(await play.getAttribute('aria-label'), 'Пауза')
  assert.equal(await manual.page.locator('.mvp__controls').evaluate(n => getComputedStyle(n).opacity), '1')
  await play.click()
  assert.equal(await clip.evaluate(video => video.paused), true)
  assert.equal(await play.getAttribute('aria-label'), 'Воспроизвести')
  await play.click()
  assert.equal(await clip.evaluate(video => video.paused), false)
  assert.equal(manual.payloads.filter(p => p.event === 'video_engaged').length, 1)
  await manual.close()

  const interrupted = await fixture()
  await interrupted.page.goto(`${origin}/public?preview=1`)
  const failedVideo = interrupted.page.locator('video')
  await failedVideo.evaluate(video => {
    video.currentTime = 5
    video.dispatchEvent(new Event('timeupdate'))
    const play = video.play.bind(video)
    video.play = () => {
      video.play = play
      return Promise.reject(new DOMException('Load failed', 'NotSupportedError'))
    }
  })
  await interrupted.page.locator('.mvp__sound-card').click()
  await interrupted.page.locator('.mvp__retry').click()
  await failedVideo.evaluate(video => video.dispatchEvent(new Event('loadedmetadata')))
  assert.equal(await failedVideo.evaluate(video => video.currentTime), 0)
  await interrupted.close()

  // The review starts as a silent loop, accepts presentation and pause commands,
  // and counts only the visitor's explicit playback of the full review.
  const anya = await fixture()
  await anya.page.goto(`${origin}/gallery`)
  const review = anya.page.frames().find(frame => frame.url().includes('anya-review'))
  const reviewVideo = review.locator('video')
  await review.waitForFunction(() => {
    const video = document.querySelector('video')
    return video.muted && video.loop && !video.paused
  })
  assert.match(await reviewVideo.getAttribute('src'), /anya-preview-/)
  await review.evaluate(() => window.addEventListener('message', event => {
    if (event.data?.type === 'edabalans:set-player-presentation') window.presentationReceived = true
  }))
  await anya.page.evaluate(() => {
    const frame = document.querySelector('iframe').contentWindow
    frame.postMessage({type:'edabalans:pause-player'}, location.origin)
    frame.postMessage({type:'edabalans:set-player-presentation', floating:true}, location.origin)
  })
  // Both parent commands have to arrive before we inspect the silent preview.
  await review.waitForFunction(() => window.presentationReceived)
  assert.equal(await reviewVideo.evaluate(v => v.paused), true)
  assert.equal(await review.locator('.mvp--floating').count(), 1)
  await anya.page.evaluate(() => {
    const frame = document.querySelector('iframe').contentWindow
    frame.postMessage({type:'edabalans:set-player-presentation', floating:false}, location.origin)
    frame.postMessage({type:'edabalans:resume-preview'}, location.origin)
  })
  await review.waitForFunction(() => !document.querySelector('video').paused)
  assert.equal(anya.payloads.length, 0)
  const reviewEvent = anya.page.waitForResponse(r => r.url().endsWith('/api/public/video-analytics'))
  await review.locator('.mvp__sound-card').click()
  await reviewEvent
  assert.match(await reviewVideo.getAttribute('src'), /anya-full-/)
  assert.equal(anya.payloads[0].video_id, 'homepage-anya-review-2026-09-01')
  assert.equal(anya.payloads[0].event, 'video_engaged')
  assert.equal(await reviewVideo.evaluate(v => v.volume), 0.5)
  assert.equal(await reviewVideo.evaluate(v => v.paused), false)
  await reviewVideo.evaluate(v => { v.currentTime = 1.25; v.dispatchEvent(new Event('timeupdate')) })
  await anya.page.evaluate(() => document.querySelector('iframe').contentWindow.postMessage(
    {type:'edabalans:set-player-presentation', floating:true}, location.origin))
  await review.locator('.mvp--floating').waitFor({state:'attached', timeout:3000})
  await reviewVideo.evaluate(v => { v.currentTime = 2; v.dispatchEvent(new Event('timeupdate')) })
  const reviewPaused = anya.page.waitForResponse(r => r.url().endsWith('/api/public/video-analytics') &&
    r.request().postDataJSON().mini_ms === 750, {timeout:3000})
  await anya.page.getByRole('button', {name:'Следующий слайд'}).click()
  await review.waitForFunction(() => document.querySelector('video').paused)
  assert.equal((await reviewPaused).request().postDataJSON().inline_ms, 1250)
  assert.equal(await anya.page.locator('#review').isVisible(), false)
  await anya.close()

  // The fixture aborts remote media. The smaller file should fall back once
  // to the old preview, without starting the full video or recording a view.
  const fallback = await fixture()
  const attempts = []
  fallback.page.on('request', request => {
    if (request.url().endsWith('.mp4')) attempts.push(request.url())
  })
  await fallback.page.goto(`${origin}/public?preview=1`)
  await fallback.page.waitForFunction(() => document.querySelector('video').error !== null)
  const originalSrc = await fallback.page.locator('video').getAttribute('src')
  assert.equal(attempts.length, 2)
  assert.match(attempts[0], /vsl-preview-50aafade0534\.mp4$/)
  assert.match(attempts[1], /vsl-preview-7732d9b66436\.mp4$/)
  assert.equal(originalSrc, attempts[1])
  assert.equal(fallback.payloads.length, 0)
  await fallback.close()

  const embedded = await fixture()
  await embedded.page.goto(`${trustedParent}/parent`)
  const embeddedResponse = embedded.page.waitForResponse(response => response.url().endsWith('/api/public/video-analytics'))
  await embedded.page.frameLocator('iframe').getByRole('button', { name: 'Включить звук' }).click()
  await embeddedResponse
  await embedded.page.waitForFunction(() => received.some(message => message.data.type === 'edabalans:video-analytics'))
  const message = await embedded.page.evaluate(() => received.find(message => message.data.type === 'edabalans:video-analytics'))
  assert.equal(message.origin, origin)
  assert.equal(message.data.context, 'homepage-vsl')
  assert.deepEqual(message.data.payload, embedded.payloads[0])
  await embedded.close()

  for (const context of ['homepage-vsl', 'anya-review', 'intensive-day-1']) {
    const profile = await fixture()
    await profile.page.goto(`${origin}/public?context=${context}`)
    const engagedResponse = profile.page.waitForResponse(response => response.url().endsWith('/api/public/video-analytics'))
    await profile.page.getByRole('button', { name: 'Включить звук' }).click()
    await engagedResponse
    const seekable = context === 'intensive-day-1'
    assert.equal(await profile.page.locator('.mvp').evaluate(root => root.classList.contains('mvp--seekable')), seekable)
    assert.equal(await profile.page.locator('.mvp__video--preview').evaluate(video => video.loop), false)
    assert.equal(await profile.page.locator('video').count(), 1)
    assert.match(await profile.page.locator('video').getAttribute('src'), seekable ? /intensive-day-1-/ : context === 'anya-review' ? /anya-full-/ : /vsl-full-/)
    const result = await profile.page.locator('.mvp__progress').evaluate(progress => {
      const video = document.querySelector('.mvp__video--preview')
      video.currentTime = 50
      video.dispatchEvent(new Event('timeupdate'))
      const shown = parseFloat(progress.querySelector('.mvp__progress-fill').style.width)
      const rect = progress.getBoundingClientRect()
      progress.dispatchEvent(new MouseEvent('click', { clientX: rect.left + rect.width / 4 }))
      return { shown, time: video.currentTime }
    })
    assert.equal(result.time, seekable ? 25 : 50)
    if (seekable) assert.equal(result.shown, 50)
    else assert.ok(Math.abs(result.shown - 56.52174) < 0.0001)
    assert.equal(profile.payloads.some(payload => payload.event === 'video_complete'), false, 'Seeking must not mark the video watched')
    if (seekable || context === 'homepage-vsl') {
      const completed = profile.page.waitForResponse(response => response.request().postDataJSON()?.event === 'video_complete')
      const completionTimes = await profile.page.locator('video').first().evaluate((video, isHero) => {
        const times = []
        document.querySelector('.mvp').addEventListener('mvp:analytics', ({detail}) => {
          if (detail.event === 'video_complete') times.push([video.currentTime, detail.inline_ms])
        })
        const visibility = hidden => {
          Object.defineProperty(document, 'hidden', { value:hidden, configurable:true })
          document.dispatchEvent(new Event('visibilitychange'))
        }
        video.currentTime = 0
        video.dispatchEvent(new Event('timeupdate'))
        for (let second = 1; second <= (isHero ? 97 : 95); second++) {
          if (isHero && second === 12) visibility(true)
          video.currentTime = second
          video.dispatchEvent(new Event('timeupdate'))
          if (isHero && second === 13) visibility(false)
        }
        return times
      }, context === 'homepage-vsl')
      if (!seekable) assert.deepEqual(completionTimes, [[97, 95000]])
      await completed
      assert.equal(profile.payloads.filter(payload => payload.event === 'video_complete').length, 1)
    }
    await profile.close()
  }

  for (const context of ['homepage-vsl', 'anya-review']) {
    const iphone = await fixture('ios-volume')
    await iphone.page.goto(`${origin}/public?context=${context}`)
    assert.equal(await iphone.page.locator('video').count(), 1)
    const previewSource = await iphone.page.locator('video').getAttribute('src')
    assert.ok(previewSource)
    await iphone.page.getByRole('button', { name: 'Включить звук' }).click()
    assert.notEqual(await iphone.page.locator('video').getAttribute('src'), previewSource)
    assert.equal(await iphone.page.locator('video').evaluate(video => video.paused), false)
    await iphone.page.locator('.mvp__play').click()
    assert.equal(await iphone.page.locator('video').evaluate(video => video.paused), true, 'Pause must stop the only media stream when iOS ignores volume writes')
    await iphone.page.locator('.mvp__play').click()
    assert.equal(await iphone.page.locator('video').evaluate(video => video.paused), false)
    await iphone.close()
  }

  const sound = await fixture()
  await sound.page.goto(`${origin}/coordinator`)
  const peers = sound.page.frames().filter(frame => frame.url().includes('/peer'))
  assert.equal(peers.length, 2)
  // Loading a silent review must not interrupt the preview above it.
  await sound.page.evaluate(() => {
    const review = document.querySelectorAll('iframe')[1]
    review.dataset.mediaContext = 'anya-review'
    review.dispatchEvent(new Event('load'))
    document.querySelector('iframe').contentWindow.postMessage({type:'after-load'}, location.origin)
  })
  await peers[0].waitForFunction(() => commands.some(command => command.type === 'after-load'))
  assert.equal(await peers[0].evaluate(() => commands.some(command => command.type === 'edabalans:pause-player')), false)
  await sound.page.evaluate(() => {
    const circle = document.querySelector('#circle')
    circle.play()
    circle.muted = false
    circle.dispatchEvent(new Event('volumechange'))
  })
  await peers[0].waitForFunction(() => commands.some(command => command.type === 'edabalans:pause-player'))
  assert.ok((await peers[0].evaluate(() => commands)).some(command => command.type === 'edabalans:pause-player'))
  await sound.page.evaluate(() => document.querySelector('#voice').play())
  assert.equal(await sound.page.locator('#circle').evaluate(video => video.paused), true)
  await peers[1].evaluate(() => parent.postMessage({ type: 'edabalans:player-active' }, 'https://player.test'))
  await sound.page.waitForFunction(() => document.querySelector('#voice').paused)
  await sound.page.evaluate(() => {
    document.querySelector('#voice').play()
    const circle = document.querySelector('#circle')
    circle.muted = false
    circle.volume = 1
    circle.dispatchEvent(new Event('volumechange'))
  })
  assert.equal(await sound.page.locator('#voice').evaluate(media => media.paused), false, 'Paused media must not claim sound focus')
  await sound.page.evaluate(() => {
    const circle = document.querySelector('#circle')
    circle.volume = 0
    circle.play()
    circle.dispatchEvent(new Event('volumechange'))
  })
  assert.equal(await sound.page.locator('#voice').evaluate(media => media.paused), false, 'Zero-volume playback must not claim sound focus')
  await sound.page.evaluate(() => {
    const circle = document.querySelector('#circle')
    circle.muted = true
    circle.volume = 1
    circle.play()
    circle.dispatchEvent(new Event('volumechange'))
  })
  assert.equal(await sound.page.locator('#circle').evaluate(video => video.paused), false, 'Muted loops must not claim sound focus')
  assert.equal(await sound.page.locator('#voice').evaluate(media => media.paused), false, 'Muted loops must not interrupt audible media')
  await sound.close()
  // Exercise the current homepage, not the historical standalone wall preview.
  const sourceFor = marker => {
    const pos = homepage.indexOf(marker)
    assert.ok(pos > 0, marker)
    return homepage.slice(homepage.lastIndexOf('(() => {', pos), homepage.indexOf('\n    })();', pos) + 10)
  }
  const styles = await readFile(new URL('homepage-preview/homepage-layout.css', staticRoot), 'utf8')
  const photoReviews = await fixture('normal', true)
  const screen = photoReviews.page
  const head = [...homepage.matchAll(/<style\b[^>]*>[\s\S]*?<\/style>/g)].map(m => m[0]).join('')
  const picture = '<img src="data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' width=\'960\' height=\'480\'/%3E">'
  const modal = homepage.split('<!-- library:reviews-lightbox:start -->')[1].split('<!-- library:reviews-lightbox:end -->')[0]
  const circle = homepage.match(/<article class="reviews-wall__feature-video"[\s\S]*?<\/article>/)[0]
  await screen.goto(origin + '/peer')
  await screen.setContent(`${head}<style>${styles}</style><body class="homepage-layout">
    <button class="reviews-featured__item">${picture}</button>
    <div data-homepage-block="reviews-wall"><button class="reviews-wall__item">${picture}</button>
    <button class="reviews-wall__item">${picture}</button></div>${circle}${modal}
    <script>${sourceFor("const feature = document.querySelector('#review-circle-video')")}
    ${sourceFor("const lightbox = document.querySelector('[data-review-lightbox]')")}</script>`)
  const toggleReview = screen.locator('#review-circle-video button')
  await toggleReview.tap({timeout:3000})
  assert.equal(await toggleReview.getAttribute('aria-pressed'), 'true')
  await toggleReview.press('Space')
  assert.equal(await toggleReview.getAttribute('aria-pressed'), 'false')
  await toggleReview.click()
  assert.equal(await toggleReview.getAttribute('aria-pressed'), 'true')
  for (const [width,height] of [[320,680],[740,360],[1366,800]]) {
    await screen.setViewportSize({width,height})
    await screen.locator('.reviews-wall__item').first().click({timeout:3000})
    const modalRoot = screen.locator('[data-review-lightbox]')
    assert(await modalRoot.isVisible())
    assert(await modalRoot.evaluate(el => {
      const photo = el.querySelector('[data-review-image]').getBoundingClientRect()
      return photo.width > 0 && photo.height > 0 && [...el.querySelectorAll('button,[data-review-counter]')].every(item => {
        const r = item.getBoundingClientRect()
        return r.width > 0 && r.height > 0 && (r.right <= photo.left || r.left >= photo.right ||
          r.bottom <= photo.top || r.top >= photo.bottom)
      })
    }), 'controls overlap at ' + width)
    if (width === 320) {
      const touch = await screen.context().newCDPSession(screen)
      for (const x of [260, 210, 150, 70]) {
        await touch.send('Input.dispatchTouchEvent', {
          type: x === 260 ? 'touchStart' : 'touchMove', touchPoints: [{x, y: 340}],
        })
      }
      await touch.send('Input.dispatchTouchEvent', {type:'touchEnd', touchPoints:[]})
      await touch.detach()
      assert.match(await screen.locator('[data-review-counter]').innerText(), /^2/)
      await screen.locator('[data-review-prev]').tap({timeout:3000})
      await screen.waitForFunction(() => document.querySelector('[data-review-counter]').textContent.startsWith('1'), null, {timeout:3000})
    }
    await screen.locator('[data-review-next]').click()
    assert.match(await screen.locator('[data-review-counter]').innerText(), /^2/)
    await screen.keyboard.press('Escape')
    assert(await modalRoot.isHidden())
  }
  await photoReviews.close()
  console.log(`Video player integration: ${checks} scenarios passed`)
} finally {
  await browser.close()
}
