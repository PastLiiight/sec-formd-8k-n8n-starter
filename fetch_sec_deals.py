from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SEC_EFTS_ENDPOINT = "https://efts.sec.gov/LATEST/search-index"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"
SEC_USER_AGENT = "PastLightData/1.0 (he2619522@gmail.com)"
APIFY_ACTOR_URL = "https://apify.com/zhengheee/sec-formd-8k-deal-feed"
PASTLIGHT_URL = "https://pastlight.dev/"

ITEM_8K_MAP = {
    "1.01": "Entry into a Material Definitive Agreement",
    "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership",
    "1.04": "Mine Safety Reporting",
    "1.05": "Material Cybersecurity Incidents",
    "2.01": "Completion of Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition",
    "2.03": "Creation of a Direct Financial Obligation",
    "2.04": "Triggering Events Accelerating Financial Obligation",
    "2.05": "Costs Associated with Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.01": "Notice of Delisting or Listing Rule Failure",
    "3.02": "Unregistered Sales of Equity Securities",
    "3.03": "Material Modification to Security Holder Rights",
    "4.01": "Changes in Certifying Accountant",
    "4.02": "Non-Reliance on Previously Issued Financial Statements",
    "5.01": "Changes in Control of Registrant",
    "5.02": "Departure/Election of Directors or Principal Officers",
    "5.03": "Amendments to Articles of Incorporation or Bylaws",
    "5.04": "Temporary Suspension of Trading Under Benefit Plans",
    "5.05": "Amendments to Code of Ethics",
    "5.06": "Change in Shell Company Status",
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "5.08": "Shareholder Director Nominations",
    "6.01": "ABS Informational and Computational Material",
    "6.02": "Change of Servicer or Trustee",
    "6.03": "Change in Credit Enhancement",
    "6.04": "Failure to Make a Required Distribution",
    "6.05": "Securities Act Updating Disclosure",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}

HIGH_PRIORITY_8K = {
    "1.01",
    "1.02",
    "1.03",
    "1.05",
    "2.01",
    "2.02",
    "2.05",
    "4.02",
    "5.01",
    "5.02",
}

MEDIUM_PRIORITY_8K = {
    "2.03",
    "2.04",
    "2.06",
    "3.01",
    "3.02",
    "3.03",
    "4.01",
    "5.03",
    "5.06",
    "7.01",
    "8.01",
}

FORM_D_EXEMPTION_MAP = {
    "04": "Rule 504",
    "04.1": "Rule 504(b)(1)(i)",
    "04.2": "Rule 504(b)(1)(ii)",
    "04.3": "Rule 504(b)(1)(iii)",
    "05": "Rule 505",
    "06": "Rule 506",
    "06B": "Rule 506(b)",
    "06C": "Rule 506(c)",
    "46": "Section 4(a)(5)",
    "3C": "Investment Company Act Section 3(c)",
    "3C.1": "Section 3(c)(1) Private Fund",
    "3C.7": "Section 3(c)(7) Qualified Purchaser Fund",
}

SIC_DIVISION_MAP = {
    "13": "Oil & Gas Extraction",
    "28": "Chemicals & Pharmaceuticals",
    "35": "Industrial & Computer Equipment",
    "36": "Electronic & Electrical Equipment",
    "37": "Transportation Equipment",
    "38": "Measuring, Medical & Optical Instruments",
    "48": "Communications",
    "49": "Electric, Gas & Sanitary Services",
    "60": "Depository Institutions & Banking",
    "62": "Security & Commodity Brokers",
    "63": "Insurance Carriers",
    "65": "Real Estate",
    "67": "Holding & Investment Offices",
    "73": "Business Services & Software",
    "80": "Health Services",
    "87": "Engineering, Accounting & R&D Services",
}

PRIORITY_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}


