import { serviceSchedule, freshUntil } from "./seoul.mjs";
export const schedulePolicy = "verified-applications-v1";
const kstDay = (t) => new Date(t + 9 * 3600000).toISOString().slice(0, 10);
export function validSchedule(b) {
  const s = b?.schedule;
  if (
    !s ||
    !Number.isSafeInteger(s.opensAt) ||
    !Number.isSafeInteger(s.closesAt) ||
    s.opensAt < 0 ||
    s.closesAt > 4102444800000 ||
    s.opensAt >= s.closesAt
  )
    return false;
  if (b.source === "seoul") return serviceSchedule(b);
  if (s.kind === "always")
    return (
      ["gov24", "suwon", "youth", "welfare"].includes(b.source) &&
      b.start === "" &&
      b.end === "" &&
      /^(상시(신청|접수)?|연중상시(신청|접수)?)$/.test(
        b.period.replace(/\s/g, ""),
      ) &&
      s.closesAt - s.opensAt <= 7 * 86400000
    );
  const label = (ms, end) => {
    const local = new Date(ms + 9 * 3600000).toISOString();
    return local.slice(11, 16) === "00:00"
      ? kstDay(ms - (end ? 1 : 0))
      : local.slice(0, 16).replace("T", " ");
  };
  const proof =
    b.source === "kosaf-notice"
      ? b.nationalRound
      : ["scholar", "suwon", "gov24", "youth", "welfare"].includes(b.source) &&
        b.period === label(s.opensAt, false) + " ~ " + label(s.closesAt, true);
  return (
    !!proof &&
    s.kind === "range" &&
    b.start === kstDay(s.opensAt) &&
    b.end === kstDay(s.closesAt - 1) &&
    (!b.nationalRound ||
      (s.opensAt === Date.parse(b.nationalRound.applyFrom) &&
        s.closesAt === Date.parse(b.nationalRound.applyUntil)))
  );
}
export function accepting(b, now) {
  return (
    validSchedule(b) &&
    b.schedule.opensAt <= now &&
    now < b.schedule.closesAt &&
    (b.source !== "seoul" ||
      (now >= freshUntil(b) - 7 * 86400000 && now < freshUntil(b)))
  );
}
