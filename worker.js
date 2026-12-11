const ADMIN_ONLY_DOWNLOAD = false;
const DOWNLOADS_FILE = 'downloads.json';
const USER_COOLDOWN_SEC = 120;
const BATCH_COOLDOWN_SEC = 300;
const MAX_CONCURRENT_DOWNLOADS = 5;
const MAX_BATCH_USER = 5;
const MAX_BATCH_ADMIN = 10;
const CHAPTERS_PER_PAGE = 8;
const REQUESTS_PER_PAGE = 6;
const CACHE_PER_PAGE = 6;
const MEMBERS_PER_PAGE = 6;
const MAX_STORED_REQUESTS = 50;
const MAX_GALLERY_IMAGES = 10;
const MAX_EXTRACT_FILES = 10;

const DOWNLOAD_SITES = [
  'asura',
  'omega',
  'vortex',
  'templetoons',
  'templecomic',
  'thunderscans',
  'rawkuma',
  'asterscans',
  'kingofshojo',
  'gomuraw',
  'naver.com',
];

let cachedBotUsername = null;
const galleryBurst = new Map();
const galleryWriteChain = new Map();
const extractBurst = new Map();
const extractWriteChain = new Map();
const unapprovedNoticeMap = new Map();

const STITCH_BUTTON_MARKUP = {
  inline_keyboard: [
    [{ text: '✂️ چسباندن متوازن (10000px)', callback_data: 'stitch:menu' }],
  ],
};

const STITCH_WIDTH_MARKUP = {
  inline_keyboard: [
    [{ text: '✨ عرض اصلی (پیشنهادی)', callback_data: 'stitch:w:0' }],
    [
      { text: '800px', callback_data: 'stitch:w:800' },
      { text: '1000px', callback_data: 'stitch:w:1000' },
      { text: '1200px', callback_data: 'stitch:w:1200' },
    ],
    [{ text: '🔙 بازگشت', callback_data: 'stitch:back' }],
  ],
};

const FSTITCH_WIDTH_MARKUP = {
  inline_keyboard: [
    [{ text: '✨ عرض اصلی (پیشنهادی)', callback_data: 'fstitch:w:0' }],
    [
      { text: '800px', callback_data: 'fstitch:w:800' },
      { text: '1000px', callback_data: 'fstitch:w:1000' },
      { text: '1200px', callback_data: 'fstitch:w:1200' },
    ],
    [{ text: '❌ لغو', callback_data: 'fstitch:cancel' }],
  ],
};

const BATCH_WIDTH_MARKUP = {
  inline_keyboard: [
    [{ text: '✨ عرض اصلی (پیشنهادی)', callback_data: 'batch:w:0' }],
    [
      { text: '800px', callback_data: 'batch:w:800' },
      { text: '1000px', callback_data: 'batch:w:1000' },
      { text: '1200px', callback_data: 'batch:w:1200' },
    ],
    [{ text: '🔙 بازگشت', callback_data: 'batch:back' }],
  ],
};

const REQ_CONFIRM_MARKUP = {
  inline_keyboard: [
    [
      { text: '✅ تایید و ارسال', callback_data: 'req:confirm' },
      { text: '✏️ تغییر چپتر', callback_data: 'req:edit' },
    ],
    [{ text: '❌ لغو', callback_data: 'req:cancel' }],
  ],
};

const REQ_FULFILL_CANCEL_MARKUP = {
  inline_keyboard: [
    [{ text: '❌ لغو انجام درخواست', callback_data: 'req:fulfill_cancel' }],
  ],
};

const JOIN_REQUEST_MARKUP = {
  inline_keyboard: [
    [{ text: '📩 درخواست عضویت', callback_data: 'join:req' }],
  ],
};

const BUTTON_MAP = {
  '📌 آخرین چپترها': '/chapters',
  '🔍 جستجو در کارها': '/searchwork',
  '✂️ چسباندن فایل': '/stitchmenu',
  '✂️ چسباندن فایل زیپ': '/stitchmenu',
  '📂 استخراج PDF/CBZ': '/extractpdf',
  '🖼 چسباندن (انتخابی)': '/stitchgallery',
  '📦 چسباندن (فایل)': '/stitchzip',
  '📬 اعلان درخواست‌ها': '/requests',
  '❓ راهنما': '/help',
  '⌨️ پنهان کردن منو': '/hide',
  '🛠 پنل مدیریت': '/admin',
  '🏠 منوی اصلی': '/menu',
  '➕ افزودن مانگا': '/addhelp',
  '➖ حذف مانگا': '/removehelp',
  '🖼 تنظیم پوستر': '/posterhelp',
  '📥 دانلود با لینک': '/testdlhelp',
  '🗑 مدیریت کش': '/cache',
  '👥 مدیریت اعضا': '/members',
};

function mainMenuKeyboard(isAdmin) {
  if (isAdmin) {
    return {
      keyboard: [
        [
          { text: '📌 آخرین چپترها', style: 'primary' },
          { text: '🔍 جستجو در کارها', style: 'primary' },
        ],
        [
          { text: '✂️ چسباندن فایل', style: 'primary' },
          { text: '📂 استخراج PDF/CBZ', style: 'primary' },
        ],
        [
          { text: '📬 اعلان درخواست‌ها', style: 'primary' },
          { text: '🛠 پنل مدیریت', style: 'primary' },
        ],
        [{ text: '❓ راهنما' }],
      ],
      resize_keyboard: true,
      is_persistent: false,
    };
  }
  const rows = [
    [
      { text: '📌 آخرین چپترها', style: 'primary' },
      { text: '🔍 جستجو در کارها', style: 'primary' },
    ],
    [
      { text: '✂️ چسباندن فایل', style: 'primary' },
      { text: '📂 استخراج PDF/CBZ', style: 'primary' },
    ],
    [{ text: '❓ راهنما' }],
  ];
  return { keyboard: rows, resize_keyboard: true, is_persistent: false };
}

function stitchMenuKeyboard() {
  return {
    keyboard: [
      [
        { text: '🖼 چسباندن (انتخابی)', style: 'primary' },
        { text: '📦 چسباندن (فایل)', style: 'primary' },
      ],
      [{ text: '🏠 منوی اصلی' }],
    ],
    resize_keyboard: true,
    is_persistent: false,
  };
}

function adminMenuKeyboard() {
  const rows = [
    [
      { text: '➕ افزودن مانگا', style: 'success' },
      { text: '➖ حذف مانگا', style: 'danger' },
    ],
    [
      { text: '🖼 تنظیم پوستر', style: 'primary' },
      { text: '📥 دانلود با لینک', style: 'primary' },
    ],
    [
      { text: '🗑 مدیریت کش', style: 'danger' },
      { text: '👥 مدیریت اعضا', style: 'primary' },
    ],
    [{ text: '🏠 منوی اصلی' }],
  ];
  return { keyboard: rows, resize_keyboard: true, is_persistent: false };
}

function fstitchHeightMarkup(width) {
  return {
    inline_keyboard: [
      [{ text: '✨ 10000px (پیشنهادی)', callback_data: 'fstitch:go:' + width + ':10000' }],
      [
        { text: '6000px', callback_data: 'fstitch:go:' + width + ':6000' },
        { text: '8000px', callback_data: 'fstitch:go:' + width + ':8000' },
      ],
      [
        { text: '12000px', callback_data: 'fstitch:go:' + width + ':12000' },
        { text: '15000px', callback_data: 'fstitch:go:' + width + ':15000' },
      ],
      [
        { text: '🔙 تغییر عرض', callback_data: 'fstitch:backw' },
        { text: '❌ لغو', callback_data: 'fstitch:cancel' },
      ],
    ],
  };
}

function galleryStatusMarkup(count) {
  const rows = [];
  if (count >= 2) {
    rows.push([{ text: '✅ اتمام و چسباندن (' + count + '/' + MAX_GALLERY_IMAGES + ')', callback_data: 'gal:go' }]);
  }
  const ctrl = [];
  if (count > 0) {
    ctrl.push({ text: '🗑 پاک کردن لیست', callback_data: 'gal:clear' });
  }
  ctrl.push({ text: '❌ لغو', callback_data: 'gal:cancel' });
  rows.push(ctrl);
  return { inline_keyboard: rows };
}

function galleryStatusText(count, overflow) {
  let msg =
    '🖼 چسباندن (انتخابی)\n\n' +
    '📸 تصاویر دریافت‌شده: ' + count + ' از ' + MAX_GALLERY_IMAGES + '\n' +
    '📌 توجه: فایل تحویلی به‌صورت یک تصویر واحد (یک‌تکه، JPG) خواهد بود.';
  if (overflow) {
    msg += '\n⚠️ حداکثر ' + MAX_GALLERY_IMAGES + ' تصویر مجاز است؛ ' + MAX_GALLERY_IMAGES + ' تصویر اول ثبت شد.';
  }
  if (count < 2) {
    msg += '\n\nحداقل ۲ تصویر از گالری بفرست (برای حفظ کامل کیفیت، بهتر است به‌صورت File بفرستی).';
  } else if (count < MAX_GALLERY_IMAGES) {
    msg += '\n\nمی‌تونی تصاویر بعدی رو بفرستی یا روی «✅ اتمام و چسباندن» بزنی:';
  } else {
    msg += '\n\nظرفیت تکمیل شد. برای دریافت فایل نهایی روی «✅ اتمام و چسباندن» بزن:';
  }
  return msg;
}

function extractStatusMarkup(count) {
  const rows = [];
  if (count >= 1) {
    rows.push([{ text: '✅ اتمام و استخراج (' + count + '/' + MAX_EXTRACT_FILES + ')', callback_data: 'ext:go' }]);
  }
  const ctrl = [];
  if (count > 0) {
    ctrl.push({ text: '🗑 پاک کردن لیست', callback_data: 'ext:clear' });
  }
  ctrl.push({ text: '❌ لغو', callback_data: 'ext:cancel' });
  rows.push(ctrl);
  return { inline_keyboard: rows };
}

function extractStatusText(files, overflow) {
  const list = Array.isArray(files) ? files : [];
  const count = list.length;
  let msg =
    '📂 استخراج تصاویر PDF و CBZ\n\n' +
    '📄 فایل‌های دریافت‌شده: ' + count + ' از ' + MAX_EXTRACT_FILES + '\n' +
    '📌 هر فایل به‌صورت ZIP جداگانه با همون اسم اصلی خودش تحویل داده می‌شه (حداکثر ۲۰ مگابایت برای هر فایل).';
  if (count > 0) {
    msg += '\n\n';
    list.forEach(function (f, i) {
      const name = String(f.file_name || ('file_' + (i + 1)));
      const shortName = name.length > 42 ? name.slice(0, 41) + '…' : name;
      msg += (i + 1) + '. ' + shortName + '\n';
    });
    msg = msg.trimEnd();
  }
  if (overflow) {
    msg += '\n\n⚠️ حداکثر ' + MAX_EXTRACT_FILES + ' فایل مجاز است؛ ' + MAX_EXTRACT_FILES + ' فایل اول ثبت شد.';
  }
  if (count === 0) {
    msg += '\n\nفایل‌های PDF یا CBZ خودت رو بفرست یا فوروارد کن (تا ' + MAX_EXTRACT_FILES + ' فایل):';
  } else if (count < MAX_EXTRACT_FILES) {
    msg += '\n\nمی‌تونی فایل‌های بعدی رو بفرستی یا روی «✅ اتمام و استخراج» بزنی:';
  } else {
    msg += '\n\nظرفیت تکمیل شد. برای شروع روی «✅ اتمام و استخراج» بزن:';
  }
  return msg;
}

function batchChoiceMarkup(start, end) {
  const label = start + ' تا ' + end;
  return {
    inline_keyboard: [
      [{ text: '📥 دانلود خام (' + label + ')', callback_data: 'batch:raw' }],
      [{ text: '✂️ دانلود + چسباندن متوازن (' + label + ')', callback_data: 'batch:stmenu' }],
      [{ text: '❌ لغو', callback_data: 'batch:cancel' }],
    ],
  };
}

function reqPromptMarkup(defaultChapter) {
  const rows = [];
  if (defaultChapter) {
    rows.push([{ text: '✅ همین چپتر (' + defaultChapter + ')', callback_data: 'req:usecur' }]);
  }
  rows.push([{ text: '❌ لغو', callback_data: 'req:cancel' }]);
  return { inline_keyboard: rows };
}

function formatUserDisplay(from) {
  if (!from) return { name: 'کاربر', username: '' };
  const full = [from.first_name, from.last_name].filter(Boolean).join(' ').trim();
  return {
    name: full || 'کاربر',
    username: from.username ? '@' + from.username : '',
  };
}

function makeRequestId() {
  return Date.now().toString(36) + Math.floor(Math.random() * 1296).toString(36).padStart(2, '0');
}

