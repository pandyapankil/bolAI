"""Price discovery must never become implicit approval, even across a redial."""
import pytest

from backend import config, db, session_manager as calls
from backend.dialogue import fixtures_loader
from backend.dialogue.engine import DialogueEngine
from backend.dialogue.formatter import format_tts_text

PHONE = '+919810000003'


@pytest.fixture
def ride():
    engine = DialogueEngine()
    session = engine.start_call(PHONE).session

    def say(text, **kwargs):
        return engine.process_turn(session, text, **kwargs)

    for phrase in ('Ride chahiye', 'Mandir', 'Metro', 'Metro nahi, Railway Station'):
        say(phrase)
    assert session.sub_step == 'select_vehicle'
    return session, say


def test_default_fares_keep_the_original_numbering(ride):
    session, say = ride
    assert [q['fare'] for q in session.to_dict()['ride_options']] == [80, 210]
    assert '₹130' in say('Kitna farak hai?').reply
    assert '₹210' in say('Car kitni mehengi hai?').reply
    assert session.ride_type is None
    assert '₹210' in say('2').reply
    assert '₹80' in say('1').reply
    assert session.ride_type == 'auto'
    assert not session.booking_committed


def test_provider_questions_never_choose_or_approve(ride):
    session, say = ride
    assert 'Raahi' not in say('Compare fares', confidence=0.69).reply
    assert 'Raahi' in say('Compare fares').reply
    assert [q['fare'] for q in session.to_dict()['ride_options']] == [80, 95, 210]
    for phrase, expected, excluded in [
        ('Kaunsa sasta hai?', ('1. Savera', '₹80'), '₹95'),
        ('Jaldi kaunsa aayega?', ('2. Raahi', '₹95'), '₹210'),
        ('₹100 ke andar', ('₹80', '₹95'), '₹210'),
        ('under 95 rupees', ('₹80',), '₹95'),
        ('₹1', ('budget',), 'Book karun'),
        ('Uber ka fare?', ('demo',), '₹'),
        ('Car under ₹100?', ('budget',), '₹80'),
        ('Kitna difference hai?', ('₹15', '3 minutes'), '₹210'),
        ('Safar aur Raahi mein kitna farak hai?', ('₹115', 'Raahi'), 'Savera'),
        ('Car kitni mehengi hai?', ('₹210', '₹130'), 'Book karun'),
        ('Auto aur car mein kitna difference hai?', ('₹130', 'Safar'), 'Raahi'),
        ('Raahi auto ka kiraya?', ('2. Raahi', '₹95'), 'Savera'),
        ('Which has AC?', ('AC',), '₹'),
        ('Auto', ('Savera', 'Raahi'), 'Book karun'),
        ('haan', ('Savera', 'Raahi'), 'Book karun'),
    ]:
        result = say(phrase, confidence=0.95)
        assert all(word in result.reply for word in expected), (phrase, result.reply)
        assert excluded not in result.reply
        assert result.receipt is None and result.sms is None
        assert session.sub_step == 'select_vehicle' and session.ride_type is None


@pytest.mark.parametrize('words, provider, fare', [
    ('Sasta wala book karo', 'Savera', 80), ('Book the fastest', 'Raahi', 95),
    ('option two', 'Raahi', 95), ('3', 'Safar', 210), ('Raahi', 'Raahi', 95),
    ('जल्दी वाला', 'Raahi', 95), ('सस्ता वाला बुक करो', 'Savera', 80),
])
def test_provider_choice_requires_a_separate_yes(ride, words, provider, fare):
    session, say = ride
    say('Compare fares')
    readback = say(words)
    assert session.sub_step == 'confirm_booking' and readback.receipt is None
    assert all(x in readback.reply for x in ('Sai Baba Mandir', 'Railway Station', provider, f'₹{fare}'))
    assert say('Haan, ruko').receipt is None
    assert say('repeat').reply == readback.reply
    assert say('yes, tell me the price').receipt is None
    assert say('book the cheapest?', confidence=0.99).receipt is None
    assert say('haan', is_obscured=True).receipt is None
    assert session.ride_provider == provider
    booked = say('Haan, book kar do')
    assert booked.receipt['payload']['provider'] == provider
    assert booked.receipt['payload']['fare'] == fare
    assert provider in booked.sms and provider in booked.reply
    assert say('yes, book it').receipt is None


def test_correction_cancel_and_missing_providers(ride, monkeypatch):
    session, say = ride
    data = fixtures_loader._DATA
    quotes = data['demo_ride_quotes']
    monkeypatch.setitem(data, 'demo_ride_quotes', [])
    assert '₹80' in say('Compare fares').reply
    assert not session.provider_quotes
    monkeypatch.setitem(data, 'demo_ride_quotes', [{**quotes[0], 'fare': None}, *quotes[1:]])
    offers = say('Compare fares').reply
    assert '1. Raahi' in offers and 'Savera' not in offers
    say('Raahi')
    assert '₹210' in say('Raahi nahi Safar').reply
    assert session.ride_provider == 'Safar'
    corrected = say('Railway Station nahi Metro')
    assert 'Rajiv Chowk Metro' in corrected.reply and 'Safar' in corrected.reply
    assert not say('cancel').receipt
    assert not session.provider_quotes and not session.ride_provider
    assert not say('haan').receipt


def test_language_switch_keeps_numbering_and_fare(ride):
    session, say = ride
    assert 'Raahi' in say('किराए की तुलना करो').reply
    for command, unit in [('தமிழில் பேசுங்கள்', 'நிமிடம்'), ('मराठीत बोला', 'मिनिटे')]:
        menu = say(command).reply
        assert '2. Raahi' in menu and '₹95' in menu and unit in menu
        speech = format_tts_text(menu, session.language)
        assert not any(ch.isdigit() for ch in speech)
    assert 'Raahi' in say('2').reply
    assert 'Raahi' in say('தமிழில் பேசுங்கள்').reply
    assert '₹95' in say('ஆம்').sms


def test_redial_uses_original_offer_and_persists_once(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', str(tmp_path / 'fares.db'))
    monkeypatch.setattr(config, 'FULFILLMENT_WEBHOOK_URL', '')
    db.init_db()
    session, _, _ = calls.get_or_start_session(PHONE)
    for phrase in ('Ride chahiye', 'Mandir', 'Station', 'Compare fares', '2', 'Haan, ruko'):
        assert calls.process_turn(session.session_id, phrase).receipt is None
    calls.process_drop(session.session_id)
    monkeypatch.setitem(fixtures_loader._DATA, 'demo_ride_quotes', [])
    resumed, _, _ = calls.get_or_start_session(PHONE)
    assert not resumed.to_dict()['ride_options']
    readback = calls.process_turn(resumed.session_id, 'haan')
    assert 'Raahi' in readback.reply and '₹95' in readback.reply
    assert db.get_receipts() == [] and db.get_sms() == []
    result = calls.process_turn(resumed.session_id, 'yes, book it')
    assert result.receipt['payload']['eta_minutes'] == 3
    assert calls.process_turn(resumed.session_id, 'haan') is None
    assert len(db.get_receipts()) == len(db.get_sms()) == 1
    assert 'Raahi' in db.get_sms()[0]['body']
