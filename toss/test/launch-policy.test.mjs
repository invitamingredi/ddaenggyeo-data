import { reviewedWelfare } from "../src/reviewed-welfare.mjs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { audience, launchKind, launchLink } from "../src/launch-policy.mjs";
import { buildTossCatalog } from "../tool/build-catalog.mjs";

const fullGzip = new URL("../../mobile/assets/catalog.gz", import.meta.url);
const fullManifest = new URL(
  "../../mobile/assets/manifest.json",
  import.meta.url,
);
const full = JSON.parse(gunzipSync(readFileSync(fullGzip))).items;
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
      full.filter(launchKind).map((b) => b.id),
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
