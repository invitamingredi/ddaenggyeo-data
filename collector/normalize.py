"""Keep source wording for all uncertain qualifications and financial amounts."""

import hashlib
import html
import re
from datetime import date
from urllib.parse import urlsplit

from .national import round_key
from .schedule import ALWAYS, display_day, display_range, schedule
from .sources import LICENSE, SOURCES, source_url

KINDS = [
    ("정책대출", r"학자금대출|대부사업|융자|저리.*대출|대출금 지원"),
    ("보증", r"특례보증|보증지원"),
    ("지역화폐", r"지역화폐|지역사랑상품권"),
    ("바우처", r"바우처|이용권"),
    ("요금 감면", r"요금 감면|요금감면|본인부담금 경감"),
    ("의료비", r"의료비|진료비"),
    ("주거비", r"주거급여|임차료|월세지원"),
    ("교육비", r"교육비|보육료"),
    ("교육", r"무료교육|무료 교육|교육 프로그램"),
    ("취업지원", r"일자리|취업지원"),
    ("현금성 지원", r"현금|연금 지급|수당 지급"),
]
CATEGORY = [
    ("여성·재취업", "경력단절|경력보유|여성새로"),
    ("출산·육아", "임신|임산부|육아|양육|영유아|출산|어린이|아동|부모급여"),
    ("중장년·노후", "노인|고령|노후|기초연금|중장년"),
    ("주거", "주거|주택|임대|월세"),
    ("취업·직장", "취업|근로자|직장|구직|실업"),
    ("창업·사업", "소상공인|창업|자영업"),
    ("청년", "청년"),
    ("의료·복지", "건강|장애|의료|복지|재활|환자"),
]
TAG_WORDS = {
    "영유아·아동": "아동|영유아",
    "초등학생": "초등",
    "중학생": "중학생",
    "고등학생": "고등학",
    "대학생": "대학",
    "대학원생": "대학원",
    "청년": "청년",
    "직장인": "근로자|직장인",
    "구직자·실업자": "구직|실업|취업",
    "경력단절·경력보유여성": "경력단절|경력보유",
    "프리랜서": "프리랜서",
    "임신 준비·임산부": "임신|임산부",
    "출산·육아": "출산|육아|양육",
    "다자녀": "다자녀",
    "한부모": "한부모",
    "신혼부부": "신혼",
    "1인 가구": "1인 가구|1인가구",
    "무주택": "무주택",
    "소상공인·자영업자": "소상공인|자영업",
    "예비창업자": "예비창업",
    "중장년": "중장년",
    "노년층": "노인|노년|고령",
    "장애인": "장애",
    "저소득층": "저소득",
    "농어업인": "농업|농어업|어업|농촌",
    "다문화 가정": "다문화",
}


def clean(value):
    text = str("" if value is None else value).strip()
    return html.unescape(
        re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE))
    ).strip()


def link(text):
    for url in re.findall(r"https?://[^\s<>]+", text, re.IGNORECASE):
        if urlsplit(url).hostname and not urlsplit(url).username:
            return url
    if re.fullmatch(r"(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:/[^\s<>]*)?", text):
        return "https://" + text
    return ""


def iso(text):
    if not text:
        return ""
    if re.match(r"^\d{8}(?:\D|$)", text):
        return date.fromisoformat(text[:8]).isoformat()
    return date.fromisoformat(text[:10]).isoformat()


def rule(field, op, value, evidence):
    return {"field": field, "op": op, "value": value, "evidence": evidence}


