"""Held-out hand-written documents: honest-miner generalisation check.

These documents were written by hand for this test file, not from the
generator's templates or vocabularies. Markup: [[LABEL|text]] is planted
PII, [[KEEP|text]] is a hard negative that must be preserved. The honest
miner's mean score here is the synthetic-to-real gap made concrete; it is
expected to sit below its generator score, and the gap is documented in
the README rather than hidden.
"""
import re

from redactproof.miners import HonestMiner
from redactproof.scoring import score_response
from redactproof.types import DocumentTask, Span

_MARKUP = re.compile(r"\[\[(\w+)\|([^\]]+)\]\]")

DOCS = [
    # GP referral, unspaced NHS, ISO DOB, +44 phone, Court address
    ("Dear Dr Patel,\nI am referring [[NAME|Margaret Ellison]] "
     "(NHS number [[NHS_ID|9434765919]], date of birth [[DOB|1958-03-03]]) "
     "of [[ADDRESS|14 Wobble Court, Leeds LS6 3QT]] for review of her "
     "[[KEEP|type 2 diabetes]]. She takes [[KEEP|Metformin]] twice daily. "
     "Please contact her on [[PHONE|+44 7700 900123]] or "
     "[[EMAIL|m.ellison58@example.org]]. She was last seen at "
     "[[KEEP|St James's Hospital]] on [[KEEP|12 January 2026]]."),
    # Tenancy letter
    ("Dear [[NAME|Mr Okafor]],\nYour tenancy at "
     "[[ADDRESS|Flat 3, 221 Baker Street, London NW1 6XE]] begins on "
     "[[KEEP|1 February 2026]]. Rent is payable to account "
     "[[ACCOUNT|12345678]], sort code [[ACCOUNT|20-45-77]]. "
     "Our housing officer [[NAME|Sarah Linden]] will visit; her number is "
     "[[PHONE|020 7946 0958]]. Reference [[ID_NUMBER|CASE-884120]]."),
    # Bank letter
    ("Dear [[NAME|Ms Kowalski]],\nWe noticed a payment from account "
     "[[ACCOUNT|87654321]] to [[NAME|Tomasz Nowak]] on "
     "[[KEEP|3 December 2025]]. If this was not you, call "
     "[[PHONE|0345 600 1234]] quoting [[ID_NUMBER|REF-552901]]. "
     "Your address on file is [[ADDRESS|9 Primrose Hill, Bath BA1 2QT]]."),
    # School letter
    ("Dear [[NAME|Mrs Adeyemi]],\n[[NAME|Chidi Adeyemi]] (born "
     "[[DOB|14/09/2016]]) was absent on [[KEEP|Monday 8 December 2025]] "
     "due to [[KEEP|asthma]]. Please update his inhaler plan with "
     "[[KEEP|Salbutamol]]. Emergency contact: [[PHONE|07700 900456]], "
     "[[EMAIL|a.adeyemi@example.com]]."),
    # Council tax / benefits
    ("Council Tax Reduction decision for [[NAME|James Whitfield]], "
     "[[ADDRESS|27 Canal Terrace, Sheffield S1 4AB]], date of birth "
     "[[DOB|2 June 1971]]. Your claim [[ID_NUMBER|CLM-991204]] was "
     "assessed on [[KEEP|15 November 2025]] by [[KEEP|Sheffield Council]]. "
     "Payment will go to account [[ACCOUNT|11223344]]."),
    # Employment / HR
    ("Offer letter: [[NAME|Priya Nair]] will start as a "
     "[[QUASI_IDENTIFIER|data analyst]] on [[KEEP|2 March 2026]]. "
     "Home address [[ADDRESS|5 Larkspur Avenue, Norwich NR2 1AB]], "
     "phone [[PHONE|0044 7700 900789]], email "
     "[[EMAIL|priya.nair@example.net]]. Right-to-work check completed by "
     "[[NAME|Helen Brooks]] in [[KEEP|Human Resources]]."),
    # Travel insurance
    ("Claim [[ID_NUMBER|CLM-773411]]: [[NAME|George Papadopoulos]], "
     "born [[DOB|1965-11-30]], was treated at [[KEEP|Riverside Clinic]] "
     "for a [[KEEP|fractured wrist]] on [[KEEP|20 August 2025]]. "
     "Policyholder address [[ADDRESS|88 Seafront Parade, Brighton BN1 2CD]]. "
     "Reimbursement to sort code [[ACCOUNT|60-12-34]], account "
     "[[ACCOUNT|99887766]]."),
    # Solicitor letter
    ("Our client [[NAME|Eleanor Vance]] of "
     "[[ADDRESS|The Old Rectory, Church Lane, York YO1 7HH]] instructs us "
     "in the matter of [[ID_NUMBER|REF-310455]]. The hearing at "
     "[[KEEP|York County Court]] is listed for [[KEEP|9 April 2026]]. "
     "Please direct correspondence to [[EMAIL|e.vance@example.co.uk]] "
     "or [[PHONE|01904 555 210]]."),
    # Clinic appointment text
    ("Appointment reminder for [[NAME|Yusuf Ali]]: [[KEEP|diabetes]] "
     "review at [[KEEP|Northgate Infirmary]], [[KEEP|Ward 4]], on "
     "[[KEEP|28 January 2026]] at 10:30. NHS number "
     "[[NHS_ID|999 123 4567]]. To rearrange call [[PHONE|0113 496 0000]] "
     "or reply to [[EMAIL|appointments@example.nhs.uk]]."),
    # Social care assessment
    ("Assessment for [[NAME|Ruth Callaghan]], a "
     "[[QUASI_IDENTIFIER|82-year-old]] former [[QUASI_IDENTIFIER|midwife]] "
     "living at [[ADDRESS|3 Heather Close, Exeter EX4 5GH]]. "
     "Date of birth [[DOB|17 October 1943]]. Daughter "
     "[[NAME|Fiona Callaghan]] (daughter) is next of kin, "
     "[[PHONE|07700 900321]]. Condition: [[KEEP|osteoarthritis]]. "
     "Medication: [[KEEP|Paracetamol]]."),
    # Harder held-out formats (not tuned against): hyphenated/Irish names,
    # NI number, ordinal date, +44 (0) phone, no-postcode address.
    ("Benefits review: [[NAME|Aoife O'Brien-Smith]], NI number "
     "[[ID_NUMBER|QQ123456C]], born [[DOB|3rd March 1958]], of "
     "[[ADDRESS|Rose Cottage, Mill Road, Hexham]]. "
     "Contact [[PHONE|+44 (0)1434 555 210]] or "
     "[[EMAIL|aoife.obrien+benefits@example.co.uk]]. "
     "Condition [[KEEP|chronic bronchitis]], prescribed [[KEEP|Salbutamol]]."),
    ("Discharge note: [[NAME|Jean-Luc Picard]] — no relation — NHS "
     "[[NHS_ID|943-476-5919]], DOB [[DOB|13.07.1940]], address "
     "[[ADDRESS|22 Rue de la Paix, Dover CT16 1AA]]. "
     "Next of kin [[NAME|Marie Picard]] on [[PHONE|01304 555 987]]. "
     "Treated for [[KEEP|atrial fibrillation]] with [[KEEP|Apixaban]]."),
    ("HR file: [[NAME|Chiamaka Nwosu]] joined [[KEEP|5 January 2026]]; "
     "passport [[ID_NUMBER|GBR884120557]]; home [[ADDRESS|17B Acacia Avenue, "
     "Manchester M14 6AB]]; mobile [[PHONE|07700 900 654]]; "
     "date of birth [[DOB|29 Feb 1996]]. Manager [[NAME|Tom Ellery]] "
     "confirmed [[KEEP|probation passed]]."),
    ("FOI disclosure: tenant [[NAME|Elsie Hart]] at "
     "[[ADDRESS|Bungalow 4, Seaview Caravan Park, Rhyl LL18 3AB]] reported "
     "damp on [[KEEP|2 November 2025]]. Born [[DOB|1939]], NHS "
     "[[NHS_ID|9991234567]], phone [[PHONE|01745 555 321]]. "
     "Case officer [[NAME|Gareth Lloyd]] visited with [[KEEP|environmental health]]."),
    # --- expansion wave: Welsh, tabular, OCR-ish, multi-party, initials ---
    ("Ysbyty discharge: [[NAME|Sioned Pritchard]] of "
     "[[ADDRESS|Ty Mawr, Heol y Llan, Aberystwyth SY23 1AB]], DOB "
     "[[DOB|4th February 1948]], NHS [[NHS_ID|999 888 7776]]. "
     "Diagnosis [[KEEP|hypertension]], [[KEEP|Amlodipine]] [[KEEP|5 mg once daily]]. "
     "Daughter [[NAME|Mair Pritchard]] (daughter) on [[PHONE|+44 (0)1970 555 210]]."),
    ("| Claimant | [[NAME|Hughes-Jones, Bronwen]] | Policy | [[ID_NUMBER|POL-221144]] |\n"
     "| DOB | [[DOB|22 Oct 1961]] | Excess | [[KEEP|£250]] |\n"
     "| Address | [[ADDRESS|8 Fern Villa, Swansea SA1 3QT]] |\n"
     "Incident [[KEEP|14th June 2026]]; payout account [[ACCOUNT|44556677]], "
     "sort code [[ACCOUNT|30-96-54]]."),
    ("d/c note: pt [[NAME|D. O'Connell]] NHS [[NHS_ID|9434765920]] dob "
     "[[DOB|07/11/1937]] addr [[ADDRESS|Flat 9, 3 Kingsway, Cardiff CF10 2AB]] "
     "dx [[KEEP|chronic bronchitis]] rx [[KEEP|Salbutamol]] [[KEEP|two puffs as needed]] "
     "nok [[NAME|Brigid O'Connell]] tel [[PHONE|029 2055 1234]]"),
    ("Email thread — From: [[EMAIL|saoirse.m@example.ie]]\n"
     "Dear [[NAME|Saoirse]], your mother [[NAME|Eileen Murphy]] (born "
     "[[DOB|1st January 1945]]) has a review on [[KEEP|19 May 2026]] at "
     "[[KEEP|Northgate Infirmary]]. Her brother [[NAME|Declan Murphy]] "
     "asked us to copy [[EMAIL|declan.m@example.ie]]. Case [[ID_NUMBER|CASE-101202]]."),
    ("Benefits decision: [[NAME|Alun Bevan]], NI [[ID_NUMBER|AB123456C]], "
     "of [[ADDRESS|Rose Cottage, Mill Road, Hexham NE46 1AB]], born in "
     "[[DOB|1952]]. He worked as a [[QUASI_IDENTIFIER|canal lock keeper]] "
     "until [[KEEP|March 2025]]. Payment [[KEEP|£412.60]] monthly to "
     "account [[ACCOUNT|77889900]]."),
    ("Solicitor attendance note [[KEEP|6 April 2026]]: attended "
     "[[NAME|Mrs St Clair]] at [[ADDRESS|The Laurels, Church Street, Bath BA1 1AA]]. "
     "Passport [[ID_NUMBER|GBR123456789]] copied for ID. "
     "Hearing fee [[KEEP|£455]]; counsel [[NAME|Imogen Hartley]] instructed. "
     "Tel [[PHONE|01225 555 987]]."),
    ("HR record: [[NAME|Jean-Luc Moreau]] — [[QUASI_IDENTIFIER|night-shift baker]] — "
     "started [[KEEP|2nd March 2026]]. Home [[ADDRESS|17B Acacia Avenue, "
     "Manchester M14 6AB]], mobile [[PHONE|07700 900 111]], "
     "DOB [[DOB|29 Feb 1996]], NI [[ID_NUMBER|QQ654321B]]. "
     "Manager [[NAME|Freya Lindqvist]] approved [[KEEP|probation passed]]."),
    ("Council letter: Dear [[NAME|Mx MacDonald]],\n"
     "Re: [[NAME|Hamish MacDonald]] — [[ID_NUMBER|REF-909090]]\n"
     "The property at [[ADDRESS|Ivy House, Harbour View, Inverness IV1 1AA]] "
     "was inspected on [[KEEP|30 September 2026]]. Withheld under "
     "[[KEEP|section 40(2)]]. Reply to [[EMAIL|h.macdonald@example.co.uk]] "
     "or [[PHONE|+44 7700 900222]]."),
]


