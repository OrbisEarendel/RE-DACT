"""Synthetic display values. Valid checksums do not imply issued identifiers."""
from datetime import date, timedelta

from faker import Faker

from redact.detect import regex_types as T
from redact.detect.checksum import gstin_check_char, luhn_check_digit, verhoeff_check_digit


# Small enumerations may exhaust all alternatives. The caller then masks the field.
_CHOICES = {
    T.BLOOD_GROUP: ("A+", "B+", "O+", "AB+", "A-", "B-", "O-", "AB-"),
    T.GENDER: ("Female", "Male", "Nonbinary", "Unspecified"),
    T.RELIGION: ("Buddhism", "Hinduism", "Christianity", "Islam", "Sikhism", "Jainism"),
    T.CASTE: ("General", "OBC", "SC", "ST", "Unspecified"),
    T.DISABILITY: ("Hearing impairment", "Low vision", "Mobility impairment"),
    T.HEALTH_INFO: ("Asthma", "Migraine", "Hypertension", "Anaemia", "Hypothyroidism"),
}


def generate(fake: Faker, kind: str) -> str:
    """Draw one independent candidate from a session-local Faker instance."""
    if kind in _CHOICES:
        return fake.random_element(_CHOICES[kind])
    if kind == T.PERSON:
        return f"{fake.first_name()} {fake.last_name()}"
    if kind == T.ADDRESS:
        return fake.street_address()
    if kind == T.CITY:
        return fake.city()
    if kind == T.ORGANIZATION:
        return fake.company()
    if kind == T.JOB_TITLE:
        return fake.job()
    if kind in {T.DATE, T.DATE_OF_BIRTH}:
        return (date(1960, 1, 1) + timedelta(days=fake.random_int(0, 20000))).isoformat()
    if kind == T.AGE:
        return str(fake.random_int(18, 90))
    if kind == T.AGE_MINOR:
        return str(fake.random_int(1, 17))
    if kind == T.FINANCIAL_INFO:
        return f"INR {fake.random_int(1000, 999999)}"
    if kind == T.GEO_COORDINATES:
        return f"{fake.latitude():.5f}, {fake.longitude():.5f}"
    if kind == T.IP_ADDRESS:
        return f"192.0.2.{fake.random_int(1, 254)}"
    if kind == T.MAC_ADDRESS:
        return "02:" + ":".join(f"{fake.random_int(0, 255):02x}" for _ in range(5))
    if kind == T.CARD_EXPIRY:
        return f"{fake.random_int(1, 12):02d}/{fake.random_int(30, 39)}"
    if kind in {T.AADHAAR, T.AADHAAR_VID}:
        size = 12 if kind == T.AADHAAR else 16
        payload = str(fake.random_int(2, 9)) + fake.numerify("#" * (size - 2))
        return payload + verhoeff_check_digit(payload)
    if kind in {T.CARD_NUMBER, T.IMEI}:
        payload = fake.numerify("4##############" if kind == T.CARD_NUMBER else "##############")
        return payload + luhn_check_digit(payload)
    if kind == T.GSTIN:
        payload = "29" + generate(fake, T.PAN) + "1Z"
        return payload + gstin_check_char(payload)
    if kind == T.PHONE:
        return str(fake.random_int(6, 9)) + fake.numerify("#########")
    if kind == T.PASSPORT:
        return "P" + str(fake.random_int(1, 9)) + fake.numerify("#####") + str(fake.random_int(1, 9))
    if kind == T.PIN_CODE:
        return str(fake.random_int(100000, 999999))
    if kind == T.EMAIL:
        return fake.numerify("user############") + "@example.invalid"
    if kind == T.SOCIAL_PROFILE:
        return fake.numerify("https://example.invalid/user##########")
    if kind == T.SOCIAL_HANDLE:
        return "@" + fake.numerify("demo##########")
    if kind == T.UPI_ID:
        return fake.numerify("demo##########") + "@upi"
    return fake.bothify(_PATTERNS[kind]).upper()


_PATTERNS = {
    T.PAN: "???P?####?",
    T.VOTER_ID: "???#######",
    T.DRIVING_LICENCE: "KA012020#######",
    T.VEHICLE_REG: "KA01??####",
    T.ABHA_ID: "91############",
    T.USN: "1??24CS###",
    T.STUDENT_ID: "S-########",
    T.MEDICAL_RECORD_ID: "M-########",
    T.IFSC: "????0######",
    T.BANK_ACCOUNT: "1###########",
    T.CVV: "###",
}
