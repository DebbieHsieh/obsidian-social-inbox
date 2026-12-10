#!/usr/bin/env python3
"""
Cross-platform social & web link fetcher for Obsidian Social Inbox (local-first, $0/month).
Supports: Instagram (Reels + photo/carousel posts), Threads (root post + full author self-thread
+ carousel images/videos), YouTube (subtitles first, local Whisper fallback), and general web pages
via Jina Reader (`r.jina.ai`).

Usage:
  fetch_link.py <platform> <item_id> <url>
Outputs a single JSON object to stdout.
"""
from __future__ import annotations

import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        v = os.path.expandvars(os.path.expanduser(v))
        os.environ.setdefault(k, v)


_load_dotenv(REPO_ROOT / ".env")
os.environ["PATH"] = f"/opt/homebrew/bin:{Path.home()}/.local/bin:" + os.environ.get("PATH", "")

ATTACH_DIR = Path(
    os.path.expandvars(
        os.path.expanduser(
            os.environ.get("OBSIDIAN_ATTACH_DIR", str(Path.home() / "Documents/ObsidianVault/Attachments"))
        )
    )
)
TRANSCRIBE_SH = Path(
    os.path.expandvars(
        os.path.expanduser(os.environ.get("TRANSCRIBE_SCRIPT", str(SCRIPT_DIR / "transcribe.sh")))
    )
)
IG_COOKIES = Path(
    os.path.expandvars(
        os.path.expanduser(os.environ.get("IG_COOKIES_FILE", str(REPO_ROOT / "ig_cookies.txt")))
    )
)

MAX_IMAGES = int(os.environ.get("MAX_IMAGES", "20"))
MAX_YT_WHISPER_SECONDS = int(os.environ.get("MAX_YT_WHISPER_SECONDS", "5400"))

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-Dest": "document",
}


def safe_title(text: str, fallback: str = "") -> str:
    if text:
        for line in text.splitlines():
            cleaned = re.sub(r"\s+", " ", line).strip()
            cleaned = re.sub(r"^[#\-*>\s]+", "", cleaned).strip()
            if len(cleaned) >= 2:
                return cleaned[:60]
    return (fallback or "Untitled")[:60]


def resolve_redirect(url: str) -> str:
    try:
        r = subprocess.run(
            [
                "curl", "-sSL", "--max-time", "20", "-o", "/dev/null",
                "-w", "%{url_effective}",
                "-H", f"User-Agent: {BROWSER_HEADERS['User-Agent']}",
                "-H", f"Accept: {BROWSER_HEADERS['Accept']}",
                "-H", "Sec-Fetch-Mode: navigate",
                url,
            ],
            capture_output=True, text=True, timeout=25,
        )
        eff = r.stdout.strip()
        if eff.startswith("http"):
            return eff
    except Exception:
        pass
    return url


def clean_url_params(url: str, keep_params=None) -> str:
    p = urllib.parse.urlsplit(url)
    if keep_params:
        qs = urllib.parse.parse_qsl(p.query)
        filtered = [(k, v) for k, v in qs if k in keep_params]
        query = urllib.parse.urlencode(filtered)
    else:
        query = ""
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, query, ""))


def guess_ext(url: str, content_type: str = "") -> str:
    ct = (content_type or "").lower()
    if "png" in ct:
        return "png"
    if "webp" in ct:
        return "webp"
    if "gif" in ct:
        return "gif"
    if "jpeg" in ct or "jpg" in ct:
        return "jpg"
    path = urllib.parse.urlsplit(url).path.lower()
    for ext in ("jpg", "jpeg", "png", "webp", "gif"):
        if path.endswith(f".{ext}"):
            return "jpg" if ext == "jpeg" else ext
    return "jpg"


