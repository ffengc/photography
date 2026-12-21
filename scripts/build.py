#!/usr/bin/env python3
"""Build the photography site from original photos kept OUTSIDE this repo.

Originals are only read, never modified or copied. Every subfolder of the originals folder is one
work: a single photo or a series. For each photo the script reads the date and camera settings,
then writes two watermarked WebP files with all metadata removed (a thumbnail for the grid, and a
large image for the work page and the lightbox), and renders the pages.

    python3 scripts/build.py                     # originals folder from config.local.yaml
    python3 scripts/build.py --originals PATH    # or give it explicitly
"""
import argparse
import datetime
import hashlib
import io
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageCms, ImageDraw, ImageFilter, ImageFont, ImageOps

REPO = Path(__file__).resolve().parent.parent
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.tif', '.tiff', '.heic', '.heif'}
# Changing anything here (or the watermark text) regenerates every image.
SETTINGS = {
    'version': 1,
    'large': {'max_w': 2048, 'max_h': 2048, 'quality': 84},
    'small': {'max_w': 1600, 'max_h': 640, 'quality': 80},
}
# The tiny previews in the row under each cover are made from the small file. Their height is in the file name
# (-t160), so changing it makes new files without renaming the others.
TINY = {'max_w': 480, 'max_h': 160, 'quality': 72}
# That row, as fractions of the tile's width: its height, the gap between previews, and the room kept for "+N".
# Keep in step with .strip in assets/css/style.css. The row holds at most STRIP_MAX previews: the cover and six others.
STRIP_HEIGHT, STRIP_GAP, STRIP_COUNT, STRIP_MAX = 0.08, 0.009, 0.09, 7
FONTS = [
    ('/System/Library/Fonts/HelveticaNeue.ttc', 0),
    ('/System/Library/Fonts/Helvetica.ttc', 0),
    ('/System/Library/Fonts/Supplemental/Arial.ttf', 0),
]
MAKES = {
    'NIKON CORPORATION': 'Nikon', 'NIKON': 'Nikon', 'CANON': 'Canon', 'SONY': 'Sony',
    'FUJIFILM': 'Fujifilm', 'PANASONIC': 'Panasonic', 'OLYMPUS CORPORATION': 'Olympus',
    'OM DIGITAL SOLUTIONS': 'OM System', 'LEICA CAMERA AG': 'Leica',
    'RICOH IMAGING COMPANY, LTD.': 'Ricoh', 'APPLE': 'Apple', 'DJI': 'DJI',
    'HASSELBLAD': 'Hasselblad', 'GOOGLE': 'Google', 'SAMSUNG': 'Samsung', 'XIAOMI': 'Xiaomi',
    'HUAWEI': 'Huawei',
}
# EXIF model codes shown under their product names.
MODELS = {'Canon EOS R6m2': 'Canon EOS R6 Mark II', 'ILCE-7CM2': 'Sony α7C II'}
EXIF_FIELDS = ('camera', 'lens', 'focal', 'aperture', 'shutter', 'iso')

Image.MAX_IMAGE_PIXELS = None  # originals are the user's own files; allow very large ones


def die(message):
    sys.exit(f'error: {message}')


def load_yaml(path):
    with open(path, encoding='utf-8') as f:
        return yaml.safe_load(f) or {}


