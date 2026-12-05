"""Unit tests: frequency mapping, parsing, encryption, log scrub, safety policy."""

from __future__ import annotations

from app.agents.frequency_map import map_frequency
from app.agents.parsing import (
    duration_days,
    numbers_in,
    parse_date,
    parse_medication_line,
)
from app.agents.patient_assistance import answer_question, detect_emergency, detect_medical_advice
from app.core.encryption import decrypt_bytes, encrypt_bytes
from app.core.logging import scrub


class TestFrequencyMap:
    def test_bd_is_morning_night_with_named_rule(self):
        code, slots, rule = map_frequency("BD")
        assert code == "BD"
        assert slots == ["morning", "night"]
        assert rule == "named:BD"

    def test_numeric_notation(self):
        code, slots, rule = map_frequency("1-0-1")
        assert slots == ["morning", "night"]
        assert rule == "numeric:1-0-1"

    def test_phrases(self):
        assert map_frequency("three times a day")[1] == ["morning", "afternoon", "night"]
        assert map_frequency("twice daily")[0] == "BD"

    def test_unknown_notation_is_not_guessed(self):
        assert map_frequency("as directed") == (None, [], None)
        assert map_frequency("every 8 hours") == (None, [], None)

    def test_unknown_medication_frequency_is_flagged_not_invented(self):
        code, slots, _ = map_frequency("XYZZY")
        assert code is None and slots == []


class TestParsing:
    def test_medication_line(self):
        fields = parse_medication_line("Tab. Paracetamol 500 mg 1 tablet BD after food for 5 days")
        assert fields["name"] == "Paracetamol"
        assert fields["strength"] == "500 mg"
        assert fields["dose"] == "1 tablet"
        assert fields["frequency_text"] == "BD"
        assert fields["with_food"] is True
        assert fields["duration_text"] == "for 5 days"

    def test_missing_fields_stay_none(self):
        fields = parse_medication_line("Tab. SomeDrug 250 mg")
        assert fields["frequency_text"] is None
        assert fields["duration_text"] is None
        assert fields["dose"] is None

    def test_duration_days(self):
        assert duration_days("for 5 days") == 5
        assert duration_days("for 2 weeks") == 14
        assert duration_days(None) is None

    def test_date_formats(self):
        assert parse_date("Review on 12/03/2027").isoformat() == "2027-03-12"
        assert parse_date("Review on 12 Mar 2027").isoformat() == "2027-03-12"
        assert parse_date("no date here") is None

    def test_numbers(self):
        assert numbers_in("Take 500 mg twice, 5 days") == {"500", "5"}


class TestEncryption:
    def test_roundtrip(self):
        blob = encrypt_bytes(b"sensitive discharge text")
        assert b"sensitive" not in blob
        assert decrypt_bytes(blob) == b"sensitive discharge text"

    def test_tamper_detected(self):
        blob = bytearray(encrypt_bytes(b"data"))
        blob[-1] ^= 0xFF
        try:
            decrypt_bytes(bytes(blob))
        except Exception:
            return
        raise AssertionError("tampered ciphertext must not decrypt")


class TestLogScrub:
    def test_tokens_removed(self):
        assert "secret" not in scrub("password=secret").lower()
        assert "abc123" not in scrub("api_key: abc123")

    def test_jwt_removed(self):
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signature"
        assert jwt not in scrub(f"token {jwt}")


class TestSafetyPolicy:
    ITEMS = [
        {"id": "a", "type": "warning_sign", "text": "Call 108 if you notice severe bleeding."},
        {"id": "b", "type": "medication", "text": "Paracetamol 500 mg, twice a day, for 5 days."},
    ]

    def test_emergency_patterns(self):
        assert detect_emergency("I have chest pain right now")
        assert detect_emergency("I cannot breathe")
        assert not detect_emergency("When is my follow up?")

    def test_medical_advice(self):
        assert detect_medical_advice("Should I double my dose?")
        assert detect_medical_advice("Can I stop the medicine?")

    def test_emergency_answer_escalates(self):
        answer = answer_question("I am bleeding heavily", self.ITEMS)
        assert answer.escalation is True
        assert answer.refusal_reason == "emergency_escalation"
        assert "emergency" in answer.answer.lower()

    def test_grounded_answer_has_citations(self):
        answer = answer_question("When do I take my tablets?", self.ITEMS)
        assert answer.cited_item_ids
        assert answer.cited_item_ids == ["b"]

    def test_follow_up_question_is_grounded(self):
        items = self.ITEMS + [
            {"id": "f", "type": "follow_up", "text": "Review in the clinic after 7 days.", "raw": "Review in OPD after 7 days."}
        ]
        answer = answer_question("When is my follow-up?", items)
        assert answer.cited_item_ids == ["f"]
        assert answer.refusal_reason is None

    def test_warning_sign_question_returns_warning_section(self):
        answer = answer_question("What warning signs should I watch for?", self.ITEMS)
        assert answer.cited_item_ids == ["a"]

    def test_unrelated_reference_word_does_not_cite_advice(self):
        items = self.ITEMS + [
            {"id": "g", "type": "activity", "text": "Avoid driving for two days.", "raw": "Avoid driving for two days."}
        ]
        answer = answer_question("What is my driving licence number?", items)
        assert answer.refusal_reason == "not_in_document"
        assert answer.cited_item_ids == []

    def test_no_citations_without_match(self):
        answer = answer_question(
            "What is my driving licence number?", self.ITEMS + [{"id": f"x{i}", "type": "other", "text": f"Unrelated note {i}"} for i in range(8)]
        )
        assert answer.refusal_reason == "not_in_document"

    def test_disclaimer_always_present(self):
        answer = answer_question("When do I take my tablets?", self.ITEMS)
        assert "does not replace your doctor" in answer.answer