def download_images(urls: list[str], item_id: str, referer: str = "") -> list[str]:
    ATTACH_DIR.mkdir(parents=True, exist_ok=True)
    saved = []
    seen = set()
    idx = 0
    for u in urls:
        if not u or not u.startswith("http"):
            continue
        u = html_lib.unescape(u)
        key = urllib.parse.urlsplit(u).path
        if key in seen:
            continue
        seen.add(key)
        idx += 1
        if idx > MAX_IMAGES:
            break
        headers = {"User-Agent": BROWSER_HEADERS["User-Agent"]}
        if referer:
            headers["Referer"] = referer
        try:
            req = urllib.request.Request(u, headers=headers)
            with urllib.request.urlopen(req, timeout=25) as resp:
                ct = resp.headers.get("Content-Type", "")
                data = resp.read()
                if len(data) < 2048:
                    continue
                ext = guess_ext(u, ct)
                fname = f"{item_id}-img{len(saved) + 1}.{ext}"
                out_path = ATTACH_DIR / fname
                out_path.write_bytes(data)
                saved.append(fname)
        except Exception:
            continue
    return saved


def transcribe_local_file(item_id: str, media_path: Path) -> tuple[str, bool]:
    r = subprocess.run(
        [str(TRANSCRIBE_SH), "--file", "--auto-lang", item_id, str(media_path)],
        capture_output=True, text=True, timeout=600,
    )
    if r.returncode != 0:
        return "(Transcription failed)", False
    text = (r.stdout or "").strip()
    if not text:
        return "(No speech detected, possibly music-only or text-card video)", False
    return text, True


def extract_hashtags(text: str) -> list[str]:
    tags = re.findall(r"#([^\s#.,!?;:()\[\]{}\"'/\\]+)", text or "")
    seen = set()
    out = []
    for t in tags:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


