import { reviewedWelfare } from "../src/reviewed-welfare.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import {
  audience,
  legacyAudience,
  v4Audience,
  launchKind,
  launchLink,
} from "../src/launch-policy.mjs";
import { fromSeoul, freshUntil } from "../src/seoul.mjs";
import { accepting } from "../src/schedule.mjs";
import { buildTossCatalog } from "../tool/build-catalog.mjs";

const fullGzip = new URL("../../mobile/assets/catalog.gz", import.meta.url);
const fullManifest = new URL(
  "../../mobile/assets/manifest.json",
  import.meta.url,
);
const full = JSON.parse(gunzipSync(readFileSync(fullGzip))).items;
const seoul = new URL("./seoul.json", import.meta.url);
const scholarship = full.find((b) => b.title === "SOS 장학금" && launchKind(b));
const [id, entry] = Object.entries(reviewedWelfare).find(
  ([, v]) => v.title === "환경보건이용권",
);
const voucher = {
  ...scholarship,
  ...entry,
  id,
  source: "welfare",
  kind: entry.sourceKind,
  sourceUrl: "https://www.data.go.kr/data/15083323/fileData.do",
};

test("장학재단의 상품 구분과 전체 지급 문구, 복지로의 확인된 이용권", () => {
  assert.equal(launchKind(scholarship), "장학금");
  assert.equal(launchKind(voucher), "바우처");
  assert.equal(launchKind({ ...voucher, body: voucher.body + " 변경" }), null);
  assert.equal(launchKind({ ...voucher, url: scholarship.url }), null);
  assert.equal(launchKind({ ...scholarship, source: "youth" }), null);
});

test("대출·혼합·불명확 자료는 장학금으로 표기돼도 제외", () => {
  for (const patch of [
    { title: "학자금대출" },
    { kind: "정책대출" },
    { kind: "학자금 지원" },
    { title: "희망 장학금 및 학자금 대여" },
    { body: "○ 장학금 100만원 또는 학자금 융자" },
    { criteria: "지급액은 취업 후 상 환합니다." },
    { documents: "장학생 선발 후 차용증 제출" },
    { criteria: "졸업 후 전액 반환" },
    { method: "원금 납부 약정" },
    { url: "https://www.example.go.kr/loan" },
    { body: "※ 기관확인필요" },
    { body: "○ 200만원 외 별도 지원" },
    { criteria: "지원 형태 미정" },
    { sourceUrl: "" },
    { kind: "기관 안내 확인", title: "장학금", body: "장학금 지급" },
  ])
    assert.equal(
      launchKind({ ...scholarship, ...patch }),
      null,
      JSON.stringify(patch),
    );
  assert.equal(launchKind(full.find((b) => b.kind === "정책대출")), null);
  assert.equal(
    launchLink({ ...scholarship, url: "https://credit.example/" }),
    "",
  );
  assert.equal(
    launchLink({ ...scholarship, url: "https://example.ac.kr/%6coan" }),
    "",
  );
  assert.equal(
    launchLink({
      ...scholarship,
      url: "https://example.ac.kr/?next=https%3A%2F%2Fcredit.example",
    }),
    "",
  );
});

