Build prompt: Native-language voice agent

Build a voice agent for rides, food orders, and ration-card renewal. All flows work over a plain keypad-phone call, with voice alone.

Section 0. Scope

Hindi and Tamil. Live telephony, ASR, and TTS. Mock all other services. Fixtures represent Indirapuram, Ghaziabad. Save receipts to an on-screen SMS simulator in the caller's language. Display digits and read each receipt aloud.

Section 1. Fixtures

Landmarks: Sai Baba Mandir (alias "mandir"), Sharma ji ki Dukaan (alias "kirana"), Rajiv Chowk Metro (alias "metro station"), Indira Nagar Gate, Railway Station (alias "station").

Restaurants: Sharmaji Ka Dhaba: thali ₹120, dal ₹60, two roti ₹40, 30 minutes. Annapurna Mess: dosa ₹60, idli ₹40, curd rice ₹50, 25 minutes. Bhairo Chaat House: samosa ₹15, pani puri ₹40, aloo tikki ₹30, 20 minutes.

Rides: Auto ₹80, 6 minutes. Car ₹210, 4 minutes. Driver Suresh, plate HR26 TK 4371.

Paperwork: Ram Kumar Sharma; card 44556677; near Sai Baba Mandir; mobile 98765 43210; mock ID MOCK-ID-1234. Reference RC-2024-1251. Demo helpline 1800 000 0000.

Caller registry: Ramesh +91 98100 00001; Lakshmi +91 98100 00002; Vishal +91 98100 00003.

Section 2. Users and agent rules

Ramesh, 58, speaks Haryanvi Hindi with English words and struggles to read SMS. Lakshmi, 67, speaks slow, soft Tamil and needs repetition and two confirmations. Vishal, 34, is visually impaired and prefers fast, concise Hinglish. Expect traffic and TV noise.

Open with "Namaste! வணக்கம்!" Greet repeat callers by name. Ask new callers for theirs. A mixed Hindi–Tamil opening gets Hindi. English inside Hindi keeps Hindi. A clear switch to Tamil changes the next reply. Mirror subsequent turns.

Use respectful language, including "aap" in Hindi. Keep sentences within 15 spoken words. Ask one question, then pause. Offer at most three choices. Read back critical details before committing. Speak amounts and times naturally, phone and card numbers digit by digit, and plates and references character by character. Finish one task before starting another.

Section 3. Voice flows

Ride: Ask pickup, then destination. Ask for a landmark if vague. Offer two numbered matches if ambiguous. Quote fare and ETA for each ride. After selection, read back pickup, destination, vehicle, and fare. Ask "Book karun?" On "haan," book once. Speak driver, plate, and ETA. Save and read the receipt.

Food: Ask delivery area. List three restaurants with sample prices. Repeat the cart and total after each addition. Confirm the delivery address separately. Read back restaurant, items, address, total, and ETA. Commit after explicit approval. Speak confirmation and read the receipt.

Paperwork: Confirm ration-card renewal. Collect and confirm each synthetic field individually. Save a mock draft. Speak the reference and demo next step. Save and read a DEMO receipt with the reference and helpline. For unknown tasks, speak the demo helpline digit by digit.

Section 4. Recovery

For confidence below 0.7, ask a narrower question once. After two failures on the same slot, offer numbered choices. After two obscured pickups, offer two landmarks and wait. Correct only the changed slot.

Start a five-second silence timer after playback. Re-prompt once. On the second timeout, tell the caller to redial within 30 minutes, end the call, and create one simulated callback record with number, language, and pending step.

Stop audible playback within 300 ms of interruption onset. Save dropped-call state by number for 30 minutes. On redial, summarize and ask to resume. Resume consent and booking approval are separate turns.

Section 5. Acceptance calls

Call 1, Ramesh: "Auto book karna hai." Two obscured pickups trigger a narrower retry, then numbered landmarks. Choose Mandir, Railway Station, then Auto. Approve after read-back. Hear Suresh, plate, and Hindi receipt.

Call 2, Lakshmi: Open with "வணக்கம்… khana order karna hai." Get Hindi, then say "தமிழில் பேசுங்கள்." Continue in Tamil. Order one thali from Sharmaji Ka Dhaba near Mandir. Confirm address, then approve the ₹120 order separately. Hear 30-minute ETA and Tamil receipt.

Call 3, Vishal: Say "Ghar se," give Mandir, then correct Metro to Railway Station. Choose Auto and approve. Hear booking confirmation within 90 seconds of connection.

Call 4, Reconnect: Interrupt twice. Verify both stops within 300 ms. Choose Auto, drop before read-back, and redial after two minutes. First yes resumes. Second yes after read-back books once.

Call 5, Paperwork: Confirm all five fields individually. Verify the saved draft, spoken reference, and matching DEMO receipt.
