// KOSAF's 상품구분 becomes kind during normalization. For other sources, kind
// can be inferred from keywords and is insufficient evidence for this feed.
import { nationalKind } from "./national-round.mjs";
import { reviewedWelfare } from "./reviewed-welfare.mjs";
import { serviceKind } from "./seoul.mjs";

export const audience = "toss-nonrepayable-v5";
export const v4Audience = "toss-nonrepayable-v4";
export const legacyAudience = "toss-nonrepayable-v3";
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

// Inspect all supplied evidence, including application instructions and URLs.
// Punctuation, invisible separators and encoded text cannot split risk words.
function normalizeEvidence(item) {
  let value = JSON.stringify(item).replace(/\\[nrt]/g, " ");
  for (let i = 0; i < 3; i++) {
    const decoded = value
      .replace(/(?:%[\da-f]{2})+/gi, (part) => {
        try {
          return decodeURIComponent(part);
        } catch {
          return "불명확";
        }
      })
      .replace(/&#(x[\da-f]+|[0-9]+);/gi, (_, s) => {
        const code = Number(s.replace(/^x/i, "0x"));
        return code <= 0x10ffff ? String.fromCodePoint(code) : "불명확";
      });
    if (decoded === value) break;
    value = decoded;
  }
  // '지원금' means a grant, not principal. Other terms still need positive proof.
  return value
    .normalize("NFKC")
    .replaceAll("지원금", "지원비")
    .replace(/[^\p{L}\p{N}]/gu, "")
    .replace(/(?:공로|유공|자유|전상|공상|특별공로)상이자/g, "보훈대상자")
    .replace(/(?:자동차|주차)관리/g, "관리")
    .replaceAll("학자금지원구간", "소득구간")
    .replaceAll("중복지급불가", "중복금지")
    .replaceAll("중복지원불가", "중복금지")
    .replaceAll("납입증명", "증명");
}
const risk =
  /원리금|이자|선급금|선납|재납부|의무납부|납부의무|선지급|납부조건|추징|연이율|빚|부채|채무|채권|분할상|분납|할부|차관|지원후납부|빌림|빌려|후불|금전대차|사후납부|저리융통|거치후|의무근로|의무기간|근로의무|의무이행|의무사항|융자금|출자|목돈마련|자산형성|민간자금|정책기금|자금조달|자금지원|분할변제|전환사채|리스료|리스계약|렌탈|유상대가|원금리|원리균등|상각|전세자금|되갚|갚아|갚는|갚을|빌린|돌려받|돌려주|돌려줘|돌려드|납입|예치|연체|담보|보증|대환|재융자|변제|수익배분|의무상환|의무종사|복무조건|사후정산|환급형|환불|현금화|현금전환|지역화폐|상품권|선불|환전|마일리지|포인트지급|포인트적립|페이백|머니충전|노란우산|공제가입|공제료|공제금|공제계약|공제상품|연금상품|연금가입|공제회가입|주식매매|재테크|펀딩|재무설계|원리균등|자금대여|이차지원|의무근속|근속의무|사후반환|납부하여야|나중에납부|분할로납부|추후납부|추후회수|추후지불|본인부담으로전환|충전식|적립식|예금|통장개설|금융|증권|가상자산|암호화폐|비트코인|주식투자|펀드|체크카드|카드사|카드신청|카드개설|보험료지원|보험금|보험계약|보험보장|보험판매|보험연계|보험제공|보험지원|보험혜택|자동차보험|실손보험|가입비지원|debt|mortgage|insurance|lend|refund|installment|interestfree|borrow|payback|repayment/i;
