import { readFile } from 'node:fs/promises'
import { performance } from 'node:perf_hooks'
import { chromium } from 'playwright'

const sources = JSON.parse(await readFile(new URL('../../docs/evaluation/sources.json', import.meta.url)))
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {})
try {
  const results = await Promise.all(sources.map(async source => {
    const page = await browser.newPage()
    const start = performance.now()
    try {
      const response = await page.goto(source.url, { waitUntil: 'domcontentloaded', timeout: 20000 })
      if (!response?.ok()) throw Error('HTTP ' + response?.status())
      await page.waitForFunction(pattern => {
        const rule = RegExp(pattern)
        return [...document.links].some(link => rule.test(link.href) && link.getClientRects().length)
      }, source.detail_pattern, { timeout: 12000 })
      const records = await page.evaluate(({ detail_pattern, id }) => {
        const rule = RegExp(detail_pattern)
        const seen = new Set()
        return [...document.links]
          .filter(link => rule.test(link.href) && link.getClientRects().length)
          .flatMap(link => {
            if (seen.has(link.href)) return []
            seen.add(link.href)
            const lines = link.innerText.split('\n').map(text => text.trim()).filter(Boolean)
            const row = link.closest('tr')
            const metadata = lines[1]?.split(' • ')
            return [{
              url: link.href,
              title: lines[0],
              company: id === 'linear' ? 'Linear' : id === 'mozilla' ? 'Mozilla' : 'Cloudflare',
              location: id === 'mozilla' ? row?.cells[1]?.innerText : id === 'linear' ? metadata?.[1] : lines[5],
              employment_type: id === 'linear' ? metadata?.[2] : null,
              posted_at: id === 'cloudflare' ? lines.find(line => line.startsWith('Date posted:'))?.slice(13) : null,
              visible_text: (row ?? link).innerText,
            }]
          }).slice(0,20)
      }, source)
      return { id: source.id, seconds: +((performance.now() - start) / 1000).toFixed(2), records }
    } catch (error) {
      return { id: source.id, seconds: +((performance.now() - start) / 1000).toFixed(2), error: error.message, records: [] }
    } finally {
      await page.close()
    }
  }))
  console.log(JSON.stringify(results, null, 2))
} finally {
  await browser.close()
}
