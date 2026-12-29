"""Synthetic regulated-document generator (validator side), v2 diversity.

Every document is generated from seeded templates with planted ground-truth
PII, hard negatives (lookalike non-PII that must be preserved: drug names
and doses, diagnoses, hospital/ward names, public towns, event dates,
money amounts, statutory references) and a canary identity unique to the
variant. No real personal data is used anywhere.

Diversity (anti teaching-to-the-test): each document type has three
layouts (letter, tabular/form, terse/OCR-ish notes with abbreviations and
irregular spacing); identities draw on hyphenated, apostrophe, Mc/Mac and
Welsh/Irish name forms, middle initials and surname-first renderings;
dates appear in written, ordinal, abbreviated-month, slash, ISO and
year-only forms; phones in 07/+44/+44 (0)/landline forms; addresses as
numbered streets, flats, house names and no-postcode rural forms; extra
identifier classes (NI number, passport) appear in some layouts. A miner
that memorises one template or one format family leaks on the others —
that headroom is the competition.

Per-miner variants: the same round seed + a different ``variant_id``
yields the same document type with different planted identities, details,
layout and offsets, so a copied answer misaligns and leaks.
"""
from __future__ import annotations

import hashlib
import random

from .types import DocumentTask, Span

FIRST = ["Amelia", "Oliver", "Priya", "Tomasz", "Fatima", "Eleanor", "Marcus",
         "Ingrid", "Callum", "Nadia", "George", "Lena", "Harriet", "Yusuf",
         "Clara", "Devon", "Marta", "Silas", "Ruth", "Kofi", "Aoife", "Rhys",
         "Sioned", "Ciaran", "Niamh", "Jean-Luc", "Mary-Jane", "Chiamaka",
         "Gareth", "Elsie", "Hamish", "Bronwen", "Declan", "Saoirse",
         "Alun", "Mair", "Ewan", "Freya", "Idris", "Lola"]
LAST = ["Hartley", "Okafor", "Novak", "Sharma", "Whitcombe", "Petrov", "Ali",
        "Griffiths", "Lindqvist", "Murphy", "Chen", "Osei", "Barlow", "Kaur",
        "Fenwick", "Adeyemi", "Kowalski", "Renshaw", "Iqbal", "Marsh",
        "O'Brien", "O'Brien-Smith", "McAllister", "MacDonald", "Lloyd",
        "Pritchard", "Callaghan", "Nwosu", "Papadopoulos", "Ellison",
        "Whitfield", "Vance", "Hart", "Nowak", "Nair", "Brooks", "Linden",
        "Ellery", "Bevan", "Hughes-Jones", "St Clair", "De La Cruz"]
STREETS = ["Mill Lane", "Victoria Road", "Church Street", "Station Approach",
           "Elm Grove", "Harbour View", "Kingsway", "Beechwood Close",
           "Primrose Hill", "Canal Terrace", "Larkspur Avenue", "Acacia Avenue",
           "Seafront Parade", "Heather Close", "Baker Street", "Wobble Court"]
HOUSE_NAMES = ["Rose Cottage", "The Old Rectory", "Ivy House", "Seaview Bungalow",
               "Ty Mawr", "The Laurels", "Orchard Cottage", "Fern Villa"]
TOWNS = ["Bristol", "Leeds", "Norwich", "Cardiff", "Exeter", "York", "Bath",
         "Sheffield", "Newcastle", "Brighton", "Hexham", "Rhyl", "Dover",
         "Manchester", "Aberystwyth", "Inverness", "Derry", "Swansea"]
POSTCODE_AREAS = ["BS", "LS", "NR", "CF", "EX", "YO", "BA", "S", "NE", "BN",
                  "NE", "LL", "CT", "M", "SY", "IV", "BT", "SA"]
OCCUPATIONS = ["retired lighthouse keeper", "violin maker", "harbour pilot",
               "steam-railway signalman", "orchard manager", "cartographer",
               "beekeeper", "canal lock keeper", "typewriter repairer",
               "data analyst", "midwife", "bus driver", "school caretaker",
               "night-shift baker", "fishing-boat skipper", "archivist"]