const uncertain =
  /불명확|불분명|불확실|미확인|불투명|불특정|미명시|명확하지않|미확정|확정전|조건부|추후결정|별도문의필수|유상제공|유료운영|대가성|미기재|예산이소진|소진시까지|접수종료|신청종료|신청중단|신청마감|마감되었습니다|종료되었습니다|지원종결|제공하지않|지급제외|지급불가|의무가있|지원이아닌|지급이아닌|일부납부|향후납부|다시납부|의무납입|졸업후납부|취업후납부|지원아님|지급아님|혼합|복합지원|융통|택일|선택지원|대체지급|별도약정|연계상품|자부담|유상지원|선착순마감|조기마감|예산소진|접수중단|접수마감|모집종료|지원종료|지급중단|지원불가|지원하지않|지원하지아니|지급하지않|지급하지아니|지원여부미정|아직미정|조건부지급|(?:지원|지급|제공|납부|의무|비용|상품)(?:유형|방식|형태|방법|종류|조건|내용|여부|유무|구분)?(?:은|는|이|가)?(?:미정|불명|별도|기관확인|기관에문의|확인중|불투명|미상|모름|미공개|확인요|알수없|공고확인|미표시|판단불가|직접확인|안내예정|확인되지않|판단이어려|미명시|추후|미확정|확인필요|미상|안내참조|공고참조|별도문의|문의|확인요망|확인바람|협의|알수없)/;
const restricted =
  /무료검진|의료예약|병원안내|의료기관안내|병원소개|병원추천|진료의뢰|의료기관지정|지정의료기관|검진기관|방문건강관리|검진연계|진료제공|치료제공|의료서비스제공|의료진|건강검진실시|의료기관예약|의원예약|병원예약|진료예약|예약진료|의료기관추천|의료기관연계|비대면진료|원격진료|병원연계|의료행위|치료연계|부동산|주택수리|주택사업|주택지원|지붕개량|주택수당|주거비|월세|임대료|주택임차|이사비용|매매계약|등기대행|주택개량|주택구입|공공임대|임대차|전세|주택청약|주택분양|주택임대|공동주택|입주자모집|매물검색|분양권|주거이전|이사비|이사지원|집수리|리모델링|인테리어|차량구입|차량구매|자동차구입|차량매매|중고차|신차구매|자동차구매|자동차정비|자동차수리|차량정비|차량유지|렌터카|렌트카|경매|공매|사행성|도박|베팅|선거운동|정당홍보|종목추천/;

function excluded(b, scope) {
  // Older WebViews validate the entire download with the original expressions.
  if (scope !== audience && financial.test(compact(JSON.stringify(b))))
    return true;
  const text = normalizeEvidence(b);
  if (
    financial.test(text) ||
    risk.test(text) ||
    uncertain.test(text) ||
    restricted.test(text)
  )
    return true;
  // Evidence of eligibility is not an insurance/card product.
  const subject = compact(b.title + b.body);
  if (
    /보험|카드/.test(
      subject.replace(
        /건강보험(?:료|공단|가입자|자격|적용)?|장애인복지카드|복지카드|주민등록증카드/g,
        "",
      ),
    )
  )
    return true;
  if (
    /보험|카드/.test(
      text.replace(
        /(?:국민)?건강보험(?:료|자격|공단|적용)?|장애인복지카드|복지카드|고용보험|산재보험|사회보험|4대보험/g,
        "",
      ),
    )
  )
    return true;
  if (b.source === "seoul" && b.reservation?.group !== "교육강좌") return true;
  if (b.source === "gov24") {
    // Reimbursement information can be described, but never arrange medical care.
    if (/의료원|보건의료원|병원|의원$/.test(b.agency)) return true;
    if (
      /협약치과|지정치과|지정병의원|협력병원|협약의료기관|의원등록|의원이용|한의원방문|진료권|진료연결|병원알선/.test(
        text,
      )
    )
      return true;
    if (
      /예약/.test(text) &&
      /의원|병원|진료|임신|보건소|건강검진|예방접종|의료기관|치료|산후조리원|간호사/.test(
        text,
      )
    )
      return true;
    if (
      /금연클리닉|무료치료|무료검사|무료접종|방문간호|치료상담|검사쿠폰|건강검진권|내원|병원선정|의료기관이용권/.test(
        subject,
      )
    )
      return true;
    if (
      !["현금", "현금(감면)"].includes(b.kind) &&
      /진료|검진|치료|시술|병원|의료기관|예방접종|건강관리서비스|심리검사|정밀검사/.test(
        subject,
      )
    )
      return true;
  }
  return /의료기관방문|협약병원|병원방문|진료신청|검진예약|병원선택|병원지정|의원방문|진료연계|검사예약|예약필수|치료서비스|상담치료|무료진료|예방접종실시|시술지원|선정병원|임대주택|이사서비스/.test(
    text,
  );
}