function normalizeManualChapter(ch) {
  let s = normalizeDigits(ch).toLowerCase().trim();
  s = s.replace(/^(?:chapter|chap|ch\.?|ep\.?|episode|چپتر|فصل|#)\s*[-_:]?\s*/i, '');
  s = s.replace(/\s+/g, ' ').trim();
  return s || normalizeDigits(ch).toLowerCase().trim();
}

function makeManualCacheKey(title, chapter) {
  const t = String(title || '').toLowerCase().trim().replace(/\s+/g, ' ');
  const c = normalizeManualChapter(chapter);
  return 'manual::' + t + '::' + c;
}

function formatChapterLabel(ch) {
  const clean = normalizeDigits(ch).trim();
  if (/^\d+(?:[.-]\d+)?(?:\s*[-–—]\s*\d+(?:[.-]\d+)?)?$/.test(clean)) {
    return 'Chapter ' + clean;
  }
  return String(ch || '').trim();
}

function isExtractableDocument(doc) {
  if (!doc) return false;
  const fname = String(doc.file_name || '').toLowerCase();
  const mime = String(doc.mime_type || '').toLowerCase();
  return (
    fname.endsWith('.pdf') ||
    fname.endsWith('.cbz') ||
    mime === 'application/pdf' ||
    mime === 'application/x-cbz' ||
    mime === 'application/vnd.comicbook+zip'
  );
}

function isImageDocument(doc) {
  if (!doc) return false;
  const mime = String(doc.mime_type || '').toLowerCase();
  const fname = String(doc.file_name || '').toLowerCase();
  return mime.startsWith('image/') || /\.(?:jpe?g|png|webp|bmp|avif)$/i.test(fname);
}

function runSerialGallery(chatId, fn) {
  const prev = galleryWriteChain.get(chatId) || Promise.resolve();
  const next = prev.then(fn, fn);
  galleryWriteChain.set(chatId, next);
  next.finally(function () {
    if (galleryWriteChain.get(chatId) === next) {
      galleryWriteChain.delete(chatId);
    }
  });
  return next;
}

function enqueueGalleryMedia(chatId, item, env, isAdmin) {
  let bucket = galleryBurst.get(chatId);
  if (!bucket) {
    bucket = { items: [], promise: null };
    galleryBurst.set(chatId, bucket);
    bucket.promise = (async function () {
      await new Promise(function (r) { setTimeout(r, 500); });
      galleryBurst.delete(chatId);
      await runSerialGallery(chatId, function () {
        return flushGalleryItems(chatId, bucket.items, env, isAdmin);
      });
    })();
  }
  bucket.items.push(item);
  return bucket.promise;
}

async function flushGalleryItems(chatId, items, env, isAdmin) {
  const downloads = await loadDownloads(env);
  const now = Math.floor(Date.now() / 1000);
  const session = downloads._gallery && downloads._gallery[chatId];

  if (!session || (now - (session.updated_at || 0)) > 1800) {
    if (isAdmin && items.some(function (x) { return x.isPhoto; })) {
      await sendMessage(env, chatId, 'To save a poster, send the photo with this caption:\n\n/poster key');
    }
    return;
  }

  const existing = Array.isArray(session.files) ? session.files : [];
  const byMsgId = new Map();
  existing.forEach(function (f) {
    if (f && f.file_id) byMsgId.set(String(f.msg_id), f);
  });
  items.forEach(function (it) {
    if (it && it.file_id) {
      byMsgId.set(String(it.msg_id), { msg_id: it.msg_id, file_id: it.file_id });
    }
  });

  const merged = Array.from(byMsgId.values()).sort(function (a, b) {
    return (Number(a.msg_id) || 0) - (Number(b.msg_id) || 0);
  });
  const overflow = merged.length > MAX_GALLERY_IMAGES;
  const finalFiles = merged.slice(0, MAX_GALLERY_IMAGES);

  if (session.status_msg_id) {
    await deleteMessage(env, chatId, session.status_msg_id);
  }
  const sent = await sendMessage(
    env,
    chatId,
    galleryStatusText(finalFiles.length, overflow),
    galleryStatusMarkup(finalFiles.length)
  );

  session.files = finalFiles;
  session.status_msg_id = sent && sent.message_id ? sent.message_id : null;
  session.updated_at = now;
  downloads._gallery[chatId] = session;
  await saveDownloads(env, downloads);
}

function runSerialExtract(chatId, fn) {
  const prev = extractWriteChain.get(chatId) || Promise.resolve();
  const next = prev.then(fn, fn);
  extractWriteChain.set(chatId, next);
  next.finally(function () {
    if (extractWriteChain.get(chatId) === next) {
      extractWriteChain.delete(chatId);
    }
  });
  return next;
}

function enqueueExtractMedia(chatId, item, env) {
  let bucket = extractBurst.get(chatId);
  if (!bucket) {
    bucket = { items: [], promise: null };
    extractBurst.set(chatId, bucket);
    bucket.promise = (async function () {
      await new Promise(function (r) { setTimeout(r, 500); });
      extractBurst.delete(chatId);
      await runSerialExtract(chatId, function () {
        return flushExtractItems(chatId, bucket.items, env);
      });
    })();
  }
  bucket.items.push(item);
  return bucket.promise;
}

async function flushExtractItems(chatId, items, env) {
  const downloads = await loadDownloads(env);
  const now = Math.floor(Date.now() / 1000);
  const session = downloads._extract && downloads._extract[chatId];

  if (!session || (now - (session.updated_at || 0)) > 1800) {
    await sendMessage(env, chatId, '📂 برای استخراج تصاویر PDF یا CBZ، اول روی دکمه «📂 استخراج PDF/CBZ» در منوی اصلی بزن.');
    return;
  }

  const existing = Array.isArray(session.files) ? session.files : [];
  const byMsgId = new Map();
  existing.forEach(function (f) {
    if (f && f.file_id) byMsgId.set(String(f.msg_id), f);
  });
  items.forEach(function (it) {
    if (it && it.file_id) {
      byMsgId.set(String(it.msg_id), {
        msg_id: it.msg_id,
        file_id: it.file_id,
        file_name: it.file_name,
      });
    }
  });

  const merged = Array.from(byMsgId.values()).sort(function (a, b) {
    return (Number(a.msg_id) || 0) - (Number(b.msg_id) || 0);
  });
  const overflow = merged.length > MAX_EXTRACT_FILES;
  const finalFiles = merged.slice(0, MAX_EXTRACT_FILES);

  if (session.status_msg_id) {
    await deleteMessage(env, chatId, session.status_msg_id);
  }
  const sent = await sendMessage(
    env,
    chatId,
    extractStatusText(finalFiles, overflow),
    extractStatusMarkup(finalFiles.length)
  );

  session.files = finalFiles;
  session.status_msg_id = sent && sent.message_id ? sent.message_id : null;
  session.updated_at = now;
  downloads._extract[chatId] = session;
  await saveDownloads(env, downloads);
}

function isDownloadableUrl(url) {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return DOWNLOAD_SITES.some(function (s) { return host.includes(s); });
  } catch (e) {
    return false;
  }
}

function chapterButtons(url) {
  const rows = [[{ text: '📖 مطالعه', url: url }]];
  if (isDownloadableUrl(url)) {
    const actionRow = [{ text: '📥 دانلود چپتر', callback_data: 'dl:asura' }];
    if (buildChapterUrl(url, '1')) {
      actionRow.push({ text: '🔍 سرچ چپتر', callback_data: 'search:ch' });
    }
    rows.push(actionRow);
  } else {
    rows.push([{ text: '📩 درخواست آپلود به ادمین', callback_data: 'req:start' }]);
  }
  return { inline_keyboard: rows };
}

function slugify(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'series';
}

function safeKeySlice(key) {
  const s = String(key || '');
  const enc = new TextEncoder();
  let out = '';
  let bytes = 0;
  for (const ch of s) {
    const b = enc.encode(ch).length;
    if (bytes + b > 58) break;
    out += ch;
    bytes += b;
  }
  return out;
}

function shortHash(str) {
  let h = 2166136261;
  const s = String(str || '');
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(16).padStart(8, '0').slice(0, 6);
}

function makeStartPayload(key) {
  const clean = String(key || '').replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 50);
  return 'w_' + shortHash(key) + (clean ? '_' + clean : '');
}

function findSeriesByStartPayload(seriesMap, payload) {
  for (const [k, item] of Object.entries(seriesMap || {})) {
    if (makeStartPayload(k) === payload) return item;
  }
  return null;
}

async function getBotUsername(env) {
  if (cachedBotUsername) return cachedBotUsername;
  if (env.BOT_USERNAME) {
    cachedBotUsername = String(env.BOT_USERNAME).replace(/^@/, '').trim();
    return cachedBotUsername;
  }
  try {
    const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/getMe');
    const d = await r.json();
    if (d && d.ok && d.result && d.result.username) {
      cachedBotUsername = d.result.username;
      return cachedBotUsername;
    }
  } catch (e) {}
  return '';
}

function makeKey(title, url) {
  const m = url.match(/title(?:Id|_no)=(\d+)/);
  if (m) return slugify(title) + '-' + m[1];
  try {
    const path = new URL(url).pathname.replace(/\/$/, '');
    const last = path.split('/').pop() || '';
    if (last && !['rss', 'feed', 'list', 'detail'].includes(last.toLowerCase())) {
      return slugify(last);
    }
  } catch (e) {}
  return slugify(title);
}

function normalizeCacheKey(url) {
  try {
    const u = new URL(url.trim());
    const base = u.host.toLowerCase() + u.pathname.replace(/\/+$/, '');
    if (u.host.toLowerCase().includes('naver.com')) {
      const tid = u.searchParams.get('titleId') || '';
      const no = u.searchParams.get('no') || '';
      if (tid || no) return base + '?titleId=' + tid + '&no=' + no;
    }
    return base;
  } catch (e) {
    return url.trim();
  }
}

function normalizeDigits(str) {
  return String(str || '')
    .replace(/[۰-۹]/g, function (d) { return String(d.charCodeAt(0) - 1776); })
    .replace(/[٠-٩]/g, function (d) { return String(d.charCodeAt(0) - 1632); });
}