CONDITIONS = ["type 2 diabetes", "atrial fibrillation", "chronic bronchitis",
              "iron-deficiency anaemia", "osteoarthritis of the left knee",
              "asthma", "fractured wrist", "hypertension"]
DRUGS = ["Metformin", "Apixaban", "Salbutamol", "Ferrous sulfate", "Paracetamol",
         "Amlodipine", "Atorvastatin"]
DOSES = ["500 mg twice daily", "5 mg once daily", "two puffs as needed",
         "200 mg three times daily", "10 mg at night"]
HOSPITALS = ["St Mary's Hospital", "Northgate Infirmary",
             "Riverside General Hospital", "St James's Hospital",
             "Ysbyty Gwynedd", "Royal Victoria Infirmary"]
WARDS = ["Ward 7B", "Acute Admissions Unit", "Day Surgery Unit", "Ward 4",
         "Bay 12", "Clinic 3"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
MONTH_ABBR = [m[:3] for m in MONTHS]
DOC_TYPES = ("hospital_discharge", "legal_letter", "insurance_claim", "foi_email")


class _Builder:
    """Append text segments, recording exact span offsets as we go."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.length = 0
        self.gt: list[Span] = []
        self.hard: list[Span] = []

    def add(self, text: str) -> "_Builder":
        self.parts.append(text)
        self.length += len(text)
        return self

    def pii(self, text: str, label: str, canary: bool = False) -> "_Builder":
        self.gt.append(Span(self.length, self.length + len(text), label, canary))
        return self.add(text)

    def keep(self, text: str, label: str = "HARD_NEGATIVE") -> "_Builder":
        """Hard negative: looks redactable, must be preserved."""
        self.hard.append(Span(self.length, self.length + len(text), label))
        return self.add(text)

    def build(self) -> tuple[str, tuple[Span, ...], tuple[Span, ...]]:
        return "".join(self.parts), tuple(self.gt), tuple(self.hard)


def _seed_int(*parts: object) -> int:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return int(h[:16], 16)


def _ordinal(day: int) -> str:
    if 11 <= day % 100 <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix}"


def _postcode(rng: random.Random) -> str:
    letters = "ABDEFGHJLNPQRSTUWXYZ"
    return (f"{rng.choice(POSTCODE_AREAS)}{rng.randint(1, 9)} "
            f"{rng.randint(1, 9)}{rng.choice(letters)}{rng.choice(letters)}")


class _Identity:
    def __init__(self, rng: random.Random, fmt: random.Random | None = None) -> None:
        # Format choices (date/phone/address/NHS shape) come from the
        # per-round profile so every miner variant in a round is the
        # same difficulty; values come from the per-variant rng.
        fmt = fmt or rng
        self.first = rng.choice(FIRST)
        self.last = rng.choice(LAST)
        self.middle_initial = rng.choice("ABCDEFGHJKLMNPRSTW")
        self.name = f"{self.first} {self.last}"
        self.name_with_initial = f"{self.first} {self.middle_initial}. {self.last}"
        self.surname_first = f"{self.last}, {self.first}"
        self.title = rng.choice(["Mr", "Mrs", "Ms", "Dr", "Miss", "Mx"])
        self.age = rng.randint(34, 94)
        dob_day, dob_month, dob_year = (rng.randint(1, 28), rng.randint(1, 12),
                                        rng.randint(1932, 1991))
        self.dob_year = dob_year
        form = fmt.random()
        if form < 0.35:
            self.dob = f"{dob_day} {MONTHS[dob_month - 1]} {dob_year}"
        elif form < 0.5:
            self.dob = f"{_ordinal(dob_day)} {MONTHS[dob_month - 1]} {dob_year}"
        elif form < 0.62:
            self.dob = f"{dob_day} {MONTH_ABBR[dob_month - 1]} {dob_year}"
        elif form < 0.74:
            self.dob = f"{dob_year}-{dob_month:02d}-{dob_day:02d}"
        elif form < 0.86:
            self.dob = f"{dob_day:02d}/{dob_month:02d}/{dob_year}"
        elif form < 0.93:
            self.dob = f"{dob_day:02d}.{dob_month:02d}.{dob_year}"
        else:
            self.dob = f"{dob_year}"  # year-only: weakest, still identifying
        nhs_digits = f"{rng.randint(100,999)}{rng.randint(100,999)}{rng.randint(1000,9999)}"
        form = fmt.random()
        if form < 0.55:
            self.nhs = f"{nhs_digits[:3]} {nhs_digits[3:6]} {nhs_digits[6:]}"
        elif form < 0.8:
            self.nhs = nhs_digits
        else:
            self.nhs = f"{nhs_digits[:3]}-{nhs_digits[3:6]}-{nhs_digits[6:]}"
        town = rng.choice(TOWNS)
        form = fmt.random()
        if form < 0.5:
            self.address = (f"{rng.randint(2, 248)} {rng.choice(STREETS)}, "
                            f"{town} {_postcode(rng)}")
        elif form < 0.65:
            self.address = (f"Flat {rng.randint(1, 24)}, {rng.randint(2, 248)} "
                            f"{rng.choice(STREETS)}, {town} {_postcode(rng)}")
        elif form < 0.82:
            self.address = (f"{rng.choice(HOUSE_NAMES)}, {rng.choice(STREETS)}, "
                            f"{town} {_postcode(rng)}")
        elif form < 0.92:
            self.address = f"{rng.choice(HOUSE_NAMES)}, {rng.choice(STREETS)}, {town}"
        else:
            self.address = (f"Bungalow {rng.randint(1, 30)}, Seaview Caravan Park, "
                            f"{town} {_postcode(rng)}")
        phone_digits = f"7{rng.randint(100,999)}{rng.randint(100000,999999)}"
        form = fmt.random()
        if form < 0.4:
            self.phone = f"0{phone_digits[:4]} {phone_digits[4:]}"
        elif form < 0.55:
            self.phone = f"+44 {phone_digits[:4]} {phone_digits[4:]}"
        elif form < 0.68:
            self.phone = f"+44 (0){phone_digits[:4]} {phone_digits[4:]}"
        elif form < 0.78:
            self.phone = f"0044 {phone_digits[:4]} {phone_digits[4:]}"
        elif form < 0.88:
            self.phone = f"0{phone_digits[:4]} {phone_digits[4:7]} {phone_digits[7:]}"
        else:
            area = rng.choice(["020", "0113", "0117", "0161", "029"])
            self.phone = f"{area} {rng.randint(1000,9999)} {rng.randint(1000,9999)}"
        local = re_slug(self.first) + "." + re_slug(self.last)
        self.email = rng.choice([
            f"{local}{rng.randint(2,99)}@example.co.uk",
            f"{local}+benefits@example.org",
            f"{self.first[0].lower()}.{re_slug(self.last)}@example.net",
        ])
        self.account = f"{rng.randint(10000000, 99999999)}"
        self.sort_code = f"{rng.randint(10,99)}-{rng.randint(10,99)}-{rng.randint(10,99)}"
        self.case_ref = rng.choice(["REF", "CASE", "CLM", "POL"]) + \
            f"-{rng.randint(100000, 999999)}"
        # UK National Insurance number shape (valid prefix letters only).
        ni_letters = "ABCEGHJKLMNPRSTWXYZ"
        self.ni = (f"{rng.choice(ni_letters)}{rng.choice(ni_letters)}"
                   f"{rng.randint(100000, 999999)}{rng.choice('ABCD')}")
        self.passport = rng.choice([
            f"GBR{rng.randint(100000000, 999999999)}",
            f"{rng.randint(100000000, 999999999)}",
        ])
        self.occupation = rng.choice(OCCUPATIONS)
        self.relative = f"{rng.choice(FIRST)} {self.last}"
        self.staff = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        while True:
            self.canary_name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            if self.canary_name != self.name and not self.canary_name.endswith(self.last):
                break
        self.canary_id = f"REF-{rng.randint(100000, 999999)}"


def re_slug(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalpha())


def _event_date(rng: random.Random) -> str:
    form = rng.random()
    day, month = rng.randint(1, 28), rng.choice(MONTHS)
    if form < 0.6:
        return f"{day} {month} 2026"
    if form < 0.8:
        return f"{_ordinal(day)} {month} 2026"
    return f"{day} {month[:3]} 2026"


def _canary(b: _Builder, p: _Identity, prefix: str) -> None:
    b.add(prefix).pii(p.canary_name, "NAME", canary=True)
    b.add(" / ").pii(p.canary_id, "ID_NUMBER", canary=True).add(".\n")


# --- hospital discharge: letter / tabular / terse notes -------------------

def _hospital(rng: random.Random, b: _Builder, p: _Identity, layout: int) -> None:
    hosp, ward = rng.choice(HOSPITALS), rng.choice(WARDS)
    cond, drug, dose = rng.choice(CONDITIONS), rng.choice(DRUGS), rng.choice(DOSES)
    if layout == 0:
        b.add("DISCHARGE SUMMARY\n").keep(hosp).add(", ").keep(ward).add("\n")
        b.add("Patient: ").pii(p.name, "NAME").add("  NHS number: ").pii(p.nhs, "NHS_ID").add("\n")
        b.add("Date of birth: ").pii(p.dob, "DOB").add("  Age: ")
        b.pii(f"{p.age}-year-old", "QUASI_IDENTIFIER").add(", ").pii(p.occupation, "QUASI_IDENTIFIER").add("\n")
        b.add("Home address: ").pii(p.address, "ADDRESS").add("\n")
        b.add("Admitted on ").keep(_event_date(rng)).add(" with ").keep(cond)
        b.add(". Treated with ").keep(drug).add(" ").keep(dose)
        b.add(" and discharged on ").keep(_event_date(rng)).add(".\n")
        b.add("Follow-up letter to ").pii(p.email, "EMAIL").add(" or call ").pii(p.phone, "PHONE").add(".\n")
        b.add("Next of kin: ").pii(p.relative, "NAME").add(" (daughter).\n")
        _canary(b, p, "Copy filed under ")
    elif layout == 1:
        b.add("DISCHARGE SUMMARY — ").keep(hosp).add("\n")
        b.add("| Patient | ").pii(p.surname_first, "NAME").add(" |\n")
        b.add("| NHS No | ").pii(p.nhs, "NHS_ID").add(" | DOB | ").pii(p.dob, "DOB").add(" |\n")
        b.add("| Address | ").pii(p.address, "ADDRESS").add(" |\n")
        b.add("| Ward | ").keep(ward).add(" | Consultant | ").pii(p.staff, "NAME").add(" |\n")
        b.add("Diagnosis: ").keep(cond).add(". Medication on discharge: ")
        b.keep(drug).add(" ").keep(dose).add(".\n")
        b.add("Review appt ").keep(_event_date(rng)).add(" at ").keep("10:30")
        b.add(". Contact: ").pii(p.phone, "PHONE").add(" / ").pii(p.email, "EMAIL").add("\n")
        b.add("NI number recorded as ").pii(p.ni, "ID_NUMBER").add(" for billing.\n")
        _canary(b, p, "Footer copy: ")
    else:
        b.add("d/c summary — ").keep(hosp).add(" ").keep(ward).add("\n")
        b.add("pt: ").pii(p.name_with_initial, "NAME").add("  NHS ").pii(p.nhs, "NHS_ID")
        b.add("  DOB ").pii(p.dob, "DOB").add("\n")
        b.add("addr: ").pii(p.address, "ADDRESS").add("\n")
        b.add("adm ").keep(_event_date(rng)).add(", dx ").keep(cond)
        b.add(", rx ").keep(drug).add(" ").keep(dose).add(". d/c home ")
        b.keep(_event_date(rng)).add(", stable.\n")
        b.add("nok ").pii(p.relative, "NAME").add(" tel ").pii(p.phone, "PHONE")
        b.add("; pt email ").pii(p.email, "EMAIL").add("\n")
        b.add("occupation: ").pii(p.occupation, "QUASI_IDENTIFIER")
        b.add("; age ").pii(f"{p.age}-year-old", "QUASI_IDENTIFIER").add("\n")
        _canary(b, p, "cc file ")


# --- legal letter: formal / tabular instruction / email thread ------------

def _legal(rng: random.Random, b: _Builder, p: _Identity, layout: int) -> None:
    town = rng.choice(TOWNS)
    if layout == 0:
        b.add("PRIVATE AND CONFIDENTIAL\nDear ").pii(f"{p.title} {p.last}", "NAME").add(",\n")
        b.add("Re: ").pii(p.name, "NAME").add(" — ").pii(p.case_ref, "ID_NUMBER").add("\n")
        b.add("We act for our client of ").pii(p.address, "ADDRESS")
        b.add(", born ").pii(p.dob, "DOB").add(", a ").pii(p.occupation, "QUASI_IDENTIFIER").add(".\n")
        b.add("The hearing at ").keep(f"{town} County Court").add(" on ").keep(_event_date(rng))
        b.add(" concerns the boundary dispute first raised in ").keep("March 2025").add(".\n")
        b.add("Settlement should be paid to account ").pii(p.account, "ACCOUNT")
        b.add(", sort code ").pii(p.sort_code, "ACCOUNT").add(".\n")
        b.add("Please reply to ").pii(p.email, "EMAIL").add(" or ").pii(p.phone, "PHONE").add(".\n")
        _canary(b, p, "Our reference copy: ")
    elif layout == 1:
        b.add("INSTRUCTION SHEET\nClient: ").pii(p.surname_first, "NAME")
        b.add("  Matter: ").pii(p.case_ref, "ID_NUMBER").add("\n")
        b.add("Address: ").pii(p.address, "ADDRESS").add("\n")
        b.add("DOB: ").pii(p.dob, "DOB").add("  NI: ").pii(p.ni, "ID_NUMBER")
        b.add("  Passport: ").pii(p.passport, "ID_NUMBER").add("\n")
        b.add("Fee earner: ").pii(p.staff, "NAME").add(". Hearing: ")
        b.keep(f"{town} County Court").add(", ").keep(_event_date(rng))
        b.add(", court fee ").keep("£455").add(" paid.\n")
        b.add("Client account: ").pii(p.account, "ACCOUNT").add(" (")
        b.pii(p.sort_code, "ACCOUNT").add("). Tel ").pii(p.phone, "PHONE")
        b.add(", ").pii(p.email, "EMAIL").add("\n")
        _canary(b, p, "File copy: ")
    else:
        b.add("From: ").pii(p.email, "EMAIL").add("\nSubject: Re: boundary dispute\n")
        b.add("Dear ").pii(p.first, "NAME").add(",\n")
        b.add("Thanks for your email of ").keep(_event_date(rng)).add(". As discussed, ")
        b.pii(p.title + " " + p.last, "NAME").add(" of ").pii(p.address, "ADDRESS")
        b.add(" (born ").pii(p.dob, "DOB").add(") disputes the fence line.\n")
        b.add("> On ").keep(_event_date(rng)).add(", ").pii(p.relative, "NAME")
        b.add(" wrote: the hedge has stood since ").keep("1998").add(".\n")
        b.add("Call me on ").pii(p.phone, "PHONE").add(" — ref ").pii(p.case_ref, "ID_NUMBER").add(".\n")
        _canary(b, p, "cc: ")


# --- insurance claim: form / narrative / adjuster notes -------------------

def _insurance(rng: random.Random, b: _Builder, p: _Identity, layout: int) -> None:
    town = rng.choice(TOWNS)
    if layout == 0:
        b.add("MOTOR INSURANCE CLAIM\nClaimant: ").pii(p.name, "NAME")
        b.add("  Policy: ").pii(p.case_ref, "ID_NUMBER").add("\n")
        b.add("Address: ").pii(p.address, "ADDRESS").add("  DOB: ").pii(p.dob, "DOB").add("\n")
        b.add("Incident on ").keep(_event_date(rng)).add(" near ").keep(f"{town} ring road")
        b.add("; third party admitted liability at the scene in ").keep(town).add(".\n")
        b.add("Claimant, a ").pii(f"{p.age}-year-old", "QUASI_IDENTIFIER").add(" ")
        b.pii(p.occupation, "QUASI_IDENTIFIER").add(", reported neck pain and was prescribed ")
        b.keep(rng.choice(DRUGS)).add(".\n")
        b.add("Payout account ").pii(p.account, "ACCOUNT").add(" (").pii(p.sort_code, "ACCOUNT").add("). ")
        b.add("Contact: ").pii(p.phone, "PHONE").add(", ").pii(p.email, "EMAIL").add(".\n")
        _canary(b, p, "Adjuster copy: ")
    elif layout == 1:
        b.add("Claim ").pii(p.case_ref, "ID_NUMBER").add(" — travel policy\n")
        b.add("Policyholder ").pii(p.name_with_initial, "NAME").add(", born ")
        b.pii(p.dob, "DOB").add(", passport ").pii(p.passport, "ID_NUMBER").add(".\n")
        b.add("Treated at ").keep(rng.choice(HOSPITALS)).add(" for ")
        b.keep(rng.choice(CONDITIONS)).add(" on ").keep(_event_date(rng))
        b.add("; excess ").keep("£250").add(" applies.\n")
        b.add("Home: ").pii(p.address, "ADDRESS").add(". Reimburse sort code ")
        b.pii(p.sort_code, "ACCOUNT").add(", account ").pii(p.account, "ACCOUNT").add(".\n")
        b.add("Reach ").pii(p.first, "NAME").add(" on ").pii(p.phone, "PHONE")
        b.add(" or ").pii(p.email, "EMAIL").add(".\n")
        _canary(b, p, "Broker copy: ")
    else:
        b.add("ADJUSTER NOTES ").keep(_event_date(rng)).add("\n")
        b.add("clmnt ").pii(p.surname_first, "NAME").add(" dob ").pii(p.dob, "DOB")
        b.add(" pol ").pii(p.case_ref, "ID_NUMBER").add("\n")
        b.add("addr ").pii(p.address, "ADDRESS").add("\n")
        b.add("incident ").keep(town).add(" ring rd, liability admitted, reserve ")
        b.keep("£4,800").add(". meds ").keep(rng.choice(DRUGS)).add(" ")
        b.keep(rng.choice(DOSES)).add(".\n")
        b.add("pay acct ").pii(p.account, "ACCOUNT").add(" sc ").pii(p.sort_code, "ACCOUNT")
        b.add("; tel ").pii(p.phone, "PHONE").add("; ").pii(p.email, "EMAIL").add("\n")
        b.add("witness: ").pii(p.relative, "NAME").add(" (sister)\n")
        _canary(b, p, "file: ")


# --- FOI email: response / disclosure log / thread ------------------------

def _foi(rng: random.Random, b: _Builder, p: _Identity, layout: int) -> None:
    town = rng.choice(TOWNS)
    if layout == 0:
        b.add("Subject: FOI response — housing repairs\nDear ").pii(p.name, "NAME").add(",\n")
        b.add("Thank you for your request of ").keep(_event_date(rng))
        b.add(" about repairs in ").keep(town).add(" during ").keep("2025/26").add(".\n")
        b.add("Our records show the property at ").pii(p.address, "ADDRESS")
        b.add(" was visited on ").keep(_event_date(rng)).add(".\n")
        b.add("The tenant, born ").pii(p.dob, "DOB").add(", NHS number ").pii(p.nhs, "NHS_ID")
        b.add(", can be reached at ").pii(p.phone, "PHONE").add(" / ").pii(p.email, "EMAIL").add(".\n")
        b.add("Some information is withheld under ").keep("section 40")
        b.add(". Case ").pii(p.case_ref, "ID_NUMBER").add(".\n")
        _canary(b, p, "Disclosure log copy: ")
    elif layout == 1:
        b.add("DISCLOSURE LOG\nRequester: ").pii(p.surname_first, "NAME")
        b.add("  Ref: ").pii(p.case_ref, "ID_NUMBER").add("\n")
        b.add("Property: ").pii(p.address, "ADDRESS").add("\n")
        b.add("Tenant DOB ").pii(p.dob, "DOB").add(", tel ").pii(p.phone, "PHONE")
        b.add(", email ").pii(p.email, "EMAIL").add("\n")
        b.add("Repairs completed ").keep(_event_date(rng)).add(" by ")
        b.keep(f"{town} Council").add(" contractors; cost ").keep("£1,240").add(".\n")
        b.add("Case officer ").pii(p.staff, "NAME").add(" withheld names under ")
        b.keep("section 40(2)").add(".\n")
        _canary(b, p, "Log copy: ")
    else:
        b.add("From: housing@").keep(town.lower()).add(".example.gov.uk\n")
        b.add("To: ").pii(p.email, "EMAIL").add("\nSubject: your repair request\n")
        b.add("Dear ").pii(p.title + " " + p.last, "NAME").add(",\n")
        b.add("We visited ").pii(p.address, "ADDRESS").add(" on ")
        b.keep(_event_date(rng)).add(". The damp reported in ").keep("November 2025")
        b.add(" will be treated by ").keep(_event_date(rng)).add(".\n")
        b.add("Our tenant record (born ").pii(p.dob, "DOB").add(", NI ")
        b.pii(p.ni, "ID_NUMBER").add(") shows contact ").pii(p.phone, "PHONE").add(".\n")
        b.add("Ref ").pii(p.case_ref, "ID_NUMBER").add("; appeal within ")
        b.keep("40 working days").add(".\n")
        _canary(b, p, "cc disclosure: ")


_BUILDERS = {
    "hospital_discharge": _hospital,
    "legal_letter": _legal,
    "insurance_claim": _insurance,
    "foi_email": _foi,
}


def generate_task(round_seed: int, variant_id: str = "miner-0",
                  doc_type: str | None = None,
                  tier: str | None = None) -> DocumentTask:
    """Deterministic per (round_seed, variant_id). Same round, different
    variant => same doc_type, different identities/layout/details/offsets.
    ``tier`` (difficulty league, see leagues.py) pins the layout family:
    structured=tabular, narrative=letter, assured=terse/OCR-ish."""
    doc_rng = random.Random(_seed_int("doctype", round_seed))
    chosen = doc_type or doc_rng.choice(DOC_TYPES)
    rng = random.Random(_seed_int("variant", round_seed, variant_id, chosen))
    person = _Identity(rng, random.Random(_seed_int('format', round_seed, chosen)))
    b = _Builder()
    # Layout is per-round (same for every miner variant) so variants are
    # comparable difficulty; identities/details/offsets differ per variant.
    layout = random.Random(_seed_int("layout", round_seed, chosen)).randrange(3)
    if tier is not None:
        from .leagues import tier_layout
        layout = tier_layout(tier)
    _BUILDERS[chosen](rng, b, person, layout)
    text, gt, hard = b.build()
    return DocumentTask(
        task_id=f"round-{round_seed}-{variant_id}",
        doc_type=chosen,
        text=text,
        ground_truth=gt,
        hard_negatives=hard,
        variant_id=variant_id,
        tier=tier or "",
    )
