const playwrightModule = process.env.PLAYWRIGHT_MODULE_URL || 'playwright'
const { chromium } = await import(playwrightModule)

const baseUrl = process.env.HOMEPAGE_BASE_URL || 'http://127.0.0.1:8790'
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.CHROME_EXECUTABLE_PATH || undefined,
})

try {
  const page = await browser.newPage({ viewport: { width: 1200, height: 800 } })
  await page.addInitScript(() => {
    window.ym = () => {};
    window.EdabalansBrowserJourney={ready:Promise.resolve(),decorate:value=>{const url=new URL(value);url.searchParams.set('visitor_transfer','day4-visitor-carrier');return url.href;}};
  })
  let offerRequests = 0
  await page.route(`${baseUrl}/api/intensive/state`, route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({
      identified: true,
      platform: 'telegram',
      opened_days: [1, 2, 3, 4],
      assignment_days: [1, 2, 3],
      current_day: 4,
      unlocked_days: [1, 2, 3, 4],
      unlock_at: {},
      offer: null,
    }),
  }))
  await page.route(`${baseUrl}/api/intensive/offer-token`, route => {
    offerRequests += 1
    return route.fulfill({status:404})
  })
  await page.route(`${baseUrl}/api/intensive/events`, route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ok: true}),
  }))
  await page.route(`${baseUrl}/?*`, route => route.fulfill({
    contentType: 'text/html',
    body: '<!doctype html><title>Masterclass checkout target</title>',
  }))

  await page.goto(`${baseUrl}/intensive/day-4?utm_source=codex&utm_medium=qa`, { waitUntil: 'domcontentloaded' })
  const cta = page.locator('.masterclass-cta')
  await cta.waitFor({state: 'attached'})
  await page.waitForFunction(() => {
    const value = document.querySelector('.masterclass-cta')?.href
    return value?.endsWith('#pricing') && !value.includes('intensive_offer=')
  })
  await page.waitForTimeout(250)
  if (offerRequests !== 0) {
    throw new Error(`Offer started before the day-four CTA entered the viewport: ${offerRequests}`)
  }

  await cta.scrollIntoViewIfNeeded()
  await page.waitForTimeout(250)
  if (offerRequests !== 0) {
    throw new Error(`Offer started by reading or scrolling to the day-four CTA: ${offerRequests}`)
  }

  await Promise.all([
    page.waitForURL(url => url.pathname === '/' && url.hash === '#pricing'),
    cta.click(),
  ])
  const href = page.url()
  if (new URL(href).origin !== new URL(baseUrl).origin) {
    throw new Error(`Day-four CTA escaped the current origin: ${href}`)
  }
  const target = new URL(href)
  if (offerRequests !== 0 || target.searchParams.has('intensive_offer')) {
    throw new Error('Retired offer requested or added to the link')
  }
  if (target.searchParams.get('utm_source') !== 'codex' ||
      target.searchParams.get('visitor_transfer') !== 'day4-visitor-carrier') {
    throw new Error('Attribution lost on the way to pricing')
  }
} finally {
  await browser.close()
}