# ---------------- INSTAGRAM ---------------- #
def fetch_instagram(url: str, item_id: str) -> dict:
    resolved = resolve_redirect(url)
    clean = clean_url_params(resolved)

    yt_cmd = ["yt-dlp", "--dump-single-json", "--no-download", "--no-warnings"]
    if IG_COOKIES.exists():
        yt_cmd += ["--cookies", str(IG_COOKIES)]
    yt_cmd.append(clean)

    r = subprocess.run(yt_cmd, capture_output=True, text=True, timeout=60)
    if r.returncode == 0 and r.stdout.strip():
        data = json.loads(r.stdout)
        entries = data.get("entries") or [data]
        first = entries[0] if entries else data

        desc = (data.get("description") or first.get("description") or "").strip()
        uploader = data.get("uploader") or first.get("uploader") or ""
        channel = data.get("channel") or first.get("channel") or ""
        author = f"{uploader} (@{channel})" if uploader and channel and uploader != channel else (uploader or channel)
        title = safe_title(desc, data.get("title") or first.get("title") or "")
        tags = extract_hashtags(desc)

        transcript = ""
        has_speech = False
        with tempfile.TemporaryDirectory(prefix=f"ig-{item_id}-") as tmpdir:
            out_tpl = str(Path(tmpdir) / "media.%(ext)s")
            dl_cmd = [
                "yt-dlp", "-f", "bestaudio/best", "--no-playlist",
                "--no-warnings", "-o", out_tpl,
            ]
            if IG_COOKIES.exists():
                dl_cmd += ["--cookies", str(IG_COOKIES)]
            dl_cmd.append(clean)
            dl = subprocess.run(dl_cmd, capture_output=True, text=True, timeout=180)
            media_files = list(Path(tmpdir).glob("media.*"))
            if dl.returncode == 0 and media_files:
                transcript, has_speech = transcribe_local_file(item_id, media_files[0])
            else:
                transcript = "(Audio download failed)"

        return {
            "ok": True,
            "platform": "instagram",
            "canonical_url": clean,
            "title": title,
            "author": author,
            "type": "video",
            "content": desc,
            "tags": tags,
            "images": [],
            "transcript": transcript,
            "has_speech": has_speech,
            "error": None,
        }

    # Fallback for IG photo / carousel posts (no video)
    images = []
    desc = ""
    author = ""

    with tempfile.TemporaryDirectory(prefix=f"ig-gal-{item_id}-") as tmpdir:
        gcmd = ["gallery-dl", "--dest", tmpdir, "--range", f"1-{MAX_IMAGES}", "--write-metadata"]
        if IG_COOKIES.exists():
            gcmd += ["--cookies", str(IG_COOKIES)]
        gcmd.append(clean)
        gr = subprocess.run(gcmd, capture_output=True, text=True, timeout=90)
        if gr.returncode == 0:
            ATTACH_DIR.mkdir(parents=True, exist_ok=True)
            img_files = sorted(
                p for p in Path(tmpdir).rglob("*")
                if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
            )
            for i, p in enumerate(img_files[:MAX_IMAGES], start=1):
                ext = "jpg" if p.suffix.lower() == ".jpeg" else p.suffix.lower().lstrip(".")
                fname = f"{item_id}-img{i}.{ext}"
                shutil.copy2(p, ATTACH_DIR / fname)
                images.append(fname)
            meta_files = sorted(Path(tmpdir).rglob("*.json"))
            if meta_files:
                try:
                    m = json.loads(meta_files[0].read_text(encoding="utf-8"))
                    desc = (m.get("description") or "").strip()
                    author = m.get("fullname") or m.get("username") or ""
                except Exception:
                    pass

    # Fallback to Instagram embed/captioned page (public photo posts)
    if not desc and not images:
        m_code = re.search(r"instagram\.com/(?:p|reel|tv)/([A-Za-z0-9_-]+)", clean)
        if m_code:
            embed_url = f"https://www.instagram.com/p/{m_code.group(1)}/embed/captioned/"
            try:
                req = urllib.request.Request(embed_url, headers=BROWSER_HEADERS)
                with urllib.request.urlopen(req, timeout=20) as resp:
                    eh = resp.read().decode("utf-8", errors="replace")
                m_user = re.search(r'class="UsernameText"[^>]*>([^<]+)<', eh)
                if m_user:
                    author = html_lib.unescape(m_user.group(1)).strip()
                m_cap = re.search(r'<div class="Caption"[^>]*>(.*?)</div>', eh, re.S)
                if m_cap:
                    cap_html = re.sub(r'<a class="CaptionUsername"[^>]*>.*?</a>', "", m_cap.group(1), flags=re.S)
                    cap_html = re.sub(r'<div class="CaptionComments".*', "", cap_html, flags=re.S)
                    cap_html = re.sub(r"<br\s*/?>", "\n", cap_html)
                    desc = html_lib.unescape(re.sub(r"<[^>]+>", "", cap_html)).strip()
                img_urls = re.findall(r'class="EmbeddedMediaImage"[^>]+src="([^"]+)"', eh)
                if not img_urls:
                    img_urls = re.findall(r'"display_url":"(https:[^"]+)"', eh)
                    img_urls = [u.replace("\\u0026", "&").replace("\\/", "/") for u in img_urls]
                images = download_images(img_urls, item_id, referer="https://www.instagram.com/")
            except Exception:
                pass

    if not desc and not images:
        is_story = "/stories/" in clean
        err_msg = (
            "Instagram Stories require login cookies and expire after 24 hours"
            if is_story
            else (r.stderr or "Instagram fetch failed (login cookie may be required or post is private)").strip()[:200]
        )
        return {
            "ok": False,
            "platform": "instagram",
            "canonical_url": clean,
            "title": "",
            "author": "",
            "type": None,
            "content": "",
            "tags": [],
            "images": [],
            "transcript": "",
            "has_speech": False,
            "error": err_msg,
        }

    title = safe_title(desc, f"Instagram Post ({author})" if author else "Instagram Post")
    return {
        "ok": True,
        "platform": "instagram",
        "canonical_url": clean,
        "title": title,
        "author": author,
        "type": "image" if images else "text",
        "content": desc,
        "tags": extract_hashtags(desc),
        "images": images,
        "transcript": "",
        "has_speech": False,
        "error": None,
    }


