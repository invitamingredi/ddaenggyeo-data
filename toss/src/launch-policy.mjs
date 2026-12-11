// KOSAF's 상품구분 becomes kind during normalization. For other sources, kind
// can be inferred from keywords and is insufficient evidence for this feed.
import { nationalKind } from "./national-round.mjs";
import { reviewedWelfare } from "./reviewed-welfare.mjs";

export const audience = "toss-nonrepayable-v3";
const scholarshipSource = "https://www.data.go.kr/data/15028252/fileData.do";
const welfareSource = "https://www.data.go.kr/data/15083323/fileData.do";
const financial =
  /대출|융자|대부|대여|상환|반환|반납|환수|회수|변제|거치기간|의무근무|의무복무|의무종사|근무의무|약정|채권|이율|융통|차입|채무|차용|보증|무이자|저금리|저리자금|금리|이자지원|이차보전|금융지원|금융상품|정책자금|원리금|원금|분할납부|적금|저축|투자|증권|신용카드|카드발급|보험상품|보험가입|loan|lending|repay|credit|banking|financing/i;
// Accept only complete, single-purpose award descriptions. Amounts, names or
// keyword hits inside longer free text do not qualify a programme.
const simpleAward =
  /^(?:[○●•-])?(?:(?:1인당|연간|학기당|매학기|월|연|최대|정액|장학금)){0,3}(?:[1-9][\d,]*(?:\.\d+)?(?:천|만|백만)?원|등록금전액|수업료전액)(?:이내|씩)?(?:지급|지원)?(?:\((?:생활비성장학금|생활비장학금|등록금성장학금)\))?[.]?$/u;

function compact(text) {
  return text.normalize("NFKC").replace(/[\s\u200B-\u200D\uFEFF]/gu, "");
}

export function launchKind(b) {
  if (
    !b ||
    typeof b.title !== "string" ||
    !b.title.trim() ||
    typeof b.body !== "string" ||
    !b.body.trim() ||
    !b.agency ||
    b.otherSources?.length ||
    financial.test(compact(JSON.stringify(b)))
  )
    return null;

  const unclear =
    /(?:지원(?:유형|방식|형태|종류)|상환여부)(?:는|가)?(?:미정|불명|별도|기관확인|추후|미확정)|혼합형|복합지원/u;
  if (unclear.test(compact(JSON.stringify(b)))) return null;
  if (b.source === "kosaf-notice") return nationalKind(b);
  if (b.nationalRound || b.license !== "이용허락범위 제한 없음") return null;
  if (
    b.source === "scholar" &&
    b.sourceUrl === scholarshipSource &&
    /^scholar:[a-f0-9]{24}$/.test(b.id) &&
    b.kind === "장학금" &&
    /장학(?:금|생)/u.test(compact(b.title)) &&
    simpleAward.test(compact(b.body))
  ) {
    return "장학금";
  }

  if (b.source !== "welfare" || b.sourceUrl !== welfareSource) return null;
  const entry = reviewedWelfare[b.id];
  if (
    !entry ||
    entry.title !== b.title ||
    entry.body !== b.body ||
    entry.agency !== b.agency ||
    entry.url !== b.url ||
    (b.kind !== entry.sourceKind && b.kind !== entry.kind)
  )
    return null;
  return entry.kind;
}

// Generic commercial landing pages can also advertise credit products.
// Keep a public/academic institution or a reviewed scholarship foundation,
// and never expose an arbitrary redirect supplied as a query parameter.
export function launchLink(item) {
  if (!item.url) return "";
  if (item.source === "kosaf-notice") return nationalKind(item) ? item.url : "";
  if (item.source === "welfare") return reviewedWelfare[item.id]?.url ?? "";
  try {
    const url = new URL(item.url);
    const decoded = decodeURIComponent(url.pathname + url.search + url.hash);
    if (
      !["https:", "http:"].includes(url.protocol) ||
      url.username ||
      url.password ||
      url.port ||
      /https?:|\/\/|redirect|returnurl/i.test(decoded) ||
      financial.test(compact(decoded))
    )
      return "";
    const host = url.hostname;
    if (host === "www.kosaf.go.kr")
      return /scholar/i.test(url.pathname) ? item.url : "";
    if (
      /\.(?:go|ac)\.kr$/i.test(host) ||
      [
        "www.ycsf.or.kr",
        "www.gunpolove.or.kr",
        "www.ascholarship.or.kr",
        "www.ghjanghak.kr",
        "www.yijanghak.or.kr",
      ].includes(host)
    )
      return item.url;
  } catch {}
  return "";
}
