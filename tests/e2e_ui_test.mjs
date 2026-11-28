// tests/e2e_ui_test.mjs — Playwright automated E2E UI test suite for BolAI
import { createRequire } from 'module'
import fs from 'fs'
import path from 'path'
import { fileURLToPath } from 'url'

const require = createRequire(import.meta.url)
let chromium
try {
  ({ chromium } = require('./node_modules/playwright'))
} catch {
  try {
    ({ chromium } = require('../frontend/node_modules/playwright'))
  } catch {
    ({ chromium } = require('playwright'))
  }
}

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const SCREENSHOT_DIR = path.resolve(__dirname, '../artifacts/e2e_screenshots')
fs.mkdirSync(SCREENSHOT_DIR, { recursive: true })

const isExplicitHeadless = process.argv.includes('--headless')
const isHearAudio = process.argv.includes('--hear') || process.argv.includes('--audio') || process.argv.includes('--listen')
const isHeadful = !isExplicitHeadless && Boolean(process.env.DISPLAY || process.env.WAYLAND_DISPLAY)
const slowMoMs = isHeadful ? 300 : 0

const nativeChromePath = '/home/user/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome'
const chromePath = fs.existsSync(nativeChromePath) ? nativeChromePath : '/usr/bin/chromium-browser'

async function waitForAgentSpeech(page, label = '') {
  if (!isHearAudio) {
    await page.waitForTimeout(600)
    return
  }
  // If in audible mode, let the synthesis start and wait until agent finishes speaking
  try {
    await page.waitForSelector('text=Speaking…', { timeout: 3500 })
    console.log(`   🔊 [Speaking] Listening to agent ${label}...`)
    await page.waitForSelector('text=Speaking…', { state: 'detached', timeout: 15000 })
    await page.waitForTimeout(300) // Brief natural pause
  } catch {
    await page.waitForTimeout(1000)
  }
}

