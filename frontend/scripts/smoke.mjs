import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import { chromium } from 'playwright'

const demo = process.env.JOBRADAR_QA_DEMO || 'http://127.0.0.1:8765'
const live = process.env.JOBRADAR_QA_LIVE
const output = process.env.JOBRADAR_SCREENSHOTS || 'docs/screenshots'
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {})
const errors = []
function observe(page) {
  page.on('pageerror', error => errors.push(error.message))
}
async function nav(page, name) {
  await page.getByRole('navigation').getByRole('button', { name, exact: true }).click()
}
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  observe(page)
  await page.goto(demo)
  await page.getByText('Demo · simulated data').waitFor()
  await page.getByRole('button', { name: 'Sync sources' }).click()
  await page.getByRole('heading', { name: 'Sync history' }).waitFor()
  await page.waitForFunction(() => document.querySelectorAll('.run .badge.green').length >= 3)
  await nav(page, 'Discover')
  await page.getByRole('textbox', { name: 'Search jobs' }).fill('Software Engineer')
  const cards = page.locator('.job-card')
  assert.equal(await cards.count(), 3)
  await cards.first().getByRole('button', { name: 'Save job' }).click()
  await page.getByText('Job saved.', { exact: true }).waitFor()
  await nav(page, 'Saved')
  const saved = cards.first()
  await saved.getByRole('button', { name: 'Mark applied' }).click()
  await page.getByText('Job marked applied.').waitFor()
  await saved.getByRole('button', { name: 'Mark read' }).click()
  await page.getByText('Job marked read.').waitFor()
  await nav(page, 'Applied')
  await cards.first().getByRole('button', { name: 'Remove saved job' }).waitFor()
  await nav(page, 'Watchlist')
  await page.getByRole('textbox', { name: 'Name', exact: true }).fill('QA Source')
  await page.getByRole('textbox', { name: 'Public career or listings URL' }).fill('https://example.com/qa')
  await page.getByRole('button', { name: 'Add source' }).click()
  const source = page.getByRole('article').filter({ hasText: 'QA Source' })
  await source.getByRole('button', { name: 'Pause' }).click()
  await source.getByRole('button', { name: 'Follow' }).waitFor()
  await source.getByRole('button', { name: 'Follow' }).click()
  await source.getByRole('button', { name: 'Sync source' }).click()
  await page.getByRole('heading', { name: 'Sync history' }).waitFor()
  await page.locator('.run').filter({ hasText: 'QA Source' }).getByText('completed', { exact: true }).waitFor()
  await nav(page, 'Preferences')
  await page.getByRole('textbox', { name: 'Titles or role examples' }).fill('Platform engineer')
  await page.getByRole('button', { name: 'Save preferences' }).click()
  await page.getByText('Preferences saved.').waitFor()
  await page.reload()
  await nav(page, 'Preferences')
  assert.equal(await page.getByRole('textbox', { name: 'Titles or role examples' }).inputValue(), 'Platform engineer')
  await nav(page, 'Manual import')
  await page.getByRole('textbox', { name: 'Job URL' }).fill('https://example.org/listing/qa')
  await page.getByRole('textbox', { name: 'Title', exact: true }).fill('QA Engineer')
  await page.getByRole('textbox', { name: 'Company', exact: true }).fill('QA Studio')
  await page.getByRole('button', { name: 'Import job' }).click()
  await page.getByText('Job imported.').waitFor()
  await nav(page, 'Discover')
  await page.getByRole('link', { name: 'QA Engineer' }).waitFor()

  await mkdir(output, { recursive: true })
  if (live) {
    await page.goto(live)
    await page.getByText('Live · TinyFish').waitFor()
    await page.locator('.job-card').first().waitFor()
    await page.screenshot({ path: output + '/discover-live.png' })
    await nav(page, 'Sync history')
    await page.getByText(/Remote run/).first().waitFor()
    await page.screenshot({ path: output + '/sync-history-live.png' })
  } else {
    await page.screenshot({ path: output + '/discover-demo.png' })
    await nav(page, 'Sync history')
    await page.screenshot({ path: output + '/sync-history-demo.png' })
  }

  const paidSource = process.env.JOBRADAR_QA_PAID_SOURCE
  if (paidSource) {
    await nav(page, 'Watchlist')
    const source = page.getByRole('article').filter({ has: page.getByRole('heading', { name: paidSource, exact: true }) })
    await source.getByRole('button', { name: 'Sync source' }).click()
    await page.getByRole('heading', { name: 'Sync history' }).waitFor()
    const latest = page.locator('.run').first()
    await latest.getByRole('heading', { name: paidSource, exact: true }).waitFor()
    await latest.locator('progress').waitFor()
    await page.screenshot({ path: output + '/sync-progress-live.png' })
    await latest.getByText(/^(completed|partial|failed)$/).waitFor({ timeout: 245000 })
    assert.equal(await latest.getByText('failed', { exact: true }).count(), 0)
    await latest.getByText(/Remote run/).waitFor()
    await page.screenshot({ path: output + '/sync-history-live.png' })
  }

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  observe(mobile)
  await mobile.goto(live || demo)
  await mobile.locator('.job-card').first().waitFor()
  assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth), 390)
  await mobile.screenshot({ path: output + '/discover-mobile.png' })
  assert.deepEqual(errors, [])
  console.log('Chromium workflow and responsive screenshots passed')
} finally {
  await browser.close()
}