def slugify(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


def resolve_paths(args):
    data = Path(args.data).expanduser().resolve()
    if not data.is_file():
        die(f'gallery data not found: {data}')
    out = Path(args.out).expanduser().resolve()
    originals = args.originals
    local = REPO / 'config.local.yaml'
    if not originals and local.is_file():
        originals = load_yaml(local).get('originals')
    if not originals:
        die('no originals folder: pass --originals PATH or set "originals:" in config.local.yaml')
    originals = Path(originals).expanduser().resolve()
    if not originals.is_dir():
        die(f'originals folder not found: {originals}')
    # Originals must never live inside the repo, and nothing may ever be written into them.
    if originals == REPO or REPO in originals.parents:
        die(f'the originals folder {originals} is inside the repo; move it outside {REPO}')
    if out == originals or originals in out.parents:
        die(f'the output folder {out} is inside the originals folder')
    return data, originals, out


def collect(data, originals):
    """Return the works and every photo, keyed by '<folder name>/<file name>'.

    Each subfolder of the originals folder is a work and its image files are the photos.
    gallery.yaml only adds information, keyed by folder name and then by file name.
    """
    config = data.get('works') or {}
    folders = sorted((p for p in originals.iterdir() if p.is_dir() and not p.name.startswith(('.', '_'))),
                     key=lambda p: p.name.lower())
    for name in config:
        if not (originals / name).is_dir():
            die(f'works: "{name}" in gallery.yaml has no folder in {originals}')
    works, photos, ids = [], {}, set()
    for folder in folders:
        meta = config.get(folder.name) or {}
        if meta.get('hidden'):
            continue  # the whole folder stays off the site: nothing in it is read or processed
        wid = str(meta.get('id') or slugify(folder.name) or 'work-' + hashlib.sha1(folder.name.encode()).hexdigest()[:6])
        if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', wid):
            die(f'works: id "{wid}" for "{folder.name}" must be lowercase letters, digits and hyphens')
        if wid in ids:
            die(f'works: two folders share the id "{wid}"; give one of them its own id in gallery.yaml')
        ids.add(wid)
        files = {p.name: p for p in sorted(folder.iterdir(), key=lambda p: p.name.lower())
                 if p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.startswith('.')}
        photo_config = meta.get('photos') or {}
        for name in photo_config:
            if name not in files:
                die(f'works: "{folder.name}/{name}" is in gallery.yaml but not in the folder')
        keys = []
        for name, path in files.items():
            entry = dict(photo_config.get(name) or {})
            if entry.get('hidden'):
                continue
            key = f'{folder.name}/{name}'
            pid = 'p-' + (slugify(path.stem) or hashlib.sha1(name.encode()).hexdigest()[:8])
            photos[key] = {'key': key, 'work': wid, 'path': path, 'entry': entry, 'pid': pid}
            keys.append(key)
        cover = meta.get('cover')
        if cover and f'{folder.name}/{cover}' not in photos:
            die(f'works: cover "{cover}" of "{folder.name}" is not a photo in that folder (or is hidden)')
        if keys:
            works.append({'id': wid, 'folder': folder.name, 'meta': meta, 'keys': keys,
                          'title': str(meta.get('title') or folder.name),
                          'location': str(meta.get('location') or folder.name)})
    return works, photos


def open_original(path, raw, tmp):
    """Open an original lazily. HEIC goes through macOS sips into a temp JPEG outside the repo."""
    if path.suffix.lower() in ('.heic', '.heif'):
        converted = Path(tmp) / (hashlib.sha1(raw).hexdigest() + '.jpg')
        if not converted.exists():
            subprocess.run(['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '100',
                            str(path), '--out', str(converted)], check=True, capture_output=True)
        return Image.open(converted)
    return Image.open(io.BytesIO(raw))


def read_exif(im):
    """Return the camera settings that are present, and the capture time (or None)."""
    exif = im.getexif()
    sub = exif.get_ifd(0x8769)

    def text(value):
        if isinstance(value, bytes):
            value = value.decode('utf-8', 'ignore')
        return str(value or '').replace('\x00', '').strip()

    def number(value):
        if isinstance(value, (tuple, list)):
            value = value[0] if value else None
        try:
            value = float(value)
        except (TypeError, ValueError, ZeroDivisionError):
            return None
        return value if math.isfinite(value) and value > 0 else None

    make, model, lens = text(exif.get(0x010F)), text(exif.get(0x0110)), text(sub.get(0xA434))
    brand = MAKES.get(make.upper(), make)
    if model in MODELS:
        camera = MODELS[model]
    elif brand == 'Apple' or (model and brand and brand.split()[0].lower() in model.lower()):
        camera = model or brand
    else:
        camera = f'{brand} {model}'.strip()
    # Drop empty lens names and generic ones like "6.7 mm f/1.7" that only repeat focal length and aperture.
    if re.fullmatch(r'[-\s]*', lens) or ' f/0' in lens or re.fullmatch(r'[\d.]+\s*mm\s*f/[\d.]+', lens):
        lens = ''
    focal, fnum, expo, iso, focal35 = (number(sub.get(tag)) for tag in (0x920A, 0x829D, 0x829A, 0x8827, 0xA405))
    result = {'camera': camera, 'lens': lens}
    if focal:
        result['focal'] = f'{round(focal, 1):g}mm'
        if focal35 and focal35 / focal > 1.6:  # small sensors (phones, drones): add the 35mm equivalent
            result['focal'] += f' ({round(focal35):g}mm equiv.)'
    if fnum:
        result['aperture'] = f'f/{round(fnum, 1):g}'
    if expo:
        inverse = 1 / expo
        if expo < 1 and abs(inverse - round(inverse)) < 0.05 * inverse:
            result['shutter'] = f'1/{round(inverse)}s'
        else:
            result['shutter'] = f'{round(expo, 1):g}s'
    if iso:
        result['iso'] = f'ISO {int(iso)}'
    stamp = text(sub.get(0x9003)) or text(sub.get(0x9004))
    try:
        taken = datetime.datetime.strptime(stamp[:19], '%Y:%m:%d %H:%M:%S') if stamp else None
    except ValueError:
        taken = None
    return result, taken


def normalize(field, value):
    """Tidy a camera setting typed into gallery.yaml, e.g. aperture 4 -> f/4, iso 400 -> ISO 400."""
    text = str(value).strip()
    is_number = re.fullmatch(r'\d+(\.\d+)?', text)
    if field == 'iso' and is_number:
        return f'ISO {text}'
    if field == 'aperture' and is_number:
        return f'f/{text}'
    if field == 'focal' and is_number:
        return f'{text}mm'
    if field == 'shutter' and re.fullmatch(r'(1/)?\d+(\.\d+)?', text):
        return f'{text}s'
    return text


def exif_line(info, work_meta):
    """Camera settings shown under a photo: read from the file, filled in or overridden by gallery.yaml."""
    entry = info['entry']
    if entry.get('show_exif') is False:
        return ''
    values = dict(info['exif'])
    for field in EXIF_FIELDS:
        if not values.get(field) and work_meta.get(field) not in (None, ''):
            values[field] = normalize(field, work_meta[field])
        if entry.get(field) not in (None, ''):
            values[field] = normalize(field, entry[field])
    return ' · '.join(values[f] for f in EXIF_FIELDS if values.get(f))


def to_srgb(im):
    icc = im.info.get('icc_profile')
    if icc:
        try:
            if im.mode not in ('RGB', 'CMYK', 'L'):
                im = im.convert('RGB')
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                           ImageCms.createProfile('sRGB'), outputMode='RGB')
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass  # unusable profile: treat the pixels as sRGB
    return im.convert('RGB')