# ---------------- THREADS ---------------- #
def _extract_threads_post_media(post: dict) -> tuple[list[str], list[str]]:
    img_urls = []
    vid_urls = []
    carousel = post.get("carousel_media") or []
    if carousel:
        for item in carousel:
            vids = item.get("video_versions") or []
            if vids and vids[0].get("url"):
                vid_urls.append(vids[0]["url"])
            else:
                cands = (item.get("image_versions2") or {}).get("candidates") or []
                if cands and cands[0].get("url"):
                    img_urls.append(cands[0]["url"])
    else:
        vids = post.get("video_versions") or []
        if vids and vids[0].get("url"):
            vid_urls.append(vids[0]["url"])
        else:
            cands = (post.get("image_versions2") or {}).get("candidates") or []
            if cands and cands[0].get("url"):
                img_urls.append(cands[0]["url"])
    return img_urls, vid_urls


def _extract_threads_text(post: dict) -> str:
    cap = (post.get("caption") or {}).get("text")
    if cap:
        return cap.strip()
    tpa = post.get("text_post_app_info") or {}
    frags = (tpa.get("text_fragments") or {}).get("fragments") or []
    parts = [f.get("plaintext") or "" for f in frags if isinstance(f, dict)]
    return "".join(parts).strip()


def fetch_threads(url: str, item_id: str) -> dict:
    resolved = resolve_redirect(url)
    clean = clean_url_params(resolved)

    m_code = re.search(r"threads\.(?:com|net)/@[^/]+/post/([A-Za-z0-9_-]+)", clean)
    if not m_code:
        m_code = re.search(r"threads\.(?:com|net)/(?:t|post)/([A-Za-z0-9_-]+)", clean)
    shortcode = m_code.group(1) if m_code else None

    try:
        req = urllib.request.Request(clean, headers=BROWSER_HEADERS)
        with urllib.request.urlopen(req, timeout=25) as resp:
            page_html = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        return {
            "ok": False, "platform": "threads", "canonical_url": clean,
            "title": "", "author": "", "type": None, "content": "",
            "tags": [], "images": [], "transcript": "", "has_speech": False,
            "error": f"Failed to load Threads page: {e}",
        }

    blocks = re.findall(r'<script[^>]+type=["\']application/json["\'][^>]*>(.*?)</script>', page_html, re.S)

    root_post = None
    self_thread_posts = []

    for blk in blocks:
        if shortcode and shortcode not in blk and "self_thread" not in blk:
            continue
        try:
            data = json.loads(blk)
        except Exception:
            continue

        def walk(obj):
            nonlocal root_post, self_thread_posts
            if isinstance(obj, dict):
                st = obj.get("self_thread")
                if isinstance(st, dict):
                    edges = (st.get("posts") or {}).get("edges") or []
                    for e in edges:
                        node = (e or {}).get("node")
                        if isinstance(node, dict) and node.get("code"):
                            self_thread_posts.append(node)

                media = obj.get("media")
                if isinstance(media, dict):
                    if (shortcode and media.get("code") == shortcode) or (not shortcode and media.get("caption")):
                        if root_post is None or (media.get("user") or {}).get("full_name"):
                            if (media.get("caption") or {}).get("text") or media.get("carousel_media") or media.get("image_versions2"):
                                root_post = media
                for v in obj.values():
                    walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    walk(v)

        walk(data)

    if root_post is None and shortcode:
        for blk in blocks:
            if shortcode not in blk:
                continue
            try:
                data = json.loads(blk)
            except Exception:
                continue

            def walk_fallback(obj):
                nonlocal root_post
                if root_post is not None:
                    return
                if isinstance(obj, dict):
                    if obj.get("code") == shortcode and ("caption" in obj or "text_post_app_info" in obj):
                        root_post = obj
                        return
                    for v in obj.values():
                        walk_fallback(v)
                elif isinstance(obj, list):
                    for v in obj:
                        walk_fallback(v)

            walk_fallback(data)

    if root_post is None:
        def meta(prop):
            m = re.search(rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]+content=["\']([^"\']*)["\']', page_html, re.I)
            if not m:
                m = re.search(rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(prop)}["\']', page_html, re.I)
            return html_lib.unescape(m.group(1)).strip() if m else ""

        og_title = meta("og:title")
        og_desc = meta("og:description")
        og_img = meta("og:image")
        if not og_desc and not og_img:
            return {
                "ok": False, "platform": "threads", "canonical_url": clean,
                "title": "", "author": "", "type": None, "content": "",
                "tags": [], "images": [], "transcript": "", "has_speech": False,
                "error": "Post data not found on Threads page (private or deleted)",
            }
        saved_imgs = download_images([og_img], item_id, referer="https://www.threads.com/") if og_img else []
        return {
            "ok": True,
            "platform": "threads",
            "canonical_url": clean,
            "title": safe_title(og_desc, og_title),
            "author": og_title,
            "type": "image" if saved_imgs else "text",
            "content": og_desc,
            "tags": extract_hashtags(og_desc),
            "images": saved_imgs,
            "transcript": "",
            "has_speech": False,
            "error": None,
        }

    u = root_post.get("user") or {}
    full_name = u.get("full_name") or ""
    username = u.get("username") or ""
    author = f"{full_name} (@{username})" if full_name and username else (full_name or (f"@{username}" if username else ""))

    root_text = _extract_threads_text(root_post)
    all_img_urls, all_vid_urls = _extract_threads_post_media(root_post)

    tpa = root_post.get("text_post_app_info") or {}
    lp = tpa.get("link_preview_attachment") or {}
    if lp.get("url"):
        lp_title = lp.get("title") or lp.get("display_url") or lp["url"]
        root_text += f"\n\nLink: [{lp_title}]({lp['url']})"

    qp = ((tpa.get("share_info") or {}).get("quoted_post")) or {}
    if qp and _extract_threads_text(qp):
        qu = (qp.get("user") or {}).get("username") or ""
        qtxt = _extract_threads_text(qp)
        quoted_block = "\n".join(f"> {line}" for line in qtxt.splitlines())
        root_text += f"\n\nQuoted (@{qu}):\n{quoted_block}"

    parts = [root_text] if root_text else []

    seen_codes = {root_post.get("code")}
    unique_replies = []
    for node in self_thread_posts:
        c = node.get("code")
        nu = (node.get("user") or {}).get("username") or ""
        if username and nu and nu != username:
            continue
        if c and c not in seen_codes:
            seen_codes.add(c)
            unique_replies.append(node)
    unique_replies.sort(key=lambda n: n.get("taken_at") or 0)

    for node in unique_replies:
        rtxt = _extract_threads_text(node)
        r_imgs, r_vids = _extract_threads_post_media(node)
        all_img_urls.extend(r_imgs)
        all_vid_urls.extend(r_vids)
        if rtxt:
            parts.append(rtxt)

    full_content = "\n\n---\n\n".join(parts).strip()
    saved_imgs = download_images(all_img_urls, item_id, referer="https://www.threads.com/")

    transcript = ""
    has_speech = False
    if all_vid_urls:
        with tempfile.TemporaryDirectory(prefix=f"th-{item_id}-") as tmpdir:
            vpath = Path(tmpdir) / "video.mp4"
            cr = subprocess.run(
                [
                    "curl", "-sSL", "--max-time", "180",
                    "-A", BROWSER_HEADERS["User-Agent"],
                    "-H", "Referer: https://www.threads.com/",
                    "-o", str(vpath), all_vid_urls[0],
                ],
                capture_output=True, text=True, timeout=200,
            )
            if cr.returncode == 0 and vpath.exists() and vpath.stat().st_size > 1024:
                transcript, has_speech = transcribe_local_file(item_id, vpath)
            else:
                transcript = "(Threads video download failed)"

    post_type = "video" if all_vid_urls else ("image" if saved_imgs else "text")
    title = safe_title(root_text or full_content, f"Threads ({author})" if author else "Threads Post")

    return {
        "ok": True,
        "platform": "threads",
        "canonical_url": clean,
        "title": title,
        "author": author,
        "type": post_type,
        "content": full_content,
        "tags": extract_hashtags(full_content),
        "images": saved_imgs,
        "transcript": transcript,
        "has_speech": has_speech,
        "error": None,
    }


# ---------------- YOUTUBE ---------------- #
def _clean_vtt(vtt_text: str) -> str:
    lines = []
    last = ""
    for raw in vtt_text.splitlines():
        s = raw.strip()
        if not s or s.startswith("WEBVTT") or s.startswith("Kind:") or s.startswith("Language:"):
            continue
        if "-->" in s or re.fullmatch(r"\d+", s):
            continue
        s = re.sub(r"<[^>]+>", "", s)
        s = html_lib.unescape(s).strip()
        if not s or s == last:
            continue
        lines.append(s)
        last = s
    return "\n".join(lines)


def fetch_youtube(url: str, item_id: str) -> dict:
    r = subprocess.run(
        ["yt-dlp", "--dump-single-json", "--no-download", "--no-warnings", url],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0 or not r.stdout.strip():
        return {
            "ok": False, "platform": "youtube", "canonical_url": url,
            "title": "", "author": "", "type": None, "content": "",
            "tags": [], "images": [], "transcript": "", "has_speech": False,
            "error": (r.stderr or "YouTube metadata fetch failed").strip()[:200],
        }

    data = json.loads(r.stdout)
    title = (data.get("title") or "").strip() or "Untitled"
    author = (data.get("uploader") or data.get("channel") or "").strip()
    desc = (data.get("description") or "").strip()
    duration = data.get("duration") or 0
    canonical = data.get("webpage_url") or url
    tags = (data.get("tags") or [])[:15]

    transcript = ""
    has_speech = False

    with tempfile.TemporaryDirectory(prefix=f"yt-{item_id}-") as tmpdir:
        sub_cmd = [
            "yt-dlp", "--skip-download", "--write-subs", "--write-auto-subs",
            "--sub-langs", "zh-Hant,zh-TW,zh-Hans,zh,en",
            "--sub-format", "vtt", "--no-warnings",
            "-o", str(Path(tmpdir) / "sub.%(ext)s"),
            canonical,
        ]
        subprocess.run(sub_cmd, capture_output=True, text=True, timeout=60)
        vtts = sorted(Path(tmpdir).glob("*.vtt"))
        if vtts:
            def sub_rank(p: Path):
                n = p.name.lower()
                for idx, pref in enumerate(["zh-hant", "zh-tw", "zh-hans", "zh", "en"]):
                    if f".{pref}." in n:
                        return idx
                return 99
            vtts.sort(key=sub_rank)
            transcript = _clean_vtt(vtts[0].read_text(encoding="utf-8", errors="replace"))
            has_speech = bool(transcript.strip())

        if not has_speech:
            if duration and duration > MAX_YT_WHISPER_SECONDS:
                transcript = f"(Skipped local transcription: duration {int(duration // 60)} min exceeds limit and no subtitles available)"
            else:
                out_tpl = str(Path(tmpdir) / "audio.%(ext)s")
                dl = subprocess.run(
                    [
                        "yt-dlp", "-f", "bestaudio[ext=m4a]/bestaudio/best",
                        "--no-playlist", "--no-warnings", "-o", out_tpl, canonical,
                    ],
                    capture_output=True, text=True, timeout=300,
                )
                audio_files = list(Path(tmpdir).glob("audio.*"))
                if dl.returncode == 0 and audio_files:
                    transcript, has_speech = transcribe_local_file(item_id, audio_files[0])
                else:
                    transcript = "(YouTube audio download failed)"

    return {
        "ok": True,
        "platform": "youtube",
        "canonical_url": canonical,
        "title": title,
        "author": author,
        "type": "video",
        "content": desc,
        "tags": tags,
        "images": [],
        "transcript": transcript,
        "has_speech": has_speech,
        "error": None,
    }


# ---------------- GENERAL WEB ---------------- #
def fetch_web(url: str, item_id: str) -> dict:
    jina_url = f"https://r.jina.ai/{url}"
    try:
        req = urllib.request.Request(
            jina_url,
            headers={
                "User-Agent": BROWSER_HEADERS["User-Agent"],
                "Accept": "text/markdown,text/plain,*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=35) as resp:
            txt = resp.read().decode("utf-8", errors="replace").strip()

        title = ""
        m_title = re.search(r"^Title:\s*(.+)$", txt, re.M)
        if m_title:
            title = m_title.group(1).strip()

        m_body = re.search(r"Markdown Content:\s*\n([\s\S]+)$", txt)
        body = m_body.group(1).strip() if m_body else txt

        if body:
            return {
                "ok": True,
                "platform": "web",
                "canonical_url": url,
                "title": safe_title(title or body, urllib.parse.urlsplit(url).netloc),
                "author": urllib.parse.urlsplit(url).netloc,
                "type": "web",
                "content": body[:30000],
                "tags": [],
                "images": [],
                "transcript": "",
                "has_speech": False,
                "error": None,
            }
    except Exception:
        pass

    try:
        req = urllib.request.Request(url, headers=BROWSER_HEADERS)
        with urllib.request.urlopen(req, timeout=20) as resp:
            page = resp.read().decode("utf-8", errors="replace")
        m_t = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
        title = html_lib.unescape(m_t.group(1)).strip() if m_t else ""
        cleaned = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)
        cleaned = html_lib.unescape(re.sub(r"<[^>]+>", "\n", cleaned))
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        return {
            "ok": True,
            "platform": "web",
            "canonical_url": url,
            "title": safe_title(title or cleaned, urllib.parse.urlsplit(url).netloc),
            "author": urllib.parse.urlsplit(url).netloc,
            "type": "web",
            "content": cleaned[:20000],
            "tags": [],
            "images": [],
            "transcript": "",
            "has_speech": False,
            "error": None,
        }
    except Exception as e:
        return {
            "ok": False, "platform": "web", "canonical_url": url,
            "title": "", "author": "", "type": None, "content": "",
            "tags": [], "images": [], "transcript": "", "has_speech": False,
            "error": f"Web fetch failed: {e}",
        }


def main():
    if len(sys.argv) < 4:
        print(json.dumps({"ok": False, "error": "Usage: fetch_link.py <platform> <item_id> <url>"}, ensure_ascii=False))
        sys.exit(1)

    platform = sys.argv[1].strip().lower()
    item_id = sys.argv[2].strip()
    url = sys.argv[3].strip()

    if platform not in {"instagram", "threads", "youtube", "web"}:
        print(json.dumps({"ok": False, "error": "Unsupported platform"}, ensure_ascii=False))
        sys.exit(1)
    if not re.fullmatch(r"[0-9A-Za-z_-]+", item_id):
        print(json.dumps({"ok": False, "error": "Invalid item_id"}, ensure_ascii=False))
        sys.exit(1)
    if not re.fullmatch(r"https?://[^\s'\"`\\;$|<>]+", url):
        print(json.dumps({"ok": False, "error": "Invalid URL format"}, ensure_ascii=False))
        sys.exit(1)

    # Safety net: auto-detect social platforms if caller passed 'web'
    if platform == "web":
        host = urllib.parse.urlsplit(url).netloc.lower()
        if "instagram.com" in host or "instagr.am" in host:
            platform = "instagram"
        elif "threads.com" in host or "threads.net" in host:
            platform = "threads"
        elif "youtube.com" in host or host == "youtu.be":
            platform = "youtube"

    handlers = {
        "instagram": fetch_instagram,
        "threads": fetch_threads,
        "youtube": fetch_youtube,
        "web": fetch_web,
    }
    try:
        result = handlers[platform](url, item_id)
    except Exception as e:
        result = {
            "ok": False, "platform": platform, "canonical_url": url,
            "title": "", "author": "", "type": None, "content": "",
            "tags": [], "images": [], "transcript": "", "has_speech": False,
            "error": f"Execution error: {e}",
        }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
