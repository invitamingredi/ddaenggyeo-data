"""Application windows from designated official fields. Date-only ends include the KST day."""

import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
POLICY = "verified-applications-v1"
ALWAYS = {"상시", "상시신청", "상시접수", "연중상시", "연중상시신청", "연중상시접수"}
DAY = r"(?:20\d{2}[-.]\d{1,2}[-.]\d{1,2}\.?|20\d{6})"
POINT = rf"{DAY}(?:[ T]\d{{1,2}}:\d{{2}}(?::00)?)?"


def millis(dt):
    return int(dt.timestamp() * 1000)


def point(value):
    if not re.fullmatch(POINT, value):
        raise ValueError("Incomplete date")
    parts = re.split("[ T]", value)
    day = parts[0].rstrip(".")
    y, m, d = [day[:4], day[4:6], day[6:]] if day.isdigit() else re.split("[-.]", day)
    hm = parts[1].split(":") if len(parts) == 2 else ["0", "0"]
    return datetime(*map(int, [y, m, d, hm[0], hm[1]]), tzinfo=KST), len(parts) == 1


def schedule(source, r, period, verified_day):
    if source == "gov24":
        mode = r.get("신청기한유형")
        continuous = re.sub(r"\s+", "", period) in ALWAYS
        if mode:
            if mode not in ("상시신청", "직접입력", "기간설정") or continuous != (mode == "상시신청"):
                return None
        elif ("신청기한유형" in r or "_types" in r) and (
            not period or period != r.get("_confirmed_period")
        ):
            return None
        if continuous:
            text = " ".join(r.get(k, "") for k in ("서비스명", "신청방법", "지원내용", "_eligibility"))
            if re.search(
                r"20\d{2}\s*(?:년|[.\-/]\s*\d)|(?:신청|접수|모집)\s*(?:기간|기한|마감|종료|일정)|"
                r"(?:예산|인원|재원)\s*(?:이\s*)?(?:범위|한도|소진)|선착순|정원\s*충족|"
                r"(?:신청|접수)\s*(?:절차\s*)?(?:불필요|없음)|별도(?:의)?\s*신청\s*(?:절차가\s*)?없",
                text,
            ):
                return None
    wording = "\n".join(
        v for k, v in r.items() if k not in {"홈페이지 주소", "상세조회URL"}
    )
    if re.search(
        r"(?:예산|인원|재원)\s*(?:소진|충원)\s*시|조기\s*마감|(?:신청|접수|모집)\s*(?:기간|일정)\s*[:：]?\s*(?:미정|추후|별도|대학별|기관별)|(?:신청|접수)\s*(?:중단|종료|취소)",
        wording,
    ):
        return None
    # An additional application timetable embedded in prose requires reconciliation.
    narrative = "\n".join(
        v
        for k, v in r.items()
        if k.endswith("상세내용")
        or k
        in {
            "신청방법",
            "지원내용",
            "_eligibility",
            "plcyAplyMthdCn",
            "plcySprtCn",
            "etcMttrCn",
        }
    )
    if re.search(
        r"(신청|모집|접수)\s*(기간|일정|기한|마감)\s*[:：]?\s*(?:20\d\d|\d+월|\d+시|별도|추후)",
        narrative,
    ):
        return None
    if source == "welfare" and (not r.get("신청기간") or r["신청기간"] != period):
        return None
    if source == "scholar":
        # Foundation-wide academic programme windows can span several intakes.
        if r.get("운영기관구분") == "한국장학재단" and not re.search(
            r"\d\s*학기.*\d\s*차", r["상품명"]
        ):
            return None
        first, last = r["모집시작일"], r["모집종료일"]
    elif source in {"gov24", "suwon", "youth", "welfare"}:
        if re.sub(r"\s+", "", period) in ALWAYS:
            checked, _ = point(verified_day)
            until = checked + timedelta(days=7)
            # A policy that already ended cannot confirm continuing acceptance.
            if source == "youth" and r.get("bizPrdEndYmd"):
                try:
                    end, is_day = point(r["bizPrdEndYmd"])
                except ValueError:
                    return None
                until = min(until, end + timedelta(days=int(is_day)))
            if checked >= until:
                return None
            return {
                "kind": "always",
                "opensAt": millis(checked),
                "closesAt": millis(until),
            }
        pair = re.fullmatch(rf"({POINT})\s*[~∼～]\s*({POINT})", period)
        if not pair:
            return None
        first, last = pair.groups()
    else:
        return None
    try:
        a, _ = point(first)
        b, date_only = point(last)
        if date_only:
            b += timedelta(days=1)
        if a < b:
            return {"kind": "range", "opensAt": millis(a), "closesAt": millis(b)}
    except (ValueError, OverflowError):
        pass
    return None


def accepting(window, now):
    return bool(window and window["opensAt"] <= millis(now) < window["closesAt"])


def display_day(ms):
    return datetime.fromtimestamp(ms / 1000, KST).date().isoformat()


def display_range(window):
    a, z = (
        datetime.fromtimestamp(window[k] / 1000, KST) for k in ("opensAt", "closesAt")
    )
    first = a.strftime("%Y-%m-%d %H:%M") if a.hour or a.minute else a.date().isoformat()
    last = (
        z.strftime("%Y-%m-%d %H:%M")
        if z.hour or z.minute
        else display_day(window["closesAt"] - 1)
    )
    return f"{first} ~ {last}"


def valid_schedule(b):
    w = b.get("schedule")
    if not isinstance(w, dict):
        return False
    a, z = w.get("opensAt"), w.get("closesAt")
    if type(a) is not int or type(z) is not int or not 0 <= a < z <= 4102444800000:
        return False
    if w["kind"] == "always":
        return (
            b["source"] in {"gov24", "suwon", "youth", "welfare"}
            and not b["start"]
            and not b["end"]
            and re.sub(r"\s+", "", b["period"]) in ALWAYS
            and z - a <= 7 * 86400000
        )
    return (
        w["kind"] == "range"
        and b["start"] == display_day(a)
        and b["end"] == display_day(z - 1)
        and (
            b["source"] == "kosaf-notice"
            or b["source"] in {"scholar", "suwon", "gov24", "youth", "welfare"}
            and b["period"] == display_range(w)
        )
    )