function buildChapterUrl(baseUrl, chNum) {
  const cleanNum = String(chNum).trim();
  if (String(baseUrl).toLowerCase().includes('rawkuma')) {
    return null;
  }
  if (String(baseUrl).toLowerCase().includes('naver.com') && /([?&]no=)(\d+)/i.test(baseUrl)) {
    return baseUrl.replace(/([?&]no=)(\d+)/i, '$1' + cleanNum);
  }
  const re1 = /(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)/i;
  if (re1.test(baseUrl)) {
    return baseUrl.replace(re1, '$1$2' + cleanNum);
  }
  const re2 = /\/(\d+(?:[.-]\d+)?)(\/?)(?=($|[?#]))/;
  if (re2.test(baseUrl)) {
    return baseUrl.replace(re2, '/' + cleanNum + '$2');
  }
  return null;
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function buildRequestsPage(requestsList, page) {
  const list = Array.isArray(requestsList) ? requestsList.slice().reverse() : [];
  if (list.length === 0) {
    return { text: '📬 هیچ درخواست آپلودی در صف نیست.', markup: null };
  }

  const totalPages = Math.max(1, Math.ceil(list.length / REQUESTS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * REQUESTS_PER_PAGE;
  const slice = list.slice(start, start + REQUESTS_PER_PAGE);

  const lines = [
    '📬 <b>اعلان درخواست‌های آپلود (' + list.length + ' مورد)</b>',
    'صفحه ' + curPage + ' از ' + totalPages,
    '',
  ];

  const keyboard = [];

  slice.forEach(function (req, i) {
    const num = start + i + 1;
    const title = escapeHtml(req.title || 'نامشخص');
    const chap = escapeHtml(req.chapter || '-');
    const who = escapeHtml(req.user_name || 'کاربر') +
      (req.username ? ' (' + escapeHtml(req.username) + ')' : ' (ID: ' + escapeHtml(req.user_id || '-') + ')');
    const linkPart = (req.url && String(req.url).startsWith('http'))
      ? ' • <a href="' + escapeHtml(req.url) + '">لینک</a>'
      : '';
    lines.push('<b>' + num + '. ' + title + '</b> — ' + chap + linkPart + '\n└ 👤 ' + who);

    keyboard.push([
      { text: '📤 انجام دادن #' + num, callback_data: 'req:fulfill:' + req.id },
      { text: '🗑 حذف #' + num, callback_data: 'req:del:' + req.id + ':' + curPage },
    ]);
  });

  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) {
      navRow.push({ text: '◀️ قبلی', callback_data: 'reqp:' + (curPage - 1) });
    }
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) {
      navRow.push({ text: 'بعدی ▶️', callback_data: 'reqp:' + (curPage + 1) });
    }
    keyboard.push(navRow);
  }

  keyboard.push([{ text: '🗑 پاک کردن همه درخواست‌ها', callback_data: 'req:clearall' }]);

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function cacheKeyHash(str) {
  const s = String(str || '');
  let h1 = 2166136261;
  let h2 = 2654435769;
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    h1 ^= c;
    h1 = Math.imul(h1, 16777619);
    h2 ^= c + ((i + 1) * 31);
    h2 = Math.imul(h2, 2246822519);
  }
  return (h1 >>> 0).toString(16).padStart(8, '0').slice(0, 6) +
    (h2 >>> 0).toString(16).padStart(8, '0').slice(0, 6);
}

function buildCacheGroups(downloads) {
  const map = downloads || {};
  const regularKeys = Object.keys(map).filter(function (k) {
    return !k.startsWith('_') && map[k] && typeof map[k] === 'object';
  });
  const regularSet = new Set(regularKeys);
  const groupsMap = new Map();

  regularKeys.forEach(function (k) {
    const stitchIdx = k.indexOf('::stitch:');
    const baseKey = stitchIdx !== -1 ? k.slice(0, stitchIdx) : k;
    const hasBase = stitchIdx !== -1 && regularSet.has(baseKey);
    const groupKey = hasBase ? baseKey : k;
    const val = map[k] || {};

    let grp = groupsMap.get(groupKey);
    if (!grp) {
      grp = {
        baseKey: groupKey,
        hash: cacheKeyHash(groupKey),
        keys: [],
        title: '',
        status: '',
        pages: 0,
        manual: false,
        stitchCount: 0,
        isOrphanStitch: stitchIdx !== -1 && !hasBase,
        updatedAt: 0,
      };
      groupsMap.set(groupKey, grp);
    }

    grp.keys.push(k);
    const ts = Number(val.updated_at || 0);
    if (ts > grp.updatedAt) grp.updatedAt = ts;

    if (k === groupKey) {
      grp.title = val.title || grp.title;
      grp.status = val.status || grp.status;
      grp.pages = Number(val.pages || 0) || grp.pages;
      grp.manual = Boolean(val.manual) || groupKey.startsWith('manual::');
    } else {
      grp.stitchCount += 1;
      if (!grp.title && val.title) grp.title = val.title;
    }
  });

  return Array.from(groupsMap.values()).sort(function (a, b) {
    if (b.updatedAt !== a.updatedAt) return b.updatedAt - a.updatedAt;
    return a.baseKey.localeCompare(b.baseKey);
  });
}

function buildCachePage(downloads, page) {
  const groups = buildCacheGroups(downloads);
  const totalRawKeys = Object.keys(downloads || {}).filter(function (k) {
    return !k.startsWith('_');
  }).length;

  if (groups.length === 0) {
    if (totalRawKeys > 0) {
      return {
        text: '🗑 <b>مدیریت کش دانلودها</b>\n\n' + totalRawKeys + ' کلید ناقص در کش وجود دارد.',
        markup: {
          inline_keyboard: [[{ text: '🔥 پاک کردن کل کش', callback_data: 'cache:clearask:1' }]],
        },
      };
    }
    return { text: '🗑 کش دانلودها خالی است.', markup: null };
  }

  const totalPages = Math.max(1, Math.ceil(groups.length / CACHE_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * CACHE_PER_PAGE;
  const slice = groups.slice(start, start + CACHE_PER_PAGE);

  const lines = [
    '🗑 <b>مدیریت کش دانلودها (' + groups.length + ' مورد • ' + totalRawKeys + ' فایل)</b>',
    'صفحه ' + curPage + ' از ' + totalPages,
    '',
  ];

  const keyboard = [];
  let delRow = [];

  slice.forEach(function (grp, i) {
    const num = start + i + 1;
    const rawLabel = grp.title || grp.baseKey;
    const shortLabel = rawLabel.length > 52 ? rawLabel.slice(0, 51) + '…' : rawLabel;
    const metaParts = [];
    if (grp.manual) {
      metaParts.push('📤 دستی');
    } else if (grp.isOrphanStitch) {
      metaParts.push('✂️ چسبیده');
    } else if (grp.status === 'pending') {
      metaParts.push('⏳ در حال دانلود');
    }
    if (grp.pages) {
      metaParts.push(grp.pages + ' صفحه');
    }
    if (grp.stitchCount > 0) {
      metaParts.push('✂️ +' + grp.stitchCount + ' چسبیده');
    }
    const metaLine = metaParts.length ? '\n└ ' + metaParts.join(' • ') : '';
    lines.push('<b>' + num + '. ' + escapeHtml(shortLabel) + '</b>' + metaLine);

    delRow.push({ text: '🗑 حذف #' + num, callback_data: 'cache:del:' + grp.hash + ':' + curPage });
    if (delRow.length === 2) {
      keyboard.push(delRow);
      delRow = [];
    }
  });

  if (delRow.length > 0) {
    keyboard.push(delRow);
  }

  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) {
      navRow.push({ text: '◀️ قبلی', callback_data: 'cachep:' + (curPage - 1) });
    }
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) {
      navRow.push({ text: 'بعدی ▶️', callback_data: 'cachep:' + (curPage + 1) });
    }
    keyboard.push(navRow);
  }

  keyboard.push([{ text: '🔥 پاک کردن کل کش', callback_data: 'cache:clearask:' + curPage }]);

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function ensureAccessState(state, adminId) {
  let dirty = false;
  if (!Array.isArray(state.subscribers)) {
    state.subscribers = [];
    dirty = true;
  }
  if (!state.join_requests || typeof state.join_requests !== 'object' || Array.isArray(state.join_requests)) {
    state.join_requests = {};
    dirty = true;
  }
  if (!state.approved_users || typeof state.approved_users !== 'object' || Array.isArray(state.approved_users)) {
    const approved = {};
    const adminStr = String(adminId || '');
    const now = Math.floor(Date.now() / 1000);
    state.subscribers.map(String).forEach(function (uid) {
      if (uid && uid !== adminStr) {
        approved[uid] = {
          id: uid,
          name: 'عضو قبلی',
          username: '',
          approved_at: now,
        };
      }
    });
    state.approved_users = approved;
    dirty = true;
  }
  return dirty;
}

function isUserApproved(state, userId, adminId) {
  const uid = String(userId || '');
  if (!uid) return false;
  if (uid === String(adminId || '')) return true;
  return Boolean(state && state.approved_users && state.approved_users[uid]);
}

function syncApprovedUserProfile(state, userId, from) {
  const uid = String(userId || '');
  if (!uid || !from || !state || !state.approved_users || !state.approved_users[uid]) {
    return false;
  }
  const entry = state.approved_users[uid];
  const info = formatUserDisplay(from);
  if (entry.name !== info.name || (entry.username || '') !== info.username) {
    entry.name = info.name;
    entry.username = info.username;
    return true;
  }
  return false;
}

function buildMembersPage(state, tab, page, adminId) {
  const adminStr = String(adminId || '');
  const pendingList = Object.values((state && state.join_requests) || {})
    .filter(function (u) { return u && u.id && String(u.id) !== adminStr; })
    .sort(function (a, b) { return (Number(b.requested_at) || 0) - (Number(a.requested_at) || 0); });

  const approvedList = Object.values((state && state.approved_users) || {})
    .filter(function (u) { return u && u.id && String(u.id) !== adminStr; })
    .sort(function (a, b) { return (Number(b.approved_at) || 0) - (Number(a.approved_at) || 0); });

  const subscribersSet = new Set(((state && state.subscribers) || []).map(String));
  const activeTab = (tab === 'pending' || tab === 'approved')
    ? tab
    : (pendingList.length > 0 ? 'pending' : 'approved');

  const tabRow = [
    {
      text: (activeTab === 'pending' ? '• ' : '') + '⏳ در انتظار (' + pendingList.length + ')',
      callback_data: 'mem:tab:pending:1',
    },
    {
      text: (activeTab === 'approved' ? '• ' : '') + '✅ اعضا (' + approvedList.length + ')',
      callback_data: 'mem:tab:approved:1',
    },
  ];

  const keyboard = [tabRow];

  if (activeTab === 'pending') {
    if (pendingList.length === 0) {
      return {
        text: '👥 <b>مدیریت اعضا</b>\n\n⏳ هیچ درخواست عضویتی در انتظار تایید نیست.',
        markup: { inline_keyboard: keyboard },
      };
    }

    const totalPages = Math.max(1, Math.ceil(pendingList.length / MEMBERS_PER_PAGE));
    const curPage = Math.min(Math.max(1, page || 1), totalPages);
    const start = (curPage - 1) * MEMBERS_PER_PAGE;
    const slice = pendingList.slice(start, start + MEMBERS_PER_PAGE);

    const lines = [
      '👥 <b>مدیریت اعضا — درخواست‌های در انتظار (' + pendingList.length + ' مورد)</b>',
      'صفحه ' + curPage + ' از ' + totalPages,
      '',
    ];

    slice.forEach(function (u, i) {
      const num = start + i + 1;
      const uid = String(u.id);
      const who = escapeHtml(u.name || 'کاربر') +
        (u.username ? ' (' + escapeHtml(u.username) + ')' : '');
      lines.push('<b>' + num + '. ' + who + '</b>\n└ 🆔 <code>' + escapeHtml(uid) + '</code>');
      keyboard.push([
        { text: '✅ تایید #' + num, callback_data: 'mem:approve:' + uid + ':' + curPage },
        { text: '❌ رد #' + num, callback_data: 'mem:reject:' + uid + ':' + curPage },
      ]);
    });

    if (totalPages > 1) {
      const navRow = [];
      if (curPage > 1) navRow.push({ text: '◀️ قبلی', callback_data: 'mem:tab:pending:' + (curPage - 1) });
      navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
      if (curPage < totalPages) navRow.push({ text: 'بعدی ▶️', callback_data: 'mem:tab:pending:' + (curPage + 1) });
      keyboard.push(navRow);
    }

    return {
      text: lines.join('\n'),
      markup: { inline_keyboard: keyboard },
    };
  }

  if (approvedList.length === 0) {
    return {
      text: '👥 <b>مدیریت اعضا</b>\n\n✅ هنوز هیچ عضو تاییدشده‌ای (به جز ادمین) وجود ندارد.',
      markup: { inline_keyboard: keyboard },
    };
  }

  const totalPages = Math.max(1, Math.ceil(approvedList.length / MEMBERS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * MEMBERS_PER_PAGE;
  const slice = approvedList.slice(start, start + MEMBERS_PER_PAGE);

  const lines = [
    '👥 <b>مدیریت اعضا — اعضای تاییدشده (' + approvedList.length + ' نفر)</b>',
    'صفحه ' + curPage + ' از ' + totalPages + ' • (🔔 اعلان فعال | 🔕 اعلان متوقف)',
    '',
  ];

  let kickRow = [];
  slice.forEach(function (u, i) {
    const num = start + i + 1;
    const uid = String(u.id);
    const who = escapeHtml(u.name || 'کاربر') +
      (u.username ? ' (' + escapeHtml(u.username) + ')' : '');
    const bell = subscribersSet.has(uid) ? '🔔' : '🔕';
    lines.push('<b>' + num + '. ' + who + '</b>\n└ 🆔 <code>' + escapeHtml(uid) + '</code> • ' + bell);
    kickRow.push({ text: '🚫 لغو دسترسی #' + num, callback_data: 'mem:kickask:' + uid + ':' + curPage });
    if (kickRow.length === 2) {
      keyboard.push(kickRow);
      kickRow = [];
    }
  });

  if (kickRow.length > 0) {
    keyboard.push(kickRow);
  }

  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) navRow.push({ text: '◀️ قبلی', callback_data: 'mem:tab:approved:' + (curPage - 1) });
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) navRow.push({ text: 'بعدی ▶️', callback_data: 'mem:tab:approved:' + (curPage + 1) });
    keyboard.push(navRow);
  }

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function buildChaptersPage(seriesMap, page, botUsername) {
  const entries = Object.entries(seriesMap || {});
  if (entries.length === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  const sorted = entries
    .map(function (pair, idx) {
      const item = pair[1] || {};
      return {
        key: pair[0],
        item: item,
        idx: idx,
        ts: Number(item.updated_at || item.last_updated || 0),
      };
    })
    .sort(function (a, b) {
      if (b.ts !== a.ts) return b.ts - a.ts;
      return b.idx - a.idx;
    });

  const totalPages = Math.max(1, Math.ceil(sorted.length / CHAPTERS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * CHAPTERS_PER_PAGE;
  const slice = sorted.slice(start, start + CHAPTERS_PER_PAGE);

  const lines = [
    '📌 <b>آخرین چپترها (' + sorted.length + ' مورد)</b>',
    'صفحه ' + curPage + ' از ' + totalPages,
    '',
  ];

  slice.forEach(function (entry, i) {
    const num = start + i + 1;
    const item = entry.item;
    const title = escapeHtml(item.title || entry.key || 'Manga');
    const chap = escapeHtml(item.last_chapter || '-');
    if (botUsername) {
      const deepLink = 'https://t.me/' + botUsername + '?start=' + makeStartPayload(entry.key);
      lines.push('<b>' + num + '. <a href="' + deepLink + '">' + title + '</a></b>\n└ ' + chap);
    } else {
      lines.push('<b>' + num + '. ' + title + '</b>\n└ ' + chap);
    }
  });

  const keyboard = [];
  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) {
      navRow.push({ text: '◀️ قبلی', callback_data: 'chp:' + (curPage - 1) });
    }
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) {
      navRow.push({ text: 'بعدی ▶️', callback_data: 'chp:' + (curPage + 1) });
    }
    keyboard.push(navRow);
  }

  return {
    text: lines.join('\n'),
    markup: keyboard.length ? { inline_keyboard: keyboard } : null,
  };
}

function buildSearchWorkPage(seriesMap, page) {
  const entries = Object.entries(seriesMap || {});
  if (entries.length === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  const sorted = entries.sort(function (a, b) {
    const tA = String((a[1] && a[1].title) || a[0]).toLowerCase();
    const tB = String((b[1] && b[1].title) || b[0]).toLowerCase();
    return tA.localeCompare(tB);
  });

  const totalPages = Math.max(1, Math.ceil(sorted.length / CHAPTERS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * CHAPTERS_PER_PAGE;
  const slice = sorted.slice(start, start + CHAPTERS_PER_PAGE);

  const lines = [
    '🔍 <b>جستجو در کارها (' + sorted.length + ' مورد)</b>',
    'صفحه ' + curPage + ' از ' + totalPages + ' • برای کپی اسم روی آن بزنید و بفرستید (لغو: /cancel):',
    '',
  ];

  slice.forEach(function (pair, i) {
    const key = pair[0];
    const item = pair[1] || {};
    const num = start + i + 1;
    const title = escapeHtml(item.title || key);
    lines.push('<b>' + num + '.</b> <code>' + title + '</code>');
  });

  const keyboard = [];
  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) {
      navRow.push({ text: '◀️ قبلی', callback_data: 'swp:' + (curPage - 1) });
    }
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) {
      navRow.push({ text: 'بعدی ▶️', callback_data: 'swp:' + (curPage + 1) });
    }
    keyboard.push(navRow);
  }

  return {
    text: lines.join('\n'),
    markup: keyboard.length ? { inline_keyboard: keyboard } : null,
  };
}

function buildRemovePage(seriesMap, page) {
  const entries = Object.entries(seriesMap || {});
  if (entries.length === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  const sorted = entries.sort(function (a, b) {
    const tA = String((a[1] && a[1].title) || a[0]).toLowerCase();
    const tB = String((b[1] && b[1].title) || b[0]).toLowerCase();
    return tA.localeCompare(tB);
  });

  const totalPages = Math.max(1, Math.ceil(sorted.length / CHAPTERS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * CHAPTERS_PER_PAGE;
  const slice = sorted.slice(start, start + CHAPTERS_PER_PAGE);

  const lines = [
    '➖ <b>حذف مانگا (' + sorted.length + ' مورد)</b>',
    'صفحه ' + curPage + ' از ' + totalPages + ' • برای کپی دستور روی آن بزنید:',
    '',
  ];

  slice.forEach(function (pair, i) {
    const key = pair[0];
    const item = pair[1] || {};
    const num = start + i + 1;
    const title = escapeHtml(item.title || key);
    lines.push('<b>' + num + '. ' + title + '</b>\n└ <code>/remove ' + escapeHtml(key) + '</code>');
  });

  const keyboard = [];
  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) {
      navRow.push({ text: '◀️ قبلی', callback_data: 'remp:' + (curPage - 1) });
    }
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) {
      navRow.push({ text: 'بعدی ▶️', callback_data: 'remp:' + (curPage + 1) });
    }
    keyboard.push(navRow);
  }

  return {
    text: lines.join('\n'),
    markup: keyboard.length ? { inline_keyboard: keyboard } : null,
  };
}

function buildPosterPage(seriesMap, page) {
  const entries = Object.entries(seriesMap || {});
  if (entries.length === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  const sorted = entries.sort(function (a, b) {
    const tA = String((a[1] && a[1].title) || a[0]).toLowerCase();
    const tB = String((b[1] && b[1].title) || b[0]).toLowerCase();
    return tA.localeCompare(tB);
  });

  const totalPages = Math.max(1, Math.ceil(sorted.length / CHAPTERS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * CHAPTERS_PER_PAGE;
  const slice = sorted.slice(start, start + CHAPTERS_PER_PAGE);

  const lines = [
    '🖼 <b>تنظیم پوستر (' + sorted.length + ' مورد)</b>',
    'صفحه ' + curPage + ' از ' + totalPages + ' • عکس را با این کپشن بفرستید (✅ دارد | ⬜ ندارد):',
    '',
  ];

  slice.forEach(function (pair, i) {
    const key = pair[0];
    const item = pair[1] || {};
    const num = start + i + 1;
    const icon = item.poster_file_id ? '✅ ' : '⬜ ';
    const title = escapeHtml(item.title || key);
    lines.push('<b>' + num + '. ' + icon + title + '</b>\n└ <code>/poster ' + escapeHtml(key) + '</code>');
  });

  const keyboard = [];
  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) {
      navRow.push({ text: '◀️ قبلی', callback_data: 'postp:' + (curPage - 1) });
    }
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) {
      navRow.push({ text: 'بعدی ▶️', callback_data: 'postp:' + (curPage + 1) });
    }
    keyboard.push(navRow);
  }

  return {
    text: lines.join('\n'),
    markup: keyboard.length ? { inline_keyboard: keyboard } : null,
  };
}

async function loadState(env) {
  const r = await fetch('https://api.github.com/gists/' + env.GIST_ID, {
    headers: {
      'Authorization': 'token ' + env.GIST_TOKEN,
      'Accept': 'application/vnd.github+json',
      'User-Agent': 'manga-bot',
    },
  });
  const data = await r.json();
  const files = data.files || {};
  const file = files['state.json'];
  if (!file) return { series: {}, subscribers: [] };
  return JSON.parse(file.content);
}

async function saveState(env, state) {
  await fetch('https://api.github.com/gists/' + env.GIST_ID, {
    method: 'PATCH',
    headers: {
      'Authorization': 'token ' + env.GIST_TOKEN,
      'Accept': 'application/vnd.github+json',
      'User-Agent': 'manga-bot',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      files: { 'state.json': { content: JSON.stringify(state, null, 2) } },
    }),
  });
}

async function loadDownloads(env) {
  const r = await fetch('https://api.github.com/gists/' + env.GIST_ID, {
    headers: {
      'Authorization': 'token ' + env.GIST_TOKEN,
      'Accept': 'application/vnd.github+json',
      'User-Agent': 'manga-bot',
    },
  });
  const data = await r.json();
  const files = data.files || {};
  const file = files[DOWNLOADS_FILE];
  if (!file) return {};
  try {
    return JSON.parse(file.content);
  } catch (e) {
    return {};
  }
}

async function saveDownloads(env, downloads) {
  await fetch('https://api.github.com/gists/' + env.GIST_ID, {
    method: 'PATCH',
    headers: {
      'Authorization': 'token ' + env.GIST_TOKEN,
      'Accept': 'application/vnd.github+json',
      'User-Agent': 'manga-bot',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      files: { [DOWNLOADS_FILE]: { content: JSON.stringify(downloads, null, 2) } },
    }),
  });
}

async function sendMessage(env, chatId, text, markup, parseMode, replyToId) {
  const payload = { chat_id: String(chatId), text: text, disable_web_page_preview: true };
  if (markup) payload.reply_markup = markup;
  if (parseMode) payload.parse_mode = parseMode;
  if (replyToId) payload.reply_to_message_id = replyToId;
  const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/sendMessage', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  try {
    const d = await r.json();
    return d && d.result ? d.result : null;
  } catch (e) {
    return null;
  }
}

async function sendPhoto(env, chatId, photoId, caption, markup) {
  const payload = { chat_id: String(chatId), photo: photoId };
  if (caption) payload.caption = caption;
  if (markup) payload.reply_markup = markup;
  const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/sendPhoto', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  try {
    const d = await r.json();
    return d && d.ok ? d.result : null;
  } catch (e) {
    return null;
  }
}

async function sendSeriesCard(env, chatId, item) {
  const targetUrl = item.last_url || item.url;
  const cardText = '📚 مشخصات کار\n\n' + (item.title || 'Manga') + '\n' + (item.last_chapter || 'Chapter');
  const markup = targetUrl && targetUrl.startsWith('http') ? chapterButtons(targetUrl) : null;
  if (item.poster_file_id) {
    const sent = await sendPhoto(env, chatId, item.poster_file_id, cardText, markup);
    if (sent) return;
  }
  await sendMessage(env, chatId, cardText, markup);
}

async function editMessageText(env, chatId, messageId, text, markup, parseMode) {
  const payload = { chat_id: String(chatId), message_id: messageId, text: text, disable_web_page_preview: true };
  if (markup) payload.reply_markup = markup;
  if (parseMode) payload.parse_mode = parseMode;
  await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/editMessageText', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

async function deleteMessage(env, chatId, messageId) {
  if (!messageId) return;
  try {
    await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/deleteMessage', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chat_id: String(chatId), message_id: messageId }),
    });
  } catch (e) {}
}

async function sendDocumentById(env, chatId, fileId, caption, markup) {
  const payload = { chat_id: String(chatId), document: fileId };
  if (caption) payload.caption = caption;
  if (markup) payload.reply_markup = markup;
  try {
    const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/sendDocument', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    return Boolean(d && d.ok);
  } catch (e) {
    return false;
  }
}

async function editMessageReplyMarkup(env, chatId, messageId, markup) {
  await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/editMessageReplyMarkup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      chat_id: String(chatId),
      message_id: messageId,
      reply_markup: markup,
    }),
  });
}

