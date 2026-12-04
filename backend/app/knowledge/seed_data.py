from __future__ import annotations

import hashlib
from typing import Any


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# Canonical documents & hierarchical legal units (including temporal versions & provisos)
SEED_DOCUMENTS: list[dict[str, Any]] = [
    {
        "document_id": "cgst-act-2017-core",
        "document_type": "ACT",
        "document_number": "Act 12 of 2017",
        "title": "Central Goods and Services Tax Act, 2017",
        "authority": "Parliament of India / CBIC",
        "jurisdiction": "Central",
        "category": "registration",
        "issue_date": "2017-04-12",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": ["Finance Act, 2026"],
        "sections_affected": ["2(6)", "8", "9", "12", "13", "15(3)(b)", "16(2)", "17(5)", "22", "23", "24", "31", "37", "39", "52"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-act",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("cgst-act-2017-core-v1"),
    },
    {
        "document_id": "igst-act-2017-core",
        "document_type": "ACT",
        "document_number": "Act 13 of 2017",
        "title": "Integrated Goods and Services Tax Act, 2017",
        "authority": "Parliament of India / CBIC",
        "jurisdiction": "Central",
        "category": "place_of_supply_export",
        "issue_date": "2017-04-12",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": ["Finance Act, 2026"],
        "sections_affected": ["2(6)", "5", "7", "8", "10(1)(a)", "12", "13(2)", "13(8)(b)", "16"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-act",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("igst-act-2017-core-v1"),
    },
    {
        "document_id": "cgst-rules-2017-core",
        "document_type": "RULE",
        "document_number": "Notification 3/2017-CT (Rules)",
        "title": "Central Goods and Services Tax Rules, 2017",
        "authority": "Ministry of Finance / CBIC",
        "jurisdiction": "Central",
        "category": "general",
        "issue_date": "2017-06-19",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": ["Notification 26/2022-CT", "Notification 10/2023-CT"],
        "sections_affected": ["Rule 35", "Rule 36(4)", "Rule 37", "Rule 37A", "Rule 48(4)", "Rule 50", "Rule 59", "Rule 61", "Rule 67", "Rule 89(4)", "Rule 96A"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-rules",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("cgst-rules-2017-core-v1"),
    },
    {
        "document_id": "notif-10-2019-ct",
        "document_type": "NOTIFICATION",
        "document_number": "Notification No. 10/2019-Central Tax",
        "title": "Threshold Exemption up to ₹40 Lakh for Exclusive Suppliers of Goods",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "registration",
        "issue_date": "2019-03-07",
        "effective_from": "2019-04-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": [],
        "sections_affected": ["Section 23(2)", "Section 22"],
        "source_url": "https://www.cbic.gov.in/entities/cbic-content-mst/notification-10-2019-ct",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("notif-10-2019-ct"),
    },
    {
        "document_id": "notif-34-2023-ct",
        "document_type": "NOTIFICATION",
        "document_number": "Notification No. 34/2023-Central Tax",
        "title": "Exemption from Compulsory Registration for Intra-State Supplies of Goods via ECO",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "registration",
        "issue_date": "2023-07-31",
        "effective_from": "2023-10-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": [],
        "sections_affected": ["Section 24(ix)", "Section 23(2)"],
        "source_url": "https://www.cbic.gov.in/entities/cbic-content-mst/notification-34-2023-ct",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("notif-34-2023-ct"),
    },
    {
        "document_id": "notif-37-2023-ct",
        "document_type": "NOTIFICATION",
        "document_number": "Notification No. 37/2023-Central Tax",
        "title": "Special Procedure for Electronic Commerce Operators for Supplies by Persons Exempt under Notification 34/2023-CT",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "registration",
        "issue_date": "2023-08-04",
        "effective_from": "2023-10-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": [],
        "sections_affected": ["Section 52", "Section 148"],
        "source_url": "https://www.cbic.gov.in/entities/cbic-content-mst/notification-37-2023-ct",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("notif-37-2023-ct"),
    },
    {
        "document_id": "notif-12-2017-ctr",
        "document_type": "NOTIFICATION",
        "document_number": "Notification No. 12/2017-Central Tax (Rate)",
        "title": "Exemptions on Intra-State Supply of Services (Including Interest & Legal Services)",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "registration",
        "issue_date": "2017-06-28",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": [],
        "sections_affected": ["Entry 27", "Entry 45"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-notification",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("notif-12-2017-ctr"),
    },
    {
        "document_id": "notif-13-2017-ctr",
        "document_type": "NOTIFICATION",
        "document_number": "Notification No. 13/2017-Central Tax (Rate)",
        "title": "Services Under Reverse Charge Mechanism (Section 9(3))",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "rcm",
        "issue_date": "2017-06-28",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": [],
        "sections_affected": ["Section 9(3)", "Entry 2", "Entry 6"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-notification",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("notif-13-2017-ctr"),
    },
    {
        "document_id": "notif-66-2017-ct",
        "document_type": "NOTIFICATION",
        "document_number": "Notification No. 66/2017-Central Tax",
        "title": "Exemption from Tax on Advances Received for Supply of Goods (Non-Composition Registered Persons)",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "time_of_supply",
        "issue_date": "2017-11-15",
        "effective_from": "2017-11-15",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": [],
        "sections_affected": ["Section 12(2)", "Section 148"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-notification",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("notif-66-2017-ct"),
    },
    {
        "document_id": "notif-13-2020-ct",
        "document_type": "NOTIFICATION",
        "document_number": "Notification No. 13/2020-Central Tax (as amended by 10/2023-CT)",
        "title": "E-Invoicing Mandatory Threshold (₹5 Crore in Any Preceding FY from 2017-18)",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "e_invoice_eway_bill",
        "issue_date": "2023-05-10",
        "effective_from": "2023-08-01",
        "effective_to": None,
        "status": "in_force",
        "amends": ["Notification No. 13/2020-CT"],
        "amended_by": [],
        "sections_affected": ["Rule 48(4)"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-notification",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("notif-13-2020-ct-amended"),
    },
    {
        "document_id": "circular-140-2020-gst",
        "document_type": "CIRCULAR",
        "document_number": "Circular No. 140/10/2020-GST",
        "title": "Clarification in Respect of Levy of GST on Director Remuneration",
        "authority": "CBIC",
        "jurisdiction": "Central",
        "category": "rcm",
        "issue_date": "2020-06-10",
        "effective_from": "2020-06-10",
        "effective_to": None,
        "status": "in_force",
        "amends": [],
        "amended_by": [],
        "sections_affected": ["Section 9(3)", "Schedule III"],
        "source_url": "https://taxinformation.cbic.gov.in/content-page/explore-circular",
        "retrieved_at": "2026-12-04T00:00:00Z",
        "content_hash": _sha("circular-140-2020-gst"),
    },
]

SEED_LEGAL_UNITS: list[dict[str, Any]] = [
    # --- Category 1: Registration & Aggregate Turnover ---
    {
        "unit_id": "cgst-sec-2-6",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "section",
        "citation_key": "section 2(6)",
        "citation_display": "Section 2(6) CGST Act, 2017",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Definition of Aggregate Turnover (PAN-wide All-India Basis)",
        "category": "registration",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 10,
        "body_text": (
            "Section 2(6) CGST Act: 'aggregate turnover' means the aggregate value of all taxable supplies "
            "(excluding the value of inward supplies on which tax is payable by a person on reverse charge basis), "
            "exempt supplies, exports of goods or services or both and inter-State supplies of persons having the "
            "same Permanent Account Number (PAN), to be computed on all India basis but excludes central tax, State tax, "
            "Union territory tax, integrated tax and cess. Multiple GSTINs or branches across States under the same PAN "
            "(e.g., Gujarat and Maharashtra) must be summed together."
        ),
    },
    {
        "unit_id": "cgst-sec-22-1",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "subsection",
        "citation_key": "section 22(1)",
        "citation_display": "Section 22(1) CGST Act, 2017",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Persons Liable for Registration Based on Aggregate Turnover Threshold",
        "category": "registration",
        "effective_from": "2019-04-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 20,
        "body_text": (
            "Section 22(1): Every supplier shall be liable to be registered under this Act in the State or Union territory "
            "(other than special category States) from where he makes a taxable supply of goods or services or both, if his "
            "aggregate turnover in a financial year exceeds twenty lakh rupees (₹10 lakh in specified special category States). "
            "For mixed suppliers of both goods and services (or service providers), the ₹20 lakh threshold applies rather than ₹40 lakh."
        ),
    },
    {
        "unit_id": "cgst-sec-22-1-proviso",
        "document_id": "notif-10-2019-ct",
        "parent_unit_id": "cgst-sec-22-1",
        "unit_type": "proviso",
        "citation_key": "notification 10/2019-ct",
        "citation_display": "Second Proviso to Section 22(1) r/w Notification No. 10/2019-Central Tax",
        "act_or_instrument": "Notification No. 10/2019-Central Tax",
        "heading": "Enhanced ₹40 Lakh Threshold for Exclusive Suppliers of Goods",
        "category": "registration",
        "effective_from": "2019-04-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 21,
        "body_text": (
            "Notification No. 10/2019-Central Tax (w.e.f. 1 April 2019) read with Second Proviso to Section 22(1): "
            "Exempts any person engaged exclusively in the supply of goods from obtaining registration where aggregate "
            "turnover in the financial year does not exceed forty lakh rupees (₹40 lakh), EXCEPT persons required to take "
            "compulsory registration under Section 24, ice cream/pan masala/tobacco manufacturers, or persons making intra-State "
            "supplies in Arunachal Pradesh, Manipur, Meghalaya, Mizoram, Nagaland, Puducherry, Sikkim, Telangana, Tripura, Uttarakhand. "
            "Note: Under Explanation to Notification 10/2019-CT, interest/discount earned on deposits/loans does NOT forfeit the "
            "'exclusive supplier of goods' benefit solely under Section 23(2)/10/2019, though bank interest remains an exempt service "
            "under Notification 12/2017-CT(R) Entry 27 for aggregate turnover inclusion."
        ),
    },
    {
        "unit_id": "cgst-sec-23",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "section",
        "citation_key": "section 23",
        "citation_display": "Section 23 CGST Act, 2017",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Persons Not Liable for Registration",
        "category": "registration",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 25,
        "body_text": (
            "Section 23(1)(a) CGST Act (OVERRIDES Section 22(1) threshold & Notification 10/2019-CT): Any person engaged EXCLUSIVELY "
            "in the business of supplying goods or services or both that are NOT liable to tax or WHOLLY EXEMPT from tax under the CGST Act "
            "or IGST Act, or an agriculturist, SHALL NOT BE LIABLE TO REGISTRATION—regardless of how high their aggregate turnover is "
            "(even ₹80 lakh or ₹5 crore exempt turnover does NOT trigger Section 22 registration). "
            "Section 23(2): Government may notify category of persons exempted from obtaining registration (overrides Section 22(1) "
            "and Section 24 per Finance Act, 2023 retrospective amendment w.e.f. 01-07-2017)."
        ),
    },
    {
        "unit_id": "cgst-sec-24-ix",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "clause",
        "citation_key": "section 24(ix)",
        "citation_display": "Section 24(ix) CGST Act, 2017",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Compulsory Registration for Persons Supplying Through Electronic Commerce Operator",
        "category": "registration",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 30,
        "body_text": (
            "Section 24(ix): Notwithstanding anything contained in Section 22(1), persons who supply goods or services or both, "
            "other than supplies specified under Section 9(5), through such electronic commerce operator who is required to collect "
            "tax at source under Section 52 shall be required to be registered compulsorily—subject to exemptions notified under Section 23(2) "
            "(such as Notification No. 34/2023-Central Tax w.e.f. 1 October 2023)."
        ),
    },
    {
        "unit_id": "notif-34-2023-unit",
        "document_id": "notif-34-2023-ct",
        "parent_unit_id": "cgst-sec-24-ix",
        "unit_type": "entry",
        "citation_key": "notification 34/2023-ct",
        "citation_display": "Notification No. 34/2023-Central Tax",
        "act_or_instrument": "Notification No. 34/2023-Central Tax",
        "heading": "Small Intra-State Goods Suppliers via ECO Exempt from Registration (w.e.f. 01-10-2023)",
        "category": "registration",
        "effective_from": "2023-10-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 31,
        "body_text": (
            "Notification No. 34/2023-Central Tax (effective 1 October 2023) exempts persons making supplies of GOODS through "
            "an electronic commerce operator (ECO) required to collect tax under Section 52 from obtaining registration under Section 24(ix), "
            "provided they have aggregate turnover in the PRECEDING financial year and in the current financial year NOT exceeding the "
            "registration threshold under Section 22(1), subject to strict conditions: (i) no inter-State supply of goods; "
            "(ii) intra-State supplies through ECO in not more than one State/UT; (iii) must have a PAN and declare PAN, address, and State/UT "
            "on the common portal before supplying via ECO, obtaining an Enrolment Number."
        ),
    },
    {
        "unit_id": "notif-37-2023-unit",
        "document_id": "notif-37-2023-ct",
        "parent_unit_id": "cgst-sec-24-ix",
        "unit_type": "entry",
        "citation_key": "notification 37/2023-ct",
        "citation_display": "Notification No. 37/2023-Central Tax",
        "act_or_instrument": "Notification No. 37/2023-Central Tax",
        "heading": "ECO Special Procedure & No TCS on Exempt Suppliers under 34/2023-CT",
        "category": "registration",
        "effective_from": "2023-10-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 32,
        "body_text": (
            "Notification No. 37/2023-Central Tax (effective 1 October 2023): Prescribes special procedure under Section 148 for ECOs "
            "facilitating supplies of goods by persons exempted under Notification 34/2023-CT: (i) ECO shall allow such supply ONLY after "
            "Enrolment Number is allotted; (ii) ECO shall NOT allow any inter-State supply of goods through it by that unregistered supplier; "
            "(iii) ECO shall NOT collect TCS under Section 52(1) on such exempt supplies; and (iv) ECO shall furnish details of supplies in FORM GSTR-8."
        ),
    },
    {
        "unit_id": "cgst-sec-52-rule-67",
        "document_id": "cgst-rules-2017-core",
        "parent_unit_id": None,
        "unit_type": "rule",
        "citation_key": "rule 67",
        "citation_display": "Section 52 CGST Act & Rule 67 CGST Rules (FORM GSTR-8)",
        "act_or_instrument": "CGST Act / Rules, 2017",
        "heading": "Collection of Tax at Source by ECO & Statement in FORM GSTR-8 (Not GSTR-6)",
        "category": "registration",
        "effective_from": "2018-10-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 33,
        "body_text": (
            "Section 52(4) CGST Act read with Rule 67 CGST Rules: Every electronic commerce operator (ECO) required to collect tax at source "
            "must furnish a monthly statement electronically in FORM GSTR-8 on or before the 10th day of the succeeding month. "
            "NOTE: FORM GSTR-6 is exclusively for Input Service Distributors (ISD) under Rule 65, NOT for ECO TCS reporting."
        ),
    },
    {
        "unit_id": "notif-12-2017-entry-27",
        "document_id": "notif-12-2017-ctr",
        "parent_unit_id": None,
        "unit_type": "entry",
        "citation_key": "notification 12/2017-ct(r) entry 27",
        "citation_display": "Notification No. 12/2017-CT(R), Entry 27 (Services by way of Interest)",
        "act_or_instrument": "Notification No. 12/2017-Central Tax (Rate)",
        "heading": "Exemption for Interest/Discount on Deposits, Loans or Advances & Impact on Aggregate Turnover",
        "category": "registration",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 34,
        "body_text": (
            "Notification No. 12/2017-Central Tax (Rate), Serial No. 27: Services by way of extending deposits, loans or advances in so far as "
            "the consideration is represented by way of interest or discount (other than interest on credit card services) are EXEMPT from GST. "
            "Under Section 2(6) r/w Section 2(47), exempt supplies form part of Aggregate Turnover (as also noted in Gujarat AAR rulings on "
            "bank deposit interest), except where excluded specifically by Explanation to Notification 10/2019-CT or Section 10 composition turnover."
        ),
    },
    # --- High-Priority Temporal & Proviso Corpus Units ---
    {
        "unit_id": "igst-sec-13-8-b-old",
        "document_id": "igst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "clause",
        "citation_key": "section 13(8)(b) igst",
        "citation_display": "Section 13(8)(b) IGST Act, 2017 [Historical Prior to Omission]",
        "act_or_instrument": "IGST Act, 2017",
        "heading": "Place of Supply of Intermediary Services (Up to 29 March 2026 Only)",
        "category": "place_of_supply_export",
        "effective_from": "2017-07-01",
        "effective_to": "2026-03-29",
        "status": "omitted",
        "sort_order": 40,
        "body_text": (
            "HISTORICAL LAW (Applicable ONLY for transactions up to 29 March 2026): Under erstwhile Section 13(8)(b) of the IGST Act, 2017, "
            "the place of supply of intermediary services was the location of the supplier of services."
        ),
    },
    {
        "unit_id": "igst-sec-13-8-b-omitted",
        "document_id": "igst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "clause",
        "citation_key": "section 13(8)(b) igst",
        "citation_display": "Omission of Section 13(8)(b) IGST Act, 2017 (w.e.f. 30 March 2026)",
        "act_or_instrument": "IGST Act, 2017 (Amended 2026)",
        "heading": "Intermediary Services Place of Supply Post-Omission (w.e.f. 30 March 2026)",
        "category": "place_of_supply_export",
        "effective_from": "2026-03-30",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 41,
        "body_text": (
            "ACTIVE LAW FROM 30 MARCH 2026: Section 13(8)(b) of the IGST Act, 2017 was omitted with effect from 30 March 2026. "
            "Consequently, for transactions on or after 30 March 2026, place of supply for cross-border intermediary services is governed by "
            "the default rule under Section 13(2) IGST Act (location of the recipient of services, or supplier only if recipient location is unavailable), "
            "enabling zero-rated export-of-services treatment where all conditions of Section 2(6) IGST Act are met."
        ),
    },
    {
        "unit_id": "cgst-sec-15-3-b-old",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "clause",
        "citation_key": "section 15(3)(b)",
        "citation_display": "Section 15(3)(b) CGST Act, 2017 [Pre-1 November 2026]",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Post-Supply Discounts (Prior Agreement & Invoice Linkage Required Before 1 Nov 2026)",
        "category": "valuation",
        "effective_from": "2017-07-01",
        "effective_to": "2026-10-31",
        "status": "amended",
        "sort_order": 50,
        "body_text": (
            "HISTORICAL VERSION (Effective up to 31 October 2026): Under pre-amendment Section 15(3)(b) CGST Act, a discount given after "
            "supply was excluded from transaction value ONLY if established in terms of an agreement entered into at or before supply, "
            "specifically linked to relevant invoices, and recipient reversed attributable ITC."
        ),
    },
    {
        "unit_id": "cgst-sec-15-3-b-2026",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "clause",
        "citation_key": "section 15(3)(b)",
        "citation_display": "Section 15(3)(b) CGST Act (As Amended by Finance Act, 2026 w.e.f. 1 November 2026)",
        "act_or_instrument": "CGST Act, 2017 (Finance Act, 2026 Amendment)",
        "heading": "Post-Supply Discounts via Section 34 Credit Note (w.e.f. 1 November 2026)",
        "category": "valuation",
        "effective_from": "2026-11-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 51,
        "body_text": (
            "AMENDED LAW FROM 1 NOVEMBER 2026 (Finance Act, 2026): Under amended Section 15(3)(b) read with Section 34 CGST Act, "
            "a post-supply discount is deductible from taxable value if allowed by issuing a credit note under Section 34 and the input tax credit "
            "attributable to the discount on the basis of the document issued by the supplier has been reversed by the recipient; the earlier rigid "
            "pre-supply agreement and invoice-by-invoice linkage condition was relaxed w.e.f. 1 November 2026."
        ),
    },
    {
        "unit_id": "cgst-sec-16-2-main",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "subsection",
        "citation_key": "section 16(2)",
        "citation_display": "Section 16(2) CGST Act, 2017",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Conditions for Availing Input Tax Credit (Including GSTR-2B Match under 16(2)(aa))",
        "category": "itc",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 60,
        "body_text": (
            "Section 16(2): No registered person shall be entitled to credit of input tax unless: (a) possession of tax invoice/debit note; "
            "(aa) details furnished in supplier GSTR-1 and communicated in GSTR-2B (Rule 36(4)); (b) goods or services actually received; "
            "(ba) details not restricted under Section 38; (c) tax charged actually paid to Government; (d) return furnished under Section 39."
        ),
    },
    {
        "unit_id": "cgst-sec-16-2-proviso-1",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": "cgst-sec-16-2-main",
        "unit_type": "proviso",
        "citation_key": "section 16(2) first proviso",
        "citation_display": "First Proviso to Section 16(2) CGST Act, 2017",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Goods Received in Lots or Instalments — Last Lot Rule",
        "category": "itc",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 61,
        "body_text": (
            "FIRST PROVISO TO SECTION 16(2): Provided that where the goods against an invoice are received in lots or instalments, "
            "the registered person shall be entitled to take credit ONLY upon receipt of the LAST lot or instalment. "
            "Proportionate ITC on earlier lots is NOT permitted."
        ),
    },
    {
        "unit_id": "cgst-sec-16-2-proviso-2-rule-37",
        "document_id": "cgst-rules-2017-core",
        "parent_unit_id": "cgst-sec-16-2-main",
        "unit_type": "proviso",
        "citation_key": "rule 37",
        "citation_display": "Second Proviso to Section 16(2) r/w Rule 37(1) CGST Rules",
        "act_or_instrument": "CGST Rules, 2017",
        "heading": "180-Day Non-Payment ITC Reversal & Applicable Section 50 Interest",
        "category": "itc",
        "effective_from": "2022-10-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 62,
        "body_text": (
            "Second Proviso to Section 16(2) & Amended Rule 37(1) (w.e.f. 01-10-2022): Where a recipient fails to pay the supplier "
            "the value of supply along with tax within 180 days from invoice date, the recipient MUST pay/reverse an amount equal to "
            "the ITC availed proportionate to the unpaid amount ALONG WITH INTEREST payable under Section 50 while furnishing GSTR-3B."
        ),
    },
    {
        "unit_id": "cgst-rule-37a",
        "document_id": "cgst-rules-2017-core",
        "parent_unit_id": "cgst-sec-16-2-main",
        "unit_type": "rule",
        "citation_key": "rule 37a",
        "citation_display": "Rule 37A CGST Rules, 2017",
        "act_or_instrument": "CGST Rules, 2017",
        "heading": "Reversal of ITC on Supplier Non-Payment of Tax by 30 September / Reversal by 30 November",
        "category": "itc",
        "effective_from": "2022-12-26",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 63,
        "body_text": (
            "Rule 37A (inserted via Notification 26/2022-CT): Where ITC was availed based on supplier's GSTR-1/2B but supplier fails to file "
            "GSTR-3B for that tax period by 30th September following the end of the financial year, the recipient shall reverse the said ITC "
            "in GSTR-3B on or before the 30th day of November following the end of that FY (without interest if reversed by 30 November; "
            "otherwise interest under Section 50 applies). Recipient may re-avail the reversed credit once supplier subsequently furnishes GSTR-3B."
        ),
    },
    {
        "unit_id": "cgst-sec-17-5-ab-b",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "clause",
        "citation_key": "section 17(5)(b)",
        "citation_display": "Section 17(5)(a), (ab) & (b) Proviso CGST Act, 2017",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Blocked Credits — Motor Vehicles, Repairs (17(5)(ab)) & Statutory Employee Obligation Proviso",
        "category": "itc",
        "effective_from": "2019-02-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 70,
        "body_text": (
            "Section 17(5)(a): ITC blocked on motor vehicles for transportation of persons having approved seating capacity <= 13 persons "
            "(unless used for further supply, passenger transport, or driving training). Section 17(5)(ab): ITC blocked on services of general "
            "insurance, servicing, repair and maintenance relating to vehicles blocked under clause (a). "
            "PROVISO TO SECTION 17(5)(b): Food/beverages, outdoor catering, health services, travel benefits, etc. are blocked EXCEPT — "
            "'Provided that the input tax credit in respect of such goods or services or both shall be available, where it is OBLIGATORY "
            "for an employer to provide the same to its employees under any law for the time being in force.'"
        ),
    },
    {
        "unit_id": "cgst-rule-48-4",
        "document_id": "notif-13-2020-ct",
        "parent_unit_id": None,
        "unit_type": "rule",
        "citation_key": "rule 48(4)",
        "citation_display": "Rule 48(4) CGST Rules r/w Notification No. 13/2020-CT (Amended to ₹5 Cr)",
        "act_or_instrument": "CGST Rules / Notification 13/2020-CT",
        "heading": "E-Invoicing Applicability — B2B Only & Any Preceding FY from 2017-18 Lookback",
        "category": "e_invoice_eway_bill",
        "effective_from": "2023-08-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 80,
        "body_text": (
            "Rule 48(4) read with Notification 13/2020-CT (as amended by Notification 10/2023-CT w.e.f. 1 August 2023): "
            "Registered persons whose aggregate turnover in ANY preceding financial year from 2017-18 onwards exceeds ₹5 crore "
            "MUST prepare e-invoice (IRN) ONLY in respect of supply of goods or services to a registered person (B2B) or for exports. "
            "E-invoicing (IRN) does NOT apply to B2C supplies (dynamic QR code rules apply instead above ₹500 Cr under Notif 14/2020-CT). "
            "Note: Rule 46A governs Invoice-cum-Bill of Supply, NOT e-invoicing."
        ),
    },
    {
        "unit_id": "cgst-notif-66-2017",
        "document_id": "notif-66-2017-ct",
        "parent_unit_id": None,
        "unit_type": "entry",
        "citation_key": "notification 66/2017-ct",
        "citation_display": "Section 31(1)(a), Section 12(2) & Notification No. 66/2017-CT",
        "act_or_instrument": "Notification No. 66/2017-Central Tax",
        "heading": "Invoice Timing on Removal of Goods vs Advance Payment Exemption for Goods",
        "category": "time_of_supply",
        "effective_from": "2017-11-15",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 90,
        "body_text": (
            "Section 31(1)(a) CGST Act: Where supply involves movement of goods, tax invoice shall be issued BEFORE OR AT THE TIME OF REMOVAL "
            "of goods for supply to the recipient (NOT delivery date). Under Notification No. 66/2017-Central Tax (w.e.f. 15-11-2017), regular "
            "registered suppliers of GOODS (not opted for composition under Section 10) are NOT liable to pay GST at the time of receipt of advance; "
            "time of supply of goods is determined strictly by the date of issue of invoice or due date under Section 31(1). Contrast Section 13(2) "
            "for SERVICES where advances remain taxable with Receipt Voucher under Section 31(3)(d) & Rule 50."
        ),
    },
    {
        "unit_id": "cgst-rcm-legal-director",
        "document_id": "notif-13-2017-ctr",
        "parent_unit_id": None,
        "unit_type": "entry",
        "citation_key": "notification 13/2017-ct(r)",
        "citation_display": "Section 9(3) r/w Notification 13/2017-CT(R) Entries 2 & 6, Circular 140/10/2020 & Entry 45",
        "act_or_instrument": "Notification No. 13/2017-CT(R) / Circular 140/10/2020-GST",
        "heading": "RCM on Advocates (Entry 2 + Exemption Entry 45(b)(iii)) and Directors (Entry 6 + Circular 140)",
        "category": "rcm",
        "effective_from": "2020-06-10",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 100,
        "body_text": (
            "Section 9(3) CGST Act & Notification No. 13/2017-CT(R): "
            "Entry 2 (Legal Services by Advocate): Taxable under RCM when supplied to a business entity in taxable territory, UNLESS exempt under "
            "Notification 12/2017-CT(R) Entry 45(b)(iii) where the business entity's aggregate turnover in the preceding FY did not exceed the registration "
            "exemption limit. "
            "Entry 6 (Director Services): Under CBIC Circular No. 140/10/2020-GST dated 10-06-2020, salary paid to whole-time/executive directors "
            "(subject to TDS under Section 192 Income Tax Act) falls under Schedule III (employee service, no GST); remuneration booked as professional "
            "fees / sitting fees (TDS under Section 194J) attracts GST under RCM under Section 9(3) (NOT Section 9(5) or 9(4))."
        ),
    },
    # --- IGST Nature of Supply (Section 7 Inter-State vs Section 8 Intra-State) ---
    {
        "unit_id": "igst-sec-7-8",
        "document_id": "igst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "section",
        "citation_key": "section 8 igst",
        "citation_display": "Section 7 (Inter-State) & Section 8 (Intra-State) IGST Act, 2017",
        "act_or_instrument": "IGST Act, 2017",
        "heading": "Inter-State Supply (Section 7 IGST) vs Intra-State Supply (Section 8 IGST)",
        "category": "place_of_supply_export",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 105,
        "body_text": (
            "Section 7 IGST Act, 2017 governs INTER-STATE supply (where location of supplier and place of supply are in two different States/UTs, "
            "imports, exports, SEZ supplies). "
            "Section 8 IGST Act, 2017 governs INTRA-STATE supply (where location of supplier and place of supply of goods/services are in the SAME State "
            "or same Union Territory, excluding SEZ/imports). NEVER confuse Section 7 (Inter-State) with Section 8 (Intra-State), and NEVER use CGST "
            "Section 2(77) or 2(5) for nature of supply."
        ),
    },
    # --- Category 2: Time of Supply & Invoicing ---
    {
        "unit_id": "cgst-sec-12-tos-goods",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "section",
        "citation_key": "section 12(2)",
        "citation_display": "Section 12(2) & 12(3) CGST Act, 2017 (Time of Supply of Goods)",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Time of Supply of Goods — Forward Charge, Notification 66/2017 Advance Relief & RCM Goods",
        "category": "time_of_supply",
        "effective_from": "2017-11-15",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 110,
        "body_text": (
            "Section 12(2) CGST Act: Time of supply of goods under forward charge is the EARLIER of (a) date of issue of invoice or last date "
            "required under Section 31(1), OR (b) date of receipt of payment. HOWEVER, vide Notification No. 66/2017-Central Tax (w.e.f. 15-11-2017), "
            "all registered persons (other than composition suppliers under Section 10) are EXEMPT from paying tax on advances received for supply of GOODS; "
            "thus time of supply of goods is purely date of invoice or due date under Section 31(1) (before/at removal). "
            "Section 12(3) (RCM on goods): Earliest of (a) date of receipt of goods, (b) date of payment, or (c) day immediately following 30 days from "
            "date of invoice of supplier. Section 12(4) (Vouchers): date of issue if supply identifiable, else date of redemption."
        ),
    },
    {
        "unit_id": "cgst-sec-13-tos-services",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "section",
        "citation_key": "section 13(2)",
        "citation_display": "Section 13(2) & 13(3) CGST Act, 2017 (Time of Supply of Services)",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Time of Supply of Services — 30-Day Invoice Rule, Advance Taxability & 60-Day RCM",
        "category": "time_of_supply",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 111,
        "body_text": (
            "Section 13(2) CGST Act (Forward Charge Services): "
            "(a) If invoice IS issued within prescribed period under Section 31(2) read with Rule 47 (30 days from date of supply of service, "
            "or 45 days for banking/insurers): EARLIER of date of issue of invoice OR date of receipt of payment (advances ARE taxable!). "
            "(b) If invoice is NOT issued within 30 days: EARLIER of date of provision/completion of service OR date of receipt of payment. "
            "NOTE: Notification 66/2017-CT advance exemption applies ONLY to goods, NEVER to services. "
            "Section 13(3) (RCM Services): EARLIER of date of payment OR day immediately following SIXTY (60) days from supplier's invoice "
            "(for associated enterprises located outside India: earlier of entry in books of recipient or date of payment)."
        ),
    },
    {
        "unit_id": "cgst-sec-31-rule-47-50",
        "document_id": "cgst-rules-2017-core",
        "parent_unit_id": "cgst-sec-13-tos-services",
        "unit_type": "rule",
        "citation_key": "section 31(3)(d)",
        "citation_display": "Section 31(1)/(2)/(3)(d) CGST Act & Rules 47, 50 CGST Rules",
        "act_or_instrument": "CGST Act / Rules, 2017",
        "heading": "Invoice Time Limits (Goods Removal vs 30-Day Services) & Receipt Voucher on Advances",
        "category": "time_of_supply",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 112,
        "body_text": (
            "Section 31(1)(a): For goods involving movement, tax invoice must be issued BEFORE or AT THE TIME OF REMOVAL of goods (NOT destination delivery). "
            "Section 31(2) r/w Rule 47: For taxable services, invoice must be issued within 30 days from date of supply of service (45 days for banks/insurers). "
            "Section 31(3)(d) r/w Rule 50: On receipt of advance payment for any supply (such as services), a registered person MUST issue a RECEIPT VOUCHER "
            "containing prescribed Rule 50 particulars (not a tax invoice); if rate/nature of supply is indeterminate at receipt, 18% GST and inter-State apply."
        ),
    },
    {
        "unit_id": "cgst-sec-14-rate-change",
        "document_id": "cgst-act-2017-core",
        "parent_unit_id": None,
        "unit_type": "section",
        "citation_key": "section 14",
        "citation_display": "Section 14 CGST Act, 2017 (Change in Rate of Tax)",
        "act_or_instrument": "CGST Act, 2017",
        "heading": "Time of Supply When There Is a Change in Rate of GST (Two-Out-of-Three Rule)",
        "category": "time_of_supply",
        "effective_from": "2017-07-01",
        "effective_to": None,
        "status": "in_force",
        "sort_order": 113,
        "body_text": (
            "Section 14 CGST Act determines time of supply when GST rate changes across three events — (1) supply completed, (2) invoice issued, "
            "(3) payment received: "
            "(a) Where supply occurs BEFORE rate change: if invoice OR payment occurs after change (1 before, 2 after), earlier of invoice or payment (new rate); "
            "if BOTH invoice AND payment occur before change, old rate applies; if BOTH occur after change, new rate applies. "
            "(b) Where supply occurs AFTER rate change: if BOTH invoice AND payment occurred before change, old rate applies; otherwise new rate applies "
            "(matching whichever 2 of the 3 events fall on the same side of the rate-change date)."
        ),
    },
]

SEED_COMPANION_LINKS: list[tuple[str, str, str, str]] = [
    ("section 22(1)", "notification 10/2019-ct", "proviso", "Enhanced ₹40L threshold for exclusive goods"),
    ("section 2(6)", "notification 12/2017-ct(r) entry 27", "companion_notification", "Bank interest exempt service under Aggregate Turnover"),
    ("section 24(ix)", "notification 34/2023-ct", "companion_notification", "ECO small intra-State goods exemption"),
    ("notification 34/2023-ct", "notification 37/2023-ct", "companion_notification", "ECO special procedure & no TCS for 34/2023 exempt suppliers"),
    ("section 24(ix)", "rule 67", "linked_rule", "ECO TCS return FORM GSTR-8 (not GSTR-6)"),
    ("section 16(2)", "section 16(2) first proviso", "proviso", "Goods in lots/instalments — last lot rule"),
    ("section 16(2)", "rule 37", "linked_rule", "180-day non-payment ITC reversal + Section 50 interest"),
    ("section 16(2)", "rule 37a", "linked_rule", "Supplier GSTR-3B default reversal by 30 November"),
    ("rule 48(4)", "rule 48(4)", "companion_notification", "Notification 13/2020-CT ₹5 Cr lookback from FY 2017-18, B2B only"),
    ("section 12(2)", "notification 66/2017-ct", "companion_notification", "Advance payment exemption for regular goods suppliers"),
    ("section 13(2)", "section 31(3)(d)", "linked_rule", "30-day service invoice & Receipt Voucher under Rule 50"),
]

# Authoritative existence & common-trap registry used by 4-state verifier & citation audit
SEED_STATUTORY_INDEX: list[tuple[str, str, str, str, str, str]] = [
    ("section 2(6)", "CGST Act, 2017", "Section 2(6) CGST Act", "Aggregate turnover definition", "active", ""),
    ("section 2(6) igst", "IGST Act, 2017", "Section 2(6) IGST Act", "Export of services conditions", "active", ""),
    ("section 2(30)", "CGST Act, 2017", "Section 2(30) CGST Act", "Composite supply definition", "active", ""),
    ("section 2(74)", "CGST Act, 2017", "Section 2(74) CGST Act", "Mixed supply definition", "active", ""),
    ("section 2(90)", "CGST Act, 2017", "Section 2(90) CGST Act", "Principal supply definition", "active", "Defines 'principal supply', NOT general 'supply'."),
    ("section 5 igst", "IGST Act, 2017", "Section 5 IGST Act", "Levy & collection of IGST", "active", ""),
    ("section 7 igst", "IGST Act, 2017", "Section 7 IGST Act", "Inter-State supply definition", "active", ""),
    ("section 8 igst", "IGST Act, 2017", "Section 8 IGST Act", "Intra-State supply definition", "active", ""),
    ("section 8", "CGST Act, 2017", "Section 8 CGST Act", "Tax liability on composite (8(a)) and mixed (8(b)) supplies", "active", "Sub-clauses are Section 8(a) and 8(b), NOT 8(1)(a)/(b)."),
    ("section 9", "CGST Act, 2017", "Section 9 CGST Act", "Levy & collection of CGST (9(3) RCM, 9(5) ECO)", "active", ""),
    ("section 10(1)(a) igst", "IGST Act, 2017", "Section 10(1)(a) IGST Act", "Place of supply of goods involving movement", "active", ""),
    ("section 12(2)", "CGST Act, 2017", "Section 12(2) CGST Act", "Time of supply of goods", "active", ""),
    ("section 12(2) igst", "IGST Act, 2017", "Section 12(2) IGST Act", "General place of supply of domestic services", "active", ""),
    ("section 12(3) igst", "IGST Act, 2017", "Section 12(3) IGST Act", "Place of supply of immovable-property services", "active", ""),
    ("section 12(7) igst", "IGST Act, 2017", "Section 12(7) IGST Act", "Place of supply of event organization services", "active", ""),
    ("section 12(3)", "CGST Act, 2017", "Section 12(3) CGST Act", "Time of supply of goods under RCM (30-day rule)", "active", ""),
    ("section 12(4)", "CGST Act, 2017", "Section 12(4) CGST Act", "Time of supply of vouchers for goods", "active", ""),
    ("section 13(2)", "CGST Act, 2017", "Section 13(2) CGST Act", "Time of supply of services (forward charge)", "active", ""),
    ("section 13(3)", "CGST Act, 2017", "Section 13(3) CGST Act", "Time of supply of services under RCM (60-day rule)", "active", ""),
    ("section 14", "CGST Act, 2017", "Section 14 CGST Act", "Time of supply on change in rate of tax", "active", ""),
    ("section 13(2) igst", "IGST Act, 2017", "Section 13(2) IGST Act", "Default cross-border place of supply (recipient location)", "active", ""),
    ("section 13(8)(b) igst", "IGST Act, 2017", "Section 13(8)(b) IGST Act", "Intermediary services POS (omitted w.e.f. 2026-03-30)", "omitted", "Omitted w.e.f. 30 March 2026; historical up to 29 March 2026."),
    ("section 15", "CGST Act, 2017", "Section 15 CGST Act", "Value of taxable supply & discounts 15(3)", "active", ""),
    ("section 15(3)(a)", "CGST Act, 2017", "Section 15(3)(a) CGST Act", "Pre-supply invoice discount exclusion", "active", ""),
    ("section 15(3)(b)", "CGST Act, 2017", "Section 15(3)(b) CGST Act", "Post-supply discount exclusion (amended w.e.f. 2026-11-01)", "active", ""),
    ("section 16(2)", "CGST Act, 2017", "Section 16(2) CGST Act", "Eligibility conditions for ITC (+ 1st & 2nd provisos)", "active", ""),
    ("section 16(2)(aa)", "CGST Act, 2017", "Section 16(2)(aa) CGST Act", "GSTR-2B communication requirement for ITC", "active", ""),
    ("section 16 igst", "IGST Act, 2017", "Section 16 IGST Act", "Zero-rated supply (exports / SEZ)", "active", ""),
    ("section 17(5)", "CGST Act, 2017", "Section 17(5) CGST Act", "Blocked ITC credits (17(5)(a),(ab),(b),(c),(d))", "active", ""),
    ("section 22", "CGST Act, 2017", "Section 22 CGST Act", "Threshold registration liability", "active", ""),
    ("section 23", "CGST Act, 2017", "Section 23 CGST Act", "Persons not liable for registration", "active", ""),
    ("section 24", "CGST Act, 2017", "Section 24 CGST Act", "Compulsory registration (incl. 24(ix) ECO)", "active", ""),
    ("section 25", "CGST Act, 2017", "Section 25 CGST Act", "Procedure for registration", "active", ""),
    ("section 31(1)(a)", "CGST Act, 2017", "Section 31(1)(a) CGST Act", "Tax invoice timing — removal of goods", "active", ""),
    ("section 31(2)", "CGST Act, 2017", "Section 31(2) CGST Act", "Tax invoice timing — supply of services", "active", ""),
    ("section 31(3)(d)", "CGST Act, 2017", "Section 31(3)(d) CGST Act", "Receipt voucher on advance payment", "active", ""),
    ("rule 47", "CGST Rules, 2017", "Rule 47 CGST Rules", "30-day time limit for issuing service tax invoice (45 days banks)", "active", ""),
    ("section 34", "CGST Act, 2017", "Section 34 CGST Act", "Credit and debit notes", "active", ""),
    ("section 37", "CGST Act, 2017", "Section 37 CGST Act", "Furnishing details of outward supplies (GSTR-1)", "active", ""),
    ("section 39", "CGST Act, 2017", "Section 39 CGST Act", "Furnishing of returns (GSTR-3B / GSTR-4)", "active", ""),
    ("section 50", "CGST Act, 2017", "Section 50 CGST Act", "Interest on delayed payment of tax", "active", ""),
    ("section 52", "CGST Act, 2017", "Section 52 CGST Act", "Collection of tax at source by ECO", "active", ""),
    ("section 54", "CGST Act, 2017", "Section 54 CGST Act", "Refund of tax", "active", ""),
    ("rule 35", "CGST Rules, 2017", "Rule 35 CGST Rules", "Value of supply inclusive of GST", "active", ""),
    ("rule 36(4)", "CGST Rules, 2017", "Rule 36(4) CGST Rules", "ITC restriction to GSTR-2B communicated invoices", "active", ""),
    ("rule 37", "CGST Rules, 2017", "Rule 37 CGST Rules", "Reversal of ITC on 180-day non-payment + interest", "active", ""),
    ("rule 37a", "CGST Rules, 2017", "Rule 37A CGST Rules", "ITC reversal on supplier GSTR-3B default by 30 Nov", "active", ""),
    ("rule 48(4)", "CGST Rules, 2017", "Rule 48(4) CGST Rules", "E-invoicing IRN preparation", "active", ""),
    ("rule 50", "CGST Rules, 2017", "Rule 50 CGST Rules", "Receipt voucher contents", "active", ""),
    ("rule 59", "CGST Rules, 2017", "Rule 59 CGST Rules", "FORM GSTR-1 details of outward supplies", "active", ""),
    ("rule 61", "CGST Rules, 2017", "Rule 61 CGST Rules", "FORM GSTR-3B monthly/quarterly return", "active", ""),
    ("rule 67", "CGST Rules, 2017", "Rule 67 CGST Rules", "FORM GSTR-8 ECO TCS statement", "active", ""),
    ("rule 89(4)", "CGST Rules, 2017", "Rule 89(4) CGST Rules", "Formula for refund of unutilized ITC on zero-rated supply", "active", ""),
    ("rule 96a", "CGST Rules, 2017", "Rule 96A CGST Rules", "Export under Bond/LUT and payment realization rules", "active", ""),
    # Explicit misattribution traps documented in evaluation
    ("section 2(77)", "CGST Act, 2017", "Section 2(77) CGST Act", "Non-resident taxable person", "trap_misattribution", "Section 2(77) defines 'non-resident taxable person', NOT intra-State supply (Section 8 IGST)."),
    ("section 2(5)", "CGST Act, 2017", "Section 2(5) CGST Act", "Agent definition", "trap_misattribution", "Section 2(5) defines 'agent', NOT inter-State supply (Section 7 IGST)."),
    ("rule 46a", "CGST Rules, 2017", "Rule 46A CGST Rules", "Invoice-cum-bill of supply", "trap_misattribution", "Rule 46A is Invoice-cum-bill of supply, NOT e-invoicing (Rule 48(4))."),
    ("section 8(1)(a)", "CGST Act, 2017", "Section 8(1)(a) (Non-existent notation)", "Invalid sub-numbering", "trap_misattribution", "Correct notation is Section 8(a) and Section 8(b), not Section 8(1)(a)/(b)."),
    ("section 8(1)(b)", "CGST Act, 2017", "Section 8(1)(b) (Non-existent notation)", "Invalid sub-numbering", "trap_misattribution", "Correct notation is Section 8(a) and Section 8(b), not Section 8(1)(a)/(b)."),
]
