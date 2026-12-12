export const seoulSource =
  "https://data.seoul.go.kr/dataList/OA-20497/S/1/datasetView.do";
const reservation =
  "https://yeyak.seoul.go.kr/web/reservation/selectReservView.do?rsv_svc_id=";
const license = "이용허락범위 제한 없음";
const day = 86400000;
const local = (ms) => new Date(ms + 9 * 3600000).toISOString().slice(0, 10);
function instant(value) {
  if (!/^20\d\d-\d\d-\d\d \d\d:\d\d:\d\d(?:\.0+)?$/.test(value)) return NaN;
  const iso = value.slice(0, 19).replace(" ", "T");
  const t = Date.parse(iso + "+09:00");
  return Number.isFinite(t) &&
    new Date(t + 9 * 3600000).toISOString().slice(0, 19) === iso
    ? t
    : NaN;
}
const label = (time) => time.slice(0, time.slice(17, 19) === "00" ? 16 : 19);
export const freshUntil = (b) =>
  Date.parse(b.updated + "T00:00:00+09:00") + 7 * day;

// Keep the source's explicit timestamps, including a midnight cutoff.
export function serviceSchedule(b) {
  const proof = b.reservation;
  if (!proof || b.schedule?.kind !== "range") return false;
  const start = instant(proof.from),
    end = instant(proof.until);
  return (
    start < end &&
    b.schedule.opensAt === start &&
    b.schedule.closesAt === end &&
    b.period === label(proof.from) + " ~ " + label(proof.until) &&
    b.start === local(start) &&
    b.end === local(end - 1) &&
    instant(proof.lastUse) >= instant(local(end) + " 00:00:00") &&
    Number.isFinite(freshUntil(b)) &&
    local(freshUntil(b) - 7 * day) === b.updated
  );
}

function kind(group, title) {
  if (group === "진료복지") return "진료·복지 예약";
  if (group !== "교육강좌") return null;
  return /상담|클리닉/.test(title) ? "무료 상담" : "무료 교육";
}

export function serviceKind(b) {
  const p = b.reservation;
  if (
    !serviceSchedule(b) ||
    !/^seoul:S\d{18}$/.test(b.id) ||
    b.sourceUrl !== seoulSource ||
    b.sourceName !== "서울특별시" ||
    b.license !== license ||
    b.url !== reservation + b.id.slice(6) ||
    !/^서울특별시 [가-힣]+구$/.test(b.region) ||
    !b.criteria?.trim() ||
    p.status !== "접수중" ||
    p.fee !== "무료" ||
    p.provider !== "자체" ||
    b.amount !== "" ||
    !b.manual ||
    b.rules?.length !== 0 ||
    /유료|접수마감|예약마감|대기자|접수종료|조기마감|소진시|별도비용|재료비|신청중단|선착순마감/.test(
      (b.title + b.criteria + b.body).replace(/\s/g, ""),
    )
  )
    return null;
  return kind(p.group, b.title) === b.kind ? b.kind : null;
}

export function fromSeoul(batch) {
  if (
    batch.source !== seoulSource ||
    batch.license !== license ||
    !Array.isArray(batch.rows) ||
    !Number.isSafeInteger(batch.checkedAt) ||
    !Number.isSafeInteger(batch.total) ||
    batch.total < batch.rows.length ||
    batch.total < 1 ||
    new Set(batch.rows.map((r) => r.서비스ID)).size !== batch.rows.length
  )
    throw Error("서울시 자료 검증 실패");
  return batch.rows.map((r) => {
    const title = r.서비스명,
      criteria = r.서비스대상;
    const group = r.대분류명,
      region = "서울특별시 " + r.지역명;
    const from = r.접수시작일시,
      until = r.접수종료일시;
    const opensAt = instant(from),
      closesAt = instant(until);
    if (!(opensAt <= batch.checkedAt && batch.checkedAt < closesAt))
      throw Error("서울시 접수 기간 불일치");
    const tags = [],
      categories = [];
    const audience = title + " " + criteria;
    if (/취업|직업상담|노무|노동자/.test(title)) categories.push("취업·직장");
    if (/취업|직업상담/.test(title)) tags.push("구직자·실업자");
    if (/노무|노동자/.test(title)) tags.push("직장인");
    if (/청년/.test(audience)) {
      categories.push("청년");
      tags.push("청년");
    }
    if (/임신|임산부/.test(audience)) tags.push("임신 준비·임산부");
    if (/어린이|유아|아동/.test(audience)) tags.push("영유아·아동");
    if (/초등/.test(audience)) tags.push("초등학생");
    if (/장애인/.test(criteria)) tags.push("장애인");
    if (/어르신|노년층/.test(criteria)) {
      tags.push("노년층");
      categories.push("중장년·노후");
    }
    if (/어린이|유아|임신|육아|초등|아동/.test(audience))
      categories.push("출산·육아");
    if (group === "진료복지") categories.push("의료·복지");
    if (group === "교육강좌") categories.push("교육·상담");
    categories.push("지역별 혜택");
    return {
      id: "seoul:" + r.서비스ID,
      title,
      agency: r.장소명,
      kind: kind(group, title),
      categories,
      tags,
      criteria,
      region,
      contact: r.연락처,
      url: r.바로가기URL,
      source: "seoul",
      sourceName: "서울특별시",
      sourceUrl: seoulSource,
      license,
      updated: batch.updated,
      registered: "",
      lastMonth: "",
      manual: true,
      rules: [],
      amount: "",
      documents: "",
      body: [region, r.장소명].join(" · "),
      method:
        "서울시 공공서비스예약에서 이용 날짜와 잔여 자리를 확인한 뒤 예약하세요.",
      reservation: {
        status: r.서비스상태,
        fee: r.결제방법,
        provider: r.서비스구분,
        group,
        from,
        until,
        lastUse: r.서비스개시종료일시,
      },
      schedule: { kind: "range", opensAt, closesAt },
      start: local(opensAt),
      end: local(closesAt - 1),
      period: label(from) + " ~ " + label(until),
    };
  });
}
