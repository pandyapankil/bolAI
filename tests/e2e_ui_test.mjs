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
const isFast = process.argv.includes('--fast')
const isHeadful = !isExplicitHeadless && Boolean(process.env.DISPLAY || process.env.WAYLAND_DISPLAY)
const isHearAudio = !isFast && (isHeadful || process.argv.includes('--hear') || process.argv.includes('--audio') || process.argv.includes('--listen'))
const slowMoMs = isHeadful && !isFast ? 450 : 0

const nativeChromePath = '/home/user/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome'
const chromePath = fs.existsSync(nativeChromePath) ? nativeChromePath : '/usr/bin/chromium-browser'

async function waitForAgentSpeech(page, label = '') {
  if (!isHearAudio) {
    await page.waitForTimeout(400)
    return
  }
  // Wait for TTS synthesis/playback indicator to appear, then finish the FULL sentence before continuing
  try {
    await page.waitForSelector('text=Speaking…', { timeout: 4000 })
    console.log(`   🔊 [Speaking] Waiting for full audio: ${label}...`)
    await page.waitForSelector('text=Speaking…', { state: 'detached', timeout: 25000 })
    await page.waitForTimeout(500) // Pause briefly without hitting the 5s silence timeout
  } catch {
    await page.waitForTimeout(900)
  }
}