async function answerCallback(env, callbackId, text, showAlert) {
  const payload = { callback_query_id: callbackId };
  if (text) payload.text = text;
  if (showAlert) payload.show_alert = true;
  await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/answerCallbackQuery', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

async function sendLong(env, chatId, text) {
  const limit = 3500;
  while (text.length > 0) {
    await sendMessage(env, chatId, text.slice(0, limit));
    text = text.slice(limit);
  }
}

function extractButtonUrl(message) {
  const rows = (message && message.reply_markup && message.reply_markup.inline_keyboard) || [];
  for (const row of rows) {
    for (const btn of row) {
      if (btn && btn.url) return btn.url;
    }
  }
  return null;
}

function extractChapterMeta(message) {
  const raw = (message && (message.caption || message.text)) || '';
  const lines = raw.split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
  if (lines.length >= 3 && (lines[0].toLowerCase() === 'new chapter' || lines[0].startsWith('📚'))) {
    if (lines[1] !== 'Test Preview') {
      return { seriesTitle: lines[1], chapterLabel: lines[2] };
    }
  }
  return { seriesTitle: '', chapterLabel: '' };
}

async function triggerDownloadWorkflow(env, payload) {
  return await fetch(
    'https://api.github.com/repos/' + env.GITHUB_REPO + '/actions/workflows/download.yml/dispatches',
    {
      method: 'POST',
      headers: {
        'Authorization': 'Bearer ' + env.GITHUB_ACTIONS_TOKEN,
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'manga-bot',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        ref: 'main',
        inputs: {
          chapter_url: payload.url || 'tg://cached',
          chat_id: String(payload.chatId),
          series_title: payload.seriesTitle || '',
          chapter_label: payload.chapterLabel || '',
          cache_key: payload.cacheKey || '',
          stitch_width: payload.stitchWidth !== undefined ? String(payload.stitchWidth) : '',
          source_cache_key: payload.sourceCacheKey || '',
          cleanup_msg_ids: payload.cleanupMsgIds || '',
          chapter_range: payload.chapterRange || '',
        },
      }),
    }
  );
}

async function startBatchDownload(cb, env, chatId, fromId, messageId, isAdmin, stitchWidth) {
  if (ADMIN_ONLY_DOWNLOAD && !isAdmin) {
    await answerCallback(env, cb.id, 'این قابلیت فعلاً فقط برای مدیر فعال است.', true);
    return;
  }

  const downloads = await loadDownloads(env);
  const batch = downloads._batch && downloads._batch[chatId];
  const now = Math.floor(Date.now() / 1000);

  if (!batch || (now - (batch.updated_at || 0)) > 600) {
    await answerCallback(env, cb.id, 'زمان این درخواست تمام شده. دوباره سرچ چپتر رو بزن.', true);
    return;
  }

  const cooldowns = (downloads._batch_cooldowns && typeof downloads._batch_cooldowns === 'object') ? downloads._batch_cooldowns : {};
  if (!isAdmin) {
    const lastReq = cooldowns[fromId] || 0;
    const waitLeft = BATCH_COOLDOWN_SEC - (now - lastReq);
    if (waitLeft > 0) {
      await answerCallback(env, cb.id, '⏳ برای دانلود گروهی بعدی باید ' + waitLeft + ' ثانیه صبر کنی.', true);
      return;
    }
  }

  let activeCount = 0;
  for (const [k, v] of Object.entries(downloads)) {
    if (!k.startsWith('_') && v && v.status === 'pending' && (now - (v.updated_at || 0)) < 600) {
      activeCount++;
    }
  }
  if (!isAdmin && activeCount >= MAX_CONCURRENT_DOWNLOADS) {
    await answerCallback(env, cb.id, '⏳ ربات الان شلوغه. ۱ دقیقه دیگه دوباره امتحان کن.', true);
    return;
  }

  const rangeStr = batch.start + '-' + batch.end;
  const isStitch = stitchWidth !== '';
  const batchKey = normalizeCacheKey(batch.url) + '::batch:' + rangeStr + (isStitch ? ':' + stitchWidth : '');

  if (downloads[batchKey] && downloads[batchKey].status === 'pending' && (now - (downloads[batchKey].updated_at || 0)) < 600) {
    await answerCallback(env, cb.id, '⏳ این بازه هم‌اکنون در حال دانلود است.', true);
    return;
  }

  const modeLabel = isStitch
    ? ('چسبیده ' + (stitchWidth === '0' ? 'عرض اصلی' : stitchWidth + 'px'))
    : 'خام';

  await answerCallback(env, cb.id, '⏳ دانلود گروهی ثبت شد');
  await deleteMessage(env, chatId, messageId);
  const statusMsg = await sendMessage(
    env,
    chatId,
    '⏳ در حال آماده‌سازی چپترهای ' + batch.start + ' تا ' + batch.end + ' (' + modeLabel + ')...\nهر چپتر به محض آماده شدن ارسال می‌شود.'
  );

  delete downloads._batch[chatId];
  cooldowns[fromId] = now;
  downloads._batch_cooldowns = cooldowns;
  downloads[batchKey] = { status: 'pending', updated_at: now };
  await saveDownloads(env, downloads);

  const res = await triggerDownloadWorkflow(env, {
    url: batch.url,
    chatId: chatId,
    seriesTitle: batch.title,
    chapterLabel: '',
    cacheKey: batchKey,
    stitchWidth: stitchWidth,
    chapterRange: rangeStr,
    cleanupMsgIds: statusMsg && statusMsg.message_id ? String(statusMsg.message_id) : '',
  });

  if (!res.ok) {
    delete downloads[batchKey];
    await saveDownloads(env, downloads);
    await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
    await sendMessage(env, chatId, '❌ خطا در شروع دانلود گروهی (کد ' + res.status + ')');
  }
}

