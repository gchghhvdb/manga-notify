name: Download Chapter

on:
  workflow_dispatch:
    inputs:
      chapter_url:
        description: "Chapter URL"
        required: true
        type: string
      chat_id:
        description: "Telegram chat ID (leave empty for admin)"
        required: false
        default: ""
        type: string
      series_title:
        description: "Series title (optional)"
        required: false
        default: ""
        type: string
      chapter_label:
        description: "Chapter label (optional)"
        required: false
        default: ""
        type: string
      cache_key:
        description: "Cache key (optional)"
        required: false
        default: ""
        type: string
      stitch_width:
        description: "Stitch target width (empty=raw, 0=original, 800/1000/1200)"
        required: false
        default: ""
        type: string
      source_cache_key:
        description: "Source raw cache key for stitching from Telegram"
        required: false
        default: ""
        type: string
      cleanup_msg_ids:
        description: "Comma-separated message IDs to delete after delivery"
        required: false
        default: ""
        type: string
      chapter_range:
        description: "Optional batch range like 1-10"
        required: false
        default: ""
        type: string
      smart_mode:
        description: "Enable Smart AI + Cloudflare downloader test mode (true/false)"
        required: false
        default: ""
        type: string

jobs:
  download:
    runs-on: ubuntu-latest
    timeout-minutes: 25

    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install fast libraries
        run: pip install requests curl_cffi beautifulsoup4 Pillow pymupdf

      - name: Download chapter (fast)
        id: fast
        run: python download.py
        env:
          TELEGRAM_TOKEN: ${{ secrets.TELEGRAM_TOKEN }}
          ADMIN_CHAT_ID: ${{ secrets.ADMIN_CHAT_ID }}
          GIST_ID: ${{ secrets.GIST_ID }}
          GIST_TOKEN: ${{ secrets.GIST_TOKEN }}
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          LUACOMIC_PROXY: ${{ secrets.LUACOMIC_PROXY }}
          CHAPTER_URL: ${{ inputs.chapter_url }}
          CHAT_ID: ${{ inputs.chat_id }}
          SERIES_TITLE: ${{ inputs.series_title }}
          CHAPTER_LABEL: ${{ inputs.chapter_label }}
          CACHE_KEY: ${{ inputs.cache_key }}
          STITCH_WIDTH: ${{ inputs.stitch_width }}
          SOURCE_CACHE_KEY: ${{ inputs.source_cache_key }}
          CLEANUP_MSG_IDS: ${{ inputs.cleanup_msg_ids }}
          CHAPTER_RANGE: ${{ inputs.chapter_range }}
          SMART_MODE: ${{ inputs.smart_mode }}

      - name: Install Camoufox library (fallback only)
        if: steps.fast.outputs.need_browser == 'true'
        id: camo_lib
        run: |
          pip install "camoufox[geoip]"
          VER=$(python -c 'import importlib.metadata as m; print(m.version("camoufox"))')
          echo "ver=$VER" >> "$GITHUB_OUTPUT"

      - name: Cache stealth browser (fallback only)
        if: steps.fast.outputs.need_browser == 'true'
        id: camo_cache
        uses: actions/cache@v4
        with:
          path: ~/.cache/camoufox
          key: camoufox-${{ runner.os }}-${{ steps.camo_lib.outputs.ver }}

      - name: Install stealth browser (fallback only)
        if: steps.fast.outputs.need_browser == 'true'
        env:
          GITHUB_TOKEN: ${{ github.token }}
          SMART_MODE: ${{ inputs.smart_mode }}
          CACHE_HIT: ${{ steps.camo_cache.outputs.cache-hit }}
        run: |
          if [ "$CACHE_HIT" != "true" ]; then
            for i in 1 2 3; do
              python -m camoufox fetch && break
              if [ "$i" -eq 3 ]; then rm -rf ~/.cache/camoufox; exit 1; fi
              echo "camoufox fetch failed (attempt $i), retrying..."
              sleep $((i * 5))
            done
          fi
          if [ "$SMART_MODE" = "true" ]; then
            command -v xvfb-run >/dev/null 2>&1 || (sudo apt-get update && sudo apt-get install -y xvfb)
          fi

      - name: Download chapter (browser fallback)
        if: steps.fast.outputs.need_browser == 'true'
        run: |
          if [ "$SMART_MODE" = "true" ] && command -v xvfb-run >/dev/null 2>&1; then
            xvfb-run --auto-servernum --server-args="-screen 0 1366x768x24" python download.py --browser
          else
            python download.py --browser
          fi
        env:
          GITHUB_TOKEN: ${{ github.token }}
          TELEGRAM_TOKEN: ${{ secrets.TELEGRAM_TOKEN }}
          ADMIN_CHAT_ID: ${{ secrets.ADMIN_CHAT_ID }}
          GIST_ID: ${{ secrets.GIST_ID }}
          GIST_TOKEN: ${{ secrets.GIST_TOKEN }}
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          LUACOMIC_PROXY: ${{ secrets.LUACOMIC_PROXY }}
          CHAPTER_URL: ${{ inputs.chapter_url }}
          CHAT_ID: ${{ inputs.chat_id }}
          SERIES_TITLE: ${{ inputs.series_title }}
          CHAPTER_LABEL: ${{ inputs.chapter_label }}
          CACHE_KEY: ${{ inputs.cache_key }}
          STITCH_WIDTH: ${{ inputs.stitch_width }}
          SOURCE_CACHE_KEY: ${{ inputs.source_cache_key }}
          CLEANUP_MSG_IDS: ${{ inputs.cleanup_msg_ids }}
          CHAPTER_RANGE: ${{ inputs.chapter_range }}
          SMART_MODE: ${{ inputs.smart_mode }}
