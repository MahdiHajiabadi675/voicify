import type { Env, JobPayload } from "./env";

/**
 * مصرف‌کننده‌ی صف:
 * هر Job را به سرویس پایتون می‌فرستد.
 * در صورت خطا، پیام توسط صف دوباره تلاش می‌شود (max_retries در wrangler.toml).
 */
export async function forwardBatch(batch: MessageBatch<JobPayload>, env: Env): Promise<void> {
  const base = (env.SERVICE_URL ?? "").replace(/\/+$/, "");
  if (!base) {
    console.error("SERVICE_URL تنظیم نشده است — پیام‌ها رد می‌شوند");
    await batch.ackAll();
    return;
  }
  const url = `${base}/internal/job`;

  for (const msg of batch.messages) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-internal-token": env.INTERNAL_TOKEN ?? "",
        },
        body: JSON.stringify(msg.body),
      });

      if (!res.ok) {
        const detail = await res.text().catch(() => "");
        throw new Error(`service responded ${res.status}: ${detail.slice(0, 300)}`);
      }
      msg.ack();
    } catch (err) {
      console.error(`forward failed (attempt ${msg.attempts}):`, err);
      // اگر آخرین تلاش باشد بفرست به صف مرده، وگرنه دوباره تلاش شود
      if (msg.attempts >= 3) {
        await env.JOBS_DLQ.send(msg.body).catch(() => undefined);
        msg.ack();
      } else {
        msg.retry();
      }
    }
  }
}