def fit(im, cfg):
    scale = min(cfg['max_w'] / im.width, cfg['max_h'] / im.height, 1.0)
    if scale < 1:
        size = (max(1, round(im.width * scale)), max(1, round(im.height * scale)))
        im = im.resize(size, Image.LANCZOS).filter(ImageFilter.UnsharpMask(radius=0.8, percent=40, threshold=2))
    return im


def find_font():
    return next((spec for spec in FONTS if Path(spec[0]).is_file()), None)


def add_watermark(im, text, font_spec):
    if not text:
        return im
    short = min(im.size)
    size = max(11, round(short * 0.022))
    font = ImageFont.truetype(font_spec[0], size, index=font_spec[1]) if font_spec else ImageFont.load_default(size)
    layer = Image.new('RGBA', im.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    _, _, right, bottom = draw.textbbox((0, 0), text, font=font)
    margin = max(8, round(short * 0.025))
    x, y = im.width - margin - right, im.height - margin - bottom
    offset = max(1, round(size / 16))
    draw.text((x + offset, y + offset), text, font=font, fill=(0, 0, 0, 70))
    draw.text((x, y), text, font=font, fill=(255, 255, 255, 170))
    return Image.alpha_composite(im.convert('RGBA'), layer).convert('RGB')


def save_clean(im, dest, quality):
    """Write pixels only: a fresh image carries no EXIF, GPS, XMP or ICC data."""
    clean = Image.new('RGB', im.size)
    clean.paste(im)
    dest.parent.mkdir(parents=True, exist_ok=True)
    clean.save(dest, 'WEBP', quality=quality, method=6)


def is_clean(path):
    """True if a WebP file holds image data only (no EXIF, XMP or ICC chunks)."""
    data = path.read_bytes()
    if data[:4] != b'RIFF' or data[8:12] != b'WEBP':
        return False
    i = 12
    while i + 8 <= len(data):
        fourcc, size = data[i:i + 4], struct.unpack('<I', data[i + 4:i + 8])[0]
        if fourcc not in (b'VP8 ', b'VP8L', b'VP8X', b'ALPH'):
            return False
        if fourcc == b'VP8X' and data[i + 8] & 0x2C:  # ICC, EXIF or XMP flag set
            return False
        i += 8 + size + (size & 1)
    return True


def process_all(photos, out, watermark):
    font = find_font()
    settings_tag = json.dumps([SETTINGS, watermark], sort_keys=True).encode()
    keep, made, reused = set(), 0, 0
    with tempfile.TemporaryDirectory() as tmp:
        for info in photos.values():
            raw = info['path'].read_bytes()
            digest = hashlib.sha1(raw + settings_tag).hexdigest()[:12]
            small = f'photos/{info["work"]}/{digest}-s.webp'
            large = f'photos/{info["work"]}/{digest}-l.webp'
            tiny = f'photos/{info["work"]}/{digest}-t{TINY["max_h"]}.webp'
            im = open_original(info['path'], raw, tmp)
            info['exif'], info['taken'] = read_exif(im)
            if (out / small).exists() and (out / large).exists():
                reused += 1
            else:
                upright = to_srgb(ImageOps.exif_transpose(im))
                for rel, cfg in ((large, SETTINGS['large']), (small, SETTINGS['small'])):
                    save_clean(add_watermark(fit(upright, cfg), watermark, font), out / rel, cfg['quality'])
                made += 1
            im.close()
            if not (out / tiny).exists():
                with Image.open(out / small) as s:
                    save_clean(fit(s.convert('RGB'), TINY), out / tiny, TINY['quality'])
            keep.update((small, large, tiny))
            with Image.open(out / small) as s, Image.open(out / large) as l, Image.open(out / tiny) as t:
                color = '#%02x%02x%02x' % s.convert('RGB').resize((1, 1), Image.BOX).getpixel((0, 0))
                info.update(small=small, large=large, tiny=tiny, w=s.width, h=s.height, lw=l.width, lh=l.height,
                            tw=t.width, th=t.height, color=color)
    return keep, made, reused


def parse_date(value):
    if value in (None, ''):
        return None
    if isinstance(value, datetime.datetime):
        return value
    if isinstance(value, datetime.date):
        return datetime.datetime(value.year, value.month, value.day)
    text = str(value).strip()
    for pattern in ('%Y-%m-%d', '%Y-%m', '%Y'):
        try:
            return datetime.datetime.strptime(text, pattern)
        except ValueError:
            pass
    die(f'cannot read the date "{text}"; write it like 2025-11-27')


def fmt_day(when):
    return when.strftime('%B %-d, %Y')


def fmt_range(dates):
    lo, hi = min(dates), max(dates)
    if (lo.year, lo.month) == (hi.year, hi.month):
        return lo.strftime('%B %Y')
    if lo.year == hi.year:
        return f'{lo.strftime("%B")} – {hi.strftime("%B %Y")}'
    return f'{lo.strftime("%B %Y")} – {hi.strftime("%B %Y")}'


def arrange(data, works, photos, selected):
    """Order each work's photos, and order the works two ways for the home page.

    A work shows its cover first: its `cover` photo if set, else its first photo listed under `selected`, else its
    earliest one. Its other selected photos follow in the order they are listed, then the rest by time.
    Works are ordered by time, and curated: by where their photos first appear under `selected`, the rest after by time.
    """
    newest = str((data.get('site') or {}).get('timeline') or 'newest').lower() != 'oldest'
    rank = {key: i for i, key in enumerate(selected)}
    for info in photos.values():
        info['when'] = parse_date(info['entry'].get('date')) or info['taken']
    for work in works:
        known = [photos[k]['when'] for k in work['keys'] if photos[k]['when']]
        fallback = parse_date(work['meta'].get('date')) or (min(known) if known else None)
        for key in work['keys']:
            photos[key]['sort'] = photos[key]['when'] or fallback  # undated photos sort with their work
        timed = sorted(work['keys'], key=lambda k: (photos[k]['sort'] is None, photos[k]['sort'] or datetime.datetime.min, k))
        picked = sorted((k for k in timed if k in rank), key=rank.get)
        named = work['meta'].get('cover')
        cover = f'{work["folder"]}/{named}' if named else (picked or timed)[0]
        work['keys'] = [cover] + [k for k in picked if k != cover] + [k for k in timed if k != cover and k not in rank]
        work['dates'] = known or ([fallback] if fallback else [])
        dates = [photos[k]['sort'] for k in work['keys'] if photos[k]['sort']]
        work['when'] = (max(dates) if newest else min(dates)) if dates else None
        work['rank'] = min((rank[k] for k in work['keys'] if k in rank), default=None)

    dated = sorted((w for w in works if w['when']), key=lambda w: (w['when'], w['id']), reverse=newest)
    timeline = dated + sorted((w for w in works if not w['when']), key=lambda w: w['id'])
    curated = sorted((w for w in timeline if w['rank'] is not None), key=lambda w: w['rank'])
    return {'timeline': timeline, 'curated': curated + [w for w in timeline if w['rank'] is None]}


def make_env():
    return Environment(loader=FileSystemLoader(str(REPO / 'templates')),
                       autoescape=select_autoescape(['html']), trim_blocks=True, lstrip_blocks=True)


def render(out, data, photos, orders):
    env = make_env()
    site = data.get('site') or {}
    common = {'site': site, 'year': datetime.date.today().year, 'section': 'photographs', 'has_music': bool(data.get('music'))}
    works = orders['timeline']

    def strip(work, keys, root):
        """The row of small photos under a cover: as many as fit in one row, and how many are left over.

        Each one also carries its full-size files and its place on the work page, so hovering it can show it in the
        cover's frame and clicking it can open it.
        """
        shown, used = [], 0.0
        for i, key in enumerate(keys):
            width = photos[key]['tw'] / photos[key]['th'] * STRIP_HEIGHT + (STRIP_GAP if shown else 0)
            count_room = STRIP_COUNT if i + 1 < len(keys) else 0  # "+N" follows unless this is the last photo
            if len(shown) == STRIP_MAX or used + width + count_room > 1:
                break
            shown.append(key)
            used += width
        return ([{'src': root + photos[k]['tiny'], 'w': photos[k]['tw'], 'h': photos[k]['th'], 'color': photos[k]['color'],
                  'href': f'{root}w/{work["id"]}/#{photos[k]["pid"]}', 'small': root + photos[k]['small'], 'sw': photos[k]['w'],
                  'large': root + photos[k]['large'], 'lw': photos[k]['lw']}
                 for k in shown], len(keys) - len(shown))

    def tile(work, root, eager=False):
        """One work on the home page: its cover, a row of its photos, and a link to the cover on the work page.

        The row starts with the cover itself, so a series of four shows four small photos. A single photo gets no row.
        """
        cover = photos[work['keys'][0]]
        thumbs, more = strip(work, work['keys'], root) if len(work['keys']) > 1 else ([], 0)
        return {'href': f'{root}w/{work["id"]}/#{cover["pid"]}', 'small': root + cover['small'], 'large': root + cover['large'],
                'w': cover['w'], 'h': cover['h'], 'lw': cover['lw'], 'lh': cover['lh'], 'ar': f'{cover["w"] / cover["h"]:.4f}',
                'color': cover['color'], 'title': work['title'], 'date': fmt_range(work['dates']) if work['dates'] else '',
                'alt': str(cover['entry'].get('caption') or '').strip() or work['title'],
                'strip': thumbs, 'more': more, 'count': len(work['keys']), 'eager': eager}

    home = env.get_template('home.html').render(root='', **common, views=[
        {'id': 'curated', 'tiles': [tile(w, '', i in (1, 2)) for i, w in enumerate(orders['curated'])]},
        {'id': 'timeline', 'tiles': [tile(w, '') for w in orders['timeline']]}])
    (out / 'index.html').write_text(home, encoding='utf-8')

    # Previous / next work follow the chronological order of the home page.
    root = '../../'

    def neighbour(work):
        cover = photos[work['keys'][0]]
        return {'title': work['title'], 'href': f'{root}w/{work["id"]}/', 'thumb': root + cover['small'],
                'ar': f'{cover["w"] / cover["h"]:.4f}', 'color': cover['color']}

    page = env.get_template('work.html')
    for index, work in enumerate(works):
        meta = work['meta']
        count = len(work['keys'])
        parts = [work['location'] if work['location'] != work['title'] else '',
                 fmt_range(work['dates']) if work['dates'] else '',
                 f'{count} photographs' if count > 1 else '']
        shots = []
        for key in work['keys']:
            info = photos[key]
            entry = info['entry']
            caption = str(entry.get('caption') or '').strip()
            detail = [str(entry.get('location') or '').strip(), fmt_day(info['when']) if info['when'] else '']
            shots.append({'pid': info['pid'], 'src': root + info['large'], 'thumb': root + info['small'],
                          'lw': info['lw'], 'lh': info['lh'],
                          'ar': f'{info["lw"] / info["lh"]:.4f}', 'color': info['color'], 'caption': caption,
                          'detail': ' · '.join(d for d in detail if d), 'exif': exif_line(info, meta),
                          'alt': caption or work['title']})
        many = len(works) > 1
        html = page.render(root=root, **common, shots=shots,
                           prev=neighbour(works[index - 1]) if many else None,
                           next=neighbour(works[(index + 1) % len(works)]) if many else None,
                           work={'title': work['title'], 'meta': ' · '.join(p for p in parts if p),
                                 'note': str(meta.get('note') or '').strip()})
        target = out / 'w' / work['id'] / 'index.html'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding='utf-8')
    return 1 + len(works)