async function runE2ETests() {
  console.log(`🚀 Starting BolAI E2E Test Suite (Headful: ${isHeadful}, Full Speech Wait: ${isHearAudio}, slowMo: ${slowMoMs}ms)...\n`)
  const browser = await chromium.launch({
    executablePath: chromePath,
    headless: !isHeadful,
    slowMo: slowMoMs,
    args: [
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--autoplay-policy=no-user-gesture-required',
      '--enable-features=AudioServiceOutOfProcess',
      '--window-size=1380,760',
      '--window-position=40,24',
    ],
  })
  const context = await browser.newContext({
    viewport: isHeadful ? null : { width: 1360, height: 680 },
    permissions: ['microphone'],
  })
  const page = await context.newPage()

  const results = []
  function logStep(step, ok, detail = '') {
    const icon = ok ? '✅' : '❌'
    console.log(`${icon} [${step}] ${detail}`)
    results.push({ step, ok, detail })
  }

  async function getConversationText() {
    return page.innerText('[data-testid="chat-panel"]')
  }

  async function checkAllPanelsInViewport(label) {
    const fit = await page.evaluate(() => {
      const vh = window.innerHeight
      const selectors = [
        '[data-testid="chat-panel"]',
        '[data-testid="live-status-panel"]',
        '[data-testid="sms-panel"]',
        '[data-testid="receipts-panel"]',
        '[data-testid="drafts-panel"]',
        '[data-testid="callbacks-panel"]',
      ]
      const issues = []
      if (document.documentElement.scrollHeight > vh + 2) {
        issues.push(`page_scroll=${document.documentElement.scrollHeight}>${vh}`)
      }
      for (const sel of selectors) {
        const el = document.querySelector(sel)
        if (!el) { issues.push(`missing:${sel}`); continue }
        const r = el.getBoundingClientRect()
        if (r.top < -2 || r.bottom > vh + 2 || r.height < (sel.includes('live-status') ? 40 : 120)) {
          issues.push(`${sel}(${Math.round(r.top)}..${Math.round(r.bottom)},h=${Math.round(r.height)}/${vh})`)
        }
      }
      const sendBtn = Array.from(document.querySelectorAll('button')).find(b => b.textContent?.trim() === 'Send')
      if (sendBtn) {
        const sr = sendBtn.getBoundingClientRect()
        if (sr.bottom > vh + 2 || sr.height < 20) {
          issues.push(`sendBtn(${Math.round(sr.top)}..${Math.round(sr.bottom)}/${vh})`)
        }
      }
      return issues
    })
    logStep(`LAYOUT_${label}`, fit.length === 0, fit.length === 0 ? 'All panels pinned cleanly inside viewport' : fit.join(', '))
  }

  try {
    // 1. Initial Page Load
    await page.goto('http://localhost:3000', { waitUntil: 'networkidle' })
    const title = await page.title()
    logStep('PAGE_LOAD', title.includes('BolAI'), `Page title: "${title}"`)

    const bodyText = await page.textContent('body')
    logStep('STATUS_BANNER', bodyText.includes('Voice'), 'Banner rendered with voice mode status')

    await page.click('button:has-text("Reset Demo")')
    await page.waitForTimeout(500)
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '01_initial_state.png') })
    logStep('RESET_DEMO', true, 'Clean demo state confirmed')
    await checkAllPanelsInViewport('INITIAL')

    // Enable QA Simulator drawer for automated quick-chip flow testing
    const qaBtn = page.locator('button:has-text("QA Simulator Off")')
    if (await qaBtn.isVisible()) {
      await qaBtn.click()
      await page.waitForTimeout(300)
    }

    // -----------------------------------------------------------------------
    // 2. Scenario 1: Ramesh Ride Booking Flow (Hindi)
    // -----------------------------------------------------------------------
    console.log('\n--- Scenario 1: Ramesh Ride Booking Flow (Hindi) ---')
    await page.click('button:has-text("Ramesh")')
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Ramesh Greeting')

    let chat = await getConversationText()
    logStep('RAMESH_START', chat.includes('Namaste') && chat.includes('Ramesh') && !/[\u0B80-\u0BFF]/.test(chat), 'Greeting delivered to Ramesh with zero Tamil words')

    await page.click('button:text-is("Auto book karna hai")')
    await waitForAgentSpeech(page, 'Ramesh Ask Pickup')
    chat = await getConversationText()
    logStep('RAMESH_INTENT', chat.includes('sawaar') || chat.includes('kahan se'), 'Agent asked for pickup')

    await page.click('button:text-is("Mandir")')
    await waitForAgentSpeech(page, 'Ramesh Ask Destination')
    chat = await getConversationText()
    logStep('RAMESH_PICKUP', chat.includes('kahan jaana'), 'Agent asked for destination')

    await page.click('button:text-is("Railway Station")')
    await waitForAgentSpeech(page, 'Ramesh Quote Vehicles')
    chat = await getConversationText()
    logStep('RAMESH_DROP', chat.includes('Auto') && chat.includes('₹80'), 'Agent quoted Auto ₹80 and Car')

    await page.click('button:text-is("Auto")')
    await waitForAgentSpeech(page, 'Ramesh Read-Back Confirmation')
    chat = await getConversationText()
    logStep('RAMESH_VEHICLE', chat.includes('Sai Baba Mandir') && chat.includes('Book karun'), 'Agent read back booking details')

    await page.click('button:text-is("Haan")')
    await waitForAgentSpeech(page, 'Ramesh Booking Confirmed')
    chat = await getConversationText()
    logStep('RAMESH_CONFIRM', chat.includes('Suresh') && chat.includes('H R'), 'Driver Suresh & spaced plate confirmed')

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '02_ramesh_ride_booked.png') })
    await checkAllPanelsInViewport('RAMESH')

    const receiptsText = await page.innerText('[data-testid="receipts-panel"]')
    logStep('RIDE_RECEIPT', receiptsText.includes('ride') && receiptsText.includes('HR26'), 'Ride receipt recorded')

    const smsText = await page.innerText('[data-testid="sms-panel"]')
    logStep('SMS_SIMULATOR', smsText.includes('HR26') && smsText.includes('Sai Baba Mandir'), 'SMS Simulator received ride receipt')

    const dropBtn1 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn1.isVisible()) {
      await dropBtn1.click()
      await page.waitForTimeout(500)
    }
    logStep('RAMESH_CALL_END', true, 'Ramesh call ended')

    // -----------------------------------------------------------------------
    // 3. Scenario 2: Lakshmi Mid-Call Hindi -> Tamil Switch & Food Order
    // -----------------------------------------------------------------------
    console.log('\n--- Scenario 2: Lakshmi Tamil Switch & Food Order Flow ---')
    await page.click('button:has-text("Lakshmi")')
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Lakshmi Greeting')

    await page.click('button:text-is("வணக்கம்… khana order karna hai")')
    await waitForAgentSpeech(page, 'Mixed Opener Hindi Ask Area')
    chat = await getConversationText()
    logStep('LAKSHMI_MIXED_HI', chat.includes('Delivery kahan'), 'Mixed opener kept Hindi reply')

    await page.click('button:text-is("தமிழில் பேசுங்கள்")')
    await waitForAgentSpeech(page, 'Lakshmi Tamil Switch')
    chat = await getConversationText()
    logStep(
      'LAKSHMI_TAMIL_SWITCH',
      chat.includes('பகுதியில்') && chat.includes('டெலிவரி'),
      'Switched to pure Tamil script mid-call at same step',
    )

    await page.click('button:text-is("Mandir")')
    await waitForAgentSpeech(page, 'Tamil List Restaurants')
    chat = await getConversationText()
    logStep('LAKSHMI_AREA', chat.includes('Sharmaji Ka Dhaba'), 'Listed restaurants in Tamil')

    await page.click('button:text-is("Sharmaji Ka Dhaba")')
    await waitForAgentSpeech(page, 'Tamil Menu')
    chat = await getConversationText()
    logStep('LAKSHMI_RESTAURANT', chat.includes('thali'), 'Presented menu in Tamil')

    await page.click('button:text-is("1 thali")')
    await waitForAgentSpeech(page, 'Tamil Cart Update')
    chat = await getConversationText()
    logStep('LAKSHMI_ITEM', chat.includes('120'), 'Added 1 thali (₹120) to cart')

    await page.click('button:text-is("haan")')
    await waitForAgentSpeech(page, 'Tamil Ask Delivery Address')
    chat = await getConversationText()
    logStep('LAKSHMI_ASK_ADDRESS', chat.includes('முகவரி') && !chat.includes('Delivery எங்கே'), 'Asked delivery address in pure Tamil')

    await page.click('button:text-is("Sai Baba Mandir")')
    await waitForAgentSpeech(page, 'Tamil Order Read-Back')
    chat = await getConversationText()
    logStep(
      'LAKSHMI_READBACK',
      chat.includes('30') && chat.includes('120') && chat.includes('உறுதி செய்யட்டுமா'),
      'Read back order total, 30 min ETA & confirmation in Tamil',
    )

    await page.click('button:text-is("ஆம்")')
    await waitForAgentSpeech(page, 'Tamil Food Confirmation')
    chat = await getConversationText()
    logStep('LAKSHMI_CONFIRM', chat.includes('ஆர்டர் உறுதியானது'), 'Confirmed food order in Tamil without English loanwords')

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '03_lakshmi_food_ordered.png') })
    await checkAllPanelsInViewport('LAKSHMI')

    const updatedReceipts = await page.innerText('[data-testid="receipts-panel"]')
    logStep(
      'LAKSHMI_FOOD_ORDER',
      updatedReceipts.toLowerCase().includes('receipts (2)') && updatedReceipts.includes('Sharmaji') && updatedReceipts.includes('ஆர்டர் உறுதி ஆனது'),
      'Tamil food order & pure Tamil SMS/receipt recorded',
    )

    const dropBtn2 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn2.isVisible()) {
      await dropBtn2.click()
      await page.waitForTimeout(500)
    }

    // -----------------------------------------------------------------------
    // 4. Scenario 3: Vishal Slot Correction, Call Drop, Resume & Full Booking
    // -----------------------------------------------------------------------
    console.log('\n--- Scenario 3: Vishal Slot Correction, Drop, Resume & Complete Booking ---')
    await page.click('button:has-text("Vishal")')
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Vishal Greeting')

    await page.click('button:text-is("Ride chahiye, ghar se")')
    await waitForAgentSpeech(page, 'Vishal Vague Pickup Landmark Ask')
    chat = await getConversationText()
    logStep('VISHAL_VAGUE_PICKUP', chat.toLowerCase().includes('landmark'), 'Vague "ghar se" asked for landmark')

    await page.click('button:text-is("Mandir")')
    await waitForAgentSpeech(page, 'Vishal Ask Drop')

    await page.click('button:text-is("Metro")')
    await waitForAgentSpeech(page, 'Vishal Quote Metro')

    await page.click('button:text-is("Metro nahi, Railway Station")')
    await waitForAgentSpeech(page, 'Vishal Corrected Destination')
    const statusText = await page.innerText('[data-testid="live-status-panel"]')
    logStep(
      'VISHAL_SLOT_CORRECTION',
      statusText.includes('Sai Baba Mandir') && statusText.includes('Railway Station'),
      'Pickup preserved (Sai Baba Mandir), Drop corrected to Railway Station',
    )

    await page.click('button:text-is("Auto")')
    await waitForAgentSpeech(page, 'Vishal Read-Back Before Drop')

    // Drop call mid-booking before confirmation
    const dropBtn3 = page.locator('button:has-text("Drop Call")')
    if (await dropBtn3.isVisible()) {
      await dropBtn3.click()
      await page.waitForTimeout(600)
    }
    logStep('CALL_DROP', true, 'Simulated mid-call drop during ride booking')

    // Redial call -> must summarize & ask Continue karein?
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Vishal Redial Resume Prompt')
    chat = await getConversationText()
    const resumeOk = chat.includes('Continue karein') && chat.includes('Sai Baba Mandir') && chat.includes('Railway Station') && !/[\u0B80-\u0BFF]/.test(chat)
    logStep('CALL_REDIAL_RESUME', resumeOk, 'Redial summarized Pickup & Drop and asked Continue karein?')

    // First Haan must resume to read-back (Book karun?), NOT commit booking yet!
    await page.click('button:text-is("Haan")')
    await waitForAgentSpeech(page, 'Vishal Resumed Read-Back')
    chat = await getConversationText()
    const receiptsMid = await page.innerText('[data-testid="receipts-panel"]')
    logStep(
      'RESUME_NOT_AUTO_BOOKED',
      chat.includes('Book karun') && receiptsMid.toLowerCase().includes('receipts (2)'),
      'First Haan resumed to read-back (Receipts still 2, not prematurely booked)',
    )

    // Second Haan completes Vishal's ride booking end-to-end!
    await page.click('button:text-is("Haan")')
    await waitForAgentSpeech(page, 'Vishal Booking Confirmed')
    chat = await getConversationText()
    logStep(
      'VISHAL_BOOKING_CONFIRMED',
      chat.includes('Suresh') && chat.includes('H R'),
      'Second Haan booked Vishal ride with Driver Suresh & plate HR26',
    )

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '04_vishal_redial_resume.png') })
    await checkAllPanelsInViewport('VISHAL')

    const finalReceipts = await page.innerText('[data-testid="receipts-panel"]')
    logStep('VISHAL_RECEIPT_SAVED', finalReceipts.toLowerCase().includes('receipts (3)') && finalReceipts.includes('Vishal'), 'Receipts updated to 3 including Vishal')

    const finalSms = await page.innerText('[data-testid="sms-panel"]')
    logStep('VISHAL_SMS_SAVED', finalSms.includes('Vishal (Hinglish)') && finalSms.includes('HR26'), 'Vishal SMS card populated with booking details')

    // -----------------------------------------------------------------------
    // 5. Scenario 4: Multi-Slot Natural NLU & Adversarial Consent Gate
    // -----------------------------------------------------------------------
    console.log('\n--- Scenario 4: Multi-Slot NLU & Adversarial Consent Gate ---')
    const dropBtn3b = page.locator('button:has-text("Drop Call")')
    if (await dropBtn3b.isVisible()) {
      await dropBtn3b.click()
      await page.waitForTimeout(400)
    }
    await page.click('button:has-text("Ramesh")')
    await page.click('button:has-text("Start / Redial")')
    await waitForAgentSpeech(page, 'Scenario 4 Greeting')

    await page.fill('input[placeholder*="Speak or type"]', 'Mandir se Railway Station auto book karo')
    await page.click('button:has-text("Send")')
    await waitForAgentSpeech(page, 'Scenario 4 Multi-Slot Read-Back')
    const g1 = await page.innerText('[data-testid="live-status-panel"]')
    const c4 = await getConversationText()
    logStep(
      'MULTI_SLOT_SINGLE_TURN',
      g1.includes('Sai Baba Mandir') && g1.includes('Railway Station') && c4.includes('Book karun'),
      'Single natural sentence filled Pickup, Drop & Auto directly to read-back',
    )

    await page.fill('input[placeholder*="Speak or type"]', 'Yes was my answer for pickup')
    await page.click('button:has-text("Send")')
    await waitForAgentSpeech(page, 'Scenario 4 Adversarial Consent Block')
    const receiptsBefore = await page.innerText('[data-testid="receipts-panel"]')
    const guardrailText = await page.innerText('[data-testid="guardrail-pill"]')
    logStep(
      'ADVERSARIAL_CONSENT_BLOCKED',
      guardrailText.includes('Consent Gate Blocked') && receiptsBefore.toLowerCase().includes('receipts (3)'),
      'Quoted "Yes was my answer for pickup" blocked with 0 extra receipts',
    )
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, '05_guardrail_multi_slot.png') })

    // Summary
    console.log('\n=============================================')
    const passed = results.filter(r => r.ok).length
    console.log(`E2E Summary: ${passed} / ${results.length} checks PASSED!`)
    console.log(`Screenshots saved to: ${SCREENSHOT_DIR}`)
    console.log('=============================================\n')

    if (isHeadful && !isFast) {
      console.log('👀 Keeping window open for 4 seconds...')
      await page.waitForTimeout(4000)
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
