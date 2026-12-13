// No npm dependencies: also runs in the Python collector's publication job.
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync, mkdirSync, realpathSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { gunzipSync, gzipSync } from "node:zlib";
import {
  audience,
  legacyAudience,
  launchKind,
  launchLink,
} from "../src/launch-policy.mjs";
import { fromSeoul } from "../src/seoul.mjs";

import { accepting, schedulePolicy, validSchedule } from "../src/schedule.mjs";

const sha = (data) => createHash("sha256").update(data).digest("hex");

export function buildTossCatalog(
  manifestPath,
  gzipPath,
  out,
  bundled = false,
  options = {},
) {
  const scope = options.legacy
    ? legacyAudience
    : options.v4
      ? "toss-nonrepayable-v4"
      : audience;
  const source = JSON.parse(readFileSync(manifestPath));
  const compressed = readFileSync(gzipPath);
  if (
    source.schema !== 1 ||
    source.schedulePolicy !== schedulePolicy ||
    source.audience ||
    sha(compressed) !== source.sha256
  )
    throw Error("원본 목록 검증 실패");
  const raw = gunzipSync(compressed);
  if (sha(raw) !== source.version) throw Error("원본 버전 오류");
  const data = JSON.parse(raw);
  if (
    data.schema !== 1 ||
    data.schedulePolicy !== schedulePolicy ||
    !data.items.every(validSchedule) ||
    data.audience ||
    data.items.length !== source.count ||
    new Set(data.items.map((b) => b.id)).size !== source.count
  )
    throw Error("원본 목록 형식 오류");

  const items = [];
  const batch =
    options.seoul && !options.legacy
      ? JSON.parse(readFileSync(options.seoul, "utf8"))
      : null;
  if (batch) data.items.push(...fromSeoul(batch));
  const sources = {};
  for (const item of data.items) {
    const kind = launchKind(item, scope);
    if (item.source === "kosaf-notice" && !kind)
      throw Error("국가장학금 공고 검증 실패");
    if (kind && (!batch || accepting(item, batch.checkedAt))) {
      const published = { ...item, kind, url: launchLink(item, scope) };
      if (item.source === "gov24") published.amount = "";
      if (
        item.source === "scholar" &&
        /범위\s*내/.test(item.body) &&
        item.amount
      )
        published.amount = "최대 " + item.amount;
      if (
        launchKind(published, scope) !== kind ||
        launchLink(published, scope) !== published.url
      )
        throw Error("공개 항목 재검증 실패");
      items.push(published);
      sources[item.source] = (sources[item.source] ?? 0) + 1;
    }
  }
  const payload = Buffer.from(
    JSON.stringify({ schema: 1, schedulePolicy, audience: scope, items }),
  );
  const bytes = gzipSync(payload, { level: 9 });
  const version = sha(payload);
  const file = "catalog-" + version + ".json.gz";
  const manifest = {
    schema: 1,
    schedulePolicy,
    audience: scope,
    version,
    sha256: sha(bytes),
    file,
    count: items.length,
    sources,
  };
  mkdirSync(out, { recursive: true });
  writeFileSync(join(out, bundled ? "catalog.gz" : file), bytes);
  writeFileSync(join(out, "manifest.json"), JSON.stringify(manifest));
  return manifest;
}

if (
  process.argv[1] &&
  pathToFileURL(realpathSync(process.argv[1])).href === import.meta.url
) {
  const [manifestPath, gzipPath, out, mode, input] = process.argv.slice(2);
  // The original publisher supplies a fourth positional path for v4.
  const options =
    mode === "--legacy"
      ? { legacy: true }
      : mode === "--v5"
        ? { seoul: input }
        : { seoul: mode, v4: Boolean(mode) };
  if (mode === "--v5" && !input) throw Error("서울시 원본 경로 필요");
  console.log(
    JSON.stringify(
      buildTossCatalog(manifestPath, gzipPath, out, false, options),
    ),
  );
}