class RateLimitedSecClient:
    def __init__(self, min_interval: float = 0.16, timeout: float = 20.0) -> None:
        self.min_interval = min_interval
        self.timeout = timeout
        self._next_allowed = 0.0

    def get_text(self, url: str, accept: str = "application/json", attempts: int = 3) -> str:
        last_err: Exception | None = None
        for attempt in range(1, attempts + 1):
            now = time.monotonic()
            if now < self._next_allowed:
                time.sleep(self._next_allowed - now)
            self._next_allowed = time.monotonic() + self.min_interval
            req = urllib.request.Request(
                url,
                method="GET",
                headers={
                    "Accept": accept,
                    "User-Agent": SEC_USER_AGENT,
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return resp.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as exc:
                last_err = exc
                if exc.code in {429, 500, 502, 503, 504} and attempt < attempts:
                    time.sleep(0.9 * attempt)
                    continue
                raise
            except urllib.error.URLError as exc:
                last_err = exc
                if attempt < attempts:
                    time.sleep(0.9 * attempt)
                    continue
                raise
        raise RuntimeError(f"SEC request failed: {last_err}")

    def get_json(self, url: str) -> dict:
        raw = self.get_text(url, accept="application/json")
        return json.loads(raw)


def clean_text(value: object) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def pad_cik(raw: object) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits.zfill(10) if digits else ""


def strip_cik_zeros(cik: str) -> str:
    digits = re.sub(r"\D", "", cik).lstrip("0")
    return digits or "0"


def parse_usd(raw: object) -> float | None:
    text = clean_text(raw).replace("$", "").replace(",", "")
    if not text or text.lower() == "indefinite":
        return None
    try:
        val = float(text)
    except ValueError:
        return None
    return int(val) if val.is_integer() else val


def parse_int(raw: object) -> int | None:
    num = parse_usd(raw)
    return int(num) if num is not None else None


def is_pooled_exemption(code: str) -> bool:
    return bool(re.match(r"^3C(\.|$)", clean_text(code), flags=re.IGNORECASE))


def parse_display_name(raw_name: str, extract_tickers: bool = False) -> tuple[str, list[str]]:
    text = clean_text(raw_name)
    if not text:
        return "", []
    without_cik = re.sub(r"\s*\(CIK\s+\d+\)\s*$", "", text, flags=re.IGNORECASE).strip()
    if not extract_tickers:
        return without_cik, []
    match = re.match(r"^(.*?)\s+\(([A-Z0-9.,\s-]+)\)$", without_cik)
    if not match:
        return without_cik, []
    tokens = [clean_text(t) for t in match.group(2).split(",") if clean_text(t)]
    if tokens and all(re.match(r"^[A-Z]{1,5}(?:[.-][A-Z0-9]{1,2})?$", t) for t in tokens):
        seen: list[str] = []
        for token in tokens:
            if token not in seen:
                seen.append(token)
        return clean_text(match.group(1)) or without_cik, seen
    return without_cik, []


def parse_city_state(location: str, fallback_state: str) -> tuple[str | None, str | None]:
    loc = clean_text(location)
    fb = clean_text(fallback_state).upper() or None
    if not loc:
        return None, fb
    if "," in loc:
        city_part, state_part = loc.rsplit(",", 1)
        city = clean_text(city_part) or None
        st = clean_text(state_part).upper()
        state = st if len(st) == 2 else (fb or st or None)
        return city, state
    return loc, fb


def decode_sic(sic_code: str | None) -> str | None:
    code = clean_text(sic_code)
    if not code:
        return None
    label = SIC_DIVISION_MAP.get(code[:2])
    return f"{label} (SIC {code})" if label else f"SIC {code}"


def build_archive_urls(cik: str, adsh: str, filename: str, xsl: str | None = None) -> tuple[str, str, str | None]:
    base = f"{SEC_ARCHIVES_BASE}/{strip_cik_zeros(cik)}/{adsh.replace('-', '')}"
    index_url = f"{base}/{adsh}-index.htm"
    clean_file = clean_text(filename)
    raw_url = f"{base}/{clean_file}" if clean_file else index_url
    doc_url = f"{base}/{xsl}/{clean_file}" if xsl and clean_file else raw_url
    xml_url = raw_url if clean_file.lower().endswith(".xml") else None
    return index_url, doc_url, xml_url


def compute_snapshot_sha256(record: dict) -> str:
    canonical = {
        "accession_number": record["accession_number"],
        "source_stream": record["source_stream"],
        "form_type": record["form_type"],
        "filed_date": record["filed_date"],
        "cik": record["cik"],
        "company_name": record["company_name"],
        "industry": record["industry"],
        "business_state": record["business_state"],
        "offering_amount_usd": record["offering_amount_usd"],
        "amount_sold_usd": record["amount_sold_usd"],
        "investor_count": record["investor_count"],
        "event_codes": record["event_codes"],
        "document_url": record["document_url"],
    }
    payload = json.dumps(canonical, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_efts_url(form_root: str, days_back: int, query: str, from_offset: int) -> str:
    today = datetime.datetime.now(datetime.timezone.utc).date()
    start = today - datetime.timedelta(days=days_back)
    params = {
        "forms": form_root,
        "dateRange": "custom",
        "startdt": start.isoformat(),
        "enddt": today.isoformat(),
        "from": str(from_offset),
    }
    if query:
        params["q"] = query
    return f"{SEC_EFTS_ENDPOINT}?{urllib.parse.urlencode(params)}"


def dedupe_hits_prefer_primary(hits: list[dict]) -> list[dict]:
    by_adsh: dict[str, dict] = {}
    for hit in hits:
        src = hit.get("_source") or {}
        adsh = clean_text(src.get("adsh"))
        if not adsh:
            continue
        existing = by_adsh.get(adsh)
        if existing is None:
            by_adsh[adsh] = hit
            continue
        existing_seq = int((existing.get("_source") or {}).get("sequence") or 999)
        current_seq = int(src.get("sequence") or 999)
        if current_seq < existing_seq:
            by_adsh[adsh] = hit
    return list(by_adsh.values())


def xml_text(node: ET.Element | None, path: str) -> str:
    if node is None:
        return ""
    found = node.find(path)
    if found is None:
        return ""
    return clean_text("".join(found.itertext()))


def xml_bool(node: ET.Element | None, path: str) -> bool:
    return xml_text(node, path).lower() == "true"


def parse_form_d_xml(xml_content: str, hit_meta: dict) -> dict | None:
    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError:
        return None

    issuer = root.find("primaryIssuer")
    address = issuer.find("issuerAddress") if issuer is not None else None
    offering = root.find("offeringData")
    industry_node = offering.find("industryGroup") if offering is not None else None
    type_node = offering.find("typeOfFiling") if offering is not None else None
    sec_node = offering.find("typesOfSecuritiesOffered") if offering is not None else None
    sales_node = offering.find("offeringSalesAmounts") if offering is not None else None
    inv_node = offering.find("investors") if offering is not None else None
    sig_node = offering.find("signatureBlock/signature") if offering is not None else None

    adsh = clean_text(hit_meta.get("adsh"))
    cik = pad_cik(xml_text(issuer, "cik") or hit_meta.get("cik"))
    form_type = clean_text(xml_text(root, "submissionType") or hit_meta.get("form") or "D")
    is_amendment = "/A" in form_type.upper() or xml_bool(type_node, "newOrAmendment/isAmendment")
    filed_date = clean_text(hit_meta.get("file_date"))

    fallback_name, _ = parse_display_name(hit_meta.get("display_name") or "", False)
    company_name = xml_text(issuer, "entityName") or fallback_name or f"CIK {cik}"
    entity_type = xml_text(issuer, "entityType") or None
    year_inc = parse_int(xml_text(issuer, "yearOfInc/value"))
    city = xml_text(address, "city") or hit_meta.get("fallback_city") or None
    raw_state = xml_text(address, "stateOrCountry") or hit_meta.get("fallback_state") or ""
    state = raw_state.upper() if raw_state else None
    inc_state = xml_text(issuer, "jurisdictionOfInc") or hit_meta.get("inc_state") or None
    phone = xml_text(issuer, "issuerPhoneNumber") or None

    ind_base = xml_text(industry_node, "industryGroupType")
    fund_sub = xml_text(industry_node, "investmentFundInfo/investmentFundType")
    industry = f"{ind_base} - {fund_sub}" if ind_base and fund_sub else (ind_base or None)

    exemption_codes: list[str] = []
    if offering is not None:
        for item in offering.findall("federalExemptionsExclusions/item"):
            code = clean_text(item.text).upper()
            if code and code not in exemption_codes:
                exemption_codes.append(code)
    if not exemption_codes:
        exemption_codes = list(hit_meta.get("items") or [])
    exemptions = []
    for code in exemption_codes:
        label = FORM_D_EXEMPTION_MAP.get(code, code)
        if label not in exemptions:
            exemptions.append(label)

    security_types: list[str] = []
    for tag, label in [
        ("isEquityType", "Equity"),
        ("isDebtType", "Debt"),
        ("isOptionToAcquireType", "Option / Warrant / SAFE"),
        ("isSecurityToBeAcquiredType", "Security to be Acquired"),
        ("isPooledInvestmentFundType", "Pooled Investment Fund"),
        ("isTenantInCommonType", "Tenant-in-Common"),
        ("isMineralPropertyType", "Mineral Property"),
    ]:
        if xml_bool(sec_node, tag):
            security_types.append(label)
    if xml_bool(sec_node, "isOtherType"):
        desc = xml_text(sec_node, "descriptionOfOtherType")
        security_types.append(f"Other ({desc})" if desc else "Other")

    is_pooled = (
        bool(re.search(r"pooled investment", industry or "", flags=re.IGNORECASE))
        or xml_bool(sec_node, "isPooledInvestmentFundType")
        or any(is_pooled_exemption(code) for code in exemption_codes)
    )

    offering_usd = parse_usd(xml_text(sales_node, "totalOfferingAmount"))
    sold_usd = parse_usd(xml_text(sales_node, "totalAmountSold"))
    remaining_usd = parse_usd(xml_text(sales_node, "totalRemaining"))
    min_inv_usd = parse_usd(xml_text(offering, "minimumInvestmentAccepted"))
    investor_count = parse_int(xml_text(inv_node, "totalNumberAlreadyInvested"))
    first_sale_date = xml_text(type_node, "dateOfFirstSale/value") or None

    executives: list[str] = []
    for person in root.findall("relatedPersonsList/relatedPersonInfo"):
        parts = [
            xml_text(person, "relatedPersonName/firstName"),
            xml_text(person, "relatedPersonName/middleName"),
            xml_text(person, "relatedPersonName/lastName"),
        ]
        full_name = clean_text(" ".join(p for p in parts if p))
        if not full_name:
            continue
        roles: list[str] = []
        for rel in person.findall("relatedPersonRelationshipList/relationship"):
            r_text = clean_text(rel.text)
            if r_text and r_text not in roles:
                roles.append(r_text)
        entry = f"{full_name} ({', '.join(roles)})" if roles else full_name
        if entry not in executives:
            executives.append(entry)

    signer_name = (
        xml_text(sig_node, "nameOfSigner")
        or re.sub(r"^/s/", "", xml_text(sig_node, "signatureName"), flags=re.IGNORECASE).strip()
        or None
    )
    signer_title = xml_text(sig_node, "signatureTitle") or None

    signal_priority = "LOW"
    if (sold_usd is not None and sold_usd >= 1000000) or (offering_usd is not None and offering_usd >= 5000000):
        signal_priority = "HIGH"
    elif (sold_usd is not None and sold_usd > 0) or (offering_usd is not None and offering_usd > 0):
        signal_priority = "MEDIUM"

    index_url, doc_url, xml_url = build_archive_urls(
        cik,
        adsh,
        hit_meta.get("filename") or "primary_doc.xml",
        hit_meta.get("xsl") or "xslFormDX01",
    )

    record = {
        "accession_number": adsh,
        "source_stream": "FORM_D",
        "form_type": form_type,
        "is_amendment": is_amendment,
        "filed_date": filed_date,
        "cik": cik,
        "company_name": company_name,
        "tickers": [],
        "entity_type": entity_type,
        "industry": industry,
        "sic_code": None,
        "business_city": city,
        "business_state": state,
        "incorporation_state": inc_state,
        "year_incorporated": year_inc,
        "issuer_phone": phone,
        "offering_amount_usd": offering_usd,
        "amount_sold_usd": sold_usd,
        "amount_remaining_usd": remaining_usd,
        "min_investment_usd": min_inv_usd,
        "investor_count": investor_count,
        "first_sale_date": first_sale_date,
        "is_pooled_fund": is_pooled,
        "exemptions": exemptions,
        "security_types": security_types,
        "executives": executives,
        "signer_name": signer_name,
        "signer_title": signer_title,
        "event_codes": exemption_codes,
        "event_descriptions": exemptions or ["Regulation D Private Placement"],
        "signal_priority": signal_priority,
        "filing_index_url": index_url,
        "document_url": doc_url,
        "raw_xml_url": xml_url,
    }
    record["snapshot_sha256"] = compute_snapshot_sha256(record)
    return record


def normalize_8k_hit(hit: dict) -> dict | None:
    src = hit.get("_source") or {}
    adsh = clean_text(src.get("adsh"))
    ciks = src.get("ciks") or []
    cik = pad_cik(ciks[0] if isinstance(ciks, list) and ciks else ciks)
    if not adsh or not cik:
        return None

    form_type = clean_text(src.get("form") or "8-K")
    is_amendment = "/A" in form_type.upper()
    filed_date = clean_text(src.get("file_date"))
    display_names = src.get("display_names") or []
    company_name, tickers = parse_display_name(display_names[0] if display_names else "", True)

    sics = src.get("sics") or []
    sic_code = clean_text(sics[0]) if isinstance(sics, list) and sics else None
    industry = decode_sic(sic_code)

    locs = src.get("biz_locations") or []
    states = src.get("biz_states") or []
    inc_states = src.get("inc_states") or []
    city, state = parse_city_state(locs[0] if locs else "", states[0] if states else "")
    inc_state = clean_text(inc_states[0]).upper() if inc_states else None

    event_codes: list[str] = []
    for code in src.get("items") or []:
        c = clean_text(code)
        if c and c not in event_codes:
            event_codes.append(c)

    event_descriptions = (
        [f"{c}: {ITEM_8K_MAP[c]}" if c in ITEM_8K_MAP else f"Item {c}" for c in event_codes]
        if event_codes
        else ["Current Report (Form 8-K)"]
    )

    signal_priority = "LOW"
    if any(c in HIGH_PRIORITY_8K for c in event_codes):
        signal_priority = "HIGH"
    elif any(c in MEDIUM_PRIORITY_8K for c in event_codes):
        signal_priority = "MEDIUM"

    hit_id = clean_text(hit.get("_id"))
    filename = hit_id.split(":", 1)[1] if ":" in hit_id else ""
    index_url, doc_url, _ = build_archive_urls(cik, adsh, filename, None)

    record = {
        "accession_number": adsh,
        "source_stream": "8-K",
        "form_type": form_type,
        "is_amendment": is_amendment,
        "filed_date": filed_date,
        "cik": cik,
        "company_name": company_name or f"CIK {cik}",
        "tickers": tickers,
        "entity_type": "Public Registrant",
        "industry": industry,
        "sic_code": sic_code,
        "business_city": city,
        "business_state": state,
        "incorporation_state": inc_state,
        "year_incorporated": None,
        "issuer_phone": None,
        "offering_amount_usd": None,
        "amount_sold_usd": None,
        "amount_remaining_usd": None,
        "min_investment_usd": None,
        "investor_count": None,
        "first_sale_date": None,
        "is_pooled_fund": False,
        "exemptions": [],
        "security_types": [],
        "executives": [],
        "signer_name": None,
        "signer_title": None,
        "event_codes": event_codes,
        "event_descriptions": event_descriptions,
        "signal_priority": signal_priority,
        "filing_index_url": index_url,
        "document_url": doc_url,
        "raw_xml_url": None,
    }
    record["snapshot_sha256"] = compute_snapshot_sha256(record)
    return record


def fetch_8k_filings(
    client: RateLimitedSecClient,
    days_back: int,
    query: str,
    states: set[str],
    target: int,
) -> list[dict]:
    records: list[dict] = []
    seen: set[str] = set()
    max_pages = 4 if states else 2
    for page in range(max_pages):
        if len(records) >= target:
            break
        data = client.get_json(build_efts_url("8-K", days_back, query, page * 100))
        raw_hits = (data.get("hits") or {}).get("hits") or []
        if not raw_hits:
            break
        for hit in dedupe_hits_prefer_primary(raw_hits):
            record = normalize_8k_hit(hit)
            if not record or record["accession_number"] in seen:
                continue
            seen.add(record["accession_number"])
            if states and (record["business_state"] or "").upper() not in states:
                continue
            records.append(record)
            if len(records) >= target:
                break
        total = int(((data.get("hits") or {}).get("total") or {}).get("value") or 0)
        if (page + 1) * 100 >= total or len(raw_hits) < 100:
            break
    return records


def fetch_form_d_filings(
    client: RateLimitedSecClient,
    days_back: int,
    query: str,
    states: set[str],
    min_sold: int,
    exclude_pooled: bool,
    target: int,
) -> tuple[list[dict], int]:
    records: list[dict] = []
    seen: set[str] = set()
    pooled_filtered = 0
    xml_fetched = 0
    max_xml = min(150, max(target * 3, 40))

    for page in range(4):
        if len(records) >= target or xml_fetched >= max_xml:
            break
        data = client.get_json(build_efts_url("D", days_back, query, page * 100))
        raw_hits = (data.get("hits") or {}).get("hits") or []
        if not raw_hits:
            break
        for hit in dedupe_hits_prefer_primary(raw_hits):
            if len(records) >= target or xml_fetched >= max_xml:
                break
            src = hit.get("_source") or {}
            adsh = clean_text(src.get("adsh"))
            ciks = src.get("ciks") or []
            cik = pad_cik(ciks[0] if isinstance(ciks, list) and ciks else ciks)
            if not adsh or not cik or adsh in seen:
                continue
            seen.add(adsh)

            pre_states = [clean_text(s).upper() for s in (src.get("biz_states") or []) if clean_text(s)]
            if states and pre_states and not any(s in states for s in pre_states):
                continue

            pre_items = [clean_text(i).upper() for i in (src.get("items") or []) if clean_text(i)]
            if exclude_pooled and any(is_pooled_exemption(i) for i in pre_items):
                pooled_filtered += 1
                continue

            hit_id = clean_text(hit.get("_id"))
            filename = hit_id.split(":", 1)[1] if ":" in hit_id else "primary_doc.xml"
            _, _, xml_url = build_archive_urls(cik, adsh, filename, src.get("xsl") or "xslFormDX01")
            if not xml_url:
                continue

            xml_fetched += 1
            try:
                xml_body = client.get_text(xml_url, accept="application/xml, text/xml, */*")
            except (urllib.error.URLError, urllib.error.HTTPError, RuntimeError):
                continue

            locs = src.get("biz_locations") or []
            fb_city, fb_state = parse_city_state(locs[0] if locs else "", pre_states[0] if pre_states else "")
            inc_states = src.get("inc_states") or []
            record = parse_form_d_xml(
                xml_body,
                {
                    "adsh": adsh,
                    "cik": cik,
                    "form": src.get("form") or "D",
                    "file_date": src.get("file_date") or "",
                    "display_name": (src.get("display_names") or [""])[0],
                    "filename": filename,
                    "xsl": src.get("xsl") or "xslFormDX01",
                    "items": pre_items,
                    "fallback_city": fb_city,
                    "fallback_state": fb_state,
                    "inc_state": inc_states[0] if inc_states else None,
                },
            )
            if not record:
                continue
            if exclude_pooled and record["is_pooled_fund"]:
                pooled_filtered += 1
                continue
            if states and (record["business_state"] or "").upper() not in states:
                continue
            if min_sold > 0 and (record["amount_sold_usd"] is None or record["amount_sold_usd"] < min_sold):
                continue
            records.append(record)

        total = int(((data.get("hits") or {}).get("total") or {}).get("value") or 0)
        if (page + 1) * 100 >= total or len(raw_hits) < 100:
            break

    return records, pooled_filtered


def merge_records(buckets: list[list[dict]], limit: int) -> list[dict]:
    non_empty = [b for b in buckets if b]
    if not non_empty:
        return []
    cursors = [0] * len(non_empty)
    selected: list[dict] = []
    seen: set[str] = set()
    while len(selected) < limit:
        progressed = False
        for idx, bucket in enumerate(non_empty):
            if len(selected) >= limit:
                break
            while cursors[idx] < len(bucket):
                item = bucket[cursors[idx]]
                cursors[idx] += 1
                if item["accession_number"] in seen:
                    continue
                seen.add(item["accession_number"])
                selected.append(item)
                progressed = True
                break
        if not progressed:
            break
    selected.sort(
        key=lambda r: (
            r.get("filed_date") or "",
            PRIORITY_RANK.get(r.get("signal_priority") or "LOW", 0),
            r.get("amount_sold_usd") or 0,
            r.get("accession_number") or "",
        ),
        reverse=True,
    )
    return selected


def format_usd(amount: float | int | None) -> str:
    if amount is None:
        return "n/a"
    return f"${amount:,.0f}"


def render_markdown(records: list[dict], summary: dict) -> str:
    lines = [
        "# US SEC EDGAR Form D & 8-K Deal Brief",
        "",
        f"- Generated (UTC): `{summary['queried_at_utc']}`",
        f"- Lookback window: `{summary['days_back']}` days | Stream: `{summary['form_filter']}`",
        f"- Returned records: **{summary['returned_records']}** (`{summary['form_d_records']}` Form D, `{summary['form_8k_records']}` Form 8-K, `{summary['high_priority_records']}` HIGH priority)",
        f"- Total Form D amount sold: **{format_usd(summary['total_amount_sold_usd'])}** | Pooled funds filtered: `{summary['pooled_funds_filtered']}`",
        "",
    ]

    form_d_rows = [r for r in records if r["source_stream"] == "FORM_D"]
    if form_d_rows:
        lines.extend(
            [
                "## Form D Private Fundraising Leads",
                "",
                "| Filed | Priority | Company | State | Industry | Sold (USD) | Offering (USD) | Phone | Filing |",
                "| --- | --- | --- | --- | --- | ---: | ---: | --- | --- |",
            ]
        )
        for r in form_d_rows:
            company = (r["company_name"] or "").replace("|", "/")
            industry = (r["industry"] or "n/a").replace("|", "/")
            phone = (r["issuer_phone"] or "n/a").replace("|", "/")
            lines.append(
                f"| {r['filed_date']} | {r['signal_priority']} | {company} | {r['business_state'] or '--'} | {industry} | {format_usd(r['amount_sold_usd'])} | {format_usd(r['offering_amount_usd'])} | {phone} | [View]({r['document_url']}) |"
            )
        lines.append("")

    eight_k_rows = [r for r in records if r["source_stream"] == "8-K"]
    if eight_k_rows:
        lines.extend(
            [
                "## Form 8-K Material Events",
                "",
                "| Filed | Priority | Company | Tickers | State | Events | Filing |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for r in eight_k_rows:
            company = (r["company_name"] or "").replace("|", "/")
            tickers = ", ".join(r["tickers"]) if r["tickers"] else "--"
            events = "; ".join(r["event_descriptions"]).replace("|", "/")
            lines.append(
                f"| {r['filed_date']} | {r['signal_priority']} | {company} | {tickers} | {r['business_state'] or '--'} | {events} | [View]({r['document_url']}) |"
            )
        lines.append("")

    if not records:
        lines.extend(["No matching SEC EDGAR filings found for the selected filters.", ""])

    lines.extend(
        [
            "---",
            f"Automate daily scheduled Form D + 8-K alerts in the cloud (128 MB, Clay/n8n/MCP ready) with the hosted Apify Actor: {APIFY_ACTOR_URL}",
            f"Need custom private deal-flow watchlists or CRM enrichment pipelines? Visit {PASTLIGHT_URL}",
        ]
    )
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="fetch_sec_deals.py",
        description="Fetch live US SEC EDGAR Form D startup fundraising and Form 8-K material events over official public APIs.",
    )
    parser.add_argument("--days", type=int, default=7, help="Lookback window in calendar days (1-90).")
    parser.add_argument(
        "--form",
        choices=["all", "form_d", "8-k"],
        default="all",
        help="Filing stream to fetch: all, form_d, or 8-k.",
    )
    parser.add_argument("--query", default="", help="Optional EDGAR full-text, company name, or ticker query.")
    parser.add_argument("--state", default="", help="Optional comma-separated 2-letter US state codes (e.g. CA,NY).")
    parser.add_argument("--min-sold", type=int, default=0, help="Minimum USD amount sold for Form D filings.")
    parser.add_argument("--include-pooled", action="store_true", help="Include pooled investment funds on Form D.")
    parser.add_argument("--limit", type=int, default=20, help="Maximum total deduplicated records (1-200).")
    parser.add_argument("--json", action="store_true", help="Emit JSON payload instead of Markdown brief.")
    parser.add_argument("--out", default="", help="Optional output file path.")
    return parser.parse_args(argv)


def run_fetch(args: argparse.Namespace, client: RateLimitedSecClient | None = None) -> tuple[list[dict], dict]:
    days_back = max(1, min(90, int(args.days)))
    limit = max(1, min(200, int(args.limit)))
    min_sold = max(0, int(args.min_sold))
    query = clean_text(args.query)
    states = {clean_text(s).upper() for s in str(args.state or "").split(",") if len(clean_text(s)) >= 2}
    exclude_pooled = not bool(args.include_pooled)
    sec_client = client or RateLimitedSecClient()

    wants_8k = args.form in {"all", "8-k"}
    wants_form_d = args.form in {"all", "form_d"}

    eight_k_records: list[dict] = []
    form_d_records: list[dict] = []
    pooled_filtered = 0

    if wants_8k:
        eight_k_records = fetch_8k_filings(sec_client, days_back, query, states, limit)

    if wants_form_d:
        form_d_target = max((limit + 1) // 2, limit - len(eight_k_records)) if wants_8k else limit
        form_d_records, pooled_filtered = fetch_form_d_filings(
            sec_client,
            days_back,
            query,
            states,
            min_sold,
            exclude_pooled,
            form_d_target,
        )

    records = merge_records([form_d_records, eight_k_records], limit)
    summary = {
        "returned_records": len(records),
        "form_d_records": sum(1 for r in records if r["source_stream"] == "FORM_D"),
        "form_8k_records": sum(1 for r in records if r["source_stream"] == "8-K"),
        "high_priority_records": sum(1 for r in records if r["signal_priority"] == "HIGH"),
        "total_amount_sold_usd": sum(
            r["amount_sold_usd"] for r in records if isinstance(r.get("amount_sold_usd"), (int, float))
        ),
        "pooled_funds_filtered": pooled_filtered,
        "form_filter": args.form,
        "days_back": days_back,
        "query": query,
        "queried_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return records, summary


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    records, summary = run_fetch(args)
    if args.json:
        output = json.dumps({"summary": summary, "records": records}, indent=2, ensure_ascii=False) + "\n"
    else:
        output = render_markdown(records, summary)

    if args.out:
        pathlib.Path(args.out).write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
