import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const root = resolve(import.meta.dirname, '../../evaluation/screenshots')
const chromePath = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
await mkdir(root, { recursive: true })

const browser = await chromium.launch({ headless: true, executablePath: chromePath })
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 })
  const pageErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  await page.goto('http://127.0.0.1:5173', { waitUntil: 'networkidle' })
  await page.locator('.job-row').first().waitFor({ timeout: 15_000 })
  const rows = await page.locator('.job-row').count()
  assert.ok(rows >= 4, `Expected four live-backed recommendation rows, got ${rows}`)
  await page.screenshot({ path: resolve(root, 'radar-desktop.png'), fullPage: true })
  await page.locator('.job-row').filter({ hasText: 'AI Developer (Full-Stack | Ai/Agent Applications)' }).click()
  await page.locator('.job-drawer').waitFor()
  assert.ok(await page.getByText('Career and qualification fit').count(), 'The job detail drawer should show separate career and qualification assessment')
  const firstEvidence = page.locator('.claim-evidence').first()
  await firstEvidence.locator('summary').click()
  const resolvedQuote = await firstEvidence.locator('blockquote').first().textContent()
  assert.ok(resolvedQuote?.trim(), 'The drawer should render a Python-resolved evidence quote')
  await page.screenshot({ path: resolve(root, 'job-detail-desktop.png'), fullPage: true })

  await page.getByRole('button', { name: 'Close' }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: resolve(root, 'radar-mobile.png') })

  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.locator('.side-nav button').nth(1).click()
  await page.locator('.source-row').first().waitFor()
  await page.screenshot({ path: resolve(root, 'watchlist-desktop.png'), fullPage: true })
  await page.locator('.side-nav button').nth(3).click()
  await page.locator('.settings-section').first().waitFor()
  await page.screenshot({ path: resolve(root, 'settings-desktop.png'), fullPage: true })

  assert.deepEqual(pageErrors, [], `Browser runtime errors: ${pageErrors.join('; ')}`)

  console.log(`Captured radar, evidence-backed job details, watchlist, settings, and mobile screens (${rows} live-backed rows; no browser runtime errors).`)
} finally {
  await browser.close()
}
