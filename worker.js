const ADMIN_ONLY_DOWNLOAD = false;
const DOWNLOADS_FILE = 'downloads.json';
const NEWS_FILE = 'news.json';
const USER_COOLDOWN_SEC = 120;
const BATCH_COOLDOWN_SEC = 300;
const MAX_CONCURRENT_DOWNLOADS = 5;
const MAX_BATCH_USER = 5;
const MAX_BATCH_ADMIN = 10;
const CHAPTERS_PER_PAGE = 8;
const REQUESTS_PER_PAGE = 6;
const CACHE_PER_PAGE = 6;
const MEMBERS_PER_PAGE = 6;
const EDIT_PER_PAGE = 8;
const NOTIFY_PER_PAGE = 8;
const FOLDERS_PER_PAGE = 8;
const FOLDER_ITEMS_PER_PAGE = 8;
const MAX_STORED_REQUESTS = 50;
const MAX_GALLERY_IMAGES = 10;
const MAX_EXTRACT_FILES = 10;

const NEWS_CATEGORY_META = {
  delay: { icon: '⏳', label: 'تأخیر چپتر' },
  hiatus: { icon: '⏸', label: 'توقف موقت (Hiatus)' },
  season_end: { icon: '🏁', label: 'پایان فصل' },
  return: { icon: '▶️', label: 'بازگشت / شروع فصل جدید' },
  cancel: { icon: '🛑', label: 'توقف / کنسل شدن' },
};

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
  'hivetoons',
  'hivetoon',
  'luacomic',
  'comix.li',
  'comix.to',
  'mangafire',
  'webtoons.com',
  'mgeko',
  'mangageko',
];

let cachedBotUsername = null;
const galleryBurst = new Map();
const galleryWriteChain = new Map();
const extractBurst = new Map();
const extractWriteChain = new Map();
const unapprovedNoticeMap = new Map();

const DRAFT_KEYS = [
  '_search',
  '_worksearch',
  '_batch',
  '_req_draft',
  '_req_fulfill',
  '_gallery',
  '_extract',
  '_edit_draft',
  '_bcast_draft',
  '_folder_draft',
];

function clearChatDrafts(downloads, chatId, exceptKey) {
  if (!downloads || typeof downloads !== 'object') return false;
  let dirty = false;
  DRAFT_KEYS.forEach(function (k) {
    if (k === exceptKey) return;
    if (downloads[k] && typeof downloads[k] === 'object' && Object.prototype.hasOwnProperty.call(downloads[k], chatId)) {
      delete downloads[k][chatId];
      dirty = true;
    }
  });
  return dirty;
}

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

const EDIT_CANCEL_MARKUP = {
  inline_keyboard: [
    [{ text: '❌ لغو ویرایش', callback_data: 'ed:cancel' }],
  ],
};

const BCAST_CANCEL_MARKUP = {
  inline_keyboard: [
    [{ text: '❌ لغو پیام همگانی', callback_data: 'bc:cancel' }],
  ],
};

const BCAST_CONFIRM_MARKUP = {
  inline_keyboard: [
    [
      { text: '✅ تایید و ارسال', callback_data: 'bc:send' },
      { text: '✏️ تغییر پیام', callback_data: 'bc:edit' },
    ],
    [{ text: '❌ لغو', callback_data: 'bc:cancel' }],
  ],
};

