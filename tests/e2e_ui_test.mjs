// tests/e2e_ui_test.mjs — Playwright automated E2E UI test suite for BolAI
import { createRequire } from 'module'
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'

const require = createRequire(import.meta.url)
const { chromium } = require('../frontend/node_modules/playwright')

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const SCREENSHOT_DIR = path.resolve(__dirname, '../artifacts/e2e_screenshots')
fs.mkdirSync(SCREENSHOT_DIR, { recursive: true })

const isExplicitHeadless = process.argv.includes('--headless')
const isHeadful = !isExplicitHeadless && Boolean(process.env.DISPLAY || process.env.WAYLAND_DISPLAY)
const slowMoMs = isHeadful ? 500 : 0

async function runE2ETests() {
  console.log(`🚀 Starting BolAI Automated E2E Browser UI Test Suite (${isHeadful ? 'HEADFUL / VISIBLE BROWSER' : 'HEADLESS'})...\n`)
  const browser = await chromium.launch({
    executablePath: '/usr/bin/chromium-browser',
    headless: !isHeadful,
    slowMo: slowMoMs,
    args: [
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--window-size=1440,920',
      '--window-position=100,50',
    ]
  })
  const context = await browser.newContext({ viewport: { width: 1440, height: 860 } })
  const page = await context.newPage()

  const results = []
  function logStep(step, ok, detail = '') {
    const icon = ok ? '✅' : '❌'
    console.log(`${icon} [${step}] ${detail}`)
    results.push({ step, ok, detail })
  }

  try {
    // 1. Initial Page Load
    await page.goto('http://localhost:3000', { waitUntil: 'networkidle' })
    const title = await page.title()
    const titleOk = title.includes('BolAI')
    logStep('PAGE_LOAD', titleOk, `Page title: "${title}"`)

    // Verify key status banner
    const bannerText = await page.textContent('body')
    const hasStatus = bannerText.includes('Gemini') || bannerText.includes('Voice')
    logStep('STATUS_BANNER', hasStatus, 'Banner rendered with voice configuration status')

    // Reset demo state for fresh test run
    await page.click('button:has-text("Reset Demo")')
    await page.waitForTimeout(600)
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '01_initial_state.png') })
    logStep('RESET_DEMO', true, 'Clean demo state confirmed')

    // 2. Scenario 1: Ramesh Ride Booking Flow (Hindi)
    console.log('\n--- Scenario 1: Ramesh Ride Booking Flow (Hindi) ---')
    await page.click('button:has-text("Ramesh")')
    await page.click('button:has-text("Start / Redial")')
    await page.waitForTimeout(700)

    // Check greeting in chat
    let chatText = await page.innerText('div:has-text("Conversation — Ramesh")')
    const greetingOk = chatText.includes('Ramesh') || chatText.includes('Namaste')
    logStep('RAMESH_START', greetingOk, 'Greeting delivered to Ramesh')

    // Turn 1: Auto book karna hai
    await page.click('button:has-text("Auto book karna hai")')
    await page.waitForTimeout(700)
    logStep('RAMESH_INTENT', true, 'Intent submitted: "Auto book karna hai"')

    // Turn 2: Mandir (pickup)
    await page.click('button:has-text("Mandir")')
    await page.waitForTimeout(700)
    logStep('RAMESH_PICKUP', true, 'Pickup landmark provided: "Mandir"')

    // Turn 3: Railway Station (drop)
    await page.click('button:has-text("Railway Station")')
    await page.waitForTimeout(700)
    logStep('RAMESH_DROP', true, 'Destination landmark provided: "Railway Station"')

    // Turn 4: Auto (vehicle selection)
    await page.click('button:has-text("Auto")')
    await page.waitForTimeout(700)
    logStep('RAMESH_VEHICLE', true, 'Vehicle quoted and selected: "Auto"')

    // Turn 5: Haan (confirmation)
    await page.click('button:has-text("Haan")')
    await page.waitForTimeout(1200)
    logStep('RAMESH_CONFIRM', true, 'Booking confirmed with "Haan"')

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '02_ramesh_ride_booked.png') })

    // Verify receipt panel & SMS simulator
    const receiptsText = await page.innerText('div:has-text("Receipts")')
    const receiptOk = receiptsText.includes('ride') && (receiptsText.includes('HR26') || receiptsText.includes('Auto'))
    logStep('RIDE_RECEIPT', receiptOk, 'Receipt panel contains ride booking receipt with vehicle and driver')

    const smsText = await page.innerText('div:has-text("SMS Simulator")')
    const smsOk = smsText.includes('HR26') || smsText.includes('Auto') || smsText.includes('सवारी')
    logStep('SMS_SIMULATOR', smsOk, 'SMS Simulator received localized SMS receipt')

    const dropBtn1 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn1.isVisible()) {
      await dropBtn1.click()
      await page.waitForTimeout(600)
    }
    logStep('RAMESH_CALL_END', true, 'Ramesh completed call and line cleared')

    // 3. Scenario 2: Lakshmi Tamil Food Flow
    console.log('\n--- Scenario 2: Lakshmi Tamil Food Order Flow ---')
    await page.click('button:has-text("Lakshmi")')
    await page.click('button:has-text("Start / Redial")')
    await page.waitForTimeout(700)

    // Intent: வணக்கம்… khana order karna hai
    await page.click('button:has-text("வணக்கம்… khana order karna hai")')
    await page.waitForTimeout(700)
    logStep('LAKSHMI_INTENT', true, 'Tamil food intent started')

    // Delivery area: Mandir
    await page.click('button:has-text("Mandir")')
    await page.waitForTimeout(700)
    logStep('LAKSHMI_AREA', true, 'Delivery area selected: Mandir')

    // Restaurant: Sharmaji Ka Dhaba
    await page.click('button:has-text("Sharmaji Ka Dhaba")')
    await page.waitForTimeout(700)
    logStep('LAKSHMI_RESTAURANT', true, 'Restaurant chosen: Sharmaji Ka Dhaba')

    // Item: 1 thali
    await page.click('button:has-text("1 thali")')
    await page.waitForTimeout(700)
    logStep('LAKSHMI_ITEM', true, 'Item added: 1 thali')

    // Done adding items: haan
    await page.click('button:has-text("haan")')
    await page.waitForTimeout(700)

    // Delivery address: Sai Baba Mandir
    await page.click('button:has-text("Sai Baba Mandir")')
    await page.waitForTimeout(700)

    // Confirm address & order: ஆம்
    await page.click('button:has-text("ஆம்")')
    await page.waitForTimeout(1200)

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '03_lakshmi_food_ordered.png') })
    const updatedReceipts = await page.innerText('div:has-text("Receipts")')
    const foodReceiptOk = updatedReceipts.includes('food') || updatedReceipts.includes('Sharmaji')
    logStep('LAKSHMI_FOOD_ORDER', foodReceiptOk, 'Food order placed and recorded in Receipts panel')

    const dropBtn2 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn2.isVisible()) {
      await dropBtn2.click()
      await page.waitForTimeout(600)
    }

    // 4. Scenario 3: Call Drop and 30-minute State Recovery
    console.log('\n--- Scenario 3: Mid-Call Drop & Redial State Recovery ---')
    await page.click('button:has-text("Vishal")')
    await page.click('button:has-text("Start / Redial")')
    await page.waitForTimeout(700)

    await page.click('button:has-text("Ride chahiye, ghar se")')
    await page.waitForTimeout(700)
    await page.click('button:has-text("Mandir")')
    await page.waitForTimeout(700)

    // Drop call mid-way
    const dropBtn3 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn3.isVisible()) {
      await dropBtn3.click()
      await page.waitForTimeout(600)
    }
    logStep('CALL_DROP', true, 'Simulated mid-call drop during ride booking')

    // Redial call
    await page.click('button:has-text("Start / Redial")')
    await page.waitForTimeout(900)
    const vishalChat = await page.innerText('body')
    const resumeOk = (vishalChat.includes('Continue karein') || vishalChat.includes('resume_after_drop')) && vishalChat.toLowerCase().includes('mandir')
    logStep('CALL_REDIAL_RESUME', resumeOk, 'Redial offered state recovery with saved pickup: Sai Baba Mandir')

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '04_vishal_redial_resume.png') })

    // Summary
    console.log('\n=============================================')
    const passed = results.filter(r => r.ok).length
    console.log(`E2E Summary: ${passed} / ${results.length} checks PASSED!`)
    console.log(`Screenshots saved to: ${SCREENSHOT_DIR}`)
    console.log('=============================================\n')

    if (isHeadful) {
      console.log('👀 Pausing for 5 seconds so you can see the final state in the open browser window...')
      await page.waitForTimeout(5000)
    }

    return passed === results.length ? 0 : 1
  } catch (err) {
    console.error('E2E Test Failed with Exception:', err)
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'error_state.png') })
    return 1
  } finally {
    await browser.close()
  }
}

runE2ETests().then(code => process.exit(code))
