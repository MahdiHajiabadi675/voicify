/**
 * تایپ‌های مشترک بین ماژول‌های Worker
 */

export interface Env {
  /** دیتابیس D1 */
  DB: D1Database;
  /** صف پیام‌ها → سرویس پایتون */
  JOBS: Queue<JobPayload>;
  /** صف پیام‌های مرده */
  JOBS_DLQ: Queue<JobPayload>;
  /** آدرس سرویس پایتون */
  SERVICE_URL: string;
  /** توکن ربات تلگرام (secret) */
  TELEGRAM_BOT_TOKEN?: string;
  /** secret_token هنگام setWebhook (secret) */
  TELEGRAM_WEBHOOK_SECRET?: string;
  /** توکن مشترک Worker ↔ سرویس پایتون (secret) */
  INTERNAL_TOKEN?: string;
  /** کلید امضای فید RSS و صفحه‌ی پخش (secret؛ همان مقدار در GitHub Secrets) */
  RSS_SECRET?: string;
}

/** پیامی که Worker برای سرویس پایتون می‌فرستد */
export interface JobPayload {
  kind: "post" | "callback" | "setup";
  /** برای callback: شناسه‌ی پاسخ به تلگرام */
  callback_id?: string;
  /** فرستنده/کلیک‌کننده */
  from?: { id: number; username?: string; first_name?: string };
  chat: {
    id: number;
    type: string;
    title?: string;
    username?: string;
  };
  message_id?: number;
  /** file_id بزرگ‌ترین نسخه‌ی عکس پست (برای توضیح تصویر و برندسازی) */
  photo_file_id?: string;
  text?: string;
  entities?: TelegramEntity[];
  /** آیا این آپدیت، ویرایش پست قبلی است؟ */
  edit?: boolean;
  data?: string;
  /** تنظیمات کانال از D1 (همراه با payload تا سرویس نیاز به فراخوانی مجدد نداشته باشد) */
  settings?: Record<string, unknown>;
}

export interface TelegramEntity {
  type: string;
  offset: number;
  length: number;
  url?: string;
}

export interface ChannelPost {
  message_id: number;
  date: number;
  chat: {
    id: number;
    type: string;
    title?: string;
    username?: string;
  };
  from?: { id: number; username?: string; first_name?: string };
  text?: string;
  caption?: string;
  entities?: TelegramEntity[];
  caption_entities?: TelegramEntity[];
  photo?: { file_id: string }[];
  video?: unknown;
  document?: unknown;
}

export interface Update {
  update_id: number;
  message?: ChannelPost;
  channel_post?: ChannelPost;
  edited_channel_post?: ChannelPost;
  callback_query?: {
    id: string;
    from: { id: number; username?: string; first_name?: string };
    data?: string;
    message?: ChannelPost;
  };
}