MONTHS = {m: i for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}
DAY_PREFIX = r'([a-z]{3})(\d{1,2})-(\d{4})(?!\d)'


def name_date(name):
    """'apr09-2023-sysu.JPG' -> (datetime(2023, 4, 9), 'apr09-2023'), or (None, None) when the name starts with no date."""
    m = re.match(DAY_PREFIX, name.lower())
    if not m or m.group(1) not in MONTHS:
        return None, None
    try:
        when = datetime.datetime(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
    except ValueError:
        return None, None
    return when, f'{m.group(1)}{when.day:02d}-{when.year}'


def collect_music(data, originals):
    """The Music page: the song, and the performance photos in `music.folder` (a folder inside the originals folder).

    These are photos of the user taken by others: no watermark and no camera settings. Their dates come from the
    file names, because their EXIF dates are when the files were saved. A collage listed under `split` becomes one
    photo per box; piece n of a collage is called "<file name>#n".
    """
    cfg = data.get('music')
    if not cfg:
        return None
    folder = (originals / str(cfg.get('folder') or '')).resolve()
    if originals not in folder.parents or not folder.is_dir():
        die(f'music: folder "{cfg.get("folder")}" not found inside {originals}')
    files = {p.name: p for p in sorted(folder.iterdir(), key=lambda p: p.name.lower())
             if p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.startswith('.')}
    split = cfg.get('split') or {}
    for name, boxes in split.items():
        if name not in files:
            die(f'music: "{name}" under split is not in {folder}')
        if not (isinstance(boxes, list) and boxes and all(
                isinstance(b, list) and len(b) == 4 and all(isinstance(v, int) for v in b) for b in boxes)):
            die(f'music: split of "{name}" must be a list of boxes like [left, top, right, bottom]')
    labels = {}
    for key, text in (cfg.get('labels') or {}).items():
        day = name_date(str(key))[1]
        if not day:
            die(f'music: label "{key}" is not a date like dec18-2023')
        labels[day] = str(text)
    items = {}
    for name, path in files.items():
        boxes = split.get(name) or [None]
        when, day = name_date(name)
        rest = Path(re.sub(DAY_PREFIX, '', name.lower(), count=1)).stem
        seq = re.search(r'-(\d+)$', rest)  # "-2": a later photo of the same day
        for i, box in enumerate(boxes, 1):
            key = f'{name}#{i}' if len(boxes) > 1 else name
            items[key] = {'key': key, 'path': path, 'box': box, 'when': when, 'label': labels.get(day, ''),
                          'order': (int(seq.group(1)) if seq else 1, i)}
    unused = set(labels) - {name_date(name)[1] for name in files}
    if unused:
        die(f'music: no photo is dated {", ".join(sorted(unused))} (labels)')
    song = dict(cfg.get('song') or {})
    refs = [r for r in [song.get('cover')] + list(song.get('studio') or []) if r]
    for ref in refs:
        if ref not in items:
            die(f'music: "{ref}" in song is not a photo in {folder} (piece n of a collage is "<file name>#n")')
    stage = [item for key, item in items.items() if key not in refs]
    undated = sorted(item['key'] for item in stage if item['when'] is None)
    if undated:
        die(f'music: no date at the start of the file name of {", ".join(undated)}; name them like apr09-2023-....jpg')
    stage.sort(key=lambda item: (-item['when'].toordinal(), item['order'], item['key']))
    used = set(refs) | {item['key'] for item in stage}
    return {'cfg': cfg, 'song': song, 'items': {k: v for k, v in items.items() if k in used}, 'stage': stage}


def process_plain(items, out, sub='music'):
    """Web files for photos that are not the user's photography: an optional crop, no watermark, no metadata."""
    tag = json.dumps([SETTINGS, 'plain'], sort_keys=True)
    keep, made = set(), 0
    with tempfile.TemporaryDirectory() as tmp:
        for item in items:
            raw = item['path'].read_bytes()
            digest = hashlib.sha1(raw + (tag + json.dumps(item['box'])).encode()).hexdigest()[:12]
            small, large = f'photos/{sub}/{digest}-s.webp', f'photos/{sub}/{digest}-l.webp'
            if not ((out / small).exists() and (out / large).exists()):
                im = open_original(item['path'], raw, tmp)
                upright = to_srgb(ImageOps.exif_transpose(im))
                im.close()
                if item['box']:
                    left, top, right, bottom = item['box']
                    if not (0 <= left < right <= upright.width and 0 <= top < bottom <= upright.height):
                        die(f'music: box {item["box"]} is outside {item["path"].name} ({upright.width}x{upright.height})')
                    upright = upright.crop((left, top, right, bottom))
                for rel, cfg in ((large, SETTINGS['large']), (small, SETTINGS['small'])):
                    save_clean(fit(upright, cfg), out / rel, cfg['quality'])
                made += 1
            keep.update((small, large))
            with Image.open(out / small) as s, Image.open(out / large) as l:
                color = '#%02x%02x%02x' % s.convert('RGB').resize((1, 1), Image.BOX).getpixel((0, 0))
                item.update(small=small, large=large, w=s.width, h=s.height, lw=l.width, lh=l.height, color=color)
    return keep, made


def side_fill(path, stops=16):
    """CSS background for the space beside a cover shown in a wider frame: its left and right edge colours, top to bottom."""
    with Image.open(path) as im:
        im = im.convert('RGB')
        band = max(1, im.width // 40)

        def edge(left):
            column = im.crop((left, 0, left + band, im.height)).resize((1, stops), Image.BOX)
            return ', '.join('#%02x%02x%02x' % column.getpixel((0, y)) for y in range(stops))

        return (f'linear-gradient({edge(0)}) left / 50% 100% no-repeat, '
                f'linear-gradient({edge(im.width - band)}) right / 50% 100% no-repeat')


def render_music(out, data, music):
    root = '../'
    site = data.get('site') or {}
    song = music['song']

    def view(item, alt=''):
        date = fmt_day(item['when']) if item['when'] else ''
        return {'small': root + item['small'], 'large': root + item['large'], 'w': item['w'], 'h': item['h'],
                'lw': item['lw'], 'lh': item['lh'], 'ar': f'{item["w"] / item["h"]:.4f}', 'color': item['color'],
                'date': date, 'label': item['label'],
                'alt': alt or ', '.join(t for t in (f'{site.get("author", "")} on stage', item['label'], date) if t)}

    shots = [view(item) for item in music['stage']]
    years = sorted({item['when'].year for item in music['stage']})
    song_view = None
    if song.get('title'):
        bv, nid = song.get('bilibili'), song.get('netease')
        song_view = {
            'title': str(song['title']), 'band': str(song.get('band') or ''), 'year': str(song.get('year') or ''),
            'note': str(song.get('note') or '').strip(), 'credits': [str(c) for c in song.get('credits') or []],
            'bilibili': f'https://www.bilibili.com/video/{bv}/' if bv else '',
            'embed': f'https://player.bilibili.com/player.html?bvid={bv}&autoplay=1&danmaku=0&high_quality=1' if bv else '',
            'netease': f'https://music.163.com/#/song?id={nid}' if nid else '',
            'poster': dict(view(music['items'][song['cover']]), sides=side_fill(out / music['items'][song['cover']]['small']))
                      if song.get('cover') else None,
            'studio': [view(music['items'][r], f'Recording {song["title"]}') for r in song.get('studio') or []]}
    html = make_env().get_template('music.html').render(
        root=root, site=site, year=datetime.date.today().year, section='music', has_music=True,
        song=song_view, shots=shots,
        span=(f'{years[0]} – {years[-1]}' if len(years) > 1 else str(years[0])) if years else '')
    target = out / 'music' / 'index.html'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding='utf-8')


def clean_stale(out, keep, work_ids):
    """Delete images and work pages that the current build no longer produces."""
    removed = 0
    photos_dir = out / 'photos'
    if photos_dir.is_dir():
        for path in sorted(photos_dir.rglob('*'), reverse=True):
            if path.is_file() and path.relative_to(out).as_posix() not in keep:
                path.unlink()
                removed += 1
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    pages_dir = out / 'w'
    if pages_dir.is_dir():
        for folder in pages_dir.iterdir():
            if folder.is_dir() and folder.name not in work_ids:
                (folder / 'index.html').unlink(missing_ok=True)
                if not any(folder.iterdir()):
                    folder.rmdir()
    return removed


def main():
    parser = argparse.ArgumentParser(description='Build the photography site.')
    parser.add_argument('--originals', help='folder with the original photos (must be outside this repo)')
    parser.add_argument('--data', default=str(REPO / 'gallery.yaml'), help='gallery data (default: gallery.yaml)')
    parser.add_argument('--out', default=str(REPO), help='where to write the site (default: this repo)')
    args = parser.parse_args()

    data_path, originals, out = resolve_paths(args)
    data = load_yaml(data_path)
    works, photos = collect(data, originals)
    selected = []
    for key in data.get('selected') or []:
        if key not in photos:
            die(f'selected: "{key}" not found; write it as "<folder name>/<file name>"')
        if key in selected:
            die(f'selected: "{key}" is listed twice')
        selected.append(key)

    music = collect_music(data, originals)  # checked before any image work, so mistakes in gallery.yaml fail fast
    if music and 'music' in {work['id'] for work in works}:
        die('works: the id "music" is taken by the Music page; give that folder another id in gallery.yaml')

    watermark = str((data.get('site') or {}).get('watermark') or '')
    keep, made, reused = process_all(photos, out, watermark)
    if music:
        music_keep, music_made = process_plain(music['items'].values(), out)
        keep |= music_keep
        made += music_made
    dirty = [rel for rel in sorted(keep) if not is_clean(out / rel)]
    if dirty:
        die('metadata found in: ' + ', '.join(dirty))
    orders = arrange(data, works, photos, selected)
    if out != REPO:
        shutil.copytree(REPO / 'assets', out / 'assets', dirs_exist_ok=True)
    page_count = render(out, data, photos, orders)
    if music:
        render_music(out, data, music)
        page_count += 1
    elif (out / 'music' / 'index.html').exists():
        (out / 'music' / 'index.html').unlink()
    removed = clean_stale(out, keep, {work['id'] for work in works})

    print(f'{len(works)} works, {len(photos)} photos ({made} processed, {reused} unchanged), '
          f'{page_count} pages, {removed} stale files removed.')
    print(f'All {len(keep)} images checked: no metadata.')
    undated = [key for key, info in photos.items() if not info['when']]
    if undated:
        print('No capture date (sorted with their work; add "date:" in gallery.yaml to set one):')
        for key in undated:
            print(f'  {key}')


if __name__ == '__main__':
    main()