const FOLDER_CANCEL_MARKUP = {
  inline_keyboard: [
    [{ text: '❌ لغو', callback_data: 'fld:cancel' }],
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
  '👑 مدیر': '/managers',
  '🔔 تنظیم اعلان‌ها': '/notify',
  '✏️ ویرایش کار': '/editwork',
  '📢 پیام همگانی': '/broadcast',
  '📰 بررسی اخبار': '/checknews',
  '📁 مدیریت پوشه‌ها': '/folders',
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
          { text: '🔔 تنظیم اعلان‌ها', style: 'primary' },
          { text: '📬 اعلان درخواست‌ها', style: 'primary' },
        ],
        [{ text: '🛠 پنل مدیریت', style: 'primary' }],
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
    [{ text: '🔔 تنظیم اعلان‌ها', style: 'primary' }],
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

function adminMenuKeyboard(isOwner) {
  const showNews = isOwner !== false;
  const folderNewsRow = showNews
    ? [
        { text: '📁 مدیریت پوشه‌ها', style: 'primary' },
        { text: '📰 بررسی اخبار', style: 'primary' },
      ]
    : [{ text: '📁 مدیریت پوشه‌ها', style: 'primary' }];
  const rows = [
    [
      { text: '➕ افزودن مانگا', style: 'success' },
      { text: '➖ حذف مانگا', style: 'danger' },
    ],
    [
      { text: '✏️ ویرایش کار', style: 'primary' },
      { text: '🖼 تنظیم پوستر', style: 'primary' },
    ],
    [
      { text: '📥 دانلود با لینک', style: 'primary' },
      { text: '📢 پیام همگانی', style: 'primary' },
    ],
    [
      { text: '🗑 مدیریت کش', style: 'danger' },
      { text: '👥 مدیریت اعضا', style: 'primary' },
    ],
    folderNewsRow,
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

function isHttpUrl(url) {
  return /^https?:\/\//i.test(String(url || '').trim());
}

function isAdminUser(env, fromId, chatId) {
  const adminId = String((env && env.ADMIN_CHAT_ID) || '').trim();
  if (!adminId) return false;
  if (adminId.startsWith('-')) return String(chatId || '') === adminId;
  const f = String(fromId || '');
  return f ? f === adminId : String(chatId || '') === adminId;
}

function timingSafeEqualStr(a, b) {
  const enc = new TextEncoder();
  const ab = enc.encode(String(a));
  const bb = enc.encode(String(b));
  const len = Math.max(ab.length, bb.length);
  let diff = ab.length ^ bb.length;
  for (let i = 0; i < len; i++) {
    diff |= (ab[i] || 0) ^ (bb[i] || 0);
  }
  return diff === 0;
}

function sleepMs(ms) {
  return new Promise(function (resolve) { setTimeout(resolve, ms); });
}

function clampTgText(text, maxLen) {
  const s = String(text || '');
  const limit = maxLen || 4096;
  return s.length > limit ? (s.slice(0, limit - 3) + '...') : s;
}

async function flushPendingBurst(burstMap, chatId) {
  const bucket = burstMap.get(chatId);
  if (bucket && bucket.promise) {
    try {
      await bucket.promise;
    } catch (e) {
      console.error('Burst flush error:', e);
    }
  }
}

function restoreCooldown(downloads, field, userId, prevTs) {
  const map = (downloads[field] && typeof downloads[field] === 'object') ? downloads[field] : {};
  if (prevTs === undefined) {
    delete map[userId];
  } else {
    map[userId] = prevTs;
  }
  downloads[field] = map;
}

async function rollbackDownloads(env, mutator) {
  try {
    const fresh = await loadDownloads(env);
    mutator(fresh);
    await saveDownloads(env, fresh);
  } catch (e) {
    console.error('Rollback downloads error:', e);
  }
}

function chapterButtons(url) {
  const rows = [];
  if (isHttpUrl(url)) {
    rows.push([{ text: '📖 مطالعه', url: url }]);
  }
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

function findSeriesEntryByStartPayload(seriesMap, payload) {
  for (const [k, item] of Object.entries(seriesMap || {})) {
    if (makeStartPayload(k) === payload) return { key: k, item: item };
  }
  return null;
}

function findSeriesKeyByHash(seriesMap, targetHash) {
  for (const k of Object.keys(seriesMap || {})) {
    if (cacheKeyHash(k) === targetHash) return k;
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

const GENERIC_PATH_SLUGS = new Set([
  'rss', 'feed', 'list', 'detail', 'chapters', 'chapter',
  'index', 'home', 'manga', 'series', 'comic', 'comics', 'title',
]);

function makeKey(title, url) {
  const m = url.match(/title(?:Id|_no)=(\d+)/);
  if (m) return slugify(title) + '-' + m[1];
  try {
    const path = new URL(url).pathname.replace(/\/+$/, '');
    const last = path.split('/').pop() || '';
    if (last && !GENERIC_PATH_SLUGS.has(last.toLowerCase())) {
      return slugify(last);
    }
  } catch (e) {}
  return slugify(title);
}

function normalizeSeriesUrl(url) {
  try {
    const u = new URL(String(url || '').trim());
    u.hash = '';
    return u.protocol + '//' + u.host.toLowerCase() + u.pathname.replace(/\/+$/, '') + u.search;
  } catch (e) {
    return String(url || '').trim().replace(/\/+$/, '').toLowerCase();
  }
}

function resolveSeriesKey(seriesMap, title, url) {
  const map = seriesMap || {};
  const normUrl = normalizeSeriesUrl(url);
  for (const [k, item] of Object.entries(map)) {
    if (item && item.url && normalizeSeriesUrl(item.url) === normUrl) {
      return { key: k, existedSameUrl: true };
    }
  }

  const baseKey = makeKey(title, url);
  if (!map[baseKey]) {
    return { key: baseKey, existedSameUrl: false };
  }

  let hostTag = '';
  try {
    const hostParts = new URL(url).hostname.toLowerCase().replace(/^www\./, '').split('.');
    hostTag = slugify(hostParts.length >= 2 ? hostParts[hostParts.length - 2] : hostParts[0]);
  } catch (e) {}

  if (hostTag) {
    const withHost = baseKey + '-' + hostTag;
    if (!map[withHost]) {
      return { key: withHost, existedSameUrl: false };
    }
  }

  const prefix = hostTag ? (baseKey + '-' + hostTag) : baseKey;
  let n = 2;
  while (map[prefix + '-' + n]) {
    n++;
  }
  return { key: prefix + '-' + n, existedSameUrl: false };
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
    if (u.host.toLowerCase().includes('webtoons.com')) {
      const tid = u.searchParams.get('title_no') || u.searchParams.get('titleNo') || '';
      const eno = u.searchParams.get('episode_no') || u.searchParams.get('episodeNo') || '';
      if (tid && eno) return 'webtoons.com/viewer?title_no=' + tid + '&episode_no=' + eno;
      if (tid) return 'webtoons.com/list?title_no=' + tid;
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

function normalizeSearchText(str) {
  return normalizeDigits(str)
    .toLowerCase()
    .replace(/[\u064B-\u065F\u0670\u0640]/g, '')
    .replace(/[يیىئ]/g, 'ی')
    .replace(/[كک]/g, 'ک')
    .replace(/[ةۀ]/g, 'ه')
    .replace(/[أإآ]/g, 'ا')
    .replace(/ؤ/g, 'و')
    .replace(/[\u200c\u200f\u200e]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function matchesSeriesQuery(key, item, rawQuery, includeUrl) {
  const qNorm = normalizeSearchText(rawQuery);
  if (!qNorm) return false;
  const qCompact = qNorm.replace(/\s+/g, '');
  const fields = [
    item && item.title,
    item && item.title_fa,
    key,
  ];
  if (includeUrl) fields.push(item && item.url);
  for (let i = 0; i < fields.length; i++) {
    const fNorm = normalizeSearchText(fields[i]);
    if (!fNorm) continue;
    if (fNorm.includes(qNorm)) return true;
    if (qCompact.length >= 2 && fNorm.replace(/\s+/g, '').includes(qCompact)) return true;
  }
  return false;
}

function buildChapterUrl(baseUrl, chNum) {
  const baseStr = String(baseUrl || '');
  const cleanNum = String(chNum).trim();
  if (!baseStr || !cleanNum) {
    return null;
  }
  const low = baseStr.toLowerCase();
  if (low.includes('rawkuma') || low.includes('mangafire')) {
    return null;
  }
  if (low.includes('naver.com') && /([?&]no=)(\d+)/i.test(baseStr)) {
    return baseStr.replace(/([?&]no=)(\d+)/i, function (_, p1) {
      return p1 + cleanNum;
    });
  }
  if (low.includes('webtoons.com')) {
    if (!/([?&]episode_no=)(\d+)/i.test(baseStr)) {
      return null;
    }
    let out = baseStr.replace(/([?&]episode_no=)(\d+)/i, function (_, p1) {
      return p1 + cleanNum;
    });
    out = out.replace(/(\/(?:episode|ep)-)(\d+)(?=\/|$)/i, function (_, p1) {
      return p1 + cleanNum;
    });
    return out;
  }
  if (low.includes('mgeko') || low.includes('mangageko')) {
    const mgekoNum = cleanNum.replace(/\./g, '-');
    const reM = /(?<![a-z0-9])(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)/gi;
    let lastM = null;
    let mm;
    while ((mm = reM.exec(baseStr)) !== null) {
      lastM = mm;
    }
    if (lastM) {
      return baseStr.slice(0, lastM.index) + lastM[1] + lastM[2] + mgekoNum + baseStr.slice(lastM.index + lastM[0].length);
    }
    return null;
  }
  const re1 = /(?<![a-z0-9])(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)/gi;
  let lastMatch = null;
  let m;
  while ((m = re1.exec(baseStr)) !== null) {
    lastMatch = m;
  }
  if (lastMatch) {
    return baseStr.slice(0, lastMatch.index) + lastMatch[1] + lastMatch[2] + cleanNum + baseStr.slice(lastMatch.index + lastMatch[0].length);
  }
  const re2 = /\/(\d+(?:[.-]\d+)?)(\/?)(?=($|[?#]))/;
  if (re2.test(baseStr)) {
    return baseStr.replace(re2, function (_, _num, slash) {
      return '/' + cleanNum + slash;
    });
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
    const linkPart = isHttpUrl(req.url)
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
  if (!Array.isArray(state.managers)) {
    state.managers = [];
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

function isManagerUser(state, userId, adminId) {
  const uid = String(userId || '');
  if (!uid || uid === String(adminId || '')) return false;
  if (!state || !Array.isArray(state.managers)) return false;
  return state.managers.map(String).includes(uid);
}

function isUserApproved(state, userId, adminId) {
  const uid = String(userId || '');
  if (!uid) return false;
  if (uid === String(adminId || '')) return true;
  if (isManagerUser(state, uid, adminId)) return true;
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

function buildMembersPage(state, tab, page, adminId, isOwner) {
  const adminStr = String(adminId || '');
  const canManageManagers = Boolean(isOwner);
  const managersSet = new Set(((state && state.managers) || []).map(String).filter(function (id) {
    return id && id !== adminStr;
  }));

  const pendingList = Object.values((state && state.join_requests) || {})
    .filter(function (u) { return u && u.id && String(u.id) !== adminStr; })
    .sort(function (a, b) { return (Number(b.requested_at) || 0) - (Number(a.requested_at) || 0); });

  const approvedList = Object.values((state && state.approved_users) || {})
    .filter(function (u) { return u && u.id && String(u.id) !== adminStr; })
    .sort(function (a, b) { return (Number(b.approved_at) || 0) - (Number(a.approved_at) || 0); });

  const subscribersSet = new Set(((state && state.subscribers) || []).map(String));
  let activeTab = (tab === 'pending' || tab === 'approved' || tab === 'managers')
    ? tab
    : (pendingList.length > 0 ? 'pending' : 'approved');
  if (activeTab === 'managers' && !canManageManagers) {
    activeTab = 'approved';
  }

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
  if (canManageManagers) {
    tabRow.push({
      text: (activeTab === 'managers' ? '• ' : '') + '👑 مدیر (' + managersSet.size + ')',
      callback_data: 'mem:tab:managers:1',
    });
  }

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

  if (activeTab === 'managers') {
    if (approvedList.length === 0) {
      return {
        text: '👑 <b>مدیریت مدیران</b>\n\nهنوز هیچ عضو تاییدشده‌ای برای انتخاب به عنوان مدیر وجود ندارد.',
        markup: { inline_keyboard: keyboard },
      };
    }

    const sortedForMgr = approvedList.slice().sort(function (a, b) {
      const am = managersSet.has(String(a.id)) ? 1 : 0;
      const bm = managersSet.has(String(b.id)) ? 1 : 0;
      if (bm !== am) return bm - am;
      return (Number(b.approved_at) || 0) - (Number(a.approved_at) || 0);
    });

    const totalPages = Math.max(1, Math.ceil(sortedForMgr.length / MEMBERS_PER_PAGE));
    const curPage = Math.min(Math.max(1, page || 1), totalPages);
    const start = (curPage - 1) * MEMBERS_PER_PAGE;
    const slice = sortedForMgr.slice(start, start + MEMBERS_PER_PAGE);

    const lines = [
      '👑 <b>مدیریت مدیران (' + managersSet.size + ' مدیر فعال)</b>',
      'صفحه ' + curPage + ' از ' + totalPages + ' • دسترسی مدیر: همه بخش‌های پنل مدیریت به جز بررسی اخبار',
      '',
    ];

    slice.forEach(function (u, i) {
      const num = start + i + 1;
      const uid = String(u.id);
      const isMgr = managersSet.has(uid);
      const who = escapeHtml(u.name || 'کاربر') +
        (u.username ? ' (' + escapeHtml(u.username) + ')' : '');
      const roleBadge = isMgr ? '👑 مدیر' : '👤 عضو';
      lines.push('<b>' + num + '. ' + who + '</b> — ' + roleBadge + '\n└ 🆔 <code>' + escapeHtml(uid) + '</code>');
      if (isMgr) {
        keyboard.push([
          { text: '🗑 حذف از مدیر #' + num, callback_data: 'mem:mgrdel:' + uid + ':' + curPage },
        ]);
      } else {
        keyboard.push([
          { text: '👑 انتخاب به عنوان مدیر #' + num, callback_data: 'mem:mgradd:' + uid + ':' + curPage },
        ]);
      }
    });

    if (totalPages > 1) {
      const navRow = [];
      if (curPage > 1) navRow.push({ text: '◀️ قبلی', callback_data: 'mem:tab:managers:' + (curPage - 1) });
      navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
      if (curPage < totalPages) navRow.push({ text: 'بعدی ▶️', callback_data: 'mem:tab:managers:' + (curPage + 1) });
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
    'صفحه ' + curPage + ' از ' + totalPages + ' • (🔔 اعلان فعال | 🔕 اعلان متوقف | 👑 مدیر)',
    '',
  ];

  let kickRow = [];
  slice.forEach(function (u, i) {
    const num = start + i + 1;
    const uid = String(u.id);
    const isMgr = managersSet.has(uid);
    const who = escapeHtml(u.name || 'کاربر') +
      (u.username ? ' (' + escapeHtml(u.username) + ')' : '');
    const bell = subscribersSet.has(uid) ? '🔔' : '🔕';
    const mgrTag = isMgr ? ' • 👑' : '';
    lines.push('<b>' + num + '. ' + who + '</b>\n└ 🆔 <code>' + escapeHtml(uid) + '</code> • ' + bell + mgrTag);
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

function getUserNotifyPrefs(state, userId) {
  const uid = String(userId || '');
  const subs = ((state && state.subscribers) || []).map(String);
  const raw = state && state.user_prefs && state.user_prefs[uid];
  const seriesMap = (state && state.series) || {};
  const validList = Array.isArray(raw && raw.series)
    ? Array.from(new Set(raw.series.map(String).filter(function (k) { return Boolean(seriesMap[k]); })))
    : [];

  let mode = (raw && (raw.mode === 'all' || raw.mode === 'selected' || raw.mode === 'mute'))
    ? raw.mode
    : (subs.includes(uid) ? 'all' : 'mute');

  if (!subs.includes(uid) && mode !== 'mute') {
    mode = 'mute';
  }
  return { mode: mode, series: validList };
}

function setUserNotifyPrefs(state, userId, mode, seriesList) {
  const uid = String(userId || '');
  if (!state.user_prefs || typeof state.user_prefs !== 'object' || Array.isArray(state.user_prefs)) {
    state.user_prefs = {};
  }
  const cleanSeries = Array.from(new Set((Array.isArray(seriesList) ? seriesList : []).map(String)));
  state.user_prefs[uid] = {
    mode: mode,
    series: cleanSeries,
  };
  const subs = (state.subscribers || []).map(String);
  if (mode === 'mute') {
    state.subscribers = subs.filter(function (x) { return x !== uid; });
  } else if (!subs.includes(uid)) {
    subs.push(uid);
    state.subscribers = subs;
  }
}

function getBroadcastRecipients(state, adminId) {
  const adminStr = String(adminId || '');
  const set = new Set();
  const approved = (state && state.approved_users && typeof state.approved_users === 'object' && !Array.isArray(state.approved_users))
    ? state.approved_users
    : null;
  if (approved) {
    Object.keys(approved).forEach(function (uid) {
      if (uid && uid !== adminStr && approved[uid]) set.add(String(uid));
    });
  }
  ((state && state.subscribers) || []).map(String).forEach(function (uid) {
    if (!uid || uid === adminStr) return;
    if (approved && !approved[uid]) return;
    set.add(uid);
  });
  return Array.from(set);
}

function getNewsRecipients(state, seriesKeyOrKeys, adminId) {
  const adminStr = String(adminId || '');
  const subs = ((state && state.subscribers) || []).map(String);
  const prefsMap = (state && state.user_prefs && typeof state.user_prefs === 'object') ? state.user_prefs : {};
  const approved = (state && state.approved_users && typeof state.approved_users === 'object' && !Array.isArray(state.approved_users))
    ? state.approved_users
    : null;
  const targetKeys = Array.isArray(seriesKeyOrKeys)
    ? seriesKeyOrKeys.map(String).filter(Boolean)
    : (seriesKeyOrKeys ? [String(seriesKeyOrKeys)] : []);
  const out = [];
  const seen = new Set();

  subs.forEach(function (uid) {
    if (!uid || uid === adminStr || seen.has(uid)) return;
    seen.add(uid);
    if (approved && !approved[uid]) return;

    const pref = prefsMap[uid];
    if (pref && typeof pref === 'object') {
      const mode = pref.mode || 'all';
      if (mode === 'mute') return;
      if (mode === 'selected') {
        const wanted = Array.isArray(pref.series) ? pref.series.map(String) : [];
        if (targetKeys.length > 0 && !targetKeys.some(function (k) { return wanted.includes(k); })) return;
      }
    }
    out.push(uid);
  });

  return out;
}

function buildPublicNewsMessage(newsItem) {
  const meta = NEWS_CATEGORY_META[newsItem.category] || { icon: '📰', label: 'خبر جدید' };
  const title = escapeHtml(newsItem.series_title || 'مانگا / مانهوا');
  const headline = escapeHtml(newsItem.headline_fa || '');
  const summary = escapeHtml(newsItem.summary_fa || '');
  const text =
    '📰 <b>خبر جدید | ' + title + '</b>\n\n' +
    meta.icon + ' <b>' + meta.label + '</b>\n' +
    '📝 <b>' + headline + '</b>\n\n' +
    summary;
  const markup = isHttpUrl(newsItem.source_url)
    ? { inline_keyboard: [[{ text: '🔗 مشاهده منبع خبر', url: newsItem.source_url }]] }
    : null;
  return { text: text, markup: markup };
}

const PRICE_FIELDS = {
  clean: 'Clean',
  type: 'Type',
  translation: 'Translation',
};

function getSeriesPrices(item) {
  const raw = (item && item.prices && typeof item.prices === 'object' && !Array.isArray(item.prices))
    ? item.prices
    : {};
  return {
    clean: String(raw.clean || '').trim(),
    type: String(raw.type || '').trim(),
    translation: String(raw.translation || '').trim(),
  };
}

function hasAnyPrice(item) {
  const p = getSeriesPrices(item);
  return Boolean(p.clean || p.type || p.translation);
}

function buildPriceAlertText(key, item) {
  const rawTitle = String((item && item.title) || key || 'کار');
  const shortTitle = rawTitle.length > 42 ? rawTitle.slice(0, 41) + '…' : rawTitle;
  const p = getSeriesPrices(item);
  const fmt = function (v) {
    if (!v) return 'تعیین نشده';
    return v.length > 35 ? v.slice(0, 34) + '…' : v;
  };
  return (
    '💰 Price | ' + shortTitle + '\n\n' +
    'Clean: ' + fmt(p.clean) + '\n' +
    'Type: ' + fmt(p.type) + '\n' +
    'Translation: ' + fmt(p.translation)
  );
}

function chapterButtonsForUser(url, state, userId, seriesKey) {
  const base = chapterButtons(url);
  if (seriesKey && state && userId) {
    const prefs = getUserNotifyPrefs(state, userId);
    const isFav = prefs.mode === 'selected' && prefs.series.includes(seriesKey);
    const hash = cacheKeyHash(seriesKey);
    base.inline_keyboard.push([
      {
        text: isFav ? '⭐ اعلان انتخابی' : '☆ اعلان انتخابی',
        callback_data: 'ntf:card:' + hash,
      },
      {
        text: '💰 Price',
        callback_data: 'price:show:' + hash,
      },
    ]);
  }
  return base;
}

function buildNotifyPage(state, userId, page) {
  const seriesMap = (state && state.series) || {};
  const entries = Object.entries(seriesMap).sort(function (a, b) {
    const tA = String((a[1] && a[1].title) || a[0]).toLowerCase();
    const tB = String((b[1] && b[1].title) || b[0]).toLowerCase();
    return tA.localeCompare(tB);
  });
  const prefs = getUserNotifyPrefs(state, userId);
  const selectedSet = new Set(prefs.series);

  let modeDesc = '🔔 <b>همه کارها</b> (اعلان همه چپترهای جدید برایت می‌آید)';
  if (prefs.mode === 'selected') {
    modeDesc = '⭐ <b>فقط کارهای انتخابی</b> (' + prefs.series.length + ' کار انتخاب‌شده)';
  } else if (prefs.mode === 'mute') {
    modeDesc = '🔕 <b>بی‌صدا</b> (هیچ اعلان چپتر جدیدی برایت نمی‌آید)';
  }

  const totalPages = Math.max(1, Math.ceil(entries.length / NOTIFY_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);

  const keyboard = [
    [
      { text: (prefs.mode === 'all' ? '✅ ' : '🔔 ') + 'همه', callback_data: 'ntf:mode:all:' + curPage },
      { text: (prefs.mode === 'selected' ? '✅ ' : '⭐ ') + 'انتخابی', callback_data: 'ntf:mode:selected:' + curPage },
      { text: (prefs.mode === 'mute' ? '✅ ' : '🔕 ') + 'بی‌صدا', callback_data: 'ntf:mode:mute:' + curPage },
    ],
  ];

  const lines = [
    '🔔 <b>تنظیم اعلان چپترهای جدید</b>',
    'وضعیت فعلی: ' + modeDesc,
  ];

  if (entries.length === 0) {
    lines.push('', 'هنوز مانگایی در لیست نیست.');
    return { text: lines.join('\n'), markup: { inline_keyboard: keyboard } };
  }

  lines.push(
    'صفحه ' + curPage + ' از ' + totalPages + ' • با زدن روی هر کار، حالت اعلان به «انتخابی» تغییر می‌کند:'
  );

  const start = (curPage - 1) * NOTIFY_PER_PAGE;
  const slice = entries.slice(start, start + NOTIFY_PER_PAGE);

  slice.forEach(function (pair) {
    const key = pair[0];
    const item = pair[1] || {};
    const title = String(item.title || key);
    const shortTitle = title.length > 44 ? title.slice(0, 43) + '…' : title;
    const isSel = selectedSet.has(key);
    keyboard.push([
      {
        text: (isSel ? '⭐ ' : '⬜ ') + shortTitle,
        callback_data: 'ntf:tog:' + cacheKeyHash(key) + ':' + curPage,
      },
    ]);
  });

  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) navRow.push({ text: '◀️ قبلی', callback_data: 'ntf:p:' + (curPage - 1) });
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) navRow.push({ text: 'بعدی ▶️', callback_data: 'ntf:p:' + (curPage + 1) });
    keyboard.push(navRow);
  }

  if (prefs.series.length > 0) {
    keyboard.push([{ text: '🗑 پاک کردن لیست انتخابی (' + prefs.series.length + ')', callback_data: 'ntf:clear:' + curPage }]);
  }

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function makeEditStartPayload(key) {
  return 'e_' + cacheKeyHash(key);
}

function buildEditFilterHub(state) {
  const seriesMap = (state && state.series) || {};
  const foldersMap = (state && state.folders && typeof state.folders === 'object' && !Array.isArray(state.folders))
    ? state.folders
    : {};
  const folders = getSortedFolders(state);
  const counts = countWorksByFolder(seriesMap, foldersMap);

  if (counts.total === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  let noPriceCount = 0;
  Object.values(seriesMap).forEach(function (it) {
    if (it && typeof it === 'object' && !hasAnyPrice(it)) noPriceCount++;
  });

  const lines = [
    '✏️ <b>ویرایش کار — فیلتر سریع</b>',
    'کل کارها: ' + counts.total + ' مورد • بدون Price: ' + noPriceCount + ' مورد',
    '',
    'پوشه یا فیلتر مورد نظرت رو انتخاب کن (یا مستقیم با اسم جستجو کن):',
  ];

  const keyboard = [
    [{ text: '🔍 جستجو با اسم', callback_data: 'ed:search' }],
    [
      { text: '📚 همه کارها (' + counts.total + ')', callback_data: 'ed:v:all:1' },
      { text: '⬜ بدون Price (' + noPriceCount + ')', callback_data: 'ed:v:noprice:1' },
    ],
  ];

  let row = [];
  folders.forEach(function (f) {
    const cnt = counts.byFolder[f.id] || 0;
    const rawName = String(f.name || '');
    const shortName = rawName.length > 18 ? rawName.slice(0, 17) + '…' : rawName;
    row.push({ text: '📁 ' + shortName + ' (' + cnt + ')', callback_data: 'ed:v:' + f.id + ':1' });
    if (row.length === 2) {
      keyboard.push(row);
      row = [];
    }
  });
  if (row.length > 0) keyboard.push(row);

  if (counts.uncategorized > 0) {
    keyboard.push([
      { text: '📂 بدون پوشه (' + counts.uncategorized + ')', callback_data: 'ed:v:none:1' },
    ]);
  }

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function buildEditListPage(seriesMap, page, filterId, foldersMap, botUsername) {
  const fMap = (foldersMap && typeof foldersMap === 'object' && !Array.isArray(foldersMap)) ? foldersMap : {};
  const activeFilter = filterId || 'all';
  const allEntries = Object.entries(seriesMap || {});
  if (allEntries.length === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  let filtered = allEntries;
  let headerLabel = 'همه کارها';
  if (activeFilter === 'noprice') {
    filtered = allEntries.filter(function (pair) {
      return pair[1] && !hasAnyPrice(pair[1]);
    });
    headerLabel = 'بدون Price';
  } else if (activeFilter === 'none') {
    filtered = allEntries.filter(function (pair) {
      const it = pair[1] || {};
      const fid = it.folder_id ? String(it.folder_id) : '';
      return !fid || !fMap[fid];
    });
    headerLabel = 'بدون پوشه';
  } else if (activeFilter !== 'all') {
    const folder = fMap[activeFilter];
    filtered = allEntries.filter(function (pair) {
      const it = pair[1] || {};
      return String(it.folder_id || '') === String(activeFilter);
    });
    headerLabel = 'پوشه «' + escapeHtml((folder && folder.name) || 'پوشه') + '»';
  }

  const keyboard = [
    [
      { text: '🔍 جستجو با اسم', callback_data: 'ed:search' },
      { text: '📁 فیلتر / پوشه‌ها', callback_data: 'ed:hub' },
    ],
  ];

  if (filtered.length === 0) {
    if (activeFilter !== 'all') {
      keyboard.push([{ text: '📚 نمایش همه کارها', callback_data: 'ed:v:all:1' }]);
    }
    return {
      text: '✏️ <b>ویرایش کار — ' + headerLabel + '</b>\n\nموردی در این بخش پیدا نشد.',
      markup: { inline_keyboard: keyboard },
    };
  }

  const sorted = filtered.sort(function (a, b) {
    const tA = String((a[1] && a[1].title) || a[0]).toLowerCase();
    const tB = String((b[1] && b[1].title) || b[0]).toLowerCase();
    return tA.localeCompare(tB);
  });

  const totalPages = Math.max(1, Math.ceil(sorted.length / EDIT_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * EDIT_PER_PAGE;
  const slice = sorted.slice(start, start + EDIT_PER_PAGE);

  const lines = [
    '✏️ <b>ویرایش کار — ' + headerLabel + ' (' + sorted.length + ' مورد)</b>',
    'صفحه ' + curPage + ' از ' + totalPages + ' • روی اسم کار بزن تا ویرایشش کنی (💰 = قیمت دارد):',
    '',
  ];

  let fallbackRow = [];
  slice.forEach(function (pair, i) {
    const key = pair[0];
    const item = pair[1] || {};
    const num = start + i + 1;
    const title = escapeHtml(item.title || key);
    const priceTag = hasAnyPrice(item) ? ' 💰' : '';
    if (botUsername) {
      const deepLink = 'https://t.me/' + botUsername + '?start=' + makeEditStartPayload(key);
      lines.push('<b>' + num + '. <a href="' + deepLink + '">' + title + '</a></b>' + priceTag);
    } else {
      lines.push('<b>' + num + '. ' + title + '</b>' + priceTag);
      fallbackRow.push({ text: '✏️ #' + num, callback_data: 'ed:pick:' + cacheKeyHash(key) + ':' + curPage + ':' + activeFilter });
      if (fallbackRow.length === 2) {
        keyboard.push(fallbackRow);
        fallbackRow = [];
      }
    }
  });
  if (fallbackRow.length > 0) keyboard.push(fallbackRow);

  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) navRow.push({ text: '◀️ قبلی', callback_data: 'ed:v:' + activeFilter + ':' + (curPage - 1) });
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) navRow.push({ text: 'بعدی ▶️', callback_data: 'ed:v:' + activeFilter + ':' + (curPage + 1) });
    keyboard.push(navRow);
  }

  if (activeFilter !== 'all') {
    keyboard.push([{ text: '📚 نمایش همه کارها', callback_data: 'ed:v:all:1' }]);
  }

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function buildEditDetailView(key, item, page, foldersMap, filterId) {
  const hash = cacheKeyHash(key);
  const fId = filterId || 'all';
  const title = escapeHtml((item && item.title) || key);
  const titleFa = escapeHtml((item && item.title_fa) || 'تعیین نشده');
  const url = escapeHtml((item && item.url) || '-');
  const lastCh = escapeHtml((item && item.last_chapter) || '-');
  const posterTxt = item && item.poster_file_id ? '✅ دارد' : '⬜ ندارد';
  const fMap = foldersMap || {};
  const fid = item && item.folder_id ? String(item.folder_id) : '';
  const folderTxt = (fid && fMap[fid] && fMap[fid].name) ? escapeHtml(fMap[fid].name) : 'بدون پوشه';
  const p = getSeriesPrices(item);
  const priceBlock =
    '💰 <b>Price:</b>\n' +
    '  • Clean: ' + escapeHtml(p.clean || 'تعیین نشده') + '\n' +
    '  • Type: ' + escapeHtml(p.type || 'تعیین نشده') + '\n' +
    '  • Translation: ' + escapeHtml(p.translation || 'تعیین نشده');
  const text =
    '✏️ <b>ویرایش کار</b>\n\n' +
    '📚 <b>اسم فعلی:</b> ' + title + '\n' +
    '🇮🇷 <b>اسم فارسی:</b> ' + titleFa + '\n' +
    '🔗 <b>لینک فعلی:</b> <code>' + url + '</code>\n' +
    '📁 <b>پوشه:</b> ' + folderTxt + '\n' +
    priceBlock + '\n' +
    '📖 <b>آخرین چپتر:</b> ' + lastCh + '\n' +
    '🖼 <b>پوستر:</b> ' + posterTxt + '\n\n' +
    'کدام مورد را می‌خواهی ویرایش کنی؟ (پوستر و آخرین چپتر حفظ می‌شوند)';
  const markup = {
    inline_keyboard: [
      [
        { text: '📝 تغییر اسم', callback_data: 'ed:title:' + hash + ':' + page + ':' + fId },
        { text: '🇮🇷 اسم فارسی', callback_data: 'ed:farsi:' + hash + ':' + page + ':' + fId },
      ],
      [
        { text: '🔗 تغییر لینک', callback_data: 'ed:url:' + hash + ':' + page + ':' + fId },
        { text: '📁 تغییر پوشه', callback_data: 'ed:fld:' + hash + ':' + page + ':' + fId },
      ],
      [{ text: '💰 تنظیم Price', callback_data: 'ed:pr:' + hash + ':' + page + ':' + fId }],
      [{ text: '🔙 بازگشت به لیست', callback_data: 'ed:v:' + fId + ':' + page }],
    ],
  };
  return { text: text, markup: markup };
}

function buildEditPriceView(key, item, page, filterId) {
  const hash = cacheKeyHash(key);
  const fId = filterId || 'all';
  const title = escapeHtml((item && item.title) || key);
  const p = getSeriesPrices(item);
  const text =
    '💰 <b>تنظیم Price</b>\n\n' +
    '📚 <b>کار:</b> ' + title + '\n\n' +
    '• <b>Clean:</b> ' + escapeHtml(p.clean || 'تعیین نشده') + '\n' +
    '• <b>Type:</b> ' + escapeHtml(p.type || 'تعیین نشده') + '\n' +
    '• <b>Translation:</b> ' + escapeHtml(p.translation || 'تعیین نشده') + '\n\n' +
    'برای تعیین یا ویرایش قیمت هر بخش روی دکمه‌اش بزن:';
  const rows = [
    [
      { text: '🧹 Clean', callback_data: 'ed:prset:' + hash + ':clean:' + page + ':' + fId },
      { text: '🔤 Type', callback_data: 'ed:prset:' + hash + ':type:' + page + ':' + fId },
    ],
    [
      { text: '🌐 Translation', callback_data: 'ed:prset:' + hash + ':translation:' + page + ':' + fId },
    ],
  ];
  if (hasAnyPrice(item)) {
    rows.push([{ text: '🗑 پاک کردن همه قیمت‌ها', callback_data: 'ed:prclr:' + hash + ':' + page + ':' + fId }]);
  }
  rows.push([{ text: '🔙 بازگشت به ویرایش کار', callback_data: 'ed:pick:' + hash + ':' + page + ':' + fId }]);
  return { text: text, markup: { inline_keyboard: rows } };
}

function buildBroadcastPreviewText(draft, recipientCount) {
  const kindLabel = draft.kind === 'photo'
    ? '🖼 عکس'
    : (draft.kind === 'document' ? '📎 فایل' : '📝 متن');
  const body = draft.kind === 'text' ? (draft.text || '') : (draft.caption || '(بدون کپشن)');
  const shortBody = body.length > 600 ? body.slice(0, 599) + '…' : body;
  return (
    '📋 <b>تایید ارسال پیام همگانی</b>\n\n' +
    '👥 <b>گیرندگان:</b> ' + recipientCount + ' عضو تاییدشده\n' +
    '📌 <b>نوع پیام:</b> ' + kindLabel + '\n\n' +
    '💬 <b>پیش‌نمایش:</b>\n' + escapeHtml(shortBody) + '\n\n' +
    'آیا برای همه اعضا ارسال شود؟'
  );
}

function makeFolderId() {
  return 'f' + Date.now().toString(36).slice(-4) + Math.floor(Math.random() * 1296).toString(36).padStart(2, '0');
}

function ensureFoldersState(state) {
  if (!state.folders || typeof state.folders !== 'object' || Array.isArray(state.folders)) {
    state.folders = {};
    return true;
  }
  return false;
}

function getSortedFolders(state) {
  const map = (state && state.folders && typeof state.folders === 'object' && !Array.isArray(state.folders))
    ? state.folders
    : {};
  return Object.values(map)
    .filter(function (f) { return f && f.id && f.name; })
    .sort(function (a, b) {
      const ca = Number(a.created_at) || 0;
      const cb = Number(b.created_at) || 0;
      if (ca !== cb) return ca - cb;
      return String(a.name || '').localeCompare(String(b.name || ''));
    });
}

function countWorksByFolder(seriesMap, foldersMap) {
  const byFolder = {};
  let uncategorized = 0;
  let total = 0;
  const fMap = foldersMap || {};
  Object.values(seriesMap || {}).forEach(function (item) {
    if (!item || typeof item !== 'object') return;
    total++;
    const fid = item.folder_id ? String(item.folder_id) : '';
    if (fid && fMap[fid]) {
      byFolder[fid] = (byFolder[fid] || 0) + 1;
    } else {
      uncategorized++;
    }
  });
  return { byFolder: byFolder, uncategorized: uncategorized, total: total };
}

function buildChaptersHub(state) {
  const seriesMap = (state && state.series) || {};
  const foldersMap = (state && state.folders && typeof state.folders === 'object' && !Array.isArray(state.folders))
    ? state.folders
    : {};
  const folders = getSortedFolders(state);
  const counts = countWorksByFolder(seriesMap, foldersMap);

  if (counts.total === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  const lines = [
    '📌 <b>آخرین چپترها — انتخاب پوشه</b>',
    'کل کارها: ' + counts.total + ' مورد • ' + folders.length + ' پوشه',
    '',
    'پوشه مورد نظرت رو انتخاب کن:',
  ];

  const keyboard = [
    [{ text: '📚 همه کارها (' + counts.total + ')', callback_data: 'chf:v:all:1' }],
  ];

  let row = [];
  folders.forEach(function (f) {
    const cnt = counts.byFolder[f.id] || 0;
    const rawName = String(f.name || '');
    const shortName = rawName.length > 18 ? rawName.slice(0, 17) + '…' : rawName;
    row.push({ text: '📁 ' + shortName + ' (' + cnt + ')', callback_data: 'chf:v:' + f.id + ':1' });
    if (row.length === 2) {
      keyboard.push(row);
      row = [];
    }
  });
  if (row.length > 0) keyboard.push(row);

  if (counts.uncategorized > 0) {
    keyboard.push([
      { text: '📂 بدون پوشه (' + counts.uncategorized + ')', callback_data: 'chf:v:none:1' },
    ]);
  }

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function buildFoldersAdminPage(state, page) {
  const seriesMap = (state && state.series) || {};
  const foldersMap = (state && state.folders && typeof state.folders === 'object' && !Array.isArray(state.folders))
    ? state.folders
    : {};
  const folders = getSortedFolders(state);
  const counts = countWorksByFolder(seriesMap, foldersMap);

  if (folders.length === 0) {
    return {
      text:
        '📁 <b>مدیریت پوشه‌ها</b>\n\n' +
        'هنوز هیچ پوشه‌ای نساخته‌ای.\n' +
        'با ساخت پوشه، بخش «📌 آخرین چپترها» به‌صورت پوشه‌بندی‌شده برای اعضا نمایش داده می‌شود.',
      markup: {
        inline_keyboard: [
          [{ text: '➕ ساخت پوشه جدید', callback_data: 'fld:new' }],
        ],
      },
    };
  }

  const totalPages = Math.max(1, Math.ceil(folders.length / FOLDERS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * FOLDERS_PER_PAGE;
  const slice = folders.slice(start, start + FOLDERS_PER_PAGE);

  const lines = [
    '📁 <b>مدیریت پوشه‌ها (' + folders.length + ' پوشه)</b>',
    'صفحه ' + curPage + ' از ' + totalPages + ' • کارهای بدون پوشه: ' + counts.uncategorized + ' مورد',
    '',
    'روی هر پوشه بزن تا کارهای داخلش را اضافه/حذف کنی یا اسمش را تغییر بدهی:',
  ];

  const keyboard = [];
  slice.forEach(function (f, i) {
    const num = start + i + 1;
    const cnt = counts.byFolder[f.id] || 0;
    const rawName = String(f.name || '');
    const shortName = rawName.length > 32 ? rawName.slice(0, 31) + '…' : rawName;
    keyboard.push([
      {
        text: '📁 ' + num + '. ' + shortName + ' (' + cnt + ' کار)',
        callback_data: 'fld:open:' + f.id + ':' + curPage,
      },
    ]);
  });

  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) navRow.push({ text: '◀️ قبلی', callback_data: 'fld:list:' + (curPage - 1) });
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) navRow.push({ text: 'بعدی ▶️', callback_data: 'fld:list:' + (curPage + 1) });
    keyboard.push(navRow);
  }

  keyboard.push([{ text: '➕ ساخت پوشه جدید', callback_data: 'fld:new' }]);

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function buildFolderDetailPage(state, folderId, listPage) {
  const foldersMap = (state && state.folders) || {};
  const folder = foldersMap[folderId];
  if (!folder) {
    return buildFoldersAdminPage(state, listPage || 1);
  }

  const seriesMap = (state && state.series) || {};
  const works = Object.entries(seriesMap)
    .filter(function (pair) { return pair[1] && String(pair[1].folder_id || '') === String(folderId); })
    .sort(function (a, b) {
      return String((a[1] && a[1].title) || a[0]).toLowerCase()
        .localeCompare(String((b[1] && b[1].title) || b[0]).toLowerCase());
    });

  const lines = [
    '📁 <b>پوشه: ' + escapeHtml(folder.name) + '</b>',
    '📚 تعداد کارهای داخل این پوشه: <b>' + works.length + ' مورد</b>',
  ];

  if (works.length > 0) {
    lines.push('');
    works.slice(0, 12).forEach(function (pair, idx) {
      lines.push((idx + 1) + '. ' + escapeHtml((pair[1] && pair[1].title) || pair[0]));
    });
    if (works.length > 12) {
      lines.push('… و ' + (works.length - 12) + ' مورد دیگر');
    }
  } else {
    lines.push('', 'هنوز کاری در این پوشه نیست. از دکمه زیر کارها را به این پوشه اضافه کن:');
  }

  const backPage = listPage || 1;
  return {
    text: lines.join('\n'),
    markup: {
      inline_keyboard: [
        [{ text: '📚 افزودن / حذف کارها', callback_data: 'fld:items:' + folderId + ':1' }],
        [
          { text: '✏️ تغییر اسم پوشه', callback_data: 'fld:ren:' + folderId + ':' + backPage },
          { text: '🗑 حذف پوشه', callback_data: 'fld:delask:' + folderId + ':' + backPage },
        ],
        [{ text: '🔙 بازگشت به لیست پوشه‌ها', callback_data: 'fld:list:' + backPage }],
      ],
    },
  };
}

function buildFolderItemsPage(state, folderId, page) {
  const foldersMap = (state && state.folders) || {};
  const folder = foldersMap[folderId];
  if (!folder) {
    return buildFoldersAdminPage(state, 1);
  }

  const seriesMap = (state && state.series) || {};
  const entries = Object.entries(seriesMap).sort(function (a, b) {
    return String((a[1] && a[1].title) || a[0]).toLowerCase()
      .localeCompare(String((b[1] && b[1].title) || b[0]).toLowerCase());
  });

  if (entries.length === 0) {
    return {
      text: '📁 <b>' + escapeHtml(folder.name) + '</b>\n\nهنوز مانگایی در ربات ثبت نشده است.',
      markup: {
        inline_keyboard: [[{ text: '🔙 بازگشت به پوشه', callback_data: 'fld:open:' + folderId + ':1' }]],
      },
    };
  }

  const inCount = entries.filter(function (pair) {
    return pair[1] && String(pair[1].folder_id || '') === String(folderId);
  }).length;

  const totalPages = Math.max(1, Math.ceil(entries.length / FOLDER_ITEMS_PER_PAGE));
  const curPage = Math.min(Math.max(1, page || 1), totalPages);
  const start = (curPage - 1) * FOLDER_ITEMS_PER_PAGE;
  const slice = entries.slice(start, start + FOLDER_ITEMS_PER_PAGE);

  const lines = [
    '📚 <b>انتخاب کارهای پوشه «' + escapeHtml(folder.name) + '» (' + inCount + ' مورد)</b>',
    'صفحه ' + curPage + ' از ' + totalPages + ' • روی هر کار بزن تا اضافه/حذف شود:',
    '(✅ در این پوشه | 📁 در پوشه دیگر | ⬜ بدون پوشه)',
  ];

  const keyboard = [];
  slice.forEach(function (pair) {
    const key = pair[0];
    const item = pair[1] || {};
    const title = String(item.title || key);
    const curFid = item.folder_id ? String(item.folder_id) : '';
    let prefix = '⬜ ';
    let suffix = '';
    if (curFid === String(folderId)) {
      prefix = '✅ ';
    } else if (curFid && foldersMap[curFid]) {
      prefix = '📁 ';
      const otherName = String(foldersMap[curFid].name || '');
      const shortOther = otherName.length > 12 ? otherName.slice(0, 11) + '…' : otherName;
      suffix = ' (' + shortOther + ')';
    }
    const maxTitleLen = suffix ? 28 : 42;
    const shortTitle = title.length > maxTitleLen ? title.slice(0, maxTitleLen - 1) + '…' : title;
    keyboard.push([
      {
        text: prefix + shortTitle + suffix,
        callback_data: 'fld:tog:' + folderId + ':' + cacheKeyHash(key) + ':' + curPage,
      },
    ]);
  });

  if (totalPages > 1) {
    const navRow = [];
    if (curPage > 1) navRow.push({ text: '◀️ قبلی', callback_data: 'fld:items:' + folderId + ':' + (curPage - 1) });
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) navRow.push({ text: 'بعدی ▶️', callback_data: 'fld:items:' + folderId + ':' + (curPage + 1) });
    keyboard.push(navRow);
  }

  keyboard.push([{ text: '🔙 بازگشت به پوشه', callback_data: 'fld:open:' + folderId + ':1' }]);

  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function buildEditFolderPickerView(key, item, page, state, filterId) {
  const hash = cacheKeyHash(key);
  const fId = filterId || 'all';
  const folders = getSortedFolders(state);
  const curFid = item && item.folder_id ? String(item.folder_id) : '';
  const title = escapeHtml((item && item.title) || key);

  const lines = [
    '📁 <b>تغییر پوشه کار</b>',
    '',
    '📚 <b>کار:</b> ' + title,
  ];

  const keyboard = [];
  if (folders.length === 0) {
    lines.push('', 'هنوز پوشه‌ای ساخته نشده است. ابتدا از «📁 مدیریت پوشه‌ها» یک پوشه بساز.');
  } else {
    lines.push('', 'پوشه جدید این کار را انتخاب کن:');
    folders.forEach(function (f) {
      const isCur = curFid === String(f.id);
      const rawName = String(f.name || '');
      const shortName = rawName.length > 36 ? rawName.slice(0, 35) + '…' : rawName;
      keyboard.push([
        {
          text: (isCur ? '✅ ' : '📁 ') + shortName,
          callback_data: 'ed:setfld:' + hash + ':' + f.id + ':' + page + ':' + fId,
        },
      ]);
    });
    keyboard.push([
      {
        text: (!curFid ? '✅ ' : '⬜ ') + 'بدون پوشه',
        callback_data: 'ed:setfld:' + hash + ':none:' + page + ':' + fId,
      },
    ]);
  }

  keyboard.push([{ text: '🔙 بازگشت', callback_data: 'ed:pick:' + hash + ':' + page + ':' + fId }]);
  return {
    text: lines.join('\n'),
    markup: { inline_keyboard: keyboard },
  };
}

function buildChaptersPage(seriesMap, page, botUsername, filterId, foldersMap) {
  const fMap = (foldersMap && typeof foldersMap === 'object' && !Array.isArray(foldersMap)) ? foldersMap : {};
  const activeFilter = filterId || 'all';
  const hasFolders = Object.keys(fMap).length > 0;
  const allEntries = Object.entries(seriesMap || {});

  if (allEntries.length === 0) {
    return { text: 'هنوز مانگایی در لیست نیست.', markup: null };
  }

  let filtered = allEntries;
  let headerTitle = '📌 <b>آخرین چپترها';
  if (activeFilter === 'none') {
    filtered = allEntries.filter(function (pair) {
      const it = pair[1] || {};
      const fid = it.folder_id ? String(it.folder_id) : '';
      return !fid || !fMap[fid];
    });
    headerTitle = '📂 <b>بدون پوشه';
  } else if (activeFilter !== 'all') {
    const folder = fMap[activeFilter];
    filtered = allEntries.filter(function (pair) {
      const it = pair[1] || {};
      return String(it.folder_id || '') === String(activeFilter);
    });
    headerTitle = '📁 <b>' + escapeHtml((folder && folder.name) || 'پوشه');
  } else if (hasFolders) {
    headerTitle = '📚 <b>همه کارها';
  }

  if (filtered.length === 0) {
    const emptyText = headerTitle + '</b>\n\nهنوز کاری در این پوشه قرار نگرفته است.';
    const emptyMarkup = hasFolders
      ? { inline_keyboard: [[{ text: '🔙 بازگشت به پوشه‌ها', callback_data: 'chf:hub' }]] }
      : null;
    return { text: emptyText, markup: emptyMarkup };
  }

  const sorted = filtered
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
    headerTitle + ' (' + sorted.length + ' مورد)</b>',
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
      navRow.push({ text: '◀️ قبلی', callback_data: 'chf:v:' + activeFilter + ':' + (curPage - 1) });
    }
    navRow.push({ text: curPage + ' / ' + totalPages, callback_data: 'noop' });
    if (curPage < totalPages) {
      navRow.push({ text: 'بعدی ▶️', callback_data: 'chf:v:' + activeFilter + ':' + (curPage + 1) });
    }
    keyboard.push(navRow);
  }

  if (hasFolders) {
    keyboard.push([{ text: '🔙 بازگشت به پوشه‌ها', callback_data: 'chf:hub' }]);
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
    'صفحه ' + curPage + ' از ' + totalPages + ' • بخشی از اسم فارسی یا انگلیسی کار را بفرستید یا برای کپی روی اسم بزنید (لغو: /cancel):',
    '',
  ];

  slice.forEach(function (pair, i) {
    const key = pair[0];
    const item = pair[1] || {};
    const num = start + i + 1;
    const title = escapeHtml(item.title || key);
    const faPart = item.title_fa ? ('\n└ <code>' + escapeHtml(item.title_fa) + '</code>') : '';
    lines.push('<b>' + num + '.</b> <code>' + title + '</code>' + faPart);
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

async function fetchGistFileText(env, filename) {
  const r = await fetch('https://api.github.com/gists/' + env.GIST_ID, {
    headers: {
      'Authorization': 'token ' + env.GIST_TOKEN,
      'Accept': 'application/vnd.github+json',
      'User-Agent': 'manga-bot',
    },
  });
  if (!r.ok) {
    throw new Error('Gist load failed (' + filename + '): HTTP ' + r.status);
  }
  const data = await r.json();
  if (!data || typeof data.files !== 'object' || data.files === null) {
    throw new Error('Gist response missing files object (' + filename + ')');
  }
  const file = data.files[filename];
  if (!file) return null;
  if (file.truncated && file.raw_url) {
    let rawResp = await fetch(file.raw_url, {
      headers: {
        'Authorization': 'token ' + env.GIST_TOKEN,
        'User-Agent': 'manga-bot',
      },
    });
    if (!rawResp.ok) {
      rawResp = await fetch(file.raw_url, {
        headers: { 'User-Agent': 'manga-bot' },
      });
    }
    if (!rawResp.ok) {
      throw new Error('Gist raw load failed (' + filename + '): HTTP ' + rawResp.status);
    }
    return await rawResp.text();
  }
  return typeof file.content === 'string' ? file.content : null;
}

async function patchGistFileText(env, filename, content) {
  const r = await fetch('https://api.github.com/gists/' + env.GIST_ID, {
    method: 'PATCH',
    headers: {
      'Authorization': 'token ' + env.GIST_TOKEN,
      'Accept': 'application/vnd.github+json',
      'User-Agent': 'manga-bot',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      files: { [filename]: { content: content } },
    }),
  });
  if (!r.ok) {
    throw new Error('Gist save failed (' + filename + '): HTTP ' + r.status);
  }
}

async function loadState(env) {
  const raw = await fetchGistFileText(env, 'state.json');
  if (raw === null) return { series: {}, subscribers: [] };
  const parsed = JSON.parse(raw);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('Invalid state.json payload');
  }
  return parsed;
}

async function saveState(env, state) {
  await patchGistFileText(env, 'state.json', JSON.stringify(state, null, 2));
}

async function loadDownloads(env) {
  const raw = await fetchGistFileText(env, DOWNLOADS_FILE);
  if (raw === null || !String(raw).trim()) return {};
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return {};
    }
    return parsed;
  } catch (e) {
    console.error('Corrupted downloads.json, falling back to {}:', e);
    return {};
  }
}

async function safeClearChatDrafts(env, chatId) {
  try {
    const downloads = await loadDownloads(env);
    if (clearChatDrafts(downloads, chatId)) {
      await saveDownloads(env, downloads);
    }
  } catch (e) {
    console.error('safeClearChatDrafts error:', e);
  }
}

async function saveDownloads(env, downloads) {
  await patchGistFileText(env, DOWNLOADS_FILE, JSON.stringify(downloads, null, 2));
}

async function loadNewsData(env) {
  const raw = await fetchGistFileText(env, NEWS_FILE);
  if (raw === null) return { pending: {}, seen_hashes: [], mu_cache: {}, last_run: 0 };
  const parsed = JSON.parse(raw);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { pending: {}, seen_hashes: [], mu_cache: {}, last_run: 0 };
  }
  if (!parsed.pending || typeof parsed.pending !== 'object') parsed.pending = {};
  if (!Array.isArray(parsed.seen_hashes)) parsed.seen_hashes = [];
  if (!parsed.mu_cache || typeof parsed.mu_cache !== 'object') parsed.mu_cache = {};
  return parsed;
}

async function saveNewsData(env, newsData) {
  await patchGistFileText(env, NEWS_FILE, JSON.stringify(newsData, null, 2));
}

async function sendMessage(env, chatId, text, markup, parseMode, replyToId) {
  const payload = { chat_id: String(chatId), text: text, disable_web_page_preview: true };
  if (markup) payload.reply_markup = markup;
  if (parseMode) payload.parse_mode = parseMode;
  if (replyToId) payload.reply_to_message_id = replyToId;
  try {
    const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/sendMessage', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    return d && d.ok && d.result ? d.result : null;
  } catch (e) {
    console.error('sendMessage error:', e);
    return null;
  }
}

async function sendPhoto(env, chatId, photoId, caption, markup) {
  const payload = { chat_id: String(chatId), photo: photoId };
  if (caption) payload.caption = caption;
  if (markup) payload.reply_markup = markup;
  try {
    const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/sendPhoto', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    return d && d.ok ? d.result : null;
  } catch (e) {
    console.error('sendPhoto error:', e);
    return null;
  }
}

async function sendSeriesCard(env, chatId, item, state, seriesKey) {
  const targetUrl = item.last_url || item.url;
  const foldersMap = (state && state.folders && typeof state.folders === 'object') ? state.folders : {};
  const folderName = (item.folder_id && foldersMap[item.folder_id] && foldersMap[item.folder_id].name)
    ? foldersMap[item.folder_id].name
    : '';
  const cardText =
    '📚 مشخصات کار\n\n' +
    (item.title || 'Manga') + '\n' +
    (item.last_chapter || 'Chapter') +
    (folderName ? '\n📁 پوشه: ' + folderName : '');
  const markup = isHttpUrl(targetUrl)
    ? chapterButtonsForUser(targetUrl, state, chatId, seriesKey)
    : null;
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
  try {
    const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/editMessageText', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return r.ok;
  } catch (e) {
    console.error('editMessageText error:', e);
    return false;
  }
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
  try {
    const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/editMessageReplyMarkup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chat_id: String(chatId),
        message_id: messageId,
        reply_markup: markup,
      }),
    });
    return r.ok;
  } catch (e) {
    console.error('editMessageReplyMarkup error:', e);
    return false;
  }
}

async function answerCallback(env, callbackId, text, showAlert) {
  const payload = { callback_query_id: callbackId };
  if (text) payload.text = text;
  if (showAlert) payload.show_alert = true;
  try {
    const r = await fetch('https://api.telegram.org/bot' + env.TELEGRAM_TOKEN + '/answerCallbackQuery', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    return r.ok;
  } catch (e) {
    console.error('answerCallback error:', e);
    return false;
  }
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
  try {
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
            smart_mode: payload.smartMode ? 'true' : '',
          },
        }),
      }
    );
  } catch (e) {
    console.error('triggerDownloadWorkflow error:', e);
    return { ok: false, status: 0 };
  }
}

async function triggerNewsWorkflow(env, payload) {
  try {
    return await fetch(
      'https://api.github.com/repos/' + env.GITHUB_REPO + '/actions/workflows/news.yml/dispatches',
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
            chat_id: String(payload.chatId || ''),
            manual_trigger: payload.manualTrigger ? 'true' : 'false',
            cleanup_msg_ids: payload.cleanupMsgIds || '',
          },
        }),
      }
    );
  } catch (e) {
    console.error('triggerNewsWorkflow error:', e);
    return { ok: false, status: 0 };
  }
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

  if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
    await answerCallback(env, cb.id, 'تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.', true);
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

  const prevCooldown = Object.prototype.hasOwnProperty.call(cooldowns, fromId) ? cooldowns[fromId] : undefined;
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
    await rollbackDownloads(env, function (fresh) {
      if (fresh[batchKey] && fresh[batchKey].status === 'pending') {
        delete fresh[batchKey];
      }
      restoreCooldown(fresh, '_batch_cooldowns', fromId, prevCooldown);
    });
    await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
    await sendMessage(env, chatId, '❌ خطا در شروع دانلود گروهی (کد ' + res.status + ')');
  }
}

async function handleCallback(cb, env) {
  const data = cb.data || '';
  const fromId = String((cb.from && cb.from.id) || '');
  const chatId = String((cb.message && cb.message.chat && cb.message.chat.id) || fromId);
  const messageId = cb.message && cb.message.message_id;
  const isOwner = isAdminUser(env, fromId, chatId);
  let isAdmin = isOwner;
  if (!isOwner && data !== 'noop' && data !== 'join:req') {
    try {
      const roleState = await loadState(env);
      if (isManagerUser(roleState, fromId || chatId, env.ADMIN_CHAT_ID)) {
        isAdmin = true;
      }
    } catch (e) {}
  }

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
        const view = buildMembersPage(state, 'pending', page, env.ADMIN_CHAT_ID, isOwner);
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
      const view = buildMembersPage(state, 'pending', page, env.ADMIN_CHAT_ID, isOwner);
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
      const view = buildMembersPage(state, 'pending', page, env.ADMIN_CHAT_ID, isOwner);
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
    const rawTab = parts[2] || 'approved';
    const tab = rawTab === 'pending' ? 'pending' : (rawTab === 'managers' ? 'managers' : 'approved');
    if (tab === 'managers' && !isOwner) {
      await answerCallback(env, cb.id, 'فقط ادمین اصلی می‌تواند مدیران را مدیریت کند.', true);
      return;
    }
    const page = parseInt(parts[3], 10) || 1;
    const state = await loadState(env);
    if (ensureAccessState(state, env.ADMIN_CHAT_ID)) {
      await saveState(env, state);
    }
    const view = buildMembersPage(state, tab, page, env.ADMIN_CHAT_ID, isOwner);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('mem:mgradd:') || data.startsWith('mem:mgrdel:')) {
    if (!isOwner) {
      await answerCallback(env, cb.id, 'فقط ادمین اصلی می‌تواند مدیر انتخاب یا حذف کند.', true);
      return;
    }
    const isAdd = data.startsWith('mem:mgradd:');
    const parts = data.split(':');
    const targetId = String(parts[2] || '').trim();
    const page = parseInt(parts[3], 10) || 1;
    if (!targetId || targetId === String(env.ADMIN_CHAT_ID)) {
      await answerCallback(env, cb.id, 'شناسه نامعتبر است.', true);
      return;
    }
    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const mgrs = (state.managers || []).map(String);
    if (isAdd) {
      if (!state.approved_users[targetId]) {
        await answerCallback(env, cb.id, 'این کاربر در لیست اعضای تاییدشده نیست.', true);
        return;
      }
      if (!mgrs.includes(targetId)) {
        mgrs.push(targetId);
        state.managers = mgrs;
        await saveState(env, state);
        await sendMessage(
          env,
          targetId,
          '👑 شما توسط ادمین اصلی به عنوان <b>مدیر ربات</b> انتخاب شدید!\n\nاز منوی پایین به پنل مدیریت (همه بخش‌ها به جز بررسی اخبار) دسترسی دارید.',
          mainMenuKeyboard(true),
          'HTML'
        );
      }
      if (messageId) {
        const view = buildMembersPage(state, 'managers', page, env.ADMIN_CHAT_ID, isOwner);
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, '👑 کاربر به عنوان مدیر انتخاب شد');
    } else {
      const existed = mgrs.includes(targetId);
      state.managers = mgrs.filter(function (x) { return x !== targetId; });
      if (existed) {
        await saveState(env, state);
        await sendMessage(
          env,
          targetId,
          'ℹ️ دسترسی مدیریت شما توسط ادمین اصلی برداشته شد. همچنان به عنوان عضو عادی می‌توانید از ربات استفاده کنید.',
          mainMenuKeyboard(false)
        );
      }
      if (messageId) {
        const view = buildMembersPage(state, 'managers', page, env.ADMIN_CHAT_ID, isOwner);
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, existed ? '🗑 از لیست مدیران حذف شد' : 'این کاربر مدیر نبود.');
    }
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
        const view = buildMembersPage(state, 'approved', page, env.ADMIN_CHAT_ID, isOwner);
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, 'این کاربر دیگر در لیست اعضا نیست.');
      return;
    }
    if (!isOwner && isManagerUser(state, targetId, env.ADMIN_CHAT_ID)) {
      await answerCallback(env, cb.id, 'فقط ادمین اصلی می‌تواند دسترسی یک مدیر را لغو کند.', true);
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
    if (!isOwner && isManagerUser(state, targetId, env.ADMIN_CHAT_ID)) {
      await answerCallback(env, cb.id, 'فقط ادمین اصلی می‌تواند دسترسی یک مدیر را لغو کند.', true);
      return;
    }
    delete state.approved_users[targetId];
    delete state.join_requests[targetId];
    state.managers = (state.managers || []).map(String).filter(function (x) {
      return x !== targetId;
    });
    if (state.user_prefs && state.user_prefs[targetId]) delete state.user_prefs[targetId];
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
      const view = buildMembersPage(state, 'approved', page, env.ADMIN_CHAT_ID, isOwner);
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

  if (data.startsWith('price:show:')) {
    const targetHash = data.slice(11).trim();
    const state = await loadState(env);
    const seriesMap = state.series || {};
    const key = findSeriesKeyByHash(seriesMap, targetHash);
    if (!key || !seriesMap[key]) {
      await answerCallback(env, cb.id, 'این کار دیگر در لیست نیست.', true);
      return;
    }
    await answerCallback(env, cb.id, buildPriceAlertText(key, seriesMap[key]), true);
    return;
  }

  if (data.startsWith('ntf:')) {
    const parts = data.split(':');
    const action = parts[1] || '';
    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const uid = fromId || chatId;

    if (action === 'p') {
      const page = parseInt(parts[2], 10) || 1;
      const view = buildNotifyPage(state, uid, page);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id);
      return;
    }

    if (action === 'mode') {
      const mode = parts[2] === 'selected' ? 'selected' : (parts[2] === 'mute' ? 'mute' : 'all');
      const page = parseInt(parts[3], 10) || 1;
      const cur = getUserNotifyPrefs(state, uid);
      setUserNotifyPrefs(state, uid, mode, cur.series);
      await saveState(env, state);
      const view = buildNotifyPage(state, uid, page);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      const modeToast = mode === 'all'
        ? '🔔 اعلان همه کارها فعال شد'
        : (mode === 'mute' ? '🔕 اعلان‌ها بی‌صدا شد' : '⭐ حالت اعلان انتخابی فعال شد');
      await answerCallback(env, cb.id, modeToast);
      return;
    }

    if (action === 'tog') {
      const targetHash = parts[2] || '';
      const page = parseInt(parts[3], 10) || 1;
      const key = findSeriesKeyByHash(state.series || {}, targetHash);
      if (!key) {
        await answerCallback(env, cb.id, 'این کار دیگر در لیست نیست.', true);
        return;
      }
      const cur = getUserNotifyPrefs(state, uid);
      const set = new Set(cur.series);
      let added = false;
      if (set.has(key)) {
        set.delete(key);
      } else {
        set.add(key);
        added = true;
      }
      setUserNotifyPrefs(state, uid, 'selected', Array.from(set));
      await saveState(env, state);
      const view = buildNotifyPage(state, uid, page);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, added ? '⭐ به لیست اعلان انتخابی اضافه شد' : 'از لیست اعلان انتخابی حذف شد');
      return;
    }

    if (action === 'clear') {
      const page = parseInt(parts[2], 10) || 1;
      setUserNotifyPrefs(state, uid, 'selected', []);
      await saveState(env, state);
      const view = buildNotifyPage(state, uid, page);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, '🗑 لیست انتخابی پاک شد');
      return;
    }

    if (action === 'card') {
      const targetHash = parts[2] || '';
      const key = findSeriesKeyByHash(state.series || {}, targetHash);
      if (!key) {
        await answerCallback(env, cb.id, 'این کار دیگر در لیست نیست.', true);
        return;
      }
      const cur = getUserNotifyPrefs(state, uid);
      const set = new Set(cur.series);
      let added = false;
      if (cur.mode === 'selected' && set.has(key)) {
        set.delete(key);
      } else {
        set.add(key);
        added = true;
      }
      setUserNotifyPrefs(state, uid, 'selected', Array.from(set));
      await saveState(env, state);

      const url = extractButtonUrl(cb.message);
      if (messageId && url) {
        await editMessageReplyMarkup(env, chatId, messageId, chapterButtonsForUser(url, state, uid, key));
      }
      await answerCallback(
        env,
        cb.id,
        added
          ? '⭐ به اعلان انتخابی اضافه شد (حالت اعلان: انتخابی)'
          : 'از اعلان انتخابی حذف شد'
      );
      return;
    }

    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('edp:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const page = parseInt(data.slice(4), 10) || 1;
    const [state, botUsername] = await Promise.all([loadState(env), getBotUsername(env)]);
    ensureFoldersState(state);
    const view = buildEditListPage(state.series || {}, page, 'all', state.folders, botUsername);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'ed:hub') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const state = await loadState(env);
    ensureFoldersState(state);
    const view = buildEditFilterHub(state);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('ed:v:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const filterId = parts[2] || 'all';
    const page = parseInt(parts[3], 10) || 1;
    const [state, botUsername] = await Promise.all([loadState(env), getBotUsername(env)]);
    ensureFoldersState(state);
    const validFilter = (filterId === 'all' || filterId === 'none' || filterId === 'noprice' || Boolean(state.folders[filterId]))
      ? filterId
      : 'all';
    const view = buildEditListPage(state.series || {}, page, validFilter, state.folders, botUsername);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'ed:search') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    const now = Math.floor(Date.now() / 1000);
    const drafts = (downloads._edit_draft && typeof downloads._edit_draft === 'object') ? downloads._edit_draft : {};
    drafts[chatId] = {
      field: 'search',
      updated_at: now,
    };
    downloads._edit_draft = drafts;
    clearChatDrafts(downloads, chatId, '_edit_draft');
    await saveDownloads(env, downloads);

    await answerCallback(env, cb.id, 'بخشی از اسم کار رو بفرست');
    await sendMessage(
      env,
      chatId,
      '🔍 <b>جستجوی سریع برای ویرایش</b>\n\nبخشی از اسم فارسی یا انگلیسی کار مورد نظرت رو بنویس و بفرست:\n(لغو: /cancel)',
      EDIT_CANCEL_MARKUP,
      'HTML'
    );
    return;
  }

  if (data === 'ed:cancel') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    if (downloads._edit_draft && downloads._edit_draft[chatId]) {
      delete downloads._edit_draft[chatId];
      await saveDownloads(env, downloads);
    }
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data.startsWith('ed:pick:') || data.startsWith('ed:title:') || data.startsWith('ed:farsi:') || data.startsWith('ed:url:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const action = parts[1];
    const targetHash = parts[2] || '';
    const page = parseInt(parts[3], 10) || 1;
    const filterId = parts[4] || 'all';
    const state = await loadState(env);
    ensureFoldersState(state);
    const seriesMap = state.series || {};
    const key = findSeriesKeyByHash(seriesMap, targetHash);

    if (!key || !seriesMap[key]) {
      await answerCallback(env, cb.id, 'این کار دیگر وجود ندارد.', true);
      if (messageId) {
        const botUsername = await getBotUsername(env);
        const view = buildEditListPage(seriesMap, page, filterId, state.folders, botUsername);
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      return;
    }

    const item = seriesMap[key];
    if (action === 'pick') {
      const detail = buildEditDetailView(key, item, page, state.folders, filterId);
      if (messageId) {
        await editMessageText(env, chatId, messageId, detail.text, detail.markup, 'HTML');
      }
      await answerCallback(env, cb.id);
      return;
    }

    const downloads = await loadDownloads(env);
    const now = Math.floor(Date.now() / 1000);
    const drafts = (downloads._edit_draft && typeof downloads._edit_draft === 'object') ? downloads._edit_draft : {};
    const draftField = action === 'farsi' ? 'title_fa' : action;
    drafts[chatId] = {
      key: key,
      field: draftField,
      page: page,
      filter_id: filterId,
      updated_at: now,
    };
    downloads._edit_draft = drafts;
    clearChatDrafts(downloads, chatId, '_edit_draft');
    await saveDownloads(env, downloads);

    const toastTxt = action === 'title'
      ? 'اسم جدید رو بفرست'
      : (action === 'farsi' ? 'اسم فارسی رو بفرست' : 'لینک جدید رو بفرست');
    await answerCallback(env, cb.id, toastTxt);
    let promptMsg;
    if (action === 'title') {
      promptMsg = '📝 <b>ویرایش اسم کار</b>\n\nاسم فعلی: ' + escapeHtml(item.title || key) + '\n\nاسم جدید را بفرست (پوستر و آخرین چپتر حفظ می‌شود):\n(لغو: /cancel)';
    } else if (action === 'farsi') {
      promptMsg =
        '🇮🇷 <b>تنظیم اسم فارسی کار</b>\n\n' +
        '📚 <b>کار:</b> ' + escapeHtml(item.title || key) + '\n' +
        '🇮🇷 <b>اسم فارسی فعلی:</b> ' + escapeHtml(item.title_fa || 'تعیین نشده') + '\n\n' +
        'اسم فارسی جدید را بفرست (برای پاک کردن، فقط <code>-</code> بفرست • لغو: /cancel):';
    } else {
      promptMsg = '🔗 <b>ویرایش لینک کار</b>\n\nکار: ' + escapeHtml(item.title || key) + '\nلینک فعلی: <code>' + escapeHtml(item.url || '-') + '</code>\n\nلینک جدید را بفرست (باید با http شروع شود؛ پوستر و آخرین چپتر حفظ می‌شود):\n(لغو: /cancel)';
    }
    await sendMessage(env, chatId, promptMsg, EDIT_CANCEL_MARKUP, 'HTML');
    return;
  }

  if (data.startsWith('ed:fld:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetHash = parts[2] || '';
    const page = parseInt(parts[3], 10) || 1;
    const filterId = parts[4] || 'all';
    const state = await loadState(env);
    ensureFoldersState(state);
    const seriesMap = state.series || {};
    const key = findSeriesKeyByHash(seriesMap, targetHash);
    if (!key || !seriesMap[key]) {
      await answerCallback(env, cb.id, 'این کار دیگر وجود ندارد.', true);
      return;
    }
    const view = buildEditFolderPickerView(key, seriesMap[key], page, state, filterId);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('ed:setfld:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetHash = parts[2] || '';
    const targetFid = parts[3] || 'none';
    const page = parseInt(parts[4], 10) || 1;
    const filterId = parts[5] || 'all';
    const state = await loadState(env);
    ensureFoldersState(state);
    const seriesMap = state.series || {};
    const key = findSeriesKeyByHash(seriesMap, targetHash);
    if (!key || !seriesMap[key]) {
      await answerCallback(env, cb.id, 'این کار دیگر وجود ندارد.', true);
      return;
    }
    if (targetFid === 'none') {
      delete seriesMap[key].folder_id;
    } else if (state.folders[targetFid]) {
      seriesMap[key].folder_id = targetFid;
    } else {
      await answerCallback(env, cb.id, 'این پوشه دیگر وجود ندارد.', true);
      return;
    }
    await saveState(env, state);
    const detail = buildEditDetailView(key, seriesMap[key], page, state.folders, filterId);
    if (messageId) {
      await editMessageText(env, chatId, messageId, detail.text, detail.markup, 'HTML');
    }
    await answerCallback(env, cb.id, '✅ پوشه کار ذخیره شد');
    return;
  }

  if (data.startsWith('ed:pr:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetHash = parts[2] || '';
    const page = parseInt(parts[3], 10) || 1;
    const filterId = parts[4] || 'all';
    const state = await loadState(env);
    const seriesMap = state.series || {};
    const key = findSeriesKeyByHash(seriesMap, targetHash);
    if (!key || !seriesMap[key]) {
      await answerCallback(env, cb.id, 'این کار دیگر وجود ندارد.', true);
      return;
    }
    const view = buildEditPriceView(key, seriesMap[key], page, filterId);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('ed:prset:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetHash = parts[2] || '';
    const priceKey = parts[3] || '';
    const page = parseInt(parts[4], 10) || 1;
    const filterId = parts[5] || 'all';
    if (!Object.prototype.hasOwnProperty.call(PRICE_FIELDS, priceKey)) {
      await answerCallback(env, cb.id, 'بخش نامعتبر است.', true);
      return;
    }
    const state = await loadState(env);
    const seriesMap = state.series || {};
    const key = findSeriesKeyByHash(seriesMap, targetHash);
    if (!key || !seriesMap[key]) {
      await answerCallback(env, cb.id, 'این کار دیگر وجود ندارد.', true);
      return;
    }
    const item = seriesMap[key];
    const p = getSeriesPrices(item);
    const label = PRICE_FIELDS[priceKey];

    const downloads = await loadDownloads(env);
    const now = Math.floor(Date.now() / 1000);
    const drafts = (downloads._edit_draft && typeof downloads._edit_draft === 'object') ? downloads._edit_draft : {};
    drafts[chatId] = {
      key: key,
      field: 'price_' + priceKey,
      page: page,
      filter_id: filterId,
      updated_at: now,
    };
    downloads._edit_draft = drafts;
    clearChatDrafts(downloads, chatId, '_edit_draft');
    await saveDownloads(env, downloads);

    await answerCallback(env, cb.id, 'قیمت ' + label + ' رو بفرست');
    const promptMsg =
      '💰 <b>ویرایش قیمت ' + label + '</b>\n\n' +
      '📚 <b>کار:</b> ' + escapeHtml(item.title || key) + '\n' +
      '📌 <b>مقدار فعلی ' + label + ':</b> ' + escapeHtml(p[priceKey] || 'تعیین نشده') + '\n\n' +
      'قیمت جدید را بفرست (مثلاً: <code>15,000</code> یا <code>۲۰ هزار تومان</code>)\n' +
      'برای پاک کردن این قیمت، فقط <code>-</code> بفرست (لغو: /cancel):';
    await sendMessage(env, chatId, promptMsg, EDIT_CANCEL_MARKUP, 'HTML');
    return;
  }

  if (data.startsWith('ed:prclr:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const targetHash = parts[2] || '';
    const page = parseInt(parts[3], 10) || 1;
    const filterId = parts[4] || 'all';
    const state = await loadState(env);
    const seriesMap = state.series || {};
    const key = findSeriesKeyByHash(seriesMap, targetHash);
    if (!key || !seriesMap[key]) {
      await answerCallback(env, cb.id, 'این کار دیگر وجود ندارد.', true);
      return;
    }
    delete seriesMap[key].prices;
    await saveState(env, state);
    const view = buildEditPriceView(key, seriesMap[key], page, filterId);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id, '🗑 همه قیمت‌های این کار پاک شد');
    return;
  }

  if (data.startsWith('fld:')) {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const parts = data.split(':');
    const action = parts[1] || '';

    if (action === 'cancel') {
      const downloads = await loadDownloads(env);
      if (downloads._folder_draft && downloads._folder_draft[chatId]) {
        delete downloads._folder_draft[chatId];
        await saveDownloads(env, downloads);
      }
      await deleteMessage(env, chatId, messageId);
      await answerCallback(env, cb.id, 'لغو شد');
      return;
    }

    if (action === 'new') {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const drafts = (downloads._folder_draft && typeof downloads._folder_draft === 'object') ? downloads._folder_draft : {};
      drafts[chatId] = { action: 'create', updated_at: now };
      downloads._folder_draft = drafts;
      clearChatDrafts(downloads, chatId, '_folder_draft');
      await saveDownloads(env, downloads);

      await answerCallback(env, cb.id, 'اسم پوشه جدید رو بفرست');
      await sendMessage(
        env,
        chatId,
        '📁 <b>ساخت پوشه جدید</b>\n\nاسم پوشه مورد نظرت رو بنویس و بفرست (مثلاً: مانهوا، مانگا، در حال ترجمه، Raw):\n\n(لغو: /cancel)',
        FOLDER_CANCEL_MARKUP,
        'HTML'
      );
      return;
    }

    if (action === 'list') {
      const page = parseInt(parts[2], 10) || 1;
      const state = await loadState(env);
      ensureFoldersState(state);
      const view = buildFoldersAdminPage(state, page);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id);
      return;
    }

    if (action === 'open') {
      const fid = parts[2] || '';
      const listPage = parseInt(parts[3], 10) || 1;
      const state = await loadState(env);
      ensureFoldersState(state);
      const view = buildFolderDetailPage(state, fid, listPage);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id);
      return;
    }

    if (action === 'items') {
      const fid = parts[2] || '';
      const itemsPage = parseInt(parts[3], 10) || 1;
      const state = await loadState(env);
      ensureFoldersState(state);
      const view = buildFolderItemsPage(state, fid, itemsPage);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id);
      return;
    }

    if (action === 'tog') {
      const fid = parts[2] || '';
      const targetHash = parts[3] || '';
      const itemsPage = parseInt(parts[4], 10) || 1;
      const state = await loadState(env);
      ensureFoldersState(state);
      if (!state.folders[fid]) {
        await answerCallback(env, cb.id, 'این پوشه دیگر وجود ندارد.', true);
        const listView = buildFoldersAdminPage(state, 1);
        if (messageId) await editMessageText(env, chatId, messageId, listView.text, listView.markup, 'HTML');
        return;
      }
      const key = findSeriesKeyByHash(state.series || {}, targetHash);
      if (!key || !state.series[key]) {
        await answerCallback(env, cb.id, 'این کار دیگر وجود ندارد.', true);
        return;
      }
      let toast = '';
      if (String(state.series[key].folder_id || '') === String(fid)) {
        delete state.series[key].folder_id;
        toast = 'از این پوشه خارج شد';
      } else {
        state.series[key].folder_id = fid;
        toast = '✅ به پوشه «' + state.folders[fid].name + '» اضافه شد';
      }
      await saveState(env, state);
      const view = buildFolderItemsPage(state, fid, itemsPage);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, toast);
      return;
    }

    if (action === 'ren') {
      const fid = parts[2] || '';
      const listPage = parseInt(parts[3], 10) || 1;
      const state = await loadState(env);
      ensureFoldersState(state);
      const folder = state.folders[fid];
      if (!folder) {
        await answerCallback(env, cb.id, 'این پوشه دیگر وجود ندارد.', true);
        return;
      }
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const drafts = (downloads._folder_draft && typeof downloads._folder_draft === 'object') ? downloads._folder_draft : {};
      drafts[chatId] = { action: 'rename', folder_id: fid, page: listPage, updated_at: now };
      downloads._folder_draft = drafts;
      clearChatDrafts(downloads, chatId, '_folder_draft');
      await saveDownloads(env, downloads);

      await answerCallback(env, cb.id, 'اسم جدید پوشه رو بفرست');
      await sendMessage(
        env,
        chatId,
        '✏️ <b>تغییر اسم پوشه</b>\n\nاسم فعلی: ' + escapeHtml(folder.name) + '\n\nاسم جدید پوشه را بفرست:\n(لغو: /cancel)',
        FOLDER_CANCEL_MARKUP,
        'HTML'
      );
      return;
    }

    if (action === 'delask') {
      const fid = parts[2] || '';
      const listPage = parseInt(parts[3], 10) || 1;
      const state = await loadState(env);
      ensureFoldersState(state);
      const folder = state.folders[fid];
      if (!folder) {
        await answerCallback(env, cb.id, 'این پوشه قبلاً حذف شده است.');
        const listView = buildFoldersAdminPage(state, listPage);
        if (messageId) await editMessageText(env, chatId, messageId, listView.text, listView.markup, 'HTML');
        return;
      }
      const confirmText =
        '⚠️ <b>تایید حذف پوشه</b>\n\n' +
        'آیا مطمئنی می‌خوای پوشه <b>«' + escapeHtml(folder.name) + '»</b> را حذف کنی؟\n\n' +
        '(کارهای داخل این پوشه حذف نمی‌شوند و فقط به بخش «بدون پوشه» منتقل می‌شوند.)';
      const confirmMarkup = {
        inline_keyboard: [
          [
            { text: '✅ بله، حذف شود', callback_data: 'fld:del:' + fid + ':' + listPage },
            { text: '❌ انصراف', callback_data: 'fld:open:' + fid + ':' + listPage },
          ],
        ],
      };
      if (messageId) {
        await editMessageText(env, chatId, messageId, confirmText, confirmMarkup, 'HTML');
      }
      await answerCallback(env, cb.id);
      return;
    }

    if (action === 'del') {
      const fid = parts[2] || '';
      const listPage = parseInt(parts[3], 10) || 1;
      const state = await loadState(env);
      ensureFoldersState(state);
      if (state.folders[fid]) {
        delete state.folders[fid];
        Object.values(state.series || {}).forEach(function (it) {
          if (it && String(it.folder_id || '') === String(fid)) {
            delete it.folder_id;
          }
        });
        await saveState(env, state);
      }
      const view = buildFoldersAdminPage(state, listPage);
      if (messageId) {
        await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
      }
      await answerCallback(env, cb.id, '🗑 پوشه حذف شد');
      return;
    }

    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'chf:hub') {
    const state = await loadState(env);
    ensureFoldersState(state);
    const folders = getSortedFolders(state);
    let view;
    if (folders.length > 0) {
      view = buildChaptersHub(state);
    } else {
      const botUsername = await getBotUsername(env);
      view = buildChaptersPage(state.series || {}, 1, botUsername, 'all', {});
    }
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data.startsWith('chf:v:')) {
    const parts = data.split(':');
    const filterId = parts[2] || 'all';
    const page = parseInt(parts[3], 10) || 1;
    const [state, botUsername] = await Promise.all([loadState(env), getBotUsername(env)]);
    ensureFoldersState(state);
    if (filterId !== 'all' && filterId !== 'none' && !state.folders[filterId]) {
      const hubView = getSortedFolders(state).length > 0
        ? buildChaptersHub(state)
        : buildChaptersPage(state.series || {}, 1, botUsername, 'all', {});
      if (messageId) {
        await editMessageText(env, chatId, messageId, hubView.text, hubView.markup, 'HTML');
      }
      await answerCallback(env, cb.id, 'این پوشه دیگر وجود ندارد.');
      return;
    }
    const view = buildChaptersPage(state.series || {}, page, botUsername, filterId, state.folders);
    if (messageId) {
      await editMessageText(env, chatId, messageId, view.text, view.markup, 'HTML');
    }
    await answerCallback(env, cb.id);
    return;
  }

  if (data === 'bc:cancel') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    if (downloads._bcast_draft && downloads._bcast_draft[chatId]) {
      delete downloads._bcast_draft[chatId];
      await saveDownloads(env, downloads);
    }
    await deleteMessage(env, chatId, messageId);
    await answerCallback(env, cb.id, 'لغو شد');
    return;
  }

  if (data === 'bc:edit') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    const now = Math.floor(Date.now() / 1000);
    const drafts = (downloads._bcast_draft && typeof downloads._bcast_draft === 'object') ? downloads._bcast_draft : {};
    drafts[chatId] = { step: 'input', updated_at: now };
    downloads._bcast_draft = drafts;
    await saveDownloads(env, downloads);

    if (messageId) {
      await editMessageText(
        env,
        chatId,
        messageId,
        '📢 پیام جدید همگانی رو بفرست (متن، عکس یا فایل):\n\n(لغو: /cancel)',
        BCAST_CANCEL_MARKUP
      );
    }
    await answerCallback(env, cb.id, 'پیام جدید رو بفرست');
    return;
  }

  if (data === 'bc:send') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const downloads = await loadDownloads(env);
    const draft = downloads._bcast_draft && downloads._bcast_draft[chatId];
    const now = Math.floor(Date.now() / 1000);
    if (!draft || draft.step !== 'confirm' || (now - (draft.updated_at || 0)) > 1800) {
      await answerCallback(env, cb.id, 'این پیام همگانی منقضی شده. دوباره 📢 پیام همگانی را بزن.', true);
      return;
    }

    delete downloads._bcast_draft[chatId];
    await saveDownloads(env, downloads);

    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const recipients = getBroadcastRecipients(state, env.ADMIN_CHAT_ID);

    if (recipients.length === 0) {
      if (messageId) {
        await editMessageText(env, chatId, messageId, '⚠️ هیچ عضو تاییدشده‌ای (به جز ادمین) برای ارسال پیام وجود ندارد.', null);
      }
      await answerCallback(env, cb.id, 'عضوی وجود ندارد');
      return;
    }

    await answerCallback(env, cb.id, '📢 در حال ارسال...');
    if (messageId) {
      await editMessageText(env, chatId, messageId, '⏳ در حال ارسال پیام همگانی به ' + recipients.length + ' عضو...', null);
    }

    let okCount = 0;
    let failCount = 0;
    const prefix = '📢 پیام مدیریت:\n\n';

    for (const uid of recipients) {
      let sentOk = false;
      try {
        if (draft.kind === 'photo' && draft.file_id) {
          const cap = draft.caption ? (prefix + draft.caption) : '📢 پیام مدیریت';
          const res = await sendPhoto(env, uid, draft.file_id, cap, null);
          sentOk = Boolean(res);
        } else if (draft.kind === 'document' && draft.file_id) {
          const cap = draft.caption ? (prefix + draft.caption) : '📢 پیام مدیریت';
          sentOk = await sendDocumentById(env, uid, draft.file_id, cap, null);
        } else {
          const res = await sendMessage(env, uid, prefix + (draft.text || ''), null);
          sentOk = Boolean(res);
        }
      } catch (e) {
        sentOk = false;
      }
      if (sentOk) okCount++;
      else failCount++;
      await sleepMs(40);
    }

    const doneReport =
      '✅ پیام همگانی ارسال شد.\n\n' +
      '📬 موفق: ' + okCount + ' نفر' +
      (failCount > 0 ? '\n⚠️ ناموفق: ' + failCount + ' نفر' : '');
    if (messageId) {
      await editMessageText(env, chatId, messageId, doneReport, null);
    } else {
      await sendMessage(env, chatId, doneReport);
    }
    return;
  }

  if (data.startsWith('news:pub:') || data.startsWith('news:rej:')) {
    if (!isOwner) {
      await answerCallback(env, cb.id, 'Not allowed.', true);
      return;
    }
    const isPublish = data.startsWith('news:pub:');
    const nid = data.slice(9).trim();
    const newsData = await loadNewsData(env);
    const newsItem = newsData.pending && newsData.pending[nid];

    if (!newsItem) {
      if (messageId && cb.message && cb.message.text) {
        const keepUrl = extractButtonUrl(cb.message);
        const keepMarkup = isHttpUrl(keepUrl)
          ? { inline_keyboard: [[{ text: '🔗 مشاهده منبع خبر', url: keepUrl }]] }
          : null;
        await editMessageText(
          env,
          chatId,
          messageId,
          clampTgText(cb.message.text + '\n\nℹ️ این خبر قبلاً بررسی شده است.', 4096),
          keepMarkup
        );
      }
      await answerCallback(env, cb.id, 'این خبر قبلاً منتشر یا رد شده است.');
      return;
    }

    delete newsData.pending[nid];
    await saveNewsData(env, newsData);

    const keepUrl = newsItem.source_url || extractButtonUrl(cb.message);
    const keepMarkup = isHttpUrl(keepUrl)
      ? { inline_keyboard: [[{ text: '🔗 مشاهده منبع خبر', url: keepUrl }]] }
      : null;

    if (!isPublish) {
      if (messageId && cb.message && cb.message.text) {
        await editMessageText(
          env,
          chatId,
          messageId,
          clampTgText(cb.message.text + '\n\n❌ رد شد و برای اعضا منتشر نگردید.', 4096),
          keepMarkup
        );
      }
      await answerCallback(env, cb.id, '❌ خبر رد شد');
      return;
    }

    const state = await loadState(env);
    ensureAccessState(state, env.ADMIN_CHAT_ID);
    const targetKeys = (Array.isArray(newsItem.series_keys) && newsItem.series_keys.length > 0)
      ? newsItem.series_keys
      : newsItem.series_key;
    const recipients = getNewsRecipients(state, targetKeys, env.ADMIN_CHAT_ID);
    const pub = buildPublicNewsMessage(newsItem);

    await answerCallback(
      env,
      cb.id,
      recipients.length === 0 ? '✅ تایید شد (گیرنده فعالی نبود)' : '📰 در حال انتشار خبر...'
    );

    let okCount = 0;
    let failCount = 0;
    for (const uid of recipients) {
      try {
        const res = await sendMessage(env, uid, pub.text, pub.markup, 'HTML');
        if (res) okCount++;
        else failCount++;
      } catch (e) {
        failCount++;
      }
      await sleepMs(40);
    }

    const statusLine = recipients.length === 0
      ? '\n\n✅ تایید شد (هیچ عضوی به جز ادمین اعلان این کار را فعال نداشت).'
      : ('\n\n✅ منتشر شد (ارسال به ' + okCount + ' عضو' + (failCount > 0 ? ' • ناموفق: ' + failCount : '') + ').');

    if (messageId && cb.message && cb.message.text) {
      await editMessageText(env, chatId, messageId, clampTgText(cb.message.text + statusLine, 4096), keepMarkup);
    }
    return;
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
    await flushPendingBurst(extractBurst, chatId);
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
    await flushPendingBurst(extractBurst, chatId);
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
    if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
      await answerCallback(env, cb.id, 'تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.', true);
      return;
    }

    await flushPendingBurst(extractBurst, chatId);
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
      const savedSession = { files: files.slice(), status_msg_id: null, updated_at: now };
      const prevCooldown = Object.prototype.hasOwnProperty.call(cooldowns, fromId) ? cooldowns[fromId] : undefined;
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
        await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
        const retryMsg = await sendMessage(
          env,
          chatId,
          '❌ خطا در شروع استخراج فایل‌ها (کد ' + res.status + '). لیست فایل‌های شما حفظ شد:',
          extractStatusMarkup(savedSession.files.length)
        );
        savedSession.status_msg_id = retryMsg && retryMsg.message_id ? retryMsg.message_id : null;
        await rollbackDownloads(env, function (fresh) {
          if (fresh._extract_jobs) delete fresh._extract_jobs[jobId];
          fresh._extract = (fresh._extract && typeof fresh._extract === 'object') ? fresh._extract : {};
          if (!fresh._extract[chatId]) fresh._extract[chatId] = savedSession;
          restoreCooldown(fresh, '_cooldowns', fromId, prevCooldown);
        });
      }
    });
    return;
  }

  if (data === 'gal:cancel') {
    await flushPendingBurst(galleryBurst, chatId);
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
    await flushPendingBurst(galleryBurst, chatId);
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
    if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
      await answerCallback(env, cb.id, 'تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.', true);
      return;
    }

    await flushPendingBurst(galleryBurst, chatId);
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
      const savedSession = { files: files.slice(), status_msg_id: null, updated_at: now };
      const prevCooldown = Object.prototype.hasOwnProperty.call(cooldowns, fromId) ? cooldowns[fromId] : undefined;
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
        await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
        const retryMsg = await sendMessage(
          env,
          chatId,
          '❌ خطا در شروع چسباندن تصاویر (کد ' + res.status + '). لیست تصاویر شما حفظ شد:',
          galleryStatusMarkup(savedSession.files.length)
        );
        savedSession.status_msg_id = retryMsg && retryMsg.message_id ? retryMsg.message_id : null;
        await rollbackDownloads(env, function (fresh) {
          if (fresh._gallery_jobs) delete fresh._gallery_jobs[jobId];
          fresh._gallery = (fresh._gallery && typeof fresh._gallery === 'object') ? fresh._gallery : {};
          if (!fresh._gallery[chatId]) fresh._gallery[chatId] = savedSession;
          restoreCooldown(fresh, '_cooldowns', fromId, prevCooldown);
        });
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
    clearChatDrafts(downloads, chatId, '_req_fulfill');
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
      const keepMarkup = isHttpUrl(linkUrl)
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
    clearChatDrafts(downloads, chatId, '_req_draft');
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
      let allSent = true;
      for (let i = 0; i < total; i++) {
        const partNote = total > 1 ? ' (پارت ' + (i + 1) + ' از ' + total + ')' : '';
        const cap = '📥 ' + draft.title + '\n' + displayChap + partNote;
        const ok = await sendDocumentById(env, chatId, cached.file_ids[i], cap, null);
        if (!ok) allSent = false;
      }
      if (!allSent) {
        await sendMessage(env, chatId, '⚠️ ارسال فایل (یا یکی از پارت‌ها) از کش ناموفق بود. لطفاً دوباره امتحان کنید.');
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
      if (isHttpUrl(reqItem.url)) {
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
    ensureFoldersState(state);
    const view = buildChaptersPage(state.series || {}, page, botUsername, 'all', state.folders);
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
    let resolvedKey = seriesMap[subKey] ? subKey : null;
    if (!resolvedKey) {
      resolvedKey = findSeriesKeyByHash(seriesMap, subKey);
    }
    if (!resolvedKey) {
      resolvedKey = Object.keys(seriesMap).find(function (k) { return k.startsWith(subKey); }) || null;
    }
    const item = resolvedKey ? seriesMap[resolvedKey] : null;
    if (!item) {
      await answerCallback(env, cb.id, 'این کار پیدا نشد.', true);
      return;
    }
    await answerCallback(env, cb.id);
    await sendSeriesCard(env, chatId, item, state, resolvedKey);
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
    if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
      await answerCallback(env, cb.id, 'تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.', true);
      return;
    }

    let cooldownUpdated = false;
    let prevCooldown;
    if (!isAdmin) {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const cooldowns = (downloads._cooldowns && typeof downloads._cooldowns === 'object') ? downloads._cooldowns : {};
      const waitLeft = USER_COOLDOWN_SEC - (now - (cooldowns[fromId] || 0));
      if (waitLeft > 0) {
        await answerCallback(env, cb.id, '⏳ لطفاً ' + waitLeft + ' ثانیه صبر کن و دوباره امتحان کن.', true);
        return;
      }
      prevCooldown = Object.prototype.hasOwnProperty.call(cooldowns, fromId) ? cooldowns[fromId] : undefined;
      cooldowns[fromId] = now;
      downloads._cooldowns = cooldowns;
      await saveDownloads(env, downloads);
      cooldownUpdated = true;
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
      if (cooldownUpdated) {
        await rollbackDownloads(env, function (fresh) {
          restoreCooldown(fresh, '_cooldowns', fromId, prevCooldown);
        });
      }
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
      let allSent = true;
      for (let i = 0; i < total; i++) {
        const partNote = total > 1 ? ' (پارت ' + (i + 1) + ' از ' + total + ')' : '';
        const cap = entry.title
          ? '✂️ ' + entry.title + partNote + (entry.pages ? '\n🖼 ' + entry.pages + ' صفحه متوازن' : '')
          : '';
        const ok = await sendDocumentById(env, chatId, entry.file_ids[i], cap);
        if (!ok) allSent = false;
      }
      if (allSent) {
        await deleteMessage(env, chatId, messageId);
      } else {
        await sendMessage(env, chatId, '❌ ارسال نسخه چسبیده (یا یکی از پارت‌ها) ناموفق بود. فایل اصلی حفظ شد.');
      }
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

    if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
      await answerCallback(env, cb.id, 'تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.', true);
      return;
    }

    const wLabel = width === '0' ? 'عرض اصلی' : (width + 'px');
    await answerCallback(env, cb.id, '✂️ درخواست چسباندن ثبت شد');
    const statusMsg = await sendMessage(env, chatId, '✂️ در حال چسباندن و تقسیم متوازن (' + wLabel + ')...\nحدود ۲۰ تا ۴۰ ثانیه صبر کن.');
    const cleanupIds = [messageId, statusMsg && statusMsg.message_id].filter(Boolean).join(',');

    const prevCooldown = Object.prototype.hasOwnProperty.call(cooldowns, fromId) ? cooldowns[fromId] : undefined;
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
      await rollbackDownloads(env, function (fresh) {
        if (fresh[stitchKey] && fresh[stitchKey].status === 'pending') {
          delete fresh[stitchKey];
        }
        restoreCooldown(fresh, '_cooldowns', fromId, prevCooldown);
      });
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
    clearChatDrafts(downloads, chatId, '_search');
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

  if (data === 'dl:smart') {
    if (!isAdmin) {
      await answerCallback(env, cb.id, 'این حالت تست فعلاً فقط برای مدیر فعال است.', true);
      return;
    }

    const url = extractButtonUrl(cb.message);
    if (!isHttpUrl(url)) {
      await answerCallback(env, cb.id, 'لینک چپتر پیدا نشد.', true);
      return;
    }

    if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
      await answerCallback(env, cb.id, 'تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.', true);
      return;
    }

    await answerCallback(env, cb.id, '🧠 تست دانلود هوشمند ثبت شد');
    const statusMsg = await sendMessage(
      env,
      chatId,
      '🧠 در حال تست دانلود هوشمند (عبور از کلودفلر + تحلیل هوش مصنوعی)...\nبسته به سایت، حدود ۳۰ تا ۹۰ ثانیه صبر کن.'
    );

    const res = await triggerDownloadWorkflow(env, {
      url: url,
      chatId: chatId,
      seriesTitle: '',
      chapterLabel: '',
      cacheKey: '__nocache__',
      smartMode: true,
      cleanupMsgIds: statusMsg && statusMsg.message_id ? String(statusMsg.message_id) : '',
    });

    if (!res.ok) {
      await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
      await sendMessage(
        env,
        chatId,
        '❌ خطا در شروع تست دانلود هوشمند (کد ' + res.status + ')\nمطمئن شو فایل .github/workflows/download.yml با ورودی smart_mode در گیت‌هاب ثبت شده باشد.'
      );
    }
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
    let allSent = true;
    for (let i = 0; i < total; i++) {
      const partNote = total > 1 ? ' (پارت ' + (i + 1) + ' از ' + total + ')' : '';
      const cap = entry.title
        ? '📥 ' + entry.title + partNote + (entry.pages ? '\n🖼 ' + entry.pages + ' صفحه' : '')
        : '';
      const ok = await sendDocumentById(env, chatId, entry.file_ids[i], cap, STITCH_BUTTON_MARKUP);
      if (!ok) allSent = false;
    }
    if (!allSent) {
      await sendMessage(env, chatId, '❌ ارسال فایل (یا یکی از پارت‌ها) از کش ناموفق بود. لطفاً دوباره امتحان کن.');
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

  const prevCooldown = Object.prototype.hasOwnProperty.call(cooldowns, fromId) ? cooldowns[fromId] : undefined;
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
    await rollbackDownloads(env, function (fresh) {
      if (fresh[cacheKey] && fresh[cacheKey].status === 'pending') {
        delete fresh[cacheKey];
      }
      restoreCooldown(fresh, '_cooldowns', fromId, prevCooldown);
    });
    await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
    await sendMessage(env, chatId, '❌ خطا در شروع دانلود (کد ' + res.status + ')');
  }
}