const allowance =
  /(?:수당|장학금|축하금|위로금|조위금|위문금|장려금|격려금|보상금|기념금|효행금|효도금|공로금|포상금|정착금|양육비|아동급여|부모급여|생계급여|교육급여|해산급여|장제급여|장제비|장례비|출생지원금|출산지원금|입학지원금|육아지원금|생활지원금|재난지원금|보조금|경조금|보훈급여|보훈예우금|명절위문|효도비|위문비|보훈명예|교육지원금|생계지원금|양육지원금|명절지원금|전입지원금|입학준비금|출생축하|출산축하|효행장려|출생축하금|전입장려금|월동비|교육장려금|위문수당|노인수당|보훈보상|보육지원금|교육경비|장수지원금|참전명예|육아휴직급여|급식비|교통비|학비|학자금장학|생계비|양육보조|아동발달지원금)/;
const expense =
  /(?:교육|수강|훈련|응시|체험학습|수련활동|일상생활|휴가|여비|입학준비|특별활동|학원|수학여행|통근|교육활동|수송|포장재|농자재|보조기기|방과후활동|교재|유류|목욕이용|중식|급량|명절|부식|난방유|생활안정|상하수도|전기요금|월동|교복|보육|학습|등록|급식|식|간식|난방|냉방|통신|전기|가스|교통|통학|목욕|이미용|검사|검진|치료|의료|진료|수술|약제|의약품|의료급여|의료용품|간병|재활|입원|출산|임신|산후조리|육아|돌봄|양육|장례|장제|화장|장묘|인증|수리|구입|구매|설치|취득|운송|배송|배달|택배|제작|연료|접종|요양|방역|예방|물류|임차|안경|기저귀|통신요금|등록금|여행|활동|문화|방과후|급여|진단|검정|교육훈련)(?:비용|비|료|요금|수수료|부담금)|본인부담금|실비지원|등록금|경로당운영비/;
const delivery =
  /지급|지불|입금|송금|교부|보조|실비|정액|실제납부|경비지원|현금지원|무상지원|전액지원|일부지원|[1-9][0-9,.]*(?:천|만|백만)?원|[1-9]\d*%/;
const goods =
  /급식|도시락|식사|밑반찬|반찬|식품|김치|김장|양곡|쌀|농산물|꾸러미|간식|음료|우유|분유|기저귀|영양제|엽산|철분제|생리용품|위생용품|출산용품|육아용품|위문품|축하용품|물품|생활용품|출산준비용품|축하물품|출산축하용품|중식비|급식비|생필품|농업자재|농업용자재|포장박스|포장재|방제약제|방제약품|방제제|유기농업자재|비닐|상토|영양플러스|생활필수품|성인용품|반려동물사료|종량제|재활용봉투|부식품|먹거리|선물|기념품|축하품|키트|마스크|보급품|종량제봉투|쓰레기봉투|교복|체육복|학용품|교재|도서|가방|안전용품|보조기기|보행기|보행차|보청기|소화기|화재감지기|방충망|연탄|난방유|장비|방역물품|영농자재|농자재|비료|종자|묘목|사료|현물/;
const discount =
  /감면|면제|경감|할인|감액|무료개방|무료대관|전액면제|무상교육|무료관람|감경|무료이용|무료입장|무상이용|무상공급|전액지원/;
const fee =
  /요금|수수료|공공시설|공공체육|체육시설|입장료|관람료|등록료|이용료|사용료|강습료|주차료|통행료|수강료|하수도|상수도|주차장|수영장|체육관|체육센터|이용비|관리비|이용금액|수강비|관람권|관람요금|입장요금|운임|이용대금|티켓|강좌료|정기권|대관|대관비|교육료|이용가격|부담금|수업료|관람비|보육료|시설이용|기숙사비|입장권|대관료|임차료|교육비|학비/;