async function handleCallback(cb, env) {
  const data = cb.data || '';
  const fromId = String((cb.from && cb.from.id) || '');
  const chatId = String((cb.message && cb.message.chat && cb.message.chat.id) || fromId);
  const messageId = cb.message && cb.message.message_id;
  const isAdmin = fromId === String(env.ADMIN_CHAT_ID) || chatId === String(env.ADMIN_CHAT_ID);

  if (data === 'noop') {
    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'join:req') {
    const uid = fromId || chatId;
    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const now = Math.floor(Date.now() / 1000);

    if (isUserApproved(state, uid, env.ADMIN_CHAT_ID)) {
      await answerCallback(env, cb.id, '✅ شما هم‌اکنون عضو تاییدشده هستید.');
      if (messageId) {
        await editMessageText(env, chatId, messageId, '✅ دسترسی شما به ربات فعال است.', null);
      }
      await sendMessage(env, chatId, '🏠 منوی اصلی\n\nچه کاری انجام بدهیم؟', mainMenuKeyboard(isAdmin));
      return;
    }

    if (state.join_requests[uid]) {
      await answerCallback(env, cb.id, '⏳ درخواست عضویت شما قبلاً ارسال شده و در انتظار تایید ادمین است.', true);
      return;
    }

    const userInfo = formatUserDisplay(cb.from);
    state.join_requests[uid] = {
      id: uid,
      name: userInfo.name,
      username: userInfo.username,
      requested_at: now,
    };
    await saveState(env, state);

    await answerCallback(env, cb.id, '✅ درخواست عضویت ارسال شد');
    if (messageId) {
      await editMessageText(
        env,
        chatId,
        messageId,
        '✅ درخواست عضویت شما برای ادمین ارسال شد.\n\n⏳ لطفاً منتظر تایید ادمین بمانید؛ به محض تایید همینجا به شما اطلاع داده می‌شود.',
        null
      );
    }

    if (env.ADMIN_CHAT_ID) {
      const alertText =
        '👤 درخواست عضویت جدید!\n\n' +
        'نام: ' + userInfo.name + '\n' +
        'یوزرنیم: ' + (userInfo.username || 'ندارد') + '\n' +
        'آیدی عددی: ' + uid;
      await sendMessage(env, env.ADMIN_CHAT_ID, alertText, {
        inline_keyboard: [
          [
            { text: '✅ تایید عضویت', callback_data: 'join:approve:' + uid },
            { text: '❌ رد درخواست', callback_data: 'join:reject:' + uid },
          ],
        ],
      });
    }
    return;
  }

  if (data.startsWith('join:approve:') || data.startsWith('mem:approve:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const isPanel = data.startsWith('mem:approve:');
    const parts = data.split(':');
    const targetId = String(parts[2] || '').trim();
    const page = isPanel ? (parseInt(parts[3], 10) || 1) : 1;
    if (!targetId) {
      await answerCallback(env, cb.id, 'شناسه نامعتبر است.', true);
      return;
    }

    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const req = state.join_requests[targetId];
    const alreadyApproved = Boolean(state.approved_users[targetId]);
    const now = Math.floor(Date.now() / 1000);

    if (alreadyApproved && !req) {
      if (isPanel && messageId) {
        const view = buildMembersPage(state, 'pending', page, env.ADMIN_CHAT_ID);
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      } else if (messageId && cb.message && cb.message.text) {
        await editMessageText(env, chatId, messageId, cb.message.text + '\n\n✅ قبلاً تایید شده بود.', null);
      }
      await answerCallback(env, cb.id, 'این کاربر قبلاً تایید شده است.');
      return;
    }

    state.approved_users[targetId] = {
      id: targetId,
      name: (req && req.name) || (alreadyApproved ? state.approved_users[targetId].name : 'کاربر'),
      username: (req && req.username) || (alreadyApproved ? state.approved_users[targetId].username : ''),
      approved_at: now,
    };
    delete state.join_requests[targetId];
    const subs = (state.subscribers || []).map(String);
    if (!subs.includes(targetId)) {
      subs.push(targetId);
      state.subscribers = subs;
    }
    await saveState(env, state);

    await sendMessage(
      env,
      targetId,
      '🎉 درخواست عضویت شما توسط ادمین تایید شد!\n\n🏠 به ربات خوش آمدید. از منوی پایین می‌تونید از امکانات ربات استفاده کنید:',
      mainMenuKeyboard(false)
    );

    if (isPanel && messageId) {
      const view = buildMembersPage(state, 'pending', page, env.ADMIN_CHAT_ID);
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    } else if (messageId && cb.message && cb.message.text) {
      await editMessageText(
        env,
        chatId,
        messageId,
        cb.message.text + '\n\n✅ تایید شد و دسترسی کاربر فعال گردید.',
        null
      );
    }
    await answerCallback(env, cb.id, '✅ عضویت کاربر تایید شد');
    return;
  }

  if (data.startsWith('join:reject:') || data.startsWith('mem:reject:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const isPanel = data.startsWith('mem:reject:');
    const parts = data.split(':');
    const targetId = String(parts[2] || '').trim();
    const page = isPanel ? (parseInt(parts[3], 10) || 1) : 1;

    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const hadReq = Boolean(state.join_requests[targetId]);
    if (hadReq) {
      delete state.join_requests[targetId];
      await saveState(env, state);
      await sendMessage(env, targetId, '❌ درخواست عضویت شما توسط ادمین تایید نشد.');
    }

    if (isPanel && messageId) {
      const view = buildMembersPage(state, 'pending', page, env.ADMIN_CHAT_ID);
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    } else if (messageId && cb.message && cb.message.text) {
      await editMessageText(
        env,
        chatId,
        messageId,
        cb.message.text + '\n\n❌ درخواست رد شد.',
        null
      );
    }
    await answerCallback(env, cb.id, hadReq ? '❌ درخواست رد شد' : 'این درخواست قبلاً بررسی شده است.');
    return;
  }

  if (data.startsWith('mem:tab:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const tab = parts[2] === 'pending' ? 'pending' : 'approved';
    const page = parseInt(parts[3], 10) || 1;
    const state = await loadState(env);
    if (ensureAccessState(state, env.ADMIN_CHAT_ID)) {
      await saveState(env, state);
    }
    const view = buildMembersPage(state, tab, page, env.ADMIN_CHAT_ID);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('mem:kickask:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetId = String(parts[2] || '').trim();
    const page = parseInt(parts[3], 10) || 1;
    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const target = state.approved_users[targetId];

    if (!target) {
      if (messageId) {
        const view = buildMembersPage(state, 'approved', page, env.ADMIN_CHAT_ID);
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, 'این کاربر دیگر در لیست اعضا نیست.');
      return;
    }

    const who = escapeHtml(target.name || 'کاربر') +
      (target.username ? ' (' + escapeHtml(target.username) + ')' : '');
    const confirmText =
      '⚠️ <b>تایید لغو دسترسی عضو</b>\n\n' +
      'آیا مطمئنی می‌خوای دسترسی <b>' + who + '</b> (🆔 <code>' + escapeHtml(targetId) + '</code>) را لغو کنی؟\n\n' +
      'این کاربر دیگر نمی‌تواند از ربات استفاده کند و از لیست دریافت اعلان چپترها هم حذف می‌شود.';
    const confirmMarkup = {
      inline_keyboard: [
        [
          { text: '✅ بله، دسترسی لغو شود', callback_data: 'mem:kick:' + targetId + ':' + page },
          { text: '❌ انصراف', callback_data: 'mem:tab:approved:' + page },
        ],
      ],
    };
    if (messageId) {
      await editMessageText(env, chatId, messageId, confirmText, confirmMarkup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('mem:kick:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetId = String(parts[2] || '').trim();
    const page = parseInt(parts[3], 10) || 1;
    if (!targetId || targetId === String(env.ADMIN_CHAT_ID)) {
      await answerCallback(env, cb.id, 'امکان حذف ادمین وجود ندارد.', true);
      return;
    }

    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    delete state.approved_users[targetId];
    delete state.join_requests[targetId];
    state.subscribers = (state.subscribers || []).map(String).filter(function (x) {
      return x !== targetId;
    });
    await saveState(env, state);

    await sendMessage(
      env,
      targetId,
      '🚫 دسترسی شما به این ربات توسط ادمین لغو شد.',
      { remove_keyboard: true }
    );

    if (messageId) {
      const view = buildMembersPage(state, 'approved', page, env.ADMIN_CHAT_ID);
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id, '🚫 دسترسی کاربر لغو شد');
    return;
  }

  if (!isAdmin) {
    const uid = fromId || chatId;
    const accessState = await loadState(env);
    let stateDirty = ensureAccessState(accessState, env.ADMIN_CHAT_ID);
    if (!isUserApproved(accessState, uid, env.ADMIN_CHAT_ID)) {
      if (stateDirty) await saveState(env, accessState);
      const isPending = Boolean(accessState.join_requests && accessState.join_requests[uid]);
      await answerCallback(
        env,
        cb.id,
        isPending
          ? '⏳ درخواست عضویت شما در انتظار تایید ادمین است.'
          : '🔒 این ربات خصوصی است. ابتدا /start بزنید و درخواست عضویت بدهید.',
        true
      );
      return;
    }
    if (syncApprovedUserProfile(accessState, uid, cb.from)) {
      stateDirty = true;
    }
    if (stateDirty) await saveState(env, accessState);
  }

  if (data.startsWith('cachep:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const page = parseInt(data.slice(7), 10) || 1;
    const downloads = await loadDownloads(env);
    const view = buildCachePage(downloads, page);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('cache:del:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetHash = parts[2] || '';
    const page = parseInt(parts[3], 10) || 1;
    const downloads = await loadDownloads(env);
    const groups = buildCacheGroups(downloads);
    const target = groups.find(function (g) { return g.hash === targetHash; });

    let removed = 0;
    if (target) {
      target.keys.forEach(function (k) {
        if (Object.prototype.hasOwnProperty.call(downloads, k)) {
          delete downloads[k];
          removed += 1;
        }
      });
      await saveDownloads(env, downloads);
    }

    const view = buildCachePage(downloads, page);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(
      env,
      cb.id,
      removed > 1
        ? ('🗑 از کش حذف شد (' + removed + ' نسخه)')
        : (removed === 1 ? '🗑 از کش حذف شد' : 'این مورد قبلاً حذف شده است.')
    );
    return;
  }

  if (data.startsWith('cache:clearask:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const page = parseInt(data.slice(15), 10) || 1;
    const downloads = await loadDownloads(env);
    const totalRawKeys = Object.keys(downloads || {}).filter(function (k) {
      return !k.startsWith('_');
    }).length;

    if (totalRawKeys === 0) {
      if (messageId) {
        await editMessageText(env, chatId, messageId, '🗑 کش دانلودها هم‌اکنون خالی است.', null);
      }
      await answerCallback(env, cb.id, 'کش خالی است');
      return;
    }

    const confirmText =
      '⚠️ <b>تایید پاک کردن کل کش</b>\n\n' +
      'آیا مطمئنی می‌خوای تمام <b>' + totalRawKeys + '</b> فایل ذخیره‌شده در کش (شامل فایل‌های دانلودی، چسبیده و آپلود دستی) را برای همیشه پاک کنی؟\n\n' +
      '(صف درخواست‌های کاربران و تنظیمات ربات دست‌نخورده می‌ماند.)';
    const confirmMarkup = {
      inline_keyboard: [
        [
          { text: '✅ بله، همه را پاک کن', callback_data: 'cache:clearconfirm' },
          { text: '❌ انصراف', callback_data: 'cachep:' + page },
        ],
      ],
    };
    if (messageId) {
      await editMessageText(env, chatId, messageId, confirmText, confirmMarkup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'cache:clearconfirm') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    let removed = 0;
    Object.keys(downloads).forEach(function (k) {
      if (!k.startsWith('_')) {
        delete downloads[k];
        removed += 1;
      }
    });
    await saveDownloads(env, downloads);
    if (messageId) {
      await editMessageText(
        env,
        chatId,
        messageId,
        '✅ کل کش دانلودها (' + removed + ' مورد) با موفقیت پاک شد.',
        null
      );
    }
    await answerCallback(env, cb.id, '✅ کل کش پاک شد');
    return;
  }


  if (data === 'ext:cancel') {
    await runSerialExtract(chatId, async function () {
      const downloads = await loadDownloads(env);
      if (downloads._extract && downloads._extract[chatId]) {
        delete downloads._extract[chatId];
        await saveDownloads(env, downloads);
      }
    });
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data === 'ext:clear') {
    await runSerialExtract(chatId, async function () {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const extMap = (downloads._extract && typeof downloads._extract === 'object') ? downloads._extract : {};
      extMap[chatId] = { files: [], status_msg_id: messageId || null, updated_at: now };
      downloads._extract = extMap;
      await saveDownloads(env, downloads);
    });
    if (messageId) {
      await editMessageText(env, chatId, messageId, extractStatusText([], false), extractStatusMarkup(0));
    }
    await answerCallback(env, cb.id, 'لیست فایل‌ها پاک شد');
    return;
  }

  if (data === 'ext:go') {
    if (ADMIN_ONLY_DOWNLOAD && !isAdmin) {
      await answerCallback(env, cb.id, 'این قابلیت فعلاً فقط برای مدیر فعال است.', true);
      return;
    }

    await runSerialExtract(chatId, async function () {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const session = downloads._extract && downloads._extract[chatId];
      const files = (session && Array.isArray(session.files)) ? session.files : [];

      if (!session || files.length < 1) {
        await answerCallback(env, cb.id, '❌ حداقل ۱ فایل PDF یا CBZ بفرست.', true);
        return;
      }

      const cooldowns = (downloads._cooldowns && typeof downloads._cooldowns === 'object') ? downloads._cooldowns : {};
      if (!isAdmin) {
        const waitLeft = USER_COOLDOWN_SEC - (now - (cooldowns[fromId] || 0));
        if (waitLeft > 0) {
          await answerCallback(env, cb.id, '⏳ لطفاً ' + waitLeft + ' ثانیه صبر کن و دوباره امتحان کن.', true);
          return;
        }
      }

      let activeCount = 0;
      for (const [k, v] of Object.entries(downloads)) {
        if (!k.startsWith('_') && v && v.status === 'pending' && (now - (v.updated_at || 0)) < 300) {
          activeCount++;
        }
      }
      if (!isAdmin && activeCount >= MAX_CONCURRENT_DOWNLOADS) {
        await answerCallback(env, cb.id, '⏳ ربات الان شلوغه. ۱ دقیقه دیگه دوباره امتحان کن.', true);
        return;
      }

      const jobId = makeRequestId();
      const jobs = (downloads._extract_jobs && typeof downloads._extract_jobs === 'object') ? downloads._extract_jobs : {};
      for (const [jk, jv] of Object.entries(jobs)) {
        if (!jv || (now - (jv.updated_at || 0)) > 3600) delete jobs[jk];
      }
      const picked = files.slice(0, MAX_EXTRACT_FILES).map(function (f) {
        return { file_id: f.file_id, file_name: f.file_name || 'file' };
      });
      jobs[jobId] = { files: picked, updated_at: now };
      downloads._extract_jobs = jobs;
      delete downloads._extract[chatId];
      cooldowns[fromId] = now;
      downloads._cooldowns = cooldowns;
      await saveDownloads(env, downloads);

      await answerCallback(env, cb.id, '📂 شروع استخراج فایل‌ها...');
      await deleteMessage(env, chatId, messageId);
      const statusMsg = await sendMessage(
        env,
        chatId,
        '📂 در حال استخراج تصاویر ' + picked.length + ' فایل...\nهر فایل به محض آماده شدن با اسم اصلی خودش ارسال می‌شه.'
      );

      const res = await triggerDownloadWorkflow(env, {
        url: 'tgextract:' + jobId,
        chatId: chatId,
        seriesTitle: 'Extract',
        chapterLabel: '',
        cacheKey: '__nocache__',
        stitchWidth: '',
        cleanupMsgIds: statusMsg && statusMsg.message_id ? String(statusMsg.message_id) : '',
      });

      if (!res.ok) {
        delete downloads._extract_jobs[jobId];
        await saveDownloads(env, downloads);
        await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
        await sendMessage(env, chatId, '❌ خطا در شروع استخراج فایل‌ها (کد ' + res.status + ')');
      }
    });
    return;
  }

  if (data === 'gal:cancel') {
    await runSerialGallery(chatId, async function () {
      const downloads = await loadDownloads(env);
      if (downloads._gallery && downloads._gallery[chatId]) {
        delete downloads._gallery[chatId];
        await saveDownloads(env, downloads);
      }
    });
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data === 'gal:clear') {
    await runSerialGallery(chatId, async function () {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const galMap = (downloads._gallery && typeof downloads._gallery === 'object') ? downloads._gallery : {};
      galMap[chatId] = { files: [], status_msg_id: messageId || null, updated_at: now };
      downloads._gallery = galMap;
      await saveDownloads(env, downloads);
    });
    if (messageId) {
      await editMessageText(env, chatId, messageId, galleryStatusText(0, false), galleryStatusMarkup(0));
    }
    await answerCallback(env, cb.id, 'لیست تصاویر پاک شد');
    return;
  }

  if (data === 'gal:go') {
    if (ADMIN_ONLY_DOWNLOAD && !isAdmin) {
      await answerCallback(env, cb.id, 'این قابلیت فعلاً فقط برای مدیر فعال است.', true);
      return;
    }

    await runSerialGallery(chatId, async function () {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const session = downloads._gallery && downloads._gallery[chatId];
      const files = (session && Array.isArray(session.files)) ? session.files : [];

      if (!session || files.length < 2) {
        await answerCallback(env, cb.id, '❌ حداقل ۲ تصویر ارسال کن تا به هم چسبانده شوند.', true);
        return;
      }

      const cooldowns = (downloads._cooldowns && typeof downloads._cooldowns === 'object') ? downloads._cooldowns : {};
      if (!isAdmin) {
        const waitLeft = USER_COOLDOWN_SEC - (now - (cooldowns[fromId] || 0));
        if (waitLeft > 0) {
          await answerCallback(env, cb.id, '⏳ لطفاً ' + waitLeft + ' ثانیه صبر کن و دوباره امتحان کن.', true);
          return;
        }
      }

      let activeCount = 0;
      for (const [k, v] of Object.entries(downloads)) {
        if (!k.startsWith('_') && v && v.status === 'pending' && (now - (v.updated_at || 0)) < 300) {
          activeCount++;
        }
      }
      if (!isAdmin && activeCount >= MAX_CONCURRENT_DOWNLOADS) {
        await answerCallback(env, cb.id, '⏳ ربات الان شلوغه. ۱ دقیقه دیگه دوباره امتحان کن.', true);
        return;
      }

      const jobId = makeRequestId();
      const jobs = (downloads._gallery_jobs && typeof downloads._gallery_jobs === 'object') ? downloads._gallery_jobs : {};
      for (const [jk, jv] of Object.entries(jobs)) {
        if (!jv || (now - (jv.updated_at || 0)) > 3600) delete jobs[jk];
      }
      jobs[jobId] = {
        file_ids: files.slice(0, MAX_GALLERY_IMAGES).map(function (f) { return f.file_id; }),
        updated_at: now,
      };
      downloads._gallery_jobs = jobs;
      delete downloads._gallery[chatId];
      cooldowns[fromId] = now;
      downloads._cooldowns = cooldowns;
      await saveDownloads(env, downloads);

      await answerCallback(env, cb.id, '✂️ در حال چسباندن تصاویر...');
      await deleteMessage(env, chatId, messageId);
      const statusMsg = await sendMessage(
        env,
        chatId,
        '✂️ در حال چسباندن ' + jobs[jobId].file_ids.length + ' تصویر به یک فایل JPG با بالاترین کیفیت...\nحدود ۱۵ تا ۴۰ ثانیه صبر کن.'
      );

      const res = await triggerDownloadWorkflow(env, {
        url: 'tggallery:' + jobId,
        chatId: chatId,
        seriesTitle: 'Stitched_Image',
        chapterLabel: '',
        cacheKey: '__nocache__',
        stitchWidth: 'single',
        cleanupMsgIds: statusMsg && statusMsg.message_id ? String(statusMsg.message_id) : '',
      });

      if (!res.ok) {
        delete downloads._gallery_jobs[jobId];
        await saveDownloads(env, downloads);
        await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
        await sendMessage(env, chatId, '❌ خطا در شروع چسباندن تصاویر (کد ' + res.status + ')');
      }
    });
    return;
  }

  if (data.startsWith('reqp:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const page = parseInt(data.slice(5), 10) || 1;
    const downloads = await loadDownloads(env);
    const view = buildRequestsPage(downloads._requests || [], page);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'req:clearall') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    downloads._requests = [];
    if (downloads._req_fulfill && downloads._req_fulfill[chatId]) {
      delete downloads._req_fulfill[chatId];
    }
    await saveDownloads(env, downloads);
    if (messageId) {
      await editMessageText(env, chatId, messageId, '📬 همه درخواست‌های آپلود پاک شدند.', null);
    }
    await answerCallback(env, cb.id, 'لیست پاک شد');
    return;
  }

  if (data.startsWith('req:del:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const reqId = parts[2] || '';
    const page = parseInt(parts[3], 10) || 1;
    const downloads = await loadDownloads(env);
    const list = Array.isArray(downloads._requests) ? downloads._requests : [];
    downloads._requests = list.filter(function (r) { return r && r.id !== reqId; });
    await saveDownloads(env, downloads);
    const view = buildRequestsPage(downloads._requests, page);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id, '🗑 از لیست حذف شد');
    return;
  }

  if (data === 'req:fulfill_cancel') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    if (downloads._req_fulfill && downloads._req_fulfill[chatId]) {
      delete downloads._req_fulfill[chatId];
      await saveDownloads(env, downloads);
    }
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data.startsWith('req:fulfill:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const reqId = data.slice(12);
    const downloads = await loadDownloads(env);
    const list = Array.isArray(downloads._requests) ? downloads._requests : [];
    const target = list.find(function (r) { return r && r.id === reqId; });
    if (!target) {
      await answerCallback(env, cb.id, 'این درخواست قبلاً انجام یا حذف شده است.', true);
      return;
    }

    const now = Math.floor(Date.now() / 1000);
    const who = (target.user_name || 'کاربر') +
      (target.username ? ' (' + target.username + ')' : ' (ID: ' + (target.user_id || '-') + ')');
    const isFromAlert = Boolean(cb.message && cb.message.text && cb.message.text.startsWith('📬 درخواست آپلود جدید!'));

    await answerCallback(env, cb.id, 'فایل چپتر رو بفرست');
    const promptMsg = await sendMessage(
      env,
      chatId,
      '📤 در انتظار ارسال چپتر\n\n' +
      '📚 کار: ' + target.title + '\n' +
      '📖 چپتر: ' + target.chapter + '\n' +
      '👤 کاربر: ' + who + '\n\n' +
      'فایل این چپتر رو همینجا بفرست یا فوروارد کن تا برای کاربر ارسال و در کش ذخیره بشه.\n(برای لغو: /cancel)',
      REQ_FULFILL_CANCEL_MARKUP
    );

    const fulfillMap = (downloads._req_fulfill && typeof downloads._req_fulfill === 'object') ? downloads._req_fulfill : {};
    fulfillMap[chatId] = {
      req_id: target.id,
      title: target.title,
      chapter: target.chapter,
      url: target.url || '',
      user_id: String(target.user_id || ''),
      user_name: target.user_name || 'کاربر',
      username: target.username || '',
      cache_key: target.cache_key || makeManualCacheKey(target.title, target.chapter),
      prompt_msg_id: promptMsg && promptMsg.message_id ? promptMsg.message_id : null,
      alert_msg_id: isFromAlert ? messageId : null,
      alert_text: isFromAlert ? cb.message.text : null,
      updated_at: now,
    };
    downloads._req_fulfill = fulfillMap;
    await saveDownloads(env, downloads);
    return;
  }

  if (data.startsWith('req:done:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const reqId = data.slice(9);
    const downloads = await loadDownloads(env);
    const list = Array.isArray(downloads._requests) ? downloads._requests : [];
    const target = list.find(function (r) { return r && r.id === reqId; });
    downloads._requests = list.filter(function (r) { return r && r.id !== reqId; });
    await saveDownloads(env, downloads);
    if (messageId && cb.message && cb.message.text) {
      const linkUrl = (target && target.url) || extractButtonUrl(cb.message);
      const keepMarkup = (linkUrl && String(linkUrl).startsWith('http'))
        ? { inline_keyboard: [[{ text: '📖 مشاهده لینک', url: linkUrl }]] }
        : null;
      await editMessageText(
        env,
        chatId,
        messageId,
        cb.message.text + '\n\n✅ انجام شد و از لیست درخواست‌ها حذف شد.',
        keepMarkup
      );
    }
    await answerCallback(env, cb.id, '✅ انجام شد');
    return;
  }

  if (data === 'req:start') {
    const url = extractButtonUrl(cb.message);
    const meta = extractChapterMeta(cb.message);
    const title = meta.seriesTitle || 'این کار';
    const defCh = meta.chapterLabel || '';
    const userInfo = formatUserDisplay(cb.from);
    const now = Math.floor(Date.now() / 1000);

    const downloads = await loadDownloads(env);
    const drafts = (downloads._req_draft && typeof downloads._req_draft === 'object') ? downloads._req_draft : {};
    drafts[chatId] = {
      url: url || '',
      title: title,
      default_chapter: defCh,
      chapter: '',
      step: 'chapter',
      user_id: fromId,
      user_name: userInfo.name,
      username: userInfo.username,
      updated_at: now,
    };
    downloads._req_draft = drafts;
    if (downloads._search && downloads._search[chatId]) delete downloads._search[chatId];
    if (downloads._worksearch && downloads._worksearch[chatId]) delete downloads._worksearch[chatId];
    if (downloads._gallery && downloads._gallery[chatId]) delete downloads._gallery[chatId];
    if (downloads._extract && downloads._extract[chatId]) delete downloads._extract[chatId];
    await saveDownloads(env, downloads);

    await answerCallback(env, cb.id, 'چپتر مورد نظر رو مشخص کن');
    const promptText =
      '📩 درخواست آپلود برای «' + title + '»\n\n' +
      'چپتر مورد نظرت رو بنویس و بفرست (مثلاً 98 یا 14-16)' +
      (defCh ? '\nیا اگر همین چپتر فعلی رو می‌خوای روی دکمه زیر بزن:' : ':') +
      '\n\nبرای لغو: /cancel';
    await sendMessage(env, chatId, promptText, reqPromptMarkup(defCh));
    return;
  }

  if (data === 'req:usecur') {
    const downloads = await loadDownloads(env);
    const draft = downloads._req_draft && downloads._req_draft[chatId];
    const now = Math.floor(Date.now() / 1000);
    if (!draft || !draft.default_chapter || (now - (draft.updated_at || 0)) > 600) {
      await answerCallback(env, cb.id, 'زمان این درخواست تمام شده. دوباره دکمه درخواست آپلود رو بزن.', true);
      return;
    }
    draft.chapter = draft.default_chapter;
    draft.step = 'confirm';
    draft.updated_at = now;
    await saveDownloads(env, downloads);

    await answerCallback(env, cb.id);
    const confirmText =
      '📋 تایید درخواست آپلود\n\n' +
      '📚 کار: ' + draft.title + '\n' +
      '📖 چپتر: ' + draft.chapter + '\n\n' +
      'آیا این درخواست برای ادمین ارسال شود؟';
    if (messageId) {
      await editMessageText(env, chatId, messageId, confirmText, REQ_CONFIRM_MARKUP);
    } else {
      await sendMessage(env, chatId, confirmText, REQ_CONFIRM_MARKUP);
    }
    return;
  }

  if (data === 'req:edit') {
    const downloads = await loadDownloads(env);
    const draft = downloads._req_draft && downloads._req_draft[chatId];
    const now = Math.floor(Date.now() / 1000);
    if (!draft || (now - (draft.updated_at || 0)) > 600) {
      await answerCallback(env, cb.id, 'زمان این درخواست تمام شده. دوباره امتحان کن.', true);
      return;
    }
    draft.step = 'chapter';
    draft.updated_at = now;
    await saveDownloads(env, downloads);

    await answerCallback(env, cb.id, 'چپتر جدید رو بفرست');
    const promptText =
      '📩 درخواست آپلود برای «' + draft.title + '»\n\n' +
      'چپتر مورد نظرت رو بنویس و بفرست (مثلاً 98 یا 14-16):\n\nبرای لغو: /cancel';
    if (messageId) {
      await editMessageText(env, chatId, messageId, promptText, reqPromptMarkup(draft.default_chapter));
    } else {
      await sendMessage(env, chatId, promptText, reqPromptMarkup(draft.default_chapter));
    }
    return;
  }

  if (data === 'req:cancel') {
    const downloads = await loadDownloads(env);
    if (downloads._req_draft && downloads._req_draft[chatId]) {
      delete downloads._req_draft[chatId];
      await saveDownloads(env, downloads);
    }
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data === 'req:confirm') {
    const downloads = await loadDownloads(env);
    const draft = downloads._req_draft && downloads._req_draft[chatId];
    const now = Math.floor(Date.now() / 1000);
    if (!draft || !draft.chapter || (now - (draft.updated_at || 0)) > 600) {
      await answerCallback(env, cb.id, 'زمان این درخواست تمام شده. دوباره درخواست آپلود رو بزن.', true);
      return;
    }

    const displayChap = formatChapterLabel(draft.chapter);
    const manualKey = makeManualCacheKey(draft.title, draft.chapter);
    const cached = downloads[manualKey];

    if (cached && cached.status === 'done' && Array.isArray(cached.file_ids) && cached.file_ids.length > 0) {
      delete downloads._req_draft[chatId];
      await saveDownloads(env, downloads);

      await answerCallback(env, cb.id, '📤 این چپتر آماده است! در حال ارسال...');
      const readyText =
        '✅ این چپتر از قبل آماده بود و همین الان برایتان ارسال شد.\n\n' +
        '📚 کار: ' + draft.title + '\n' +
        '📖 چپتر: ' + displayChap;
      if (messageId) {
        await editMessageText(env, chatId, messageId, readyText, null);
      } else {
        await sendMessage(env, chatId, readyText);
      }

      const total = cached.file_ids.length;
      for (let i = 0; i < total; i++) {
        const partNote = total > 1 ? ' (پارت ' + (i + 1) + ' از ' + total + ')' : '';
        const cap = '📥 ' + draft.title + '\n' + displayChap + partNote;
        await sendDocumentById(env, chatId, cached.file_ids[i], cap, null);
      }
      return;
    }

    const userInfo = formatUserDisplay(cb.from);
    const reqItem = {
      id: makeRequestId(),
      title: draft.title || 'نامشخص',
      chapter: displayChap,
      url: draft.url || '',
      cache_key: manualKey,
      user_id: fromId,
      user_name: userInfo.name,
      username: userInfo.username,
      created_at: now,
    };

    const list = Array.isArray(downloads._requests) ? downloads._requests : [];
    list.push(reqItem);
    downloads._requests = list.slice(-MAX_STORED_REQUESTS);
    delete downloads._req_draft[chatId];
    await saveDownloads(env, downloads);

    await answerCallback(env, cb.id, '✅ ارسال شد');
    const doneText =
      '✅ درخواست آپلود شما با موفقیت ثبت و برای ادمین ارسال شد.\n\n' +
      '📚 کار: ' + reqItem.title + '\n' +
      '📖 چپتر: ' + reqItem.chapter + '\n\n' +
      '⏳ چپتر شما توسط ادمین آماده و همینجا برایتان ارسال می‌شود.';
    if (messageId) {
      await editMessageText(env, chatId, messageId, doneText, null);
    } else {
      await sendMessage(env, chatId, doneText);
    }

    if (env.ADMIN_CHAT_ID) {
      const who = reqItem.user_name +
        (reqItem.username ? ' (' + reqItem.username + ')' : ' (ID: ' + reqItem.user_id + ')');
      const alertText =
        '📬 درخواست آپلود جدید!\n\n' +
        '📚 کار: ' + reqItem.title + '\n' +
        '📖 چپتر: ' + reqItem.chapter + '\n' +
        '👤 کاربر: ' + who;
      const alertRows = [];
      if (reqItem.url && reqItem.url.startsWith('http')) {
        alertRows.push([{ text: '📖 مشاهده لینک', url: reqItem.url }]);
      }
      alertRows.push([{ text: '📤 انجام دادن درخواست', callback_data: 'req:fulfill:' + reqItem.id }]);
      await sendMessage(env, env.ADMIN_CHAT_ID, alertText, { inline_keyboard: alertRows });
    }
    return;
  }

  if (data.startsWith('chp:')) {
    const page = parseInt(data.slice(4), 10) || 1;
    const [state, botUsername] = await Promise.all([loadState(env), getBotUsername(env)]);
    const view = buildChaptersPage(state.series || {}, page, botUsername);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('swp:')) {
    const page = parseInt(data.slice(4), 10) || 1;
    const state = await loadState(env);
    const view = buildSearchWorkPage(state.series || {}, page);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('remp:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const page = parseInt(data.slice(5), 10) || 1;
    const state = await loadState(env);
    const view = buildRemovePage(state.series || {}, page);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('postp:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const page = parseInt(data.slice(6), 10) || 1;
    const state = await loadState(env);
    const view = buildPosterPage(state.series || {}, page);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('wk:')) {
    const subKey = data.slice(3);
    const state = await loadState(env);
    const seriesMap = state.series || {};
    let item = seriesMap[subKey];
    if (!item) {
      const foundKey = Object.keys(seriesMap).find(function (k) { return k.startsWith(subKey); });
      if (foundKey) item = seriesMap[foundKey];
    }
    if (!item) {
      await answerCallback(env, cb.id, 'این کار پیدا نشد.', true);
      return;
    }
    await answerCallback(env, cb.id);
    await sendSeriesCard(env, chatId, item);
    return;
  }

  if (data === 'fstitch:cancel') {
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data === 'fstitch:backw') {
    if (messageId) {
      await editMessageText(
        env,
        chatId,
        messageId,
        '📦 فایل زیپ دریافت شد.\n\n۱️⃣ ابتدا عرض خروجی را انتخاب کن:',
        FSTITCH_WIDTH_MARKUP
      );
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('fstitch:w:')) {
    const width = data.split(':')[2] || '0';
    const wLabel = width === '0' ? 'عرض اصلی (پیشنهادی)' : (width + 'px');
    if (messageId) {
      await editMessageText(
        env,
        chatId,
        messageId,
        '📦 عرض انتخاب‌شده: ' + wLabel + '\n\n۲️⃣ حالا طول (ارتفاع هر صفحه) را انتخاب کن:',
        fstitchHeightMarkup(width)
      );
    }
    await answerCallback(env, cb.id, 'حالا طول صفحه رو انتخاب کن');
    return;
  }

  if (data.startsWith('fstitch:go:')) {
    if (ADMIN_ONLY_DOWNLOAD && !isAdmin) {
      await answerCallback(env, cb.id, 'این قابلیت فعلاً فقط برای مدیر فعال است.', true);
      return;
    }

    const origDoc = cb.message && cb.message.reply_to_message && cb.message.reply_to_message.document;
    if (!origDoc || !origDoc.file_id) {
      await answerCallback(env, cb.id, 'فایل زیپ پیدا نشد. دوباره فوروارد کن.', true);
      return;
    }

    if (!isAdmin) {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const cooldowns = (downloads._cooldowns && typeof downloads._cooldowns === 'object') ? downloads._cooldowns : {};
      const waitLeft = USER_COOLDOWN_SEC - (now - (cooldowns[fromId] || 0));
      if (waitLeft > 0) {
        await answerCallback(env, cb.id, '⏳ لطفاً ' + waitLeft + ' ثانیه صبر کن و دوباره امتحان کن.', true);
        return;
      }
      cooldowns[fromId] = now;
      downloads._cooldowns = cooldowns;
      await saveDownloads(env, downloads);
    }

    const parts = data.split(':');
    const width = parts[2] || '0';
    const height = parts[3] || '10000';
    const wLabel = width === '0' ? 'عرض اصلی' : (width + 'px');
    const baseName = String(origDoc.file_name || 'Stitched').replace(/\.zip$/i, '').replace(/_/g, ' ').trim();

    await answerCallback(env, cb.id, '✂️ درخواست چسباندن ثبت شد');
    await deleteMessage(env, chatId, messageId);
    const statusMsg = await sendMessage(
      env,
      chatId,
      '✂️ در حال چسباندن فایل زیپ (عرض ' + wLabel + ' • طول ' + height + 'px)...\nحدود ۲۰ تا ۴۰ ثانیه صبر کن.'
    );

    const res = await triggerDownloadWorkflow(env, {
      url: 'tgfile:' + origDoc.file_id,
      chatId: chatId,
      seriesTitle: baseName,
      chapterLabel: '',
      cacheKey: '__nocache__',
      stitchWidth: width + 'x' + height,
      cleanupMsgIds: statusMsg && statusMsg.message_id ? String(statusMsg.message_id) : '',
    });

    if (!res.ok) {
      await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
      await sendMessage(env, chatId, '❌ خطا در شروع چسباندن (کد ' + res.status + ')');
    }
    return;
  }

  if (data === 'batch:stmenu') {
    if (messageId) {
      await editMessageReplyMarkup(env, chatId, messageId, BATCH_WIDTH_MARKUP);
    }
    await answerCallback(env, cb.id, 'عرض خروجی رو انتخاب کن');
    return;
  }

  if (data === 'batch:back') {
    const downloads = await loadDownloads(env);
    const batch = downloads._batch && downloads._batch[chatId];
    if (messageId && batch) {
      await editMessageReplyMarkup(env, chatId, messageId, batchChoiceMarkup(batch.start, batch.end));
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'batch:cancel') {
    const downloads = await loadDownloads(env);
    if (downloads._batch && downloads._batch[chatId]) {
      delete downloads._batch[chatId];
      await saveDownloads(env, downloads);
    }
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data === 'batch:raw') {
    await startBatchDownload(cb, env, chatId, fromId, messageId, isAdmin, '');
    return;
  }

  if (data.startsWith('batch:w:')) {
    const width = data.split(':')[2] || '0';
    await startBatchDownload(cb, env, chatId, fromId, messageId, isAdmin, width);
    return;
  }

  if (data === 'stitch:menu') {
    if (messageId) {
      await editMessageReplyMarkup(env, chatId, messageId, STITCH_WIDTH_MARKUP);
    }
    await answerCallback(env, cb.id, 'عرض خروجی رو انتخاب کن');
    return;
  }

  if (data === 'stitch:back') {
    if (messageId) {
      await editMessageReplyMarkup(env, chatId, messageId, STITCH_BUTTON_MARKUP);
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('stitch:w:')) {
    if (ADMIN_ONLY_DOWNLOAD && !isAdmin) {
      await answerCallback(env, cb.id, 'این قابلیت فعلاً فقط برای مدیر فعال است.', true);
      return;
    }

    const width = data.split(':')[2] || '0';
    const docId = cb.message && cb.message.document && cb.message.document.file_id;
    if (!docId) {
      await answerCallback(env, cb.id, 'فایل زیپ پیدا نشد.', true);
      return;
    }

    if (messageId) {
      await editMessageReplyMarkup(env, chatId, messageId, STITCH_BUTTON_MARKUP);
    }

    const downloads = await loadDownloads(env);
    let srcKey = null;
    let srcEntry = null;
    for (const [k, v] of Object.entries(downloads)) {
      if (!k.startsWith('_') && !k.includes('::stitch:') && v && Array.isArray(v.file_ids) && v.file_ids.includes(docId)) {
        srcKey = k;
        srcEntry = v;
        break;
      }
    }

    const docUniqueId = (cb.message && cb.message.document && cb.message.document.file_unique_id) || docId;
    if (!srcKey || !srcEntry) {
      const capLine = ((cb.message && cb.message.caption) || '').split('\n')[0].replace(/^📥\s*/, '').trim();
      const fileName = ((cb.message && cb.message.document && cb.message.document.file_name) || 'Manga').replace(/\.zip$/i, '').replace(/_/g, ' ');
      srcKey = 'tgfile:' + docUniqueId;
      srcEntry = {
        url: 'tgfile:' + docId,
        title: capLine || fileName,
      };
    }

    const stitchKey = srcKey + '::stitch:' + width;
    const entry = downloads[stitchKey];
    const now = Math.floor(Date.now() / 1000);

    if (entry && entry.status === 'done' && Array.isArray(entry.file_ids) && entry.file_ids.length > 0) {
      await answerCallback(env, cb.id, '📤 در حال ارسال نسخه چسبیده...');
      const total = entry.file_ids.length;
      for (let i = 0; i < total; i++) {
        const partNote = total > 1 ? ' (پارت ' + (i + 1) + ' از ' + total + ')' : '';
        const cap = entry.title
          ? '✂️ ' + entry.title + partNote + (entry.pages ? '\n🖼 ' + entry.pages + ' صفحه متوازن' : '')
          : '';
        await sendDocumentById(env, chatId, entry.file_ids[i], cap);
      }
      await deleteMessage(env, chatId, messageId);
      return;
    }

    if (entry && entry.status === 'pending' && (now - (entry.updated_at || 0)) < 300) {
      await answerCallback(env, cb.id, '⏳ این نسخه هم‌اکنون در حال چسباندن است، کمی صبر کن.', true);
      return;
    }

    const cooldowns = (downloads._cooldowns && typeof downloads._cooldowns === 'object') ? downloads._cooldowns : {};
    if (!isAdmin) {
      const lastReq = cooldowns[fromId] || 0;
      const waitLeft = USER_COOLDOWN_SEC - (now - lastReq);
      if (waitLeft > 0) {
        await answerCallback(env, cb.id, '⏳ لطفاً ' + waitLeft + ' ثانیه صبر کن و دوباره امتحان کن.', true);
        return;
      }
    }

    let activeCount = 0;
    for (const [k, v] of Object.entries(downloads)) {
      if (!k.startsWith('_') && v && v.status === 'pending' && (now - (v.updated_at || 0)) < 300) {
        activeCount++;
      }
    }
    if (!isAdmin && activeCount >= MAX_CONCURRENT_DOWNLOADS) {
      await answerCallback(env, cb.id, '⏳ ربات الان شلوغه. ۱ دقیقه دیگه دوباره بزن.', true);
      return;
    }

    const wLabel = width === '0' ? 'عرض اصلی' : (width + 'px');
    await answerCallback(env, cb.id, '✂️ درخواست چسباندن ثبت شد');
    const statusMsg = await sendMessage(env, chatId, '✂️ در حال چسباندن و تقسیم متوازن (' + wLabel + ')...\nحدود ۲۰ تا ۴۰ ثانیه صبر کن.');
    const cleanupIds = [messageId, statusMsg && statusMsg.message_id].filter(Boolean).join(',');

    cooldowns[fromId] = now;
    downloads._cooldowns = cooldowns;
    downloads[stitchKey] = { status: 'pending', updated_at: now };
    await saveDownloads(env, downloads);

    const titleParts = String(srcEntry.title || '').split(' - ');
    const res = await triggerDownloadWorkflow(env, {
      url: srcEntry.url || 'tg://cached',
      chatId: chatId,
      seriesTitle: titleParts[0] || '',
      chapterLabel: titleParts.slice(1).join(' - ') || '',
      cacheKey: stitchKey,
      stitchWidth: width,
      sourceCacheKey: srcKey,
      cleanupMsgIds: cleanupIds,
    });

    if (!res.ok) {
      delete downloads[stitchKey];
      await saveDownloads(env, downloads);
      await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
      await sendMessage(env, chatId, '❌ خطا در شروع چسباندن (کد ' + res.status + ')');
    }
    return;
  }

  if (data === 'search:ch') {
    const url = extractButtonUrl(cb.message);
    if (!url) {
      await answerCallback(env, cb.id, 'لینک این مانهوا پیدا نشد.', true);
      return;
    }
    const meta = extractChapterMeta(cb.message);
    const title = meta.seriesTitle || 'این مانهوا';
    const downloads = await loadDownloads(env);
    const searchMap = (downloads._search && typeof downloads._search === 'object') ? downloads._search : {};
    searchMap[chatId] = {
      url: url,
      title: title,
      updated_at: Math.floor(Date.now() / 1000),
    };
    downloads._search = searchMap;
    if (downloads._worksearch && downloads._worksearch[chatId]) delete downloads._worksearch[chatId];
    if (downloads._req_draft && downloads._req_draft[chatId]) delete downloads._req_draft[chatId];
    if (downloads._gallery && downloads._gallery[chatId]) delete downloads._gallery[chatId];
    if (downloads._extract && downloads._extract[chatId]) delete downloads._extract[chatId];
    await saveDownloads(env, downloads);
    await answerCallback(env, cb.id, 'شماره یا بازه چپتر رو بفرست');
    const maxBatch = isAdmin ? MAX_BATCH_ADMIN : MAX_BATCH_USER;
    await sendMessage(
      env,
      chatId,
      '🔍 شماره چپتر مورد نظرت برای «' + title + '» رو بفرست:\n' +
      '• تکی: مثلاً 25 یا 12.5\n' +
      '• گروهی (حداکثر ' + maxBatch + ' چپتر): مثلاً 1-5 یا 10 تا 14\n\n' +
      'برای لغو، /cancel بفرست.'
    );
    return;
  }

  if (data !== 'dl:asura') {
    await answerCallback(env, cb.id);
    return;
  }

  if (ADMIN_ONLY_DOWNLOAD && !isAdmin) {
    await answerCallback(env, cb.id, 'این قابلیت به‌زودی برای همه اعضا فعال می‌شود.', true);
    return;
  }

  const url = extractButtonUrl(cb.message);
  if (!url) {
    await answerCallback(env, cb.id, 'لینک چپتر پیدا نشد.', true);
    return;
  }

  const cacheKey = normalizeCacheKey(url);
  const downloads = await loadDownloads(env);
  const entry = downloads[cacheKey];
  const now = Math.floor(Date.now() / 1000);

  if (entry && entry.status === 'done' && Array.isArray(entry.file_ids) && entry.file_ids.length > 0) {
    await answerCallback(env, cb.id, '📤 در حال ارسال فایل...');
    const total = entry.file_ids.length;
    for (let i = 0; i < total; i++) {
      const partNote = total > 1 ? ' (پارت ' + (i + 1) + ' از ' + total + ')' : '';
      const cap = entry.title
        ? '📥 ' + entry.title + partNote + (entry.pages ? '\n🖼 ' + entry.pages + ' صفحه' : '')
        : '';
      await sendDocumentById(env, chatId, entry.file_ids[i], cap, STITCH_BUTTON_MARKUP);
    }
    return;
  }

  if (entry && entry.status === 'pending' && (now - (entry.updated_at || 0)) < 300) {
    await answerCallback(env, cb.id, '⏳ این چپتر هم‌اکنون در حال آماده‌سازی است، کمی صبر کن.', true);
    return;
  }

  const cooldowns = (downloads._cooldowns && typeof downloads._cooldowns === 'object') ? downloads._cooldowns : {};
  if (!isAdmin) {
    const lastReq = cooldowns[fromId] || 0;
    const waitLeft = USER_COOLDOWN_SEC - (now - lastReq);
    if (waitLeft > 0) {
      await answerCallback(env, cb.id, '⏳ لطفاً ' + waitLeft + ' ثانیه صبر کن و دوباره امتحان کن.', true);
      return;
    }
  }

  let activeCount = 0;
  for (const [k, v] of Object.entries(downloads)) {
    if (!k.startsWith('_') && v && v.status === 'pending' && (now - (v.updated_at || 0)) < 300) {
      activeCount++;
    }
  }
  if (!isAdmin && activeCount >= MAX_CONCURRENT_DOWNLOADS) {
    await answerCallback(env, cb.id, '⏳ ربات الان در حال دانلود چپترهای دیگه است. ۱ دقیقه دیگه دوباره بزن.', true);
    return;
  }

  if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
    await answerCallback(env, cb.id, 'تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.', true);
    return;
  }

  await answerCallback(env, cb.id, '⏳ درخواست دانلود ثبت شد');
  const statusMsg = await sendMessage(env, chatId, '⏳ در حال دانلود و بسته‌بندی چپتر...\nحدود ۲۰ تا ۶۰ ثانیه صبر کن.');

  cooldowns[fromId] = now;
  downloads._cooldowns = cooldowns;
  downloads[cacheKey] = { status: 'pending', updated_at: now };
  await saveDownloads(env, downloads);

  const meta = extractChapterMeta(cb.message);
  const res = await triggerDownloadWorkflow(env, {
    url: url,
    chatId: chatId,
    seriesTitle: meta.seriesTitle,
    chapterLabel: meta.chapterLabel,
    cacheKey: cacheKey,
    cleanupMsgIds: statusMsg && statusMsg.message_id ? String(statusMsg.message_id) : '',
  });

  if (!res.ok) {
    delete downloads[cacheKey];
    await saveDownloads(env, downloads);
    await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
    await sendMessage(env, chatId, '❌ خطا در شروع دانلود (کد ' + res.status + ')');
  }
}

async function processUpdate(update, env) {
  if (update.callback_query) {
    await handleCallback(update.callback_query, env);
    return;
  }

  const message = update.message || update.edited_message;
  if (!message) return;
  const chat = message.chat || {};
  const chatId = String(chat.id);
  const fromId = String((message.from && message.from.id) || chatId);
  const isAdmin = chatId === String(env.ADMIN_CHAT_ID);

  let preloadedState = null;
  if (!isAdmin) {
    preloadedState = await loadState(env);
    let stateDirty = ensureAccessState(preloadedState, env.ADMIN_CHAT_ID);
    if (!isUserApproved(preloadedState, fromId, env.ADMIN_CHAT_ID)) {
      if (stateDirty) await saveState(env, preloadedState);
      const nowMs = Date.now();
      const lastNotice = unapprovedNoticeMap.get(chatId) || 0;
      if (nowMs - lastNotice < 3000) {
        return;
      }
      unapprovedNoticeMap.set(chatId, nowMs);
      const isPending = Boolean(preloadedState.join_requests && preloadedState.join_requests[fromId]);
      if (isPending) {
        await sendMessage(
          env,
          chatId,
          '🔒 این ربات خصوصی است.\n\n⏳ درخواست عضویت شما قبلاً ثبت شده و در انتظار تایید ادمین است.\nپس از تایید، از همینجا به شما اطلاع داده می‌شود.',
          { remove_keyboard: true }
        );
      } else {
        await sendMessage(
          env,
          chatId,
          '🔒 این ربات خصوصی است و استفاده از آن فقط برای اعضای تاییدشده امکان‌پذیر است.\n\nبرای درخواست عضویت روی دکمه زیر بزنید:',
          JOIN_REQUEST_MARKUP
        );
      }
      return;
    }
    if (syncApprovedUserProfile(preloadedState, fromId, message.from)) {
      stateDirty = true;
    }
    if (stateDirty) await saveState(env, preloadedState);
  }

  if (message.document) {
    const doc = message.document;

    if (isAdmin) {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const pendingFulfill = downloads._req_fulfill && downloads._req_fulfill[chatId];

      if (pendingFulfill && (now - (pendingFulfill.updated_at || 0)) < 1800) {
        const cacheKey = pendingFulfill.cache_key || makeManualCacheKey(pendingFulfill.title, pendingFulfill.chapter);
        const displayChap = formatChapterLabel(pendingFulfill.chapter);
        const list = Array.isArray(downloads._requests) ? downloads._requests : [];

        const recipients = new Set();
        if (pendingFulfill.user_id) recipients.add(String(pendingFulfill.user_id));
        list.forEach(function (r) {
          if (!r) return;
          const rk = r.cache_key || makeManualCacheKey(r.title, r.chapter);
          if (r.id === pendingFulfill.req_id || rk === cacheKey) {
            if (r.user_id) recipients.add(String(r.user_id));
          }
        });

        const cap = '📥 ' + pendingFulfill.title + '\n' + displayChap;
        let deliveredCount = 0;
        for (const uid of recipients) {
          const ok = await sendDocumentById(env, uid, doc.file_id, cap, null);
          if (ok) deliveredCount++;
        }

        downloads[cacheKey] = {
          status: 'done',
          file_ids: [doc.file_id],
          title: pendingFulfill.title + ' - ' + displayChap,
          url: pendingFulfill.url || '',
          manual: true,
          updated_at: now,
        };

        downloads._requests = list.filter(function (r) {
          if (!r) return false;
          const rk = r.cache_key || makeManualCacheKey(r.title, r.chapter);
          return r.id !== pendingFulfill.req_id && rk !== cacheKey;
        });

        delete downloads._req_fulfill[chatId];
        await saveDownloads(env, downloads);

        if (pendingFulfill.prompt_msg_id) {
          await deleteMessage(env, chatId, pendingFulfill.prompt_msg_id);
        }
        if (pendingFulfill.alert_msg_id && pendingFulfill.alert_text) {
          const keepMarkup = (pendingFulfill.url && String(pendingFulfill.url).startsWith('http'))
            ? { inline_keyboard: [[{ text: '📖 مشاهده لینک', url: pendingFulfill.url }]] }
            : null;
          try {
            await editMessageText(
              env,
              chatId,
              pendingFulfill.alert_msg_id,
              pendingFulfill.alert_text + '\n\n✅ انجام و ارسال شد.',
              keepMarkup
            );
          } catch (e) {}
        }

        const extraNote = deliveredCount > 1 ? ' (برای ' + deliveredCount + ' کاربر ارسال شد)' : '';
        await sendMessage(
          env,
          chatId,
          '✅ فایل چپتر ارسال و در کش ذخیره شد' + extraNote + '.\n\n' +
          '📚 کار: ' + pendingFulfill.title + '\n' +
          '📖 چپتر: ' + displayChap
        );
        return;
      }
    }

    if (isExtractableDocument(doc)) {
      if (doc.file_size && doc.file_size > 20 * 1024 * 1024) {
        await sendMessage(
          env,
          chatId,
          '❌ حجم این فایل بیشتر از ۲۰ مگابایت است (تلگرام به ربات‌ها فقط تا ۲۰ مگابایت اجازه دانلود مستقیم می‌دهد).',
          null,
          null,
          message.message_id
        );
        return;
      }
      const fallbackName = String(doc.mime_type || '').toLowerCase() === 'application/pdf'
        ? ('file_' + message.message_id + '.pdf')
        : ('file_' + message.message_id + '.cbz');
      await enqueueExtractMedia(
        chatId,
        {
          msg_id: message.message_id,
          file_id: doc.file_id,
          file_name: doc.file_name || fallbackName,
        },
        env
      );
      return;
    }

    const fname = String(doc.file_name || '').toLowerCase();
    const mime = String(doc.mime_type || '').toLowerCase();
    if (fname.endsWith('.zip') || mime === 'application/zip' || mime === 'application/x-zip-compressed') {
      if (doc.file_size && doc.file_size > 20 * 1024 * 1024) {
        await sendMessage(
          env,
          chatId,
          '❌ حجم این فایل بیشتر از ۲۰ مگابایت است (تلگرام به ربات‌ها فقط تا ۲۰ مگابایت اجازه دانلود مستقیم می‌دهد).',
          null,
          null,
          message.message_id
        );
        return;
      }
      await sendMessage(
        env,
        chatId,
        '📦 فایل زیپ دریافت شد.\n\n۱️⃣ ابتدا عرض خروجی را انتخاب کن:',
        FSTITCH_WIDTH_MARKUP,
        null,
        message.message_id
      );
      return;
    }

    if (isImageDocument(doc)) {
      if (doc.file_size && doc.file_size > 20 * 1024 * 1024) {
        await sendMessage(
          env,
          chatId,
          '❌ حجم این تصویر بیشتر از ۲۰ مگابایت است.',
          null,
          null,
          message.message_id
        );
        return;
      }
      await enqueueGalleryMedia(
        chatId,
        { msg_id: message.message_id, file_id: doc.file_id, isPhoto: false },
        env,
        isAdmin
      );
      return;
    }
  }

  const photos = message.photo || [];
  const posterId = photos.length > 0 ? photos[photos.length - 1].file_id : null;

  let text = (message.text || message.caption || '').trim();
  if (posterId && !text.startsWith('/')) {
    await enqueueGalleryMedia(
      chatId,
      { msg_id: message.message_id, file_id: posterId, isPhoto: true },
      env,
      isAdmin
    );
    return;
  }

  if (!text) {
    return;
  }
  text = BUTTON_MAP[text] || text;
  const command = text.split(/[\s@]/)[0].toLowerCase();

  if (command === '/cancel') {
    const downloads = await loadDownloads(env);
    let dirty = false;
    if (downloads._search && downloads._search[chatId]) { delete downloads._search[chatId]; dirty = true; }
    if (downloads._worksearch && downloads._worksearch[chatId]) { delete downloads._worksearch[chatId]; dirty = true; }
    if (downloads._batch && downloads._batch[chatId]) { delete downloads._batch[chatId]; dirty = true; }
    if (downloads._req_draft && downloads._req_draft[chatId]) { delete downloads._req_draft[chatId]; dirty = true; }
    if (downloads._req_fulfill && downloads._req_fulfill[chatId]) { delete downloads._req_fulfill[chatId]; dirty = true; }
    if (downloads._gallery && downloads._gallery[chatId]) { delete downloads._gallery[chatId]; dirty = true; }
    if (downloads._extract && downloads._extract[chatId]) { delete downloads._extract[chatId]; dirty = true; }
    if (dirty) await saveDownloads(env, downloads);
    await sendMessage(env, chatId, '✅ عملیات لغو شد.');
    return;
  }

  if (command === '/requests') {
    if (!isAdmin) {
      await sendMessage(env, chatId, 'Not allowed.');
      return;
    }
    const downloads = await loadDownloads(env);
    const view = buildRequestsPage(downloads._requests || [], 1);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (command === '/cache') {
    if (!isAdmin) {
      await sendMessage(env, chatId, 'Not allowed.');
      return;
    }
    const downloads = await loadDownloads(env);
    const view = buildCachePage(downloads, 1);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (command === '/members') {
    if (!isAdmin) {
      await sendMessage(env, chatId, 'Not allowed.');
      return;
    }
    const st = await loadState(env);
    if (ensureAccessState(st, env.ADMIN_CHAT_ID)) {
      await saveState(env, st);
    }
    const view = buildMembersPage(st, 'auto', 1, env.ADMIN_CHAT_ID);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (command === '/extractpdf') {
    await runSerialExtract(chatId, async function () {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const extMap = (downloads._extract && typeof downloads._extract === 'object') ? downloads._extract : {};
      if (extMap[chatId] && extMap[chatId].status_msg_id) {
        await deleteMessage(env, chatId, extMap[chatId].status_msg_id);
      }
      if (downloads._search && downloads._search[chatId]) delete downloads._search[chatId];
      if (downloads._worksearch && downloads._worksearch[chatId]) delete downloads._worksearch[chatId];
      if (downloads._req_draft && downloads._req_draft[chatId]) delete downloads._req_draft[chatId];
      if (downloads._gallery && downloads._gallery[chatId]) delete downloads._gallery[chatId];

      const sent = await sendMessage(
        env,
        chatId,
        extractStatusText([], false),
        extractStatusMarkup(0)
      );
      extMap[chatId] = {
        files: [],
        status_msg_id: sent && sent.message_id ? sent.message_id : null,
        updated_at: now,
      };
      downloads._extract = extMap;
      await saveDownloads(env, downloads);
    });
    return;
  }

  if (command === '/stitchmenu') {
    const downloads = await loadDownloads(env);
    if (downloads._extract && downloads._extract[chatId]) {
      delete downloads._extract[chatId];
      await saveDownloads(env, downloads);
    }
    await sendMessage(
      env,
      chatId,
      '✂️ بخش چسباندن فایل\n\nنوع چسباندن مورد نظرت رو از منوی پایین انتخاب کن:',
      stitchMenuKeyboard()
    );
    return;
  }

  if (command === '/stitchgallery') {
    await runSerialGallery(chatId, async function () {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const galMap = (downloads._gallery && typeof downloads._gallery === 'object') ? downloads._gallery : {};
      if (galMap[chatId] && galMap[chatId].status_msg_id) {
        await deleteMessage(env, chatId, galMap[chatId].status_msg_id);
      }
      if (downloads._search && downloads._search[chatId]) delete downloads._search[chatId];
      if (downloads._worksearch && downloads._worksearch[chatId]) delete downloads._worksearch[chatId];
      if (downloads._req_draft && downloads._req_draft[chatId]) delete downloads._req_draft[chatId];
      if (downloads._extract && downloads._extract[chatId]) delete downloads._extract[chatId];

      const sent = await sendMessage(
        env,
        chatId,
        galleryStatusText(0, false),
        galleryStatusMarkup(0)
      );
      galMap[chatId] = {
        files: [],
        status_msg_id: sent && sent.message_id ? sent.message_id : null,
        updated_at: now,
      };
      downloads._gallery = galMap;
      await saveDownloads(env, downloads);
    });
    return;
  }

  if (command === '/stitchzip') {
    const downloads = await loadDownloads(env);
    let dirty = false;
    if (downloads._gallery && downloads._gallery[chatId]) { delete downloads._gallery[chatId]; dirty = true; }
    if (downloads._extract && downloads._extract[chatId]) { delete downloads._extract[chatId]; dirty = true; }
    if (dirty) await saveDownloads(env, downloads);
    await sendMessage(
      env,
      chatId,
      '📦 چسباندن (فایل)\n\nهر فایل ZIP (تا ۲۰ مگابایت) رو از هر گروه یا کانالی به اینجا فوروارد کن یا مستقیم بفرست تا بعد از انتخاب عرض و طول، بدون ذخیره در کش برات متوازن بچسبونم.'
    );
    return;
  }

  if (command === '/searchwork') {
    const downloads = await loadDownloads(env);
    const ws = (downloads._worksearch && typeof downloads._worksearch === 'object') ? downloads._worksearch : {};
    ws[chatId] = { updated_at: Math.floor(Date.now() / 1000) };
    downloads._worksearch = ws;
    if (downloads._search && downloads._search[chatId]) delete downloads._search[chatId];
    if (downloads._req_draft && downloads._req_draft[chatId]) delete downloads._req_draft[chatId];
    if (downloads._gallery && downloads._gallery[chatId]) delete downloads._gallery[chatId];
    if (downloads._extract && downloads._extract[chatId]) delete downloads._extract[chatId];
    await saveDownloads(env, downloads);

    const state = preloadedState || await loadState(env);
    const view = buildSearchWorkPage(state.series || {}, 1);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (!text.startsWith('/')) {
    const downloads = await loadDownloads(env);
    const now = Math.floor(Date.now() / 1000);

    const pendingReq = downloads._req_draft && downloads._req_draft[chatId];
    if (pendingReq && pendingReq.step === 'chapter' && (now - (pendingReq.updated_at || 0)) < 600) {
      const chText = text.trim().slice(0, 60);
      pendingReq.chapter = chText;
      pendingReq.step = 'confirm';
      pendingReq.updated_at = now;
      await saveDownloads(env, downloads);

      const confirmText =
        '📋 تایید درخواست آپلود\n\n' +
        '📚 کار: ' + pendingReq.title + '\n' +
        '📖 چپتر: ' + formatChapterLabel(pendingReq.chapter) + '\n\n' +
        'آیا این درخواست برای ادمین ارسال شود؟';
      await sendMessage(env, chatId, confirmText, REQ_CONFIRM_MARKUP);
      return;
    }

    const pendingCh = downloads._search && downloads._search[chatId];
    if (pendingCh && (now - (pendingCh.updated_at || 0)) < 600) {
      const norm = normalizeDigits(text).trim();

      const rangeMatch = norm.match(/^(\d+)\s*(?:-|–|—|تا|to)\s*(\d+)$/i);
      if (rangeMatch) {
        let start = parseInt(rangeMatch[1], 10);
        let end = parseInt(rangeMatch[2], 10);
        if (start > end) { const tmp = start; start = end; end = tmp; }
        const count = end - start + 1;
        const maxBatch = isAdmin ? MAX_BATCH_ADMIN : MAX_BATCH_USER;

        if (count > maxBatch) {
          await sendMessage(env, chatId, '❌ حداکثر تعداد دانلود همزمان ' + maxBatch + ' چپتر است. لطفاً بازه کوچک‌تری بفرست.');
          return;
        }
        if (!buildChapterUrl(pendingCh.url, start)) {
          delete downloads._search[chatId];
          await saveDownloads(env, downloads);
          await sendMessage(env, chatId, '❌ ساختار لینک این سایت برای دانلود خودکار چپترها پشتیبانی نمی‌شود.');
          return;
        }

        delete downloads._search[chatId];
        const batchMap = (downloads._batch && typeof downloads._batch === 'object') ? downloads._batch : {};
        batchMap[chatId] = {
          url: pendingCh.url,
          title: pendingCh.title,
          start: start,
          end: end,
          updated_at: now,
        };
        downloads._batch = batchMap;
        await saveDownloads(env, downloads);

        await sendMessage(
          env,
          chatId,
          '📚 ' + pendingCh.title + '\nچپترهای ' + start + ' تا ' + end + ' (' + count + ' چپتر)\n\nحالت دانلود رو انتخاب کن:',
          batchChoiceMarkup(start, end)
        );
        return;
      }

      const numMatch = norm.match(/^(?:(?:chapter|ch|چپتر)\s*)?(\d+(?:[.-]\d+)?)$/i);
      if (numMatch) {
        const chNum = numMatch[1];
        const newUrl = buildChapterUrl(pendingCh.url, chNum);
        delete downloads._search[chatId];
        await saveDownloads(env, downloads);

        if (!newUrl) {
          await sendMessage(env, chatId, '❌ ساختار لینک این سایت برای سرچ خودکار چپتر پشتیبانی نمی‌شود.');
          return;
        }
        await sendMessage(env, chatId, '📚 مشخصات کار\n\n' + pendingCh.title + '\nChapter ' + chNum, chapterButtons(newUrl));
        return;
      }
    }

    const pendingWork = downloads._worksearch && downloads._worksearch[chatId];
    if (pendingWork && (now - (pendingWork.updated_at || 0)) < 600) {
      const q = text.toLowerCase();
      const state = await loadState(env);
      const seriesMap = state.series || {};
      const matches = [];
      for (const [k, item] of Object.entries(seriesMap)) {
        const titleStr = String(item.title || '').toLowerCase();
        if (titleStr.includes(q) || k.toLowerCase().includes(q)) {
          matches.push({ key: k, item: item });
        }
      }

      if (matches.length === 0) {
        await sendMessage(env, chatId, '❌ کاری با عبارت «' + text + '» پیدا نشد.\nیه کلمه دیگه بفرست یا /cancel بزن.');
        return;
      }

      delete downloads._worksearch[chatId];
      await saveDownloads(env, downloads);

      const shown = matches.slice(0, 15);
      const kb = shown.map(function (m) {
        const t = String(m.item.title || m.key);
        const c = String(m.item.last_chapter || '-');
        const shortT = t.length > 26 ? t.slice(0, 25) + '…' : t;
        const shortC = c.length > 16 ? c.slice(0, 15) + '…' : c;
        return [{ text: shortT + '  •  ' + shortC, callback_data: 'wk:' + safeKeySlice(m.key) }];
      });

      const note = matches.length > 15 ? '\n(۱۵ نتیجه اول نمایش داده شد؛ برای دقیق‌تر شدن، کلمه کامل‌تری بفرست)' : '';
      await sendMessage(env, chatId, '🔍 نتایج جستجو برای «' + text + '» (' + matches.length + ' مورد):' + note, {
        inline_keyboard: kb,
      });
      return;
    }
  }

  if (command === '/testdlhelp') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    await sendMessage(env, chatId, 'برای دانلود مستقیم هر چپتر، لینک آن را با این فرمت بفرست:\n\n/testdl URL');
    return;
  }

  if (command === '/testdl') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    const url = text.slice(7).trim();
    if (!url || !url.startsWith('http')) {
      await sendMessage(env, chatId, 'Format:\n/testdl URL');
      return;
    }
    await sendMessage(env, chatId, 'New chapter\n\nTest Preview\nChapter', {
      inline_keyboard: [
        [{ text: '📖 مطالعه', url: url }],
        [
          { text: '📥 دانلود چپتر', callback_data: 'dl:asura' },
          { text: '🔍 سرچ چپتر', callback_data: 'search:ch' },
        ],
      ],
    });
    return;
  }

  const state = preloadedState || await loadState(env);
  let subscribers = (state.subscribers || []).map(String);
  const seriesMap = state.series || {};
  let changed = false;

  if (command === '/start') {
    const startParts = text.split(/\s+/);
    const startParam = startParts.length > 1 ? startParts[1].trim() : '';

    if (!subscribers.includes(chatId)) {
      subscribers.push(chatId);
      state.subscribers = subscribers;
      changed = true;
    }

    if (startParam && startParam.startsWith('w_')) {
      if (changed) {
        await saveState(env, state);
        changed = false;
      }
      await deleteMessage(env, chatId, message.message_id);
      const foundItem = findSeriesByStartPayload(seriesMap, startParam);
      if (foundItem) {
        await sendSeriesCard(env, chatId, foundItem);
      } else {
        await sendMessage(env, chatId, '❌ این کار پیدا نشد.');
      }
      return;
    }

    await sendMessage(env, chatId, '🏠 منوی اصلی\n\nچه کاری انجام بدهیم؟', mainMenuKeyboard(isAdmin));
  } else if (command === '/menu') {
    const downloads = await loadDownloads(env);
    let dirty = false;
    if (downloads._gallery && downloads._gallery[chatId]) { delete downloads._gallery[chatId]; dirty = true; }
    if (downloads._extract && downloads._extract[chatId]) { delete downloads._extract[chatId]; dirty = true; }
    if (dirty) await saveDownloads(env, downloads);
    await sendMessage(env, chatId, '🏠 منوی اصلی\n\nچه کاری انجام بدهیم؟', mainMenuKeyboard(isAdmin));
  } else if (command === '/admin') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    await sendMessage(env, chatId, '🛠 پنل مدیریت\n\nگزینه مورد نظرت رو انتخاب کن:', adminMenuKeyboard());
  } else if (command === '/hide') {
    await sendMessage(env, chatId, 'Menu hidden. Send /menu to show it again.', { remove_keyboard: true });
  } else if (command === '/stop') {
    if (subscribers.includes(chatId)) {
      subscribers = subscribers.filter(function (x) { return x !== chatId; });
      state.subscribers = subscribers;
      changed = true;
    }
    await sendMessage(env, chatId, 'You are unsubscribed.');
  } else if (command === '/chapters' || command === '/list') {
    const botUsername = await getBotUsername(env);
    const view = buildChaptersPage(seriesMap, 1, botUsername);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
  } else if (command === '/help') {
    let helpText = 'Commands:\n\n/menu\n/start\n/stop\n/chapters\n/searchwork\n/stitchmenu\n/extractpdf';
    if (isAdmin) helpText += '\n\nAdmin only:\n/admin\n/requests\n/cache\n/members\n/add Title | URL\n/remove key\n/poster key (send as photo caption)\n/testdl URL';
    await sendMessage(env, chatId, helpText);
  } else if (command === '/addhelp') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    await sendMessage(env, chatId, 'To add a manga:\n\n/add Title | URL\n\nTo add with poster, send a photo with that text as caption.');
  } else if (command === '/removehelp') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    const view = buildRemovePage(seriesMap, 1);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
  } else if (command === '/posterhelp') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    const view = buildPosterPage(seriesMap, 1);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
  } else if (command === '/poster') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    if (!posterId) {
      await sendMessage(env, chatId, 'Send a photo with this caption:\n\n/poster key');
      return;
    }
    const parts = text.split(/\s+/);
    if (parts.length < 2) {
      await sendMessage(env, chatId, 'Wrong format. Caption must be: /poster key');
      return;
    }
    const key = parts[1].trim();
    if (!seriesMap[key]) {
      await sendMessage(env, chatId, 'Not found: ' + key);
      return;
    }
    seriesMap[key].poster_file_id = posterId;
    state.series = seriesMap;
    changed = true;
    await sendMessage(env, chatId, 'Poster saved.\n\nkey: ' + key + '\ntitle: ' + seriesMap[key].title);
  } else if (command === '/add') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    const parts = text.slice(4).split('|').map(function (p) { return p.trim(); }).filter(Boolean);
    if (parts.length < 2) {
      await sendMessage(env, chatId, 'Wrong format. Use: /add Title | URL');
      return;
    }
    const title = parts[0];
    const url = parts[1];
    const key = makeKey(title, url);
    const old = seriesMap[key] || {};
    seriesMap[key] = {
      title: title,
      kind: 'auto',
      url: url,
      free_only: true,
      last_chapter: null,
      fail_count: 0,
      updated_at: Math.floor(Date.now() / 1000),
    };
    const poster = posterId || old.poster_file_id;
    if (poster) seriesMap[key].poster_file_id = poster;
    state.series = seriesMap;
    changed = true;
    await sendMessage(env, chatId, (posterId ? 'Added with poster.' : 'Added.') + '\n\nkey: ' + key + '\ntitle: ' + title);
  } else if (command === '/remove') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    const parts = text.split(/\s+/);
    if (parts.length < 2) {
      await sendMessage(env, chatId, 'Wrong format. Use: /remove key');
      return;
    }
    const key = parts[1].trim();
    if (!seriesMap[key]) {
      await sendMessage(env, chatId, 'Not found: ' + key);
      return;
    }
    const title = seriesMap[key].title || key;
    delete seriesMap[key];
    state.series = seriesMap;
    changed = true;
    await sendMessage(env, chatId, 'Removed.\n\nkey: ' + key + '\ntitle: ' + title);
  }

  if (changed) await saveState(env, state);
}

export default {
  async fetch(request, env) {
    if (request.method !== 'POST') return new Response('OK', { status: 200 });

    const token = request.headers.get('X-Telegram-Bot-Api-Secret-Token');
    if (token !== env.WEBHOOK_SECRET) {
      return new Response('Forbidden', { status: 403 });
    }

    try {
      const body = await request.json();
      await processUpdate(body, env);
    } catch (e) {
      console.error(e);
    }
    return new Response('OK', { status: 200 });
  },

  async scheduled(event, env, ctx) {
    if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) return;
    ctx.waitUntil(
      fetch(
        'https://api.github.com/repos/' + env.GITHUB_REPO + '/actions/workflows/check.yml/dispatches',
        {
          method: 'POST',
          headers: {
            'Authorization': 'Bearer ' + env.GITHUB_ACTIONS_TOKEN,
            'Accept': 'application/vnd.github+json',
            'User-Agent': 'manga-bot',
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ ref: 'main' }),
        }
      )
    );
  },
};