async function processUpdate(update, env) {
  if (update.callback_query) {
    await handleCallback(update.callback_query, env);
    return;
  }

  const message = update.message;
  if (!message) return;
  const chat = message.chat || {};
  const chatId = String(chat.id);
  const fromId = String((message.from && message.from.id) || chatId);
  const isOwner = isAdminUser(env, fromId, chatId);
  let isAdmin = isOwner;

  let preloadedState = null;
  if (!isOwner) {
    preloadedState = await loadState(env);
    let stateDirty = ensureAccessState(preloadedState, env.ADMIN_CHAT_ID);
    if (isManagerUser(preloadedState, fromId, env.ADMIN_CHAT_ID)) {
      isAdmin = true;
    }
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

        const allFailed = recipients.size > 0 && deliveredCount === 0;
        if (!allFailed) {
          downloads._requests = list.filter(function (r) {
            if (!r) return false;
            const rk = r.cache_key || makeManualCacheKey(r.title, r.chapter);
            return r.id !== pendingFulfill.req_id && rk !== cacheKey;
          });
        }

        delete downloads._req_fulfill[chatId];
        await saveDownloads(env, downloads);

        if (pendingFulfill.prompt_msg_id) {
          await deleteMessage(env, chatId, pendingFulfill.prompt_msg_id);
        }
        if (!allFailed && pendingFulfill.alert_msg_id && pendingFulfill.alert_text) {
          const keepMarkup = isHttpUrl(pendingFulfill.url)
            ? { inline_keyboard: [[{ text: '📖 مشاهده لینک', url: pendingFulfill.url }]] }
            : null;
          await editMessageText(
            env,
            chatId,
            pendingFulfill.alert_msg_id,
            clampTgText(pendingFulfill.alert_text + '\n\n✅ انجام و ارسال شد.', 4096),
            keepMarkup
          );
        }

        if (allFailed) {
          await sendMessage(
            env,
            chatId,
            '⚠️ فایل در کش ذخیره شد اما ارسال آن به کاربر ناموفق بود (احتمالاً ربات را بلاک کرده است). درخواست برای بررسی در لیست باقی ماند.\n\n' +
            '📚 کار: ' + pendingFulfill.title + '\n' +
            '📖 چپتر: ' + displayChap
          );
        } else {
          const extraNote = deliveredCount > 1 ? ' (برای ' + deliveredCount + ' کاربر ارسال شد)' : '';
          const partialNote = (recipients.size > deliveredCount)
            ? ' (ناموفق برای ' + (recipients.size - deliveredCount) + ' کاربر)'
            : '';
          await sendMessage(
            env,
            chatId,
            '✅ فایل چپتر ارسال و در کش ذخیره شد' + extraNote + partialNote + '.\n\n' +
            '📚 کار: ' + pendingFulfill.title + '\n' +
            '📖 چپتر: ' + displayChap
          );
        }
        return;
      }

      const pendingBcastDoc = downloads._bcast_draft && downloads._bcast_draft[chatId];
      if (pendingBcastDoc && pendingBcastDoc.step === 'input' && (now - (pendingBcastDoc.updated_at || 0)) < 1800) {
        const capText = (message.caption || '').trim().slice(0, 950);
        const draft = {
          step: 'confirm',
          kind: 'document',
          file_id: doc.file_id,
          caption: capText,
          updated_at: now,
        };
        downloads._bcast_draft[chatId] = draft;
        await saveDownloads(env, downloads);

        const st = await loadState(env);
        ensureAccessState(st, env.ADMIN_CHAT_ID);
        const rc = getBroadcastRecipients(st, env.ADMIN_CHAT_ID).length;
        await sendMessage(env, chatId, buildBroadcastPreviewText(draft, rc), BCAST_CONFIRM_MARKUP, 'HTML');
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
    if (isAdmin) {
      const downloads = await loadDownloads(env);
      const now = Math.floor(Date.now() / 1000);
      const pendingBcastPhoto = downloads._bcast_draft && downloads._bcast_draft[chatId];
      if (pendingBcastPhoto && pendingBcastPhoto.step === 'input' && (now - (pendingBcastPhoto.updated_at || 0)) < 1800) {
        const capText = text.slice(0, 950);
        const draft = {
          step: 'confirm',
          kind: 'photo',
          file_id: posterId,
          caption: capText,
          updated_at: now,
        };
        downloads._bcast_draft[chatId] = draft;
        await saveDownloads(env, downloads);

        const st = await loadState(env);
        ensureAccessState(st, env.ADMIN_CHAT_ID);
        const rc = getBroadcastRecipients(st, env.ADMIN_CHAT_ID).length;
        await sendMessage(env, chatId, buildBroadcastPreviewText(draft, rc), BCAST_CONFIRM_MARKUP, 'HTML');
        return;
      }
    }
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
    await safeClearChatDrafts(env, chatId);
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
    const view = buildMembersPage(st, 'auto', 1, env.ADMIN_CHAT_ID, isOwner);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (command === '/managers') {
    if (!isOwner) {
      await sendMessage(env, chatId, 'فقط ادمین اصلی به این بخش دسترسی دارد.');
      return;
    }
    const st = await loadState(env);
    if (ensureAccessState(st, env.ADMIN_CHAT_ID)) {
      await saveState(env, st);
    }
    const view = buildMembersPage(st, 'managers', 1, env.ADMIN_CHAT_ID, isOwner);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (command === '/notify') {
    const st = preloadedState || await loadState(env);
    if (ensureAccessState(st, env.ADMIN_CHAT_ID)) {
      await saveState(env, st);
    }
    const view = buildNotifyPage(st, fromId, 1);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (command === '/editwork' || command === '/edit') {
    if (!isAdmin) {
      await sendMessage(env, chatId, 'Not allowed.');
      return;
    }
    await safeClearChatDrafts(env, chatId);

    const [st, botUsername] = await Promise.all([loadState(env), getBotUsername(env)]);
    ensureFoldersState(st);
    const view = buildEditListPage(st.series || {}, 1, 'all', st.folders, botUsername);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (command === '/broadcast') {
    if (!isAdmin) {
      await sendMessage(env, chatId, 'Not allowed.');
      return;
    }
    const downloads = await loadDownloads(env);
    const now = Math.floor(Date.now() / 1000);
    const drafts = (downloads._bcast_draft && typeof downloads._bcast_draft === 'object') ? downloads._bcast_draft : {};
    drafts[chatId] = { step: 'input', updated_at: now };
    downloads._bcast_draft = drafts;
    clearChatDrafts(downloads, chatId, '_bcast_draft');
    await saveDownloads(env, downloads);

    await sendMessage(
      env,
      chatId,
      '📢 ارسال پیام همگانی\n\nپیام مورد نظرت رو بفرست (متن، عکس با کپشن، یا فایل با کپشن).\nاین پیام پس از تایید، برای همه اعضای تاییدشده ربات ارسال می‌شود.\n\n(لغو: /cancel)',
      BCAST_CANCEL_MARKUP
    );
    return;
  }

  if (command === '/checknews' || command === '/news') {
    if (!isOwner) {
      await sendMessage(env, chatId, 'Not allowed.');
      return;
    }
    if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) {
      await sendMessage(env, chatId, '❌ تنظیمات GITHUB_ACTIONS_TOKEN یا GITHUB_REPO کامل نیست.');
      return;
    }
    const statusMsg = await sendMessage(
      env,
      chatId,
      '📰 در حال بررسی اخبار کارها (Google News + MangaUpdates + هوش مصنوعی)...\nحدود ۳۰ تا ۹۰ ثانیه صبر کن.'
    );
    const res = await triggerNewsWorkflow(env, {
      chatId: chatId,
      manualTrigger: true,
      cleanupMsgIds: statusMsg && statusMsg.message_id ? String(statusMsg.message_id) : '',
    });
    if (!res.ok) {
      await deleteMessage(env, chatId, statusMsg && statusMsg.message_id);
      await sendMessage(
        env,
        chatId,
        '❌ خطا در شروع بررسی اخبار (کد ' + res.status + ').\nمطمئن شو فایل .github/workflows/news.yml در گیت‌هاب ثبت شده باشد.'
      );
    }
    return;
  }

  if (command === '/folders') {
    if (!isAdmin) {
      await sendMessage(env, chatId, 'Not allowed.');
      return;
    }
    await safeClearChatDrafts(env, chatId);

    const st = await loadState(env);
    if (ensureFoldersState(st)) {
      await saveState(env, st);
    }
    const view = buildFoldersAdminPage(st, 1);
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
      clearChatDrafts(downloads, chatId, '_extract');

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
    await safeClearChatDrafts(env, chatId);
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
      clearChatDrafts(downloads, chatId, '_gallery');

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
    await safeClearChatDrafts(env, chatId);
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
    clearChatDrafts(downloads, chatId, '_worksearch');
    await saveDownloads(env, downloads);

    const state = preloadedState || await loadState(env);
    const view = buildSearchWorkPage(state.series || {}, 1);
    await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    return;
  }

  if (!text.startsWith('/')) {
    const downloads = await loadDownloads(env);
    const now = Math.floor(Date.now() / 1000);

    if (isAdmin) {
      const pendingFolder = downloads._folder_draft && downloads._folder_draft[chatId];
      if (pendingFolder && (now - (pendingFolder.updated_at || 0)) < 1800) {
        const folderName = text.trim().replace(/\s+/g, ' ').slice(0, 40);
        if (!folderName) {
          await sendMessage(env, chatId, '❌ اسم پوشه نمی‌تواند خالی باشد. دوباره بفرست یا /cancel بزن.');
          return;
        }

        const st = await loadState(env);
        ensureFoldersState(st);

        if (pendingFolder.action === 'create') {
          const dup = Object.values(st.folders).some(function (f) {
            return f && String(f.name || '').toLowerCase() === folderName.toLowerCase();
          });
          if (dup) {
            await sendMessage(env, chatId, '⚠️ پوشه‌ای با اسم «' + folderName + '» از قبل وجود دارد. اسم دیگری بفرست یا /cancel بزن.');
            return;
          }
          const fid = makeFolderId();
          st.folders[fid] = {
            id: fid,
            name: folderName,
            created_at: now,
          };
          await saveState(env, st);
          delete downloads._folder_draft[chatId];
          await saveDownloads(env, downloads);

          const detail = buildFolderDetailPage(st, fid, 1);
          await sendMessage(
            env,
            chatId,
            '✅ پوشه جدید ساخته شد!\n\n' + detail.text,
            detail.markup,
            'HTML'
          );
          return;
        }

        if (pendingFolder.action === 'rename') {
          const fid = pendingFolder.folder_id;
          const target = fid && st.folders[fid];
          if (!target) {
            delete downloads._folder_draft[chatId];
            await saveDownloads(env, downloads);
            await sendMessage(env, chatId, '❌ این پوشه دیگر وجود ندارد.');
            return;
          }
          const dup = Object.values(st.folders).some(function (f) {
            return f && f.id !== fid && String(f.name || '').toLowerCase() === folderName.toLowerCase();
          });
          if (dup) {
            await sendMessage(env, chatId, '⚠️ پوشه دیگری با اسم «' + folderName + '» وجود دارد. اسم دیگری بفرست یا /cancel بزن.');
            return;
          }
          const oldName = target.name;
          target.name = folderName;
          await saveState(env, st);
          delete downloads._folder_draft[chatId];
          await saveDownloads(env, downloads);

          const detail = buildFolderDetailPage(st, fid, pendingFolder.page || 1);
          await sendMessage(
            env,
            chatId,
            '✅ اسم پوشه از «' + escapeHtml(oldName) + '» به «' + escapeHtml(folderName) + '» تغییر کرد.\n\n' + detail.text,
            detail.markup,
            'HTML'
          );
          return;
        }
      }

      const pendingBcast = downloads._bcast_draft && downloads._bcast_draft[chatId];
      if (pendingBcast && pendingBcast.step === 'input' && (now - (pendingBcast.updated_at || 0)) < 1800) {
        const draft = {
          step: 'confirm',
          kind: 'text',
          text: text.slice(0, 3500),
          updated_at: now,
        };
        downloads._bcast_draft[chatId] = draft;
        await saveDownloads(env, downloads);

        const st = await loadState(env);
        ensureAccessState(st, env.ADMIN_CHAT_ID);
        const rc = getBroadcastRecipients(st, env.ADMIN_CHAT_ID).length;
        await sendMessage(env, chatId, buildBroadcastPreviewText(draft, rc), BCAST_CONFIRM_MARKUP, 'HTML');
        return;
      }

      const pendingEdit = downloads._edit_draft && downloads._edit_draft[chatId];
      if (pendingEdit && (now - (pendingEdit.updated_at || 0)) < 1800) {
        const st = await loadState(env);
        ensureFoldersState(st);
        const sMap = st.series || {};

        if (pendingEdit.field === 'search') {
          if (!normalizeSearchText(text)) {
            await sendMessage(env, chatId, '❌ عبارت جستجو نمی‌تواند خالی باشد. دوباره بفرست یا /cancel بزن.');
            return;
          }
          const matches = [];
          for (const [k, it] of Object.entries(sMap)) {
            if (!it || typeof it !== 'object') continue;
            if (matchesSeriesQuery(k, it, text, true)) {
              matches.push({ key: k, item: it });
            }
          }
          if (matches.length === 0) {
            await sendMessage(
              env,
              chatId,
              '❌ کاری با عبارت «' + text + '» پیدا نشد.\nعبارت دیگری بفرست یا /cancel بزن:',
              EDIT_CANCEL_MARKUP
            );
            return;
          }

          delete downloads._edit_draft[chatId];
          await saveDownloads(env, downloads);

          matches.sort(function (a, b) {
            return String((a.item && a.item.title) || a.key).toLowerCase()
              .localeCompare(String((b.item && b.item.title) || b.key).toLowerCase());
          });
          const botUsername = await getBotUsername(env);
          const shown = matches.slice(0, 15);
          const note = matches.length > 15 ? '\n(۱۵ نتیجه اول نمایش داده شد؛ برای دقیق‌تر شدن کلمه کامل‌تری بفرست)' : '';
          const resLines = [
            '🔍 <b>نتایج ویرایش برای «' + escapeHtml(text) + '» (' + matches.length + ' مورد)</b>' + note,
            'روی اسم کار بزن تا ویرایشش کنی (💰 = قیمت دارد):',
            '',
          ];
          const kb = [];
          let fbRow = [];
          shown.forEach(function (m, idx) {
            const num = idx + 1;
            const t = escapeHtml((m.item && m.item.title) || m.key);
            const faSuffix = (m.item && m.item.title_fa) ? (' — ' + escapeHtml(m.item.title_fa)) : '';
            const pTag = hasAnyPrice(m.item) ? ' 💰' : '';
            if (botUsername) {
              const deepLink = 'https://t.me/' + botUsername + '?start=' + makeEditStartPayload(m.key);
              resLines.push('<b>' + num + '. <a href="' + deepLink + '">' + t + '</a></b>' + faSuffix + pTag);
            } else {
              resLines.push('<b>' + num + '. ' + t + '</b>' + faSuffix + pTag);
              fbRow.push({ text: '✏️ #' + num, callback_data: 'ed:pick:' + cacheKeyHash(m.key) + ':1:all' });
              if (fbRow.length === 2) {
                kb.push(fbRow);
                fbRow = [];
              }
            }
          });
          if (fbRow.length > 0) kb.push(fbRow);
          kb.push([
            { text: '🔍 جستجوی جدید', callback_data: 'ed:search' },
            { text: '📚 همه کارها', callback_data: 'ed:v:all:1' },
          ]);
          await sendMessage(
            env,
            chatId,
            resLines.join('\n'),
            { inline_keyboard: kb },
            'HTML'
          );
          return;
        }

        const item = sMap[pendingEdit.key];
        if (!item) {
          delete downloads._edit_draft[chatId];
          await saveDownloads(env, downloads);
          await sendMessage(env, chatId, '❌ این کار دیگر در لیست وجود ندارد.');
          return;
        }
        const editPage = pendingEdit.page || 1;
        const editFilter = pendingEdit.filter_id || 'all';

        if (pendingEdit.field === 'title') {
          const newTitle = text.trim().slice(0, 140);
          if (!newTitle) {
            await sendMessage(env, chatId, '❌ اسم نمی‌تواند خالی باشد. دوباره بفرست یا /cancel بزن.');
            return;
          }
          const oldTitle = item.title || pendingEdit.key;
          item.title = newTitle;
          await saveState(env, st);
          delete downloads._edit_draft[chatId];
          await saveDownloads(env, downloads);

          const detailView = buildEditDetailView(pendingEdit.key, item, editPage, st.folders, editFilter);
          await sendMessage(
            env,
            chatId,
            '✅ اسم کار از «' + escapeHtml(oldTitle) + '» به «' + escapeHtml(newTitle) + '» تغییر کرد.\n\n' + detailView.text,
            detailView.markup,
            'HTML'
          );
          return;
        }

        if (pendingEdit.field === 'title_fa') {
          const newFa = text.trim().replace(/\s+/g, ' ').slice(0, 140);
          if (!newFa) {
            await sendMessage(env, chatId, '❌ اسم فارسی نمی‌تواند خالی باشد. دوباره بفرست یا /cancel بزن.');
            return;
          }
          const isClear = (newFa === '-' || newFa === 'حذف' || newFa === 'پاک');
          if (isClear) {
            delete item.title_fa;
          } else {
            item.title_fa = newFa;
          }
          await saveState(env, st);
          delete downloads._edit_draft[chatId];
          await saveDownloads(env, downloads);

          const detailView = buildEditDetailView(pendingEdit.key, item, editPage, st.folders, editFilter);
          const banner = isClear
            ? '🗑 اسم فارسی این کار پاک شد.'
            : ('✅ اسم فارسی روی «' + escapeHtml(newFa) + '» ذخیره شد.');
          await sendMessage(
            env,
            chatId,
            banner + '\n\n' + detailView.text,
            detailView.markup,
            'HTML'
          );
          return;
        }

        if (pendingEdit.field === 'url') {
          const newUrl = text.trim();
          if (!/^https?:\/\//i.test(newUrl)) {
            await sendMessage(env, chatId, '❌ لینک باید با http:// یا https:// شروع شود. دوباره بفرست یا /cancel بزن.');
            return;
          }
          item.url = newUrl;
          delete item.method;
          delete item.last_url;
          item.fail_count = 0;
          await saveState(env, st);
          delete downloads._edit_draft[chatId];
          await saveDownloads(env, downloads);

          const detailView = buildEditDetailView(pendingEdit.key, item, editPage, st.folders, editFilter);
          await sendMessage(
            env,
            chatId,
            '✅ لینک کار با موفقیت ویرایش شد.\n\n' + detailView.text,
            detailView.markup,
            'HTML'
          );
          return;
        }

        if (pendingEdit.field && pendingEdit.field.startsWith('price_')) {
          const priceKey = pendingEdit.field.slice(6);
          if (!Object.prototype.hasOwnProperty.call(PRICE_FIELDS, priceKey)) {
            delete downloads._edit_draft[chatId];
            await saveDownloads(env, downloads);
            return;
          }
          const rawVal = text.trim().replace(/\s+/g, ' ').slice(0, 35);
          if (!rawVal) {
            await sendMessage(env, chatId, '❌ مقدار نمی‌تواند خالی باشد. دوباره بفرست یا /cancel بزن.');
            return;
          }
          const label = PRICE_FIELDS[priceKey];
          const isClear = (rawVal === '-' || rawVal === 'حذف' || rawVal === 'پاک');
          const pricesObj = (item.prices && typeof item.prices === 'object' && !Array.isArray(item.prices))
            ? item.prices
            : {};
          if (isClear) {
            delete pricesObj[priceKey];
          } else {
            pricesObj[priceKey] = rawVal;
          }
          if (pricesObj.clean || pricesObj.type || pricesObj.translation) {
            item.prices = pricesObj;
          } else {
            delete item.prices;
          }
          await saveState(env, st);
          delete downloads._edit_draft[chatId];
          await saveDownloads(env, downloads);

          const priceView = buildEditPriceView(pendingEdit.key, item, editPage, editFilter);
          const banner = isClear
            ? ('🗑 قیمت <b>' + label + '</b> پاک شد.')
            : ('✅ قیمت <b>' + label + '</b> روی <code>' + escapeHtml(rawVal) + '</code> ذخیره شد.');
          await sendMessage(env, chatId, banner + '\n\n' + priceView.text, priceView.markup, 'HTML');
          return;
        }
      }
    }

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
      const state = await loadState(env);
      const seriesMap = state.series || {};
      const matches = [];
      for (const [k, item] of Object.entries(seriesMap)) {
        if (!item || typeof item !== 'object') continue;
        if (matchesSeriesQuery(k, item, text, false)) {
          matches.push({ key: k, item: item });
        }
      }

      if (matches.length === 0) {
        await sendMessage(env, chatId, '❌ کاری با عبارت «' + text + '» پیدا نشد.\nیه کلمه فارسی یا انگلیسی دیگه بفرست یا /cancel بزن.');
        return;
      }

      delete downloads._worksearch[chatId];
      await saveDownloads(env, downloads);

      const isFaQuery = /[\u0600-\u06FF]/.test(text);
      const shown = matches.slice(0, 15);
      const kb = shown.map(function (m) {
        const t = (isFaQuery && m.item.title_fa)
          ? String(m.item.title_fa)
          : String(m.item.title || m.key);
        const c = String(m.item.last_chapter || '-');
        const shortT = t.length > 26 ? t.slice(0, 25) + '…' : t;
        const shortC = c.length > 16 ? c.slice(0, 15) + '…' : c;
        return [{ text: shortT + '  •  ' + shortC, callback_data: 'wk:' + cacheKeyHash(m.key) }];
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
    await sendMessage(
      env,
      chatId,
      'برای دانلود مستقیم یا تست دانلود هوشمند روی هر سایتی، لینک چپتر را با این فرمت بفرست:\n\n/testdl URL'
    );
    return;
  }

  if (command === '/testdl') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    const url = text.replace(/^\/\S+\s*/, '').trim();
    if (!isHttpUrl(url)) {
      await sendMessage(env, chatId, 'Format:\n/testdl URL');
      return;
    }
    await sendMessage(env, chatId, 'New chapter\n\nTest Preview\nChapter', {
      inline_keyboard: [
        [{ text: '📖 مطالعه', url: url }],
        [
          { text: '📥 دانلود عادی', callback_data: 'dl:asura' },
          { text: '🔍 سرچ چپتر', callback_data: 'search:ch' },
        ],
        [{ text: '🧠 دانلود هوشمند (تست AI + کلودفلر)', callback_data: 'dl:smart' }],
      ],
    });
    return;
  }

  const state = preloadedState || await loadState(env);
  let subscribers = (state.subscribers || []).map(String);
  const seriesMap = state.series || {};
  let changed = false;

  const prefId = fromId || chatId;

  if (command === '/start') {
    const startParts = text.split(/\s+/);
    const startParam = startParts.length > 1 ? startParts[1].trim() : '';
    const existingPref = state.user_prefs && state.user_prefs[prefId];

    if (!subscribers.includes(chatId) && (!existingPref || existingPref.mode !== 'mute')) {
      subscribers.push(chatId);
      state.subscribers = subscribers;
      changed = true;
    }

    if (changed) {
      await saveState(env, state);
      changed = false;
    }

    if (startParam && startParam.startsWith('w_')) {
      await deleteMessage(env, chatId, message.message_id);
      const foundEntry = findSeriesEntryByStartPayload(seriesMap, startParam);
      if (foundEntry) {
        await sendSeriesCard(env, chatId, foundEntry.item, state, foundEntry.key);
      } else {
        await sendMessage(env, chatId, '❌ این کار پیدا نشد.');
      }
      return;
    }

    if (startParam && startParam.startsWith('e_')) {
      await deleteMessage(env, chatId, message.message_id);
      if (!isAdmin) {
        await sendMessage(env, chatId, 'Not allowed.');
        return;
      }
      const targetHash = startParam.slice(2).trim();
      const foundKey = findSeriesKeyByHash(seriesMap, targetHash);
      if (foundKey && seriesMap[foundKey]) {
        ensureFoldersState(state);
        const detail = buildEditDetailView(foundKey, seriesMap[foundKey], 1, state.folders, 'all');
        await sendMessage(env, chatId, detail.text, detail.markup, 'HTML');
      } else {
        await sendMessage(env, chatId, '❌ این کار پیدا نشد.');
      }
      return;
    }

    await sendMessage(env, chatId, '🏠 منوی اصلی\n\nچه کاری انجام بدهیم؟', mainMenuKeyboard(isAdmin));
  } else if (command === '/menu') {
    await safeClearChatDrafts(env, chatId);
    await sendMessage(env, chatId, '🏠 منوی اصلی\n\nچه کاری انجام بدهیم؟', mainMenuKeyboard(isAdmin));
  } else if (command === '/admin') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    await sendMessage(env, chatId, '🛠 پنل مدیریت\n\nگزینه مورد نظرت رو انتخاب کن:', adminMenuKeyboard(isOwner));
  } else if (command === '/hide') {
    await sendMessage(env, chatId, 'Menu hidden. Send /menu to show it again.', { remove_keyboard: true });
  } else if (command === '/stop') {
    const cur = getUserNotifyPrefs(state, prefId);
    setUserNotifyPrefs(state, prefId, 'mute', cur.series);
    await saveState(env, state);
    await sendMessage(env, chatId, '🔕 اعلان چپترهای جدید برای شما بی‌صدا شد. هر وقت خواستی از دکمه «🔔 تنظیم اعلان‌ها» دوباره فعالش کن.');
  } else if (command === '/chapters' || command === '/list') {
    const folders = getSortedFolders(state);
    if (folders.length > 0 && Object.keys(seriesMap).length > 0) {
      const hub = buildChaptersHub(state);
      await sendMessage(env, chatId, hub.text, hub.markup, 'HTML');
    } else {
      const botUsername = await getBotUsername(env);
      const view = buildChaptersPage(seriesMap, 1, botUsername, 'all', {});
      await sendMessage(env, chatId, view.text, view.markup, 'HTML');
    }
  } else if (command === '/help') {
    let helpText = 'Commands:\n\n/menu\n/start\n/stop\n/chapters\n/searchwork\n/notify\n/stitchmenu\n/extractpdf';
    if (isAdmin) helpText += '\n\nAdmin only:\n/admin\n/requests\n/cache\n/members\n/folders\n/editwork\n/broadcast' + (isOwner ? '\n/checknews' : '') + '\n/add Title | URL\n/remove key\n/poster key (send as photo caption)\n/testdl URL';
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
    await saveState(env, state);
    await sendMessage(env, chatId, 'Poster saved.\n\nkey: ' + key + '\ntitle: ' + seriesMap[key].title);
  } else if (command === '/add') {
    if (!isAdmin) { await sendMessage(env, chatId, 'Not allowed.'); return; }
    const rawArg = text.replace(/^\/\S+\s*/, '').trim();
    const pipeIdx = rawArg.indexOf('|');
    const title = pipeIdx >= 0 ? rawArg.slice(0, pipeIdx).trim() : '';
    const url = pipeIdx >= 0 ? rawArg.slice(pipeIdx + 1).trim() : '';
    if (!title || !url) {
      await sendMessage(env, chatId, 'Wrong format. Use: /add Title | URL');
      return;
    }
    if (!isHttpUrl(url)) {
      await sendMessage(env, chatId, '❌ لینک باید با http:// یا https:// شروع شود.');
      return;
    }
    const resolved = resolveSeriesKey(seriesMap, title, url);
    const key = resolved.key;
    const old = resolved.existedSameUrl ? (seriesMap[key] || {}) : {};
    seriesMap[key] = {
      title: title,
      kind: 'auto',
      url: url,
      free_only: old.free_only !== undefined ? old.free_only : true,
      last_chapter: resolved.existedSameUrl ? (old.last_chapter || null) : null,
      fail_count: 0,
      updated_at: Math.floor(Date.now() / 1000),
    };
    if (resolved.existedSameUrl && old.last_url) seriesMap[key].last_url = old.last_url;
    if (resolved.existedSameUrl && old.method) seriesMap[key].method = old.method;
    const poster = posterId || old.poster_file_id;
    if (poster) seriesMap[key].poster_file_id = poster;
    if (old.folder_id) seriesMap[key].folder_id = old.folder_id;
    if (old.prices && typeof old.prices === 'object' && !Array.isArray(old.prices)) seriesMap[key].prices = old.prices;
    if (old.title_fa) seriesMap[key].title_fa = old.title_fa;
    state.series = seriesMap;
    await saveState(env, state);
    const statusLabel = resolved.existedSameUrl
      ? (posterId ? 'Updated existing series with poster.' : 'Updated existing series.')
      : (posterId ? 'Added with poster.' : 'Added.');
    await sendMessage(env, chatId, statusLabel + '\n\nkey: ' + key + '\ntitle: ' + title);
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
    if (state.user_prefs && typeof state.user_prefs === 'object') {
      Object.values(state.user_prefs).forEach(function (pref) {
        if (pref && Array.isArray(pref.series)) {
          pref.series = pref.series.filter(function (k) { return k !== key; });
        }
      });
    }
    await saveState(env, state);
    await sendMessage(env, chatId, 'Removed.\n\nkey: ' + key + '\ntitle: ' + title);
  }

  if (changed) await saveState(env, state);
}

export default {
  async fetch(request, env) {
    if (request.method !== 'POST') return new Response('OK', { status: 200 });

    const secret = String(env.WEBHOOK_SECRET || '');
    const token = request.headers.get('X-Telegram-Bot-Api-Secret-Token') || '';
    if (!secret || !timingSafeEqualStr(token, secret)) {
      return new Response('Forbidden', { status: 403 });
    }

    let body = null;
    try {
      body = await request.json();
      await processUpdate(body, env);
    } catch (e) {
      console.error(e);
      try {
        const msg = body && (body.message || (body.callback_query && body.callback_query.message));
        const from = body && ((body.message && body.message.from) || (body.callback_query && body.callback_query.from));
        const cid = msg && msg.chat && msg.chat.id ? String(msg.chat.id) : '';
        const fid = from && from.id ? String(from.id) : cid;
        if (cid && isAdminUser(env, fid, cid)) {
          const errText = (e && e.message) ? String(e.message) : String(e || 'Unknown error');
          await sendMessage(env, cid, '⚠️ خطای ربات: ' + errText.slice(0, 300));
        }
      } catch (innerErr) {
        console.error('Error reporting failed:', innerErr);
      }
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
      ).then(function (r) {
        if (!r.ok) console.error('Scheduled check dispatch failed: HTTP ' + r.status);
      }).catch(function (e) {
        console.error('Scheduled check dispatch error:', e);
      })
    );
  },
};
