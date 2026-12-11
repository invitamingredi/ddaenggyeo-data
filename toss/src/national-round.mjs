const timeFields = [
  "applyFrom",
  "applyUntil",
  "documentsFrom",
  "documentsUntil",
];
function validTime(v) {
  if (
    typeof v !== "string" ||
    !/^20\d\d-\d\d-\d\dT\d\d:\d\d:00\+09:00$/.test(v)
  )
    return false;
  const stamp = Date.parse(v);
  return (
    Number.isFinite(stamp) &&
    new Date(stamp + 9 * 3600000).toISOString().slice(0, 19) === v.slice(0, 19)
  );
}
export function nationalKind(b) {
  const r = b.nationalRound;
  if (
    !r ||
    r.seq !== "21508" ||
    r.year !== 2027 ||
    r.semester !== 1 ||
    r.round !== 1 ||
    r.applyFrom !== "2026-11-24T09:00:00+09:00" ||
    r.applyUntil !== "2027-01-07T18:00:00+09:00" ||
    r.documentsFrom !== r.applyFrom ||
    r.documentsUntil !== "2027-01-14T18:00:00+09:00" ||
    !Number.isInteger(r.year) ||
    r.year < 2000 ||
    r.year > 2099 ||
    ![1, 2].includes(r.semester) ||
    ![1, 2].includes(r.round) ||
    typeof r.seq !== "string" ||
    !/^[1-9]\d{0,9}$/.test(r.seq) ||
    !timeFields.every(
      (k) =>
        validTime(r[k]) &&
        [r.year - 1, r.year].includes(Number(r[k].slice(0, 4))),
    ) ||
    !(
      r.applyFrom < r.applyUntil &&
      r.applyUntil <= r.documentsUntil &&
      r.documentsFrom < r.documentsUntil
    )
  )
    return null;
  const link = "https://www.kosaf.go.kr/ko/notice.do?mode=view&seqNo=" + r.seq;
  return b.id ===
    ["kosaf-notice:", r.year, "-", r.semester, "-", r.round].join("") &&
    b.title ===
      r.year + "년 " + r.semester + "학기 국가장학금 " + r.round + "차" &&
    b.kind === "장학금" &&
    b.body === "국가장학금 학생 신청 일정" &&
    b.license === "공공누리 제1유형" &&
    b.agency === "한국장학재단" &&
    b.sourceName === "교육부 (공공누리 제1유형)" &&
    b.sourceUrl ===
      "https://www.moe.go.kr/boardCnts/viewRenew.do?boardID=294&boardSeq=107785&lev=0&m=020402&s=moe" &&
    b.url === link &&
    b.manual === true &&
    b.rules?.length === 0 &&
    [
      "criteria",
      "method",
      "documents",
      "amount",
      "period",
      "contact",
      "region",
      "lastMonth",
    ].every((k) => b[k] === "") &&
    b.start === r.applyFrom.slice(0, 10) &&
    b.end === r.applyUntil.slice(0, 10) &&
    b.updated === r.published &&
    b.registered === r.published &&
    validTime(r.published + "T00:00:00+09:00")
    ? "장학금"
    : null;
}
export function kstDisplay(iso) {
  return iso.slice(0, 16).replace("T", " ") + " KST";
}
