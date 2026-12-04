import type { ChannelPost, TelegramEntity } from "./env";

/** متن اصلی پست (text یا caption) */
export function bodyOf(post: ChannelPost): string {
  return post.text ?? post.caption ?? "";
}

/** انتیتی‌های متن اصلی */
export function entitiesOf(post: ChannelPost): TelegramEntity[] {
  return post.text !== undefined ? (post.entities ?? []) : (post.caption_entities ?? []);
}

/**
 * چک می‌کند آیا پست با یک دستور ربات (مثل /settings) شروع می‌شود.
 * دستور باید در offset 0 و از نوع bot_command باشد.
 */
export function looksLikeCommand(text: string): boolean {
  return text.trimStart().startsWith("/");
}

/** جدا کردن دستور و آرگومان‌ها از متن */
export function splitCommand(text: string): { command: string; args: string } {
  const t = text.trim();
  const m = t.match(/^\/([^\s@]+)(?:@\S+)?\s*([\s\S]*)$/);
  if (!m) return { command: "", args: "" };
  return { command: m[1].toLowerCase(), args: (m[2] ?? "").trim() };
}

/** خلاصه‌ی یک پست برای لاگ */
export function summarize(text: string, max = 80): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > max ? clean.slice(0, max) + "…" : clean;
}
