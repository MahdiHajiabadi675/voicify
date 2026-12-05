<#
.SYNOPSIS
    ثبت / بررسی Webhook تلگرام — بدون نیاز به Python.

.DESCRIPTION
    نمونه‌ها:

    # ۱) ثبت وب‌هوک
    .\scripts\set_webhook.ps1 -BotToken "123456:ABC-DEF" `
        -WebhookUrl "https://voicify-worker.YOUR.workers.dev/telegram/webhook" `
        -Secret "YOUR_TELEGRAM_WEBHOOK_SECRET"

    # ۲) فقط بررسی وضعیت
    .\scripts\set_webhook.ps1 -BotToken "123456:ABC-DEF" -Info

    # ۳) اگر api.telegram.org روی سیستم مسدود است → پراکسی بده
    .\scripts\set_webhook.ps1 -BotToken "..." -WebhookUrl "..." -Secret "..." `
        -Proxy "http://127.0.0.1:7890"

    # ۴) تست ارسال پیام (توکن و شبکه را تأیید می‌کند)
    .\scripts\set_webhook.ps1 -BotToken "..." -Info -TestChat 123456789

.PARAMETER Proxy
    پراکسی HTTP رایج:
      v2rayN / Nekoray  : http://127.0.0.1:10809
      Clash / v2rayN    : http://127.0.0.1:7890
      سوکس کلاسیک       : http://127.0.0.1:1080
#>

[CmdletBinding()]
param(
    [string]$BotToken   = $env:BOT_TOKEN,
    [string]$WebhookUrl = "",
    [string]$Secret     = $env:TELEGRAM_WEBHOOK_SECRET,
    [string]$Proxy      = "",
    [switch]$Info,
    [switch]$Delete,
    [long]$TestChat     = 0
)

# ── کنسول ویندوز اغلب cp1252 است؛ خروجی فارسی UTF-8 شود ──
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

function Say([string]$msg, [string]$color = "White") {
    Write-Host $msg -ForegroundColor $color
}

if (-not $BotToken) {
    Say "❌  -BotToken خالی است (مثلاً -BotToken `"123456:ABC`")" Red
    exit 1
}

$base = "https://api.telegram.org/bot$BotToken"
$irmArgs = @{ TimeoutSec = 30 }
if ($Proxy) { $irmArgs.Proxy = $Proxy }

function Call-Telegram([string]$method, [hashtable]$body) {
    $p = @{ Uri = "$base/$method"; Method = "Post"; ContentType = "application/json" }
    foreach ($k in $irmArgs.Keys) { $p[$k] = $irmArgs[$k] }
    if ($body) { $p.Body = ($body | ConvertTo-Json -Depth 6 -Compress) }
    try {
        return Invoke-RestMethod @p
    } catch {
        $status = $null
        if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
        if ($status -eq 404) {
            Say "❌  توکن ربات نامعتبر است (404 Not Found)" Red
        } elseif (-not $status -or $status -ge 500) {
            Say "❌  اتصال به api.telegram.org برقرار نشد." Red
            Say "     احتمالاً روی این شبکه مسدود است. یکی از این‌ها را بزن:" Yellow
            Say "       -Proxy `"http://127.0.0.1:7890`"   (Clash / v2rayN)" Yellow
            Say "       -Proxy `"http://127.0.0.1:10809`"  (v2rayN پیش‌فرض)" Yellow
            Say "     یا اینکه اصلاً از همان GitHub Actions استفاده کن (تب Actions → Run workflow)" Yellow
        } else {
            Say "❌  خطا در ${method}: $($_.Exception.Message)" Red
        }
        exit 1
    }
}

# ── تست ارسال پیام (اختیاری) ──
if ($TestChat -ne 0) {
    $r = Call-Telegram "sendMessage" @{ chat_id = $TestChat; text = "✅ Voicify: اتصال ربات برقرار است." }
    if ($r.ok) { Say "✅  پیام تست ارسال شد — توکن و شبکه سالم است." Green }
    else       { Say "❌  sendMessage ناموفق: $($r | ConvertTo-Json -Compress)" Red; exit 1 }
}

# ── فقط گزارش وضعیت ──
if ($Info -or (-not $WebhookUrl -and -not $Delete)) {
    $i = Call-Telegram "getWebhookInfo" @{}
    $url = [string]$i.result.url
    if ($url) {
        Say ""
        Say "── وضعیت وب‌هوک ─────────────────────" Cyan
        Say "  url          : $url"
        Say "  pending      : $($i.result.pending_update_count)"
        if ($i.result.last_error_date)   { Say "  last_error   : $($i.result.last_error_message)" Yellow }
        if ($i.result.max_connections)  { Say "  max_conn     : $($i.result.max_connections)" }
        if (-not $i.result.last_error_message) { Say "  ✅ خطای اخیر ندارد" Green }
    } else {
        Say "⚠️  هیچ وب‌هوکی ثبت نشده است." Yellow
    }
    $me = Call-Telegram "getMe" @{}
    Say "  bot          : @$($me.result.username)  (id=$($me.result.id))" Cyan
    Say "──────────────────────────────────────" Cyan
}

if ($Delete) {
    $r = Call-Telegram "deleteWebhook" @{ drop_pending_updates = $true }
    if ($r.ok) { Say "✅  وب‌هوک حذف شد." Green } else { Say "❌  حذف ناموفق" Red; exit 1 }
    exit 0
}

# ── ثبت وب‌هوک ──
if ($WebhookUrl) {
    if (-not $Secret) {
        Say "❌  -Secret خالی است (همان TELEGRAM_WEBHOOK_SECRET ورکر)" Red
        exit 1
    }
    if ($Secret -notmatch '^[A-Za-z0-9_-]{1,256}$') {
        Say "❌  secret_token فقط باید شامل حروف انگلیسی، رقم، - و _ باشد (حداکثر 256 کاراکتر)" Red
        exit 1
    }
    if ($WebhookUrl -notmatch '^https://') {
        Say "❌  آدرس وب‌هوک باید https باشد" Red
        exit 1
    }

    $r = Call-Telegram "setWebhook" @{
        url                  = $WebhookUrl
        secret_token         = $Secret
        drop_pending_updates = $true
        max_connections      = 4
        allowed_updates      = @("channel_post", "edited_channel_post", "message", "callback_query")
    }

    if ($r.ok) {
        Say ""
        Say "✅  وب‌هوک ثبت شد:" Green
        Say "     url    : $WebhookUrl" Green
        Say "     secret : $($Secret.Substring(0, [Math]::Min(6, $Secret.Length)))…" Green
        Say ""
        Say "حالا تست کن:" Cyan
        Say "  1) به ربات پیام خصوصی بده: /start" White
        Say "  2) سپس /settings  → پنل دکمه‌ها باز می‌شود" White
    } else {
        Say "❌  setWebhook ناموفق: $($r | ConvertTo-Json -Compress)" Red
        exit 1
    }
}