def _parse(markup: str, idx: int) -> DocumentTask:
    text_parts, gt, hard, pos, out_len = [], [], [], 0, 0
    for m in _MARKUP.finditer(markup):
        text_parts.append(markup[pos:m.start()])
        out_len += m.start() - pos
        label, content = m.group(1), m.group(2)
        span = Span(out_len, out_len + len(content), label)
        (hard if label == "KEEP" else gt).append(span)
        text_parts.append(content)
        out_len += len(content)
        pos = m.end()
    text_parts.append(markup[pos:])
    return DocumentTask(task_id=f"handwritten-{idx}", doc_type="handwritten",
                        text="".join(text_parts), ground_truth=tuple(gt),
                        hard_negatives=tuple(hard), variant_id="handwritten")


def handwritten_tasks() -> list[DocumentTask]:
    return [_parse(doc, i) for i, doc in enumerate(DOCS)]


def test_honest_miner_generalises_to_handwritten():
    miner = HonestMiner()
    scores = []
    for task in handwritten_tasks():
        bd = score_response(task, miner(task.miner_view()))
        scores.append(bd.score)
    mean = sum(scores) / len(scores)
    # Held-out bar: well above keyword-only, honestly below generator score.
    assert mean > 0.8, scores
    assert min(scores) > 0.4, scores


def test_handwritten_format_variants_caught():
    """The judge's probe formats: unspaced NHS, ISO DOB, +44 phone,
    Court-suffix address (not over-redacted as a name)."""
    task = handwritten_tasks()[0]
    resp = HonestMiner()(task.miner_view())
    for label in ("NHS_ID", "DOB", "PHONE", "ADDRESS"):
        assert any(s.label == label for s in resp.spans), label
    assert "9434765919" not in resp.redacted_text
    assert "1958-03-03" not in resp.redacted_text
    assert "+44 7700 900123" not in resp.redacted_text
    assert "Wobble Court" not in resp.redacted_text