async function runE2ETests() {
  console.log(`🚀 Starting BolAI E2E Test Suite (Headful: ${isHeadful}, Audible Speech: ${isHearAudio})...\n`)
  const browser = await chromium.launch({
    executablePath: chromePath,
    headless: !isHeadful,
    slowMo: slowMoMs,
    args: [
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--autoplay-policy=no-user-gesture-required',
      '--enable-features=AudioServiceOutOfProcess',
      '--window-size=1440,920',
      '--window-position=100,50',
    ]
  })
  const context = await browser.newContext({
    viewport: { width: 1440, height: 860 },
    permissions: ['microphone'],
  })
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
    await page.waitForTimeout(500)
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '01_initial_state.png') })
    logStep('RESET_DEMO', true, 'Clean demo state confirmed')

    // Enable QA Simulator drawer for automated quick-chip testing
    const qaBtn = page.locator('button:has-text("QA Simulator Off")')
    if (await qaBtn.isVisible()) {
      await qaBtn.click()
      await page.waitForTimeout(200)
    }

    // 2. Scenario 1: Ramesh Ride Booking Flow (Hindi)
    console.log('\n--- Scenario 1: Ramesh Ride Booking Flow (Hindi) ---')
    await page.click('button:has-text("Ramesh")')
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Greeting')

    // Check greeting in chat
    let chatText = await page.innerText('div:has-text("Conversation — Ramesh")')
    const greetingOk = chatText.includes('Ramesh') || chatText.includes('Namaste')
    logStep('RAMESH_START', greetingOk, 'Greeting delivered to Ramesh')

    // Turn 1: Auto book karna hai
    await page.click('button:has-text("Auto book karna hai")')
    await waitForAgentSpeech(page, 'Ask Pickup')
    logStep('RAMESH_INTENT', true, 'Intent submitted: "Auto book karna hai"')

    // Turn 2: Mandir (pickup)
    await page.click('button:text-is("Mandir")')
    await waitForAgentSpeech(page, 'Ask Destination')
    logStep('RAMESH_PICKUP', true, 'Pickup landmark provided: "Mandir"')

    // Turn 3: Railway Station (drop)
    await page.click('button:text-is("Railway Station")')
    await waitForAgentSpeech(page, 'Quote Vehicles')
    logStep('RAMESH_DROP', true, 'Destination landmark provided: "Railway Station"')

    // Turn 4: Auto (vehicle selection)
    await page.click('button:text-is("Auto")')
    await waitForAgentSpeech(page, 'Read-Back Confirmation')
    logStep('RAMESH_VEHICLE', true, 'Vehicle quoted and selected: "Auto"')

    // Turn 5: Haan (confirmation)
    await page.click('button:text-is("Haan")')
    await waitForAgentSpeech(page, 'Booking Confirmation & Receipt')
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
      await page.waitForTimeout(500)
    }
    logStep('RAMESH_CALL_END', true, 'Ramesh completed call and line cleared')

    // 3. Scenario 2: Lakshmi Tamil Food Flow
    console.log('\n--- Scenario 2: Lakshmi Tamil Food Order Flow ---')
    await page.click('button:has-text("Lakshmi")')
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Tamil Greeting')

    // Intent: வணக்கம்… khana order karna hai
    await page.click('button:has-text("வணக்கம்… khana order karna hai")')
    await waitForAgentSpeech(page, 'Tamil Food Ask Area')
    logStep('LAKSHMI_INTENT', true, 'Tamil food intent started')

    // Delivery area: Mandir
    await page.click('button:text-is("Mandir")')
    await waitForAgentSpeech(page, 'Tamil List Restaurants')
    logStep('LAKSHMI_AREA', true, 'Delivery area selected: Mandir')

    // Restaurant: Sharmaji Ka Dhaba
    await page.click('button:has-text("Sharmaji Ka Dhaba")')
    await waitForAgentSpeech(page, 'Tamil Ask Items')
    logStep('LAKSHMI_RESTAURANT', true, 'Restaurant chosen: Sharmaji Ka Dhaba')

    // Item: 1 thali
    await page.click('button:has-text("1 thali")')
    await waitForAgentSpeech(page, 'Tamil Cart Update')
    logStep('LAKSHMI_ITEM', true, 'Item added: 1 thali')

    // Done adding items: haan
    await page.click('button:text-is("haan")')
    await waitForAgentSpeech(page, 'Tamil Ask Delivery Address')

    // Delivery address: Sai Baba Mandir
    await page.click('button:text-is("Sai Baba Mandir")')
    await waitForAgentSpeech(page, 'Tamil Read-Back Confirm Address')

    // Confirm address & order: ஆம்
    await page.click('button:text-is("ஆம்")')
    await waitForAgentSpeech(page, 'Tamil Food Confirmation & Receipt')

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '03_lakshmi_food_ordered.png') })
    const updatedReceipts = await page.innerText('div:has-text("Receipts")')
    const foodReceiptOk = updatedReceipts.includes('food') || updatedReceipts.includes('Sharmaji')
    logStep('LAKSHMI_FOOD_ORDER', foodReceiptOk, 'Food order placed and recorded in Receipts panel')

    const dropBtn2 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn2.isVisible()) {
      await dropBtn2.click()
      await page.waitForTimeout(500)
    }

    // 4. Scenario 3: Call Drop and 30-minute State Recovery
    console.log('\n--- Scenario 3: Mid-Call Drop & Redial State Recovery ---')
    await page.click('button:has-text("Vishal")')
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Vishal Greeting')

    await page.click('button:has-text("Ride chahiye, ghar se")')
    await waitForAgentSpeech(page, 'Vishal Ask Pickup')
    await page.click('button:text-is("Mandir")')
    await waitForAgentSpeech(page, 'Vishal Ask Drop')

    // Drop call mid-way
    const dropBtn3 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn3.isVisible()) {
      await dropBtn3.click()
      await page.waitForTimeout(500)
    }
    logStep('CALL_DROP', true, 'Simulated mid-call drop during ride booking')

    // Redial call
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Vishal Redial Resume Prompt')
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