function verifiedBenefit(b) {
  const body = compact(b.body),
    title = compact(b.title);
  const subject = title + " " + body;
  if (
    !b.gov24.description.startsWith(b.title + "\n") ||
    !b.gov24.description.includes(b.criteria) ||
    !b.gov24.description.includes(b.body) ||
    b.amount !== "" ||
    /세부내용미정|지원형태는확인|지원방식확인|세부사항은문의|해당없음$|내용없음|지원형태확인|미정|추후결정|외별도지원|예산범위내선착순/.test(
      body,
    )
  )
    return false;
  if (
    b.kind === "현금" &&
    /바우처|이용권|쿠폰|물품지급|현물지급|현물제공|현물지원|포인트/.test(
      compact(b.gov24.description),
    )
  )
    return false;
  if (
    b.schedule?.kind === "always" &&
    /(?:신청|접수|모집)(?:기간|일정)\s*[:：]?\s*['’]?(?:20)?\d{1,2}[년./-]/.test(
      b.gov24.description,
    )
  )
    return false;
  const free = /무료|무상|비용없음|본인부담없음|전액면제/.test(body);
  const inKind =
    goods.test(body) &&
    /지급|보급|배송|배달|전달|배부|제공|나눔|무상|지원|무료급식/.test(body);
  switch (b.kind) {
    case "현금":
      // Cash alone, even with a figure, never proves that it is a grant.
      return (
        (allowance.test(subject) &&
          delivery.test(body) &&
          (allowance.test(body) ||
            /지급|입금|교부|현금|[1-9][0-9,.]*(?:천|만)?원/.test(body))) ||
        (expense.test(subject) &&
          /지원|보조|지급|환급|보전/.test(body) &&
          delivery.test(body))
      );
    case "현금(장학금)":
      return /장학/.test(subject) && delivery.test(body);
    case "현물":
      return (
        inKind ||
        /물품지급|현물지급|무상제공/.test(body) ||
        (goods.test(title) && /무상지급|무료배부|현물지원|무상지원/.test(body))
      );
    case "시설이용":
    case "현금(감면)":
      return (
        fee.test(subject) &&
        (discount.test(body) || (discount.test(title) && /\d+%/.test(body)))
      );
    case "이용권":
      return (
        /바우처|이용권|이용쿠폰|문화누리이용권|교육쿠폰|도서쿠폰|급식쿠폰|목욕쿠폰|이용료쿠폰|할인권|수강권|관람권|목욕권|미용권|이미용권|식권|이용티켓|급식권|입장권/.test(
          body,
        ) &&
        /지원|제공|지급|배부|교부|발급|매월|분기|원권|[0-9]+(?:매|회|장|시간|만원)/.test(
          body,
        )
      );
    case "기타(상담)":
    case "기타(교육)":
    case "서비스(일자리)":
    case "기술지원":
    case "기타":
      return (
        free &&
        /교육|강좌|수강|상담|멘토링|컨설팅|법률지원|소송대리|취업|강의|이용|체험|관람|수리|점검/.test(
          subject,
        )
      );
    case "서비스(돌봄)":
      return (
        inKind ||
        (free &&
          /돌봄|가사|식사|청소|안부|동행|급식|간병|방문지원/.test(subject))
      );
    default:
      return false;
  }
}

