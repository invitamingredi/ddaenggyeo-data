// No npm dependencies: also runs in the Python collector's publication job.
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync, mkdirSync, realpathSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { gunzipSync, gzipSync } from "node:zlib";
import { audience, launchKind, launchLink } from "../src/launch-policy.mjs";

import { schedulePolicy, validSchedule } from "../src/schedule.mjs";

const sha = (data) => createHash("sha256").update(data).digest("hex");

export function buildTossCatalog(manifestPath, gzipPath, out, bundled = false) {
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
  const sources = {};
  for (const item of data.items) {
    const kind = launchKind(item);
    if (item.source === "kosaf-notice" && !kind)
      throw Error("국가장학금 공고 검증 실패");
    if (kind) {
      items.push({ ...item, kind, url: launchLink(item) });
      sources[item.source] = (sources[item.source] ?? 0) + 1;
    }
  }
  const payload = Buffer.from(
    JSON.stringify({ schema: 1, schedulePolicy, audience, items }),
  );
  const bytes = gzipSync(payload, { level: 9 });
  const version = sha(payload);
  const file = "catalog-" + version + ".json.gz";
  const manifest = {
    schema: 1,
    schedulePolicy,
    audience,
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
  const [manifestPath, gzipPath, out] = process.argv.slice(2);
  console.log(JSON.stringify(buildTossCatalog(manifestPath, gzipPath, out)));
}