test("초기 파일과 원격 파일은 같은 토스 목록을 생성하고 모바일 원본을 보존", () => {
  const dir = mkdtempSync(join(tmpdir(), "toss-scope-"));
  try {
    const initial = buildTossCatalog(fullManifest, fullGzip, dir, true);
    const update = buildTossCatalog(fullManifest, fullGzip, dir);
    assert.deepEqual(initial, update);
    const bytes = readFileSync(join(dir, update.file));
    assert.deepEqual(bytes, readFileSync(join(dir, "catalog.gz")));
    const payload = JSON.parse(gunzipSync(bytes));
    assert.equal(initial.audience, audience);
    assert.equal(payload.audience, audience);
    assert.deepEqual(
      payload.items.map((b) => b.id),
      full.filter((b) => launchKind(b)).map((b) => b.id),
    );
    assert.ok(
      payload.items.every(
        (b) => launchKind(b) === b.kind && launchLink(b) === b.url,
      ),
    );
    assert.ok(initial.count < full.length);
    const rejected = full.filter((b) =>
      ["정책대출", "상환·이자 지원", "보증", "학자금 지원"].includes(b.kind),
    );
    assert.ok(rejected.length > 0);
    const ids = new Set(payload.items.map((b) => b.id));
    assert.ok(rejected.every((b) => !ids.has(b.id)));
    assert.ok(!payload.items.some((b) => b.source === "welfare"));
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("국가장학금은 차수·공고번호·두 마감·출처가 일치하는 경우만 수록", () => {
  const b = full.find((r) => r.id === "kosaf-notice:2027-1-1");
  assert.equal(launchKind(b), "장학금");
  assert.equal(
    launchLink(b),
    "https://www.kosaf.go.kr/ko/notice.do?mode=view&seqNo=21508",
  );
  for (const bad of [
    { kind: "정책대출" },
    { title: b.title + " 대출 연계" },
    { body: b.body + " 및 정책융자" },
    { url: "https://www.kosaf.go.kr/ko/notice.do?mode=view&seqNo=7" },
    { nationalRound: { ...b.nationalRound, applyUntil: "2027-01-07" } },
    { end: "2027-01-14" },
    {
      nationalRound: {
        ...b.nationalRound,
        documentsUntil: "2027-01-01T18:00:00+09:00",
      },
    },
  ])
    assert.equal(launchKind({ ...b, ...bad }), null);
});

test("확장판은 무료 접수 근거, 예약 주소와 두 마감 시각을 검사한다", () => {
  const batch = JSON.parse(readFileSync(seoul));
  const current = fromSeoul(batch);
  const b = current.find((x) => x.title.includes("직업상담"));
  assert.equal(launchKind(b), "무료 상담");
  assert.equal(launchKind(b, legacyAudience), null);
  for (const patch of [
    { amount: "10만원" },
    { body: "창업 융자와 교육" },
    { title: "무료 교육 및 대출" },
    { url: b.url + "&redirect=other" },
    { kind: "지원 형태 미정" },
    { reservation: { ...b.reservation, fee: "유료" } },
    { reservation: { ...b.reservation, status: "예약마감" } },
    { reservation: { ...b.reservation, until: "" } },
    { period: "상시" },
  ]) {
    assert.equal(launchKind({ ...b, ...patch }), null);
    assert.equal(launchLink({ ...b, ...patch }), "");
  }
  assert.ok(accepting(b, batch.checkedAt));
  assert.ok(!accepting(b, freshUntil(b)));
  const closesSoon = current.find((x) => x.schedule.closesAt < freshUntil(x));
  assert.ok(accepting(closesSoon, closesSoon.schedule.closesAt - 1));
  assert.ok(!accepting(closesSoon, closesSoon.schedule.closesAt));
  const out = mkdtempSync(join(tmpdir(), "extended-"));
  try {
    const seed = buildTossCatalog(fullManifest, fullGzip, out, true, { seoul });
    const remote = buildTossCatalog(fullManifest, fullGzip, out, false, {
      seoul,
    });
    assert.deepEqual(seed, remote);
    const prior = buildTossCatalog(fullManifest, fullGzip, out, false, {
      legacy: true,
    });
    assert.equal(prior.audience, legacyAudience);
    assert.equal(prior.sources.seoul, undefined);
    assert.ok(
      seed.sources.seoul > 0 && seed.sources.scholar > prior.sources.scholar,
    );
    const release = JSON.parse(
      gunzipSync(readFileSync(join(out, remote.file))),
    );
    for (const item of release.items) {
      assert.ok(accepting(item, batch.checkedAt));
      assert.equal(launchKind(item), item.kind);
      assert.equal(launchKind({ ...item, criteria: "학자금대출 연계" }), null);
    }
  } finally {
    rmSync(out, { recursive: true, force: true });
  }
});

test("정부24는 단일 지원형태와 같은 서비스 ID의 공식 상세 링크가 필요하다", () => {
  const detail = "https://www.gov.kr/portal/rcvfvrSvc/dtlEx/TEST00001";
  const candidate = {
    ...scholarship,
    id: "gov24:TEST00001",
    source: "gov24",
    sourceName: "행정안전부",
    sourceUrl: "https://www.data.go.kr/data/15113968/openapi.do",
    title: "검증용",
    agency: "검증용",
    url: detail,
    criteria: "검증용",
    body: "물품 지급",
    kind: "현물",
    amount: "",
    gov24: {
      forms: ["현물"],
      description: "검증용\n물품 지급\n검증용",
      detail,
    },
  };
  assert.equal(launchKind(candidate), "현물");
  assert.equal(launchLink(candidate), detail);
  const current = {
    ...candidate,
    id: "gov24:TEST00000001",
    gov24: {
      ...candidate.gov24,
      detail:
        "https://plus.gov.kr/portal/benefitV2/benefitTotalSrvcList/benefitSrvcDtl?svcSeq=1&bnefType=all&svcId=TEST00000001",
    },
  };
  assert.equal(launchLink(current), "");
  current.url = current.gov24.detail;
  assert.equal(launchLink(current), current.gov24.detail);
  assert.equal(launchKind({ ...current, id: "gov24:TEST00000002" }), null);
  assert.equal(
    launchLink({
      ...current,
      gov24: { ...current.gov24, detail: current.gov24.detail + "&redirect=x" },
    }),
    "",
  );
  assert.equal(launchKind(candidate, legacyAudience), null);
  for (const change of [
    { forms: [] },
    { forms: ["현물", "융자"] },
    { forms: ["현금"] },
    { description: "물품 지급 및 대부" },
    { detail: detail + "2" },
    { detail: "https://example.invalid" },
  ]) {
    const item = { ...candidate, gov24: { ...candidate.gov24, ...change } };
    assert.equal(launchKind(item), null);
    assert.equal(launchLink(item), "");
  }
});

test("v5는 공식 지원형태와 실제 지급 근거를 대조하고 기존 앱의 범위를 분리한다", () => {
  const url = "https://www.gov.kr/portal/rcvfvrSvc/dtlEx/TEST00002";
  const candidate = (kind, title, body) => ({
    ...scholarship,
    source: "gov24",
    id: "gov24:TEST00002",
    sourceName: "행정안전부",
    sourceUrl: "https://www.data.go.kr/data/15113968/openapi.do",
    agency: "검증용",
    criteria: "주민",
    manual: true,
    amount: "",
    kind,
    title,
    body,
    url,
    gov24: {
      forms: [kind],
      description: [title, body, "주민"].join("\n"),
      detail: url,
    },
  });
  for (const [kind, title, body] of [
    ["현금", "출산지원금", "출산지원금 10만원 지급"],
    ["현금", "명절 위문금", "대상자에게 위문금 지급"],
    ["현금(장학금)", "대학생 장학금", "장학금 30만원 지급"],
    ["시설이용", "공영주차장", "주차 요금 50% 할인"],
    ["현금(감면)", "수도요금 할인", "수도 요금 20% 감면"],
    ["현물", "결식 예방", "도시락 제공"],
    ["기타(교육)", "주민 강좌", "무료 요리 강좌"],
    ["이용권", "어르신 목욕", "목욕권 매월 2장 지급"],
  ]) {
    const b = candidate(kind, title, body);
    assert.equal(launchKind(b), kind, title);
    assert.equal(launchLink(b), url);
    assert.equal(launchKind(b, legacyAudience), null);
    assert.equal(launchKind(b, v4Audience), null);
  }
  const grant = candidate("현금", "출산지원금", "출산지원금 10만원 지급");
  const excluded = [
    candidate("현금", "운영 지원", "현금 10만원 지급"),
    candidate("현금", "일반 지원금", "지원금 지급"),
    candidate("현금", "교육비", "기관에 문의"),
    candidate("현금", "출산지원금", "상품권으로 10만원 지급"),
    candidate("기타(교육)", "무료 교육", "수강생 모집"),
    candidate("시설이용", "시설 대관", "이용료 문의"),
    { ...grant, gov24: { ...grant.gov24, forms: ["현금", "이용권"] } },
    { ...grant, gov24: { ...grant.gov24, description: "출산지원금" } },
    { ...grant, body: "장학금 지급" },
    { ...grant, title: "사업명 불일치" },
    { ...grant, criteria: "다른 대상" },
    { ...grant, kind: "확인 필요" },
    { ...grant, amount: "100만원" },
    { ...grant, documents: "등록 후 보증서 제출" },
    { ...grant, checkQuotes: ["지급 후 일부 납부"] },
    { ...grant, contact: "신용카드 발급" },
    { ...grant, method: "https://example.invalid/%EB%8C%80%EC%B6%9C" },
    {
      ...grant,
      gov24: {
        ...grant.gov24,
        description: grant.gov24.description + " 대부 연계",
      },
    },
    ...[
      "원금",
      "대\u200b·출",
      "상-환 여부 별도",
      "지원 방식은 미정",
      "상환 불필요 대출",
      "보험료 지원",
      "조건부",
      "지급 조건은 기관 확인",
      "반납 의무",
      "융자와 혼합",
      "신청 종료",
      "병원 예약",
      "비대면 진료",
      "부동산 중개",
      "진료 예약",
      "금융상품",
      "지원 형태 불분명",
      "노란우산공제",
      "예산 소진 시",
      "졸업 후 돌려주는 방식",
      "원&#44552; 분납",
      "거치 후 납부",
      "금액의 절반을 나중에 납부",
    ].map((method) => ({ ...grant, method })),
  ];
  for (const b of excluded) {
    assert.equal(launchKind(b), null, b.method);
    assert.equal(launchLink(b), "");
  }
});

test("서울시 진료 예약은 무료 접수라도 토스에서 제외", () => {
  const [education] = fromSeoul(JSON.parse(readFileSync(seoul)));
  const item = {
    ...education, kind: "진료·복지 예약",
    reservation: { ...education.reservation, group: "진료복지" },
  };
  for (const scope of [legacyAudience, v4Audience, audience]) {
    assert.equal(launchKind(item, scope), null);
    assert.equal(launchLink(item, scope), "");
  }
});