// Require an explicit single government form plus matching non-credit benefits.
// A title, category or inferred amount is insufficient.
function governmentKind(b, scope) {
  const evidence = b.gov24;
  if (typeof b.id !== "string") return null;
  const service = b.id.slice(6);
  if (
    b.sourceUrl !== "https://www.data.go.kr/data/15113968/openapi.do" ||
    b.sourceName !== "행정안전부" ||
    !/^gov24:[A-Za-z0-9_-]{6,32}$/.test(b.id) ||
    typeof b.criteria !== "string" ||
    !b.criteria.trim() ||
    b.manual !== true ||
    typeof evidence?.description !== "string" ||
    !evidence.description.trim() ||
    b.url !== evidence.detail ||
    !Array.isArray(evidence.forms) ||
    evidence.forms.length !== 1 ||
    evidence.forms[0] !== b.kind ||
    !(
      evidence.detail ===
        "https://www.gov.kr/portal/rcvfvrSvc/dtlEx/" + service ||
      (typeof evidence.detail === "string" &&
        /^https:\/\/plus\.gov\.kr\/portal\/benefitV2\/benefitTotalSrvcList\/benefitSrvcDtl\?svcSeq=\d+&bnefType=all&svcId=[A-Za-z0-9]{12}$/.test(
          evidence.detail,
        ) &&
        evidence.detail.endsWith("&svcId=" + service))
    ) ||
    (scope === v4Audience &&
      /융통|대납|분할상|자부담|선착순마감|예산소진|자금지원|금융|대체지급|택일|선택지원|또는대|혼합|사후정산|이자|저리|무상대여|연계상품|적립식/.test(
        compact(JSON.stringify(b)),
      ))
  )
    return null;
  if (!verifiedBenefit(b)) return null;
  if (scope === audience) return b.kind;
  const grants = new Map([
    ["현물", /물품지급|무상제공|현물지급|현물지원|무상지원/],
    ["이용권", /바우처|이용권/],
    ["기타(교육)", /무료교육|무상교육|수강료전액면제/],
    ["기타(상담)", /무료상담|무상상담/],
    ["현금(감면)", /요금감면|이용료감면|수수료면제|수강료감면/],
    [
      "현금",
      /(?:장학금|아동수당|양육수당|부모급여|출산축하금|출산장려금)(?:을|를)?(?:지급|지원)/,
    ],
  ]);
  return grants.get(b.kind)?.test(compact(b.body)) ? b.kind : null;
}

// Additional complete award forms from the scholarship file. No partial matches.
function detailedAward(body) {
  return [
    /^○[1-9]\d*만원범위내귀농인자녀대학생에장학금\(입학금\/등록금\)지원○농가당[1-9]년간지원가능$/,
    /^○장학금지급\(1인당[1-9]\d*백만원이내\)※비아시아[1-9]\d*만원아시아[1-9]\d*만원$/,
    /^○[1-9]년등록금전액의\/약대각[1-9]명○[1-9]년등록금전액의\/약대[1-9]명$/,
  ].some((pattern) => pattern.test(body));
}

export function launchKind(b, scope = audience) {
  if (
    !b ||
    typeof b.title !== "string" ||
    !b.title.trim() ||
    typeof b.body !== "string" ||
    !b.body.trim() ||
    !b.agency ||
    b.otherSources?.length ||
    ![legacyAudience, v4Audience, audience].includes(scope) ||
    excluded(b, scope)
  )
    return null;

  const unclear =
    /(?:지원(?:유형|방식|형태|종류)|상환여부)(?:는|가)?(?:미정|불명|별도|기관확인|추후|미확정)|혼합형|복합지원/u;
  if (unclear.test(compact(JSON.stringify(b)))) return null;
  if (b.source === "kosaf-notice") return nationalKind(b);
  if (b.nationalRound || b.license !== "이용허락범위 제한 없음") return null;
  const expanded = scope !== legacyAudience;
  if (expanded && b.source === "seoul") return serviceKind(b);
  if (expanded && b.source === "gov24") return governmentKind(b, scope);
  if (
    b.source === "scholar" &&
    b.sourceUrl === scholarshipSource &&
    /^scholar:[a-f0-9]{24}$/.test(b.id) &&
    b.kind === "장학금" &&
    (/장학(?:금|생)/u.test(compact(b.title)) ||
      (scope === audience &&
        /^(연구지원금|교통사고생계지원금)$/.test(compact(b.title)))) &&
    (simpleAward.test(compact(b.body)) ||
      (expanded && detailedAward(compact(b.body))) ||
      (scope === audience &&
        [
          /^○[1-9][0-9,]*만원※자세한사항은첨부파일또는홈페이지참고$/,
          /^○의학\/약학각[1-9][0-9,]*만원$/,
          /^○교통사고:[1-9][0-9,]*만원○그밖의사고:[1-9][0-9,]*만원$/,
        ].some((pattern) => pattern.test(compact(b.body)))))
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
export function launchLink(item, scope = audience) {
  if (!launchKind(item, scope)) return "";
  if (item.source === "gov24") return item.gov24.detail;
  if (item.source === "seoul") return item.url;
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