def normalize(source, row, stamp, verified_day=None):
    r = {k.strip(): clean(v) for k, v in row.items()}
    field = lambda *keys: "\n".join(
        dict.fromkeys(r.get(k, "") for k in keys if r.get(k))
    )
    last_month = raw_id = start = end = registered = region = period = method = docs = (
        contact
    ) = kind = ""
    source_date = stamp
    rules = []
    needs = True
    if source == "welfare":
        raw_id, title, agency, body, url, contact = (
            r[k]
            for k in (
                "서비스아이디",
                "서비스명",
                "소관부처명",
                "서비스요약",
                "서비스URL",
                "대표문의",
            )
        )
        period = field("신청기간")
        criteria = ""
        source_date = iso(r["최종수정일"]) or stamp
        age = {
            "장애인일자리지원": ("18세 이상", "min", 18),
            "노후긴급자금 대부사업": ("만 60세 이상", "min", 60),
            "아동 입원진료비 지원": ("만 15세 이하", "max", 15),
        }.get(title)
        if age and age[0] in body:
            rules.append(rule("age", age[1], age[2], age[0]))
        if title == "장애인일자리지원" and "미취업 장애인" in body:
            rules.append(rule("disability", "one", ["해당"], "미취업 장애인"))
        if (
            title == "청소년 발달장애인 방과후활동서비스"
            and "만 6세 이상~만 18세 미만" in body
        ):
            rules.extend(
                [
                    rule("age", "min", 6, "만 6세 이상"),
                    rule("age", "max", 17, "만 18세 미만"),
                ]
            )
        if title == "환경보건이용권" and "기초생활수급자 13세 미만 어린이" in body:
            rules.extend(
                [
                    rule("age", "max", 12, "13세 미만 어린이"),
                    rule("basicSupport", "one", ["해당"], "기초생활수급자"),
                ]
            )
    elif source == "scholar":
        title, agency, body, docs, url = (
            r[k]
            for k in (
                "상품명",
                "운영기관명",
                "지원내역 상세내용",
                "제출서류 상세내용",
                "홈페이지 주소",
            )
        )
        period = " ~ ".join((r["모집시작일"], r["모집종료일"]))
        criteria = "\n".join(
            f"{k.replace(' 상세내용', '')} · {r[k]}"
            for k in (
                "대학구분",
                "학년구분",
                "학과구분",
                "성적기준 상세내용",
                "소득기준 상세내용",
                "특정자격 상세내용",
                "지역거주여부 상세내용",
                "자격제한 상세내용",
                "추천필요여부 상세내용",
                "선발방법 상세내용",
            )
            if r[k]
        )
        if r["학과구분"] in [
            "공학계열",
            "교육계열",
            "사회계열",
            "예체능계열",
            "의약계열",
            "인문계열",
            "자연계열",
        ]:
            rules.append(rule("majorGroup", "one", [r["학과구분"]], r["학과구분"]))
        if r["대학구분"] in [
            "4년제(5~6년제포함)",
            "전문대(2~3년제)",
            "일반대학원",
            "전문대학원",
        ]:
            rules.append(rule("schoolType", "one", [r["대학구분"]], r["대학구분"]))
        income = re.fullmatch(
            r"[○\s]*(?:학자금\s*)?지원\s*구간\s*(\d+)\s*구간\s*이하[.\s]*",
            r["소득기준 상세내용"],
        )
        if income:
            rules.append(rule("aidBand", "max", int(income[1]), income[0]))
        if r["학년구분"] == "대학신입생":
            rules.append(rule("freshman", "one", ["해당"], "대학신입생"))
        if "공고일 현재 군포시에 계속하여 1년이상 주소를 두고 거주하는 자" == r[
            "지역거주여부 상세내용"
        ].lstrip("○ "):
            region = "경기도 군포시"
            rules.extend(
                [
                    rule("city", "one", ["군포시"], region),
                    rule("residenceMonths", "min", 12, "공고일 현재 계속하여 1년이상"),
                ]
            )
        if "직전 정규학기 성적 백분위 80점 이상 및 최소 12학점 이상 이수" == r[
            "성적기준 상세내용"
        ].lstrip("○ "):
            rules.extend(
                [
                    rule(
                        "lastPercentile",
                        "min",
                        80,
                        "직전 정규학기 성적 백분위 80점 이상",
                    ),
                    rule("lastCredits", "min", 12, "최소 12학점 이상 이수"),
                ]
            )
        pct = re.fullmatch(
            r"[○\s]*(?:소득인정액\s*)?(?:기준\s*)?중위소득\s*(\d+)%\s*이하[.\s]*",
            r["소득기준 상세내용"],
        )
        if pct:
            rules.append(rule("incomePercent", "max", int(pct[1]), pct[0]))
        kind = "장학금" if r["상품구분"] == "장학금" else "학자금 지원"
        if re.search(r"이자\s*지원|이자\s*면제|신용회복|상환\s*지원", title):
            kind = "상환·이자 지원"
        elif (
            re.search("대출|대부|융자", title)
            or r["상품구분"] == "학자금"
            and re.search("무이자 대여|무이자 대출", body)
        ):
            kind = "정책대출"
    elif source == "suwon":
        title, agency, body, criteria, method, period, contact = (
            r[k]
            for k in (
                "사업명",
                "사업 수탁 기관명",
                "지원내용",
                "지원대상",
                "신청방법",
                "신청기간",
                "전화번호",
            )
        )
        url = field("기타 (공고문 원문 링크 또는 첨부파일 정보)")
        region = "경기도 수원시"
        if criteria in (
            "수원시 소재 소상공인",
            "수원시 중소기업",
            "수원시 관내 중소기업",
        ):
            rules = [
                rule("businessCity", "one", ["수원시"], criteria),
                rule(
                    "enterprise",
                    "one",
                    ["소상공인"]
                    if "소상공인" in criteria
                    else ["중소기업", "소상공인"],
                    criteria,
                ),
            ]
            needs = False
    elif source == "gov24":
        raw_id, title, agency, body, criteria, period, method, docs, contact, url = (
            field(k)
            for k in (
                "서비스ID",
                "서비스명",
                "소관기관명",
                "지원내용",
                "지원대상",
                "신청기한",
                "신청방법",
                "구비서류",
                "문의처",
                "상세조회URL",
            )
        )
        if "신청기한" not in r:
            raise ValueError("Government API application-period field missing")
        criteria = field("지원대상", "선정기준")
        # Use the API's own service page. Do not forward arbitrary embedded links.
        if not re.fullmatch(
            r"https://plus\.gov\.kr/portal/benefitV2/benefitTotalSrvcList/"
            r"benefitSrvcDtl\?svcSeq=\d+&bnefType=all&svcId=" + re.escape(raw_id),
            url,
        ) or not re.fullmatch("[A-Za-z0-9]{12}", raw_id):
            url = ""
        if field("소관기관유형") in ("광역시도", "시군구"):
            region = agency
        elif field("소관기관유형") == "교육청" and agency.endswith("교육청"):
            region = agency.removesuffix("교육청")
        contact = contact or field("전화문의")
        declared = field("지원유형")
        kind = declared if declared else ""
        for key, op in [("JA0110", "min"), ("JA0111", "max")]:
            if r.get(key, "").isdigit() and int(r[key]) != (0 if op == "min" else 120):
                rules.append(
                    rule(
                        "age",
                        op,
                        int(r[key]),
                        f"대상연령 {'시작' if op == 'min' else '종료'} {r[key]}세",
                    )
                )
        sexes = [
            s
            for key, s in [("JA0101", "남성"), ("JA0102", "여성")]
            if r.get(key) in ("Y", "1")
        ]
        if len(sexes) == 1:
            rules.append(rule("gender", "one", sexes, " · ".join(sexes)))
        incomes = [
            v
            for k, v in zip(
                ["JA0201", "JA0202", "JA0203", "JA0204", "JA0205"],
                ["50% 이하", "51~75%", "76~100%", "101~200%", "200% 초과"],
            )
            if r.get(k) in ("Y", "1")
        ]
        if incomes and len(incomes) < 5:
            rules.append(
                rule("income", "one", incomes, "기준 중위소득 · " + " / ".join(incomes))
            )
        registered, source_date = (
            iso(field("등록일시")),
            iso(field("수정일시")) or stamp,
        )
    else:
        raw_id, title, agency, body, criteria, period, method, docs, contact = (
            field(k)
            for k in (
                "plcyNo",
                "plcyNm",
                "sprvsnInstCdNm",
                "plcySprtCn",
                "addAplyQlfcCndCn",
                "aplyYmd",
                "plcyAplyMthdCn",
                "sbmsnDcmntCn",
                "operInstPicTelno",
            )
        )
        body = body or field("plcyExplnCn")
        criteria = field("addAplyQlfcCndCn", "ptcpPrpTrgtCn", "earnEtcCn", "etcMttrCn")
        url = (
            link(field("aplyUrlAddr", "refUrlAddr1")) or "https://www.youthcenter.go.kr"
        )
        if r.get("sprtTrgtAgeLmtYn") == "Y":
            for k, op in [("sprtTrgtMinAge", "min"), ("sprtTrgtMaxAge", "max")]:
                if r.get(k, "").isdigit():
                    rules.append(
                        rule(
                            "age",
                            op,
                            int(r[k]),
                            f"지원 연령 {r[k]}세 {'이상' if op == 'min' else '이하'}",
                        )
                    )
        source_date, registered = (
            iso(field("lastMdfcnDt")) or stamp,
            iso(field("frstRegDt")),
        )
    if source == "youth":
        if "aplyPrdSeCd" not in r and "aplyYmd" not in r:
            raise ValueError("Youth API application-period fields missing")
        status = r.get("aplyPrdSeCd", "")
        if status == "0057002" and (not period or re.sub(r"\s+", "", period) in ALWAYS):
            period = "상시 신청"
        elif status and (status != "0057001" or re.sub(r"\s+", "", period) in ALWAYS):
            period = ""
    window = schedule(source, r, period, verified_day or stamp[:10])
    if source == "gov24" and "_types" in row and not url:
        window = None
    if "국가장학금" in title.replace(" ", "") and (
        not round_key(title) or not window or window["kind"] != "range"
    ):
        window = None
    if window and window["kind"] == "range":
        period = display_range(window)
        start = display_day(window["opensAt"])
        end = display_day(window["closesAt"] - 1)
    if not raw_id:
        raw_id = hashlib.sha256(
            "|".join(
                (agency, title, r["모집시작일"] if source == "scholar" else "")
            ).encode()
        ).hexdigest()[:24]
    excerpt = title + " " + body
    if not kind:
        kind = next((k for k, p in KINDS if re.search(p, title)), None) or next(
            (k for k, p in KINDS if re.search(p, body)), "기관 안내 확인"
        )
    category = [k for k, p in CATEGORY if re.search(p, excerpt)]
    if source == "scholar":
        category.insert(0, "장학금")
    if source == "youth":
        category.insert(0, "청년")
    if region:
        category = (
            ["지역별 혜택"] + (["창업·사업"] if source == "suwon" else []) + category
        )
    amounts = re.findall(
        r"(?:최대\s*|월\s*|연\s*|1인당\s*|업소당\s*)?(?:\d[\d,.]*\s*(?:억|천만|백만|십만|만|천)?\s*원)(?:\s*(?:이상|이하|이내|상당))?",
        body,
    )
    # A single quoted figure can mislead when a programme lists multiple rates or ranges.
    amount = (
        ""
        if len(amounts) != 1 or re.search(r"~|∼|소득|예산|매출|초과|미만", body)
        else amounts[0].strip()
    )
    result = {
        "id": f"{source}:{raw_id}",
        "title": title,
        "agency": agency,
        "body": body,
        "criteria": criteria,
        "kind": kind,
        "amount": amount,
        "categories": list(dict.fromkeys(category or ["의료·복지"])),
        "tags": [k for k, p in TAG_WORDS.items() if re.search(p, excerpt)],
        "schedule": window,
        "start": start,
        "end": end,
        "lastMonth": last_month,
        "registered": registered,
        "updated": source_date,
        "region": region,
        "period": period,
        "method": method,
        "documents": docs,
        "contact": contact,
        "url": link(url),
        "source": source,
        "sourceName": SOURCES[source][1],
        "sourceUrl": source_url(source),
        "license": LICENSE,
        "rules": rules,
        "manual": needs,
    }
    if source == "gov24":
        # A figure buried in a description may be a fee or income ceiling.
        result["amount"] = ""
        result["gov24"] = {
            "forms": row.get("_types", [declared] if declared else []),
            "description": field("_eligibility") or field("지원내용"),
            "detail": field("상세조회URL"),
        }
    return result
