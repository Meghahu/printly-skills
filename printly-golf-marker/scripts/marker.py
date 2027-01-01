#!/usr/bin/env python3
"""Printly golf ball marker maker: front design + curved name -> Bambu Studio 3MF.

Run this, do not edit or re-implement it: the fixed sizes and the approval gate are
what make the last marker match the first.

  inspect --source logo.png                 (or .stl .3mf .obj .svg .jpg) numbered picture of the parts
  look    --source logo.png --key 3F2A --id eagle --map "1=none,2=black,3=red" --sample "ASHOK"
                                            2D picture of the result for the user to approve or change
  design  (the same options as look) --look 8C41D2 --user-said "looks good"     the prototype 3MF
  request --design eagle                    the message to send to the approver
  approve --design eagle --screenshot s.png --approver "Bharathan M" --reply "..." --code EAGLE-R1-7F3A
          --source whatsapp --printed --magnet-fits
  make    --design eagle --list names.txt --expect 44 [--check]

Use the same --side --split --rotate --mirror --keep-background options in inspect, look and design.
Names can only be made after the approver has confirmed a real print.
Needs: pip install shapely==2.1.2 numpy pillow scipy trimesh networkx lxml   (cairosvg for SVG)
"""
import argparse, csv, glob, hashlib, io, json, math, os, re, sys, unicodedata, zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from collections import Counter
import numpy as np
from PIL import Image, ImageDraw, ImageColor
from scipy import ndimage
import shapely
from shapely import affinity
from shapely.geometry import Polygon, MultiPolygon
from shapely.ops import unary_union

# ---------------- LOCKED STANDARD (mm) ----------------
R, H = 19.0, 4.0               # marker radius (38 mm wide), thickness
RIM = 18.25                    # black rim is 18.25..19
DEP = 0.4                      # depth of all colour on the front face
POCKET_D, POCKET_DEPTH = 6.1, 3.1   # slot for 6x3 round magnet, centre of back
CAP, BASE, SPACE_R = 4.0, 17.6, 14.6  # letter height, baseline radius, spacing radius
TRACK, SPACE_W, MAX_ARC = 0.3, 2.1, 330
ART_R = 12.5                   # art always fits a 25 mm circle
PX = 0.05                      # tracing grid
MIN_AREA = 0.15                # specks smaller than this (mm2) are merged away
PITCH = 40
BED, PER_PLATE, MAX_PLATES = 256, 25, 36    # Bambu Lab A1; 5 x 5 leaves room at the back for the prime tower
APPROVER = 'Bharathan'         # the only person whose approval counts
# ------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
FONT = json.load(open(os.path.join(HERE, "..", "assets", "barlow-medium.json"), encoding="utf-8"))
LIBRARY = os.path.join(HERE, "..", "assets", "designs")

class Fail(Exception): pass

def polys(g):
    return [p for p in getattr(g, 'geoms', [g]) if p.geom_type == 'Polygon' and p.area > 1e-6]

def circle(r, n=240):
    return Polygon([(r*math.cos(2*math.pi*i/n), r*math.sin(2*math.pi*i/n)) for i in range(n)])

def glyph(ch):
    out = None
    for ring in FONT['g'][ch][1]:
        p = Polygon(ring)
        out = p if out is None else out.symmetric_difference(p)
    return out

def clean(name):
    for a, b in ('\u2019', "'"), ('\u2018', "'"), ('`', "'"), ('\u2013', '-'), ('\u2014', '-'), ('\u200b', ''), ('\ufeff', ''):
        name = name.replace(a, b)
    return ' '.join(unicodedata.normalize('NFC', name).upper().split())

def name_shape(name):
    name = clean(name)
    if not name: raise Fail('name is empty')
    bad = sorted({c for c in name if c != ' ' and c not in FONT['g']})
    if bad:
        plain = ''.join(c for c in unicodedata.normalize('NFKD', name) if not unicodedata.combining(c))
        hint = f'; "{plain}" would work' if plain != name and all(c == ' ' or c in FONT['g'] for c in plain) else ''
        raise Fail('unsupported characters ' + ' '.join(bad) + hint)
    x, pos = 0.0, []
    for i, c in enumerate(name):
        if c == ' ': x += SPACE_W; continue
        w = FONT['g'][c][0]
        if i and name[i-1] != ' ': x += TRACK + FONT['k'].get(name[i-1]+c, 0)
        pos.append((c, x + w/2, w)); x += w
    if math.degrees(x/SPACE_R) > MAX_ARC:
        raise Fail(f'name too long by about {x - math.radians(MAX_ARC)*SPACE_R:.0f} mm; shorten it')
    parts = []
    for c, cx, w in pos:
        g = affinity.translate(glyph(c), -w/2, -BASE)
        parts.append(affinity.rotate(g, math.degrees((cx - x/2)/SPACE_R), origin=(0, 0)))
    u = unary_union(parts)
    if abs(u.area - sum(p.area for p in parts)) > 1e-3: raise Fail('letters overlap')
    return name, u

# ---------------- image -> flat colour regions ----------------
def lab(rgb):
    c = np.asarray(rgb, float)/255
    c = np.where(c > .04045, ((c+.055)/1.055)**2.4, c/12.92)
    m = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]])
    t = c @ m.T / np.array([.95047, 1, 1.08883])
    f = np.where(t > .008856, np.cbrt(t), 7.787*t + 16/116)
    return np.stack([116*f[..., 1]-16, 500*(f[..., 0]-f[..., 1]), 200*(f[..., 1]-f[..., 2])], -1)

NONE = {'none', 'skip', 'remove', 'white', 'leaveout'}

def rgb_of(v):
    try: return ImageColor.getrgb(re.sub(r'[\s_-]+', '', v))[:3]
    except ValueError: raise Fail(f'unknown colour "{v}"; use a plain colour word or name:#RRGGBB')

def read_map(txt, parts):
    """"1=none,2=black,3=red" -> palette and {part: palette index}. Every part must be answered."""
    pal, to = [('white', (255, 255, 255)), ('black', (0, 0, 0))], {}
    for item in filter(None, (q.strip() for q in re.split(r'[,;\n]', txt))):
        k, _, v = (q.strip() for q in item.partition('='))
        if k not in parts: raise Fail(f'there is no part "{k}". Parts: {", ".join(parts)}')
        if k in to: raise Fail(f'part {k} is mapped twice')
        if not v: raise Fail(f'part {k} has no colour')
        n, _, hx = (q.strip() for q in v.partition(':')); nm = re.sub(r'[^a-z0-9]+', '_', n.lower()).strip('_') or 'colour'
        c = rgb_of(hx or n)  if re.sub('_', '', nm) not in NONE else (255, 255, 255)
        if c == (255, 255, 255): to[k] = 0; continue
        hit = [i for i, (m, q) in enumerate(pal) if m == nm or q == c]
        if hit and pal[hit[0]][1] != c and nm != 'black': raise Fail(f'"{nm}" is given with two different codes')
        if not hit: pal.append((nm, c)); hit = [len(pal) - 1]
        to[k] = hit[0]
    miss = [k for k in parts if k not in to]
    if miss: raise Fail(f'no colour given for part {", ".join(miss)}. Ask the user; use none for a part to leave out')
    if len(pal) > 4: raise Fail(f'{len(pal)} colours in total: {", ".join(q[0] for q in pal)}. The maximum is 4, and white (body) and black (name and rim) are always two of them')
    return pal, to

def blur(a, r):
    for ax in (0, 1):
        for _ in range(2):
            p = np.pad(a, [(r+1, r) if i == ax else (0, 0) for i in (0, 1)], mode='edge').cumsum(ax)
            n = a.shape[ax]
            a = (np.take(p, range(2*r+1, n+2*r+1), ax) - np.take(p, range(n), ax))/(2*r+1)
    return a

def smooth(ps):
    """Remove pixel stairs; shared borders move together, so colours never gap or overlap."""
    nb = {}
    for p in ps:
        for ring in (p.exterior, *p.interiors):
            c = list(ring.coords)
            for a, b in zip(c, c[1:]): nb.setdefault(a, set()).add(b); nb.setdefault(b, set()).add(a)
    key = sorted(nb); ix = {k: i for i, k in enumerate(key)}; v = np.array(key)
    mv = np.array([i for i, k in enumerate(key) if len(nb[k]) == 2], int)
    n = np.array([[ix[q] for q in sorted(nb[key[i]])] for i in mv], int).reshape(-1, 2)
    for _ in range(8): v[mv] = v[mv]/2 + (v[n[:, 0]] + v[n[:, 1]])/4
    out = shapely.transform(np.array(ps, object), lambda a: np.array([v[ix[tuple(q)]] for q in a]))
    if not shapely.is_valid(out).all() or not shapely.coverage_is_valid(out): return ps
    return list(out)

def load(path):
    if path.lower().endswith('.svg'):
        try: import cairosvg
        except ImportError: raise Fail('SVG needs: pip install cairosvg (or send a PNG)')
        return Image.open(io.BytesIO(cairosvg.svg2png(url=path, output_width=1000))).convert('RGBA')
    return Image.open(path).convert('RGBA')

def picture_parts(path, keep_bg):
    """-> label grid (-1 = outside), {label: (description, rgb)}, how clearly each pixel belongs, warnings"""
    im = load(path); warn = []
    if max(im.size) < 400: warn.append(f'image is small ({im.width}x{im.height}); 1000 px or more is sharper')
    s = 1000/max(im.size); im = im.resize((max(1, round(im.width*s)), max(1, round(im.height*s))), Image.LANCZOS if s < 1 else Image.BICUBIC)
    a = np.array(im); solid = a[..., 3] >= 128; rgb = a[..., :3].copy()
    if solid.all() and not keep_bg:       # a plain background touching the corners is not part of the design
        h, w = solid.shape; cs = [(0, 0), (w-1, 0), (0, h-1), (w-1, h-1)]
        cl = lab(np.array([rgb[y, x] for x, y in cs]))
        if np.linalg.norm(cl - cl[0], axis=1).max() < 12:
            near = np.linalg.norm(lab(rgb) - cl[0], axis=2) < 14
            m = Image.fromarray(np.where(near, 255, 0).astype('uint8')).copy()
            for c in cs:
                if m.getpixel(c) == 255: ImageDraw.floodfill(m, c, 128)
            solid = blur((np.array(m) != 128).astype(float), 2) > .5      # ignore stray dots (JPEG noise)
        else: warn.append('no plain background found; the whole picture is used')
    if solid.sum() < 50: raise Fail('image is empty after removing the background')
    I = lab(rgb); flat = solid & (sum(ndimage.maximum_filter(I[..., c], 5) - ndimage.minimum_filter(I[..., c], 5) for c in range(3)) < 12)
    if flat.sum() < .15*solid.sum(): flat = solid
    px = I[flat]; q = np.floor(px/8).astype(int); u, inv, ct = np.unique(q, axis=0, return_inverse=True, return_counts=True); inv = inv.ravel()
    cen = []                                 # main colours, most common first
    for o in np.lexsort((u[:, 2], u[:, 1], u[:, 0], -ct)):
        c = px[inv == o].mean(0)
        if all(np.linalg.norm(c - z) > 20 for z in cen): cen.append(c)
        if ct[o] < .002*len(px) or len(cen) >= 12: break
    P = np.array(cen); d = np.linalg.norm(px[:, None] - P, axis=2); own = d.argmin(1); share = np.bincount(own, minlength=len(P))/len(px)
    keep = [i for i in np.argsort(-share, kind='stable') if share[i] > .004][:8]
    P = [np.median(px[own == i], axis=0) for i in keep]; col = [np.median(rgb[flat][own == i], axis=0).astype(int) for i in keep]
    px, prgb = I[solid], rgb[solid]          # thin lettering is never flat: add colours that are not just a blend of two others
    q = np.floor(px/8).astype(int); u, inv, ct = np.unique(q, axis=0, return_inverse=True, return_counts=True); inv = inv.ravel()
    def blend(c):
        for x in range(len(P)):
            for y in range(x):
                e = P[y] - P[x]; t = np.clip((c - P[x]) @ e/(e @ e), 0, 1)
                if np.linalg.norm(c - P[x] - t*e) < 14: return True
        return any(np.linalg.norm(c - z) < 25 for z in P)
    for o in np.lexsort((u[:, 2], u[:, 1], u[:, 0], -ct)):
        if ct[o] < .002*len(px) or len(P) >= 8: break
        c = np.median(px[inv == o], axis=0)
        if not blend(c): P.append(c); col.append(np.median(prgb[inv == o], axis=0).astype(int))
    P = np.array(P); keep = range(len(P))
    dd = np.linalg.norm(I[:, :, None] - P, axis=3); L = np.where(solid, dd.argmin(2), -1); dm = dd.min(2)
    if (dm[solid] > 22).mean() > .2 or len(keep) == 8: warn.append('this looks like a photo or has shading, so the parts may be messy; a flat-colour logo works better')
    return L, {i: ('about #%02X%02X%02X' % tuple(c), tuple(int(x) for x in c)) for i, c in enumerate(col)}, np.exp(-(dm/12)**2) + .03, warn

TINT = ['#4E79A7', '#F28E2B', '#59A14F', '#E15759', '#B07AA1', '#EDC948', '#76B7B2', '#9C755F', '#FF9DA7', '#BAB0AC']

def model_parts(path, side):
    """Looks straight at one face of a 3D model. A part = one body, or one height level of a body."""
    try:
        import trimesh
        sc = trimesh.load(path, force='scene')
        bodies = [(n, g) for n, g in ((n, sc.geometry[gn].copy().apply_transform(t)) for n in sorted(sc.graph.nodes_geometry) for t, gn in [sc.graph[n]]) if hasattr(g, 'faces') and len(g.faces)]
    except ImportError: raise Fail('run: pip install trimesh networkx lxml')
    except Exception: raise Fail('the 3D file cannot be read. Export it again as an STL')
    if not bodies: raise Fail('the 3D file has no solid model in it')
    if sum(len(g.faces) for _, g in bodies) > 1500000: raise Fail('the 3D file is too detailed (over 1.5 million triangles); simplify it first')
    warn = []
    if len(bodies) == 1:
        g = bodies[0][1]; g.merge_vertices(); q = [x for x in g.split(only_watertight=False) if len(x.faces) >= 8]
        if 1 < len(q) <= 400: bodies = [('body', x) for x in q]
    lo = np.min([g.bounds[0] for _, g in bodies], 0); hi = np.max([g.bounds[1] for _, g in bodies], 0); ext = hi - lo
    ax = 2 if ext[2] <= 1.05*ext.min() else int(ext.argmin())
    if ax != 2: warn.append('the model is standing up, so it was laid flat first')
    if ext[ax] > .6*np.sort(ext)[1]: warn.append('this model is not flat like a marker; only the view from that side is used')
    U, V = [(1, 2), (2, 0), (0, 1)][ax]; sg = 1 if side == 'top' else -1
    k = 1000/max(ext[U], ext[V]); w, h = int(ext[U]*k) + 3, int(ext[V]*k) + 3
    Z = np.full((h, w), -np.inf); B = np.full((h, w), -1)
    size = [np.prod(g.extents[[U, V]]) for _, g in bodies]
    for b in sorted(range(len(bodies)), key=lambda b: (-size[b], b)):       # smaller bodies win ties, e.g. an inlay flush with its plate
        T = bodies[b][1].triangles; x = (T[..., U] - lo[U])*k + 1; y = (hi[V] - T[..., V])*k + 1; z = T[..., ax]*sg
        if sg < 0: x = w - 1 - x
        area = (x[:, 1]-x[:, 0])*(y[:, 2]-y[:, 0]) - (x[:, 2]-x[:, 0])*(y[:, 1]-y[:, 0])
        for t in np.nonzero(abs(area) > 1e-6)[0]:
            X, Y, Q, A = x[t], y[t], z[t], area[t]
            x0, x1, y0, y1 = math.ceil(X.min()), math.floor(X.max()), math.ceil(Y.min()), math.floor(Y.max())
            if x1 < x0 or y1 < y0: continue
            gx = np.arange(x0, x1+1); gy = np.arange(y0, y1+1)[:, None]
            e1 = ((gx-X[0])*(Y[2]-Y[0]) - (X[2]-X[0])*(gy-Y[0]))/A; e2 = ((X[1]-X[0])*(gy-Y[0]) - (gx-X[0])*(Y[1]-Y[0]))/A
            m = (e1 >= -1e-7) & (e2 >= -1e-7) & (e1+e2 <= 1+1e-7); zz = Q[0] + e1*(Q[1]-Q[0]) + e2*(Q[2]-Q[0])
            S = Z[y0:y1+1, x0:x1+1]; m &= zz >= S - 1e-3*ext[ax]
            S[m] = zz[m]; B[y0:y1+1, x0:x1+1][m] = b
    solid = B >= 0; top = Z[solid].max(); L = np.full((h, w), -1); info, messy = {}, 0
    for b in range(len(bodies)):
        m = B == b
        if not m.any(): continue
        zq = np.rint((top - Z[m])/(ext[ax]*.01)).astype(int); v, c = np.unique(zq, return_counts=True)
        lev = []
        for o in np.lexsort((v, -c)):
            if c[o] >= max(.004*solid.sum(), .02*m.sum()) and all(abs(v[o]-q) > 2 for q in lev): lev.append(v[o])
        lev = sorted(lev) or [int(np.median(zq))]
        dist = abs(zq[:, None] - np.array(lev)); messy += (dist.min(1) > 3).sum(); near = dist.argmin(1); g = np.empty(len(zq), int)
        for i, q in enumerate(lev):
            n = len(info); dp = q*ext[ax]*.01; g[near == i] = n
            nm = bodies[b][0]; info[n] = ((f'{nm}, ' if len(bodies) > 1 and nm != 'body' else '') + ('at the front face' if dp < .02*ext[ax] else f'{dp:.1f} mm lower'), ImageColor.getrgb(TINT[n % len(TINT)]))
        L[m] = g
    if messy > .15*solid.sum(): warn.append('the surface is curved or sculpted, so parts follow rough height steps; a clear picture of the design may work better')
    return L, info, np.ones(L.shape), warn

def parts(a):
    """Same file + same options -> same numbers. The key proves that the user answered about this exact view."""
    ext = os.path.splitext(a.source)[1].lower()
    if ext in ('.stl', '.3mf', '.obj', '.ply'): L, info, W, warn = model_parts(a.source, a.side)
    elif ext in ('.xlsx', '.xls', '.csv'): raise Fail('this skill works from a picture or a 3D file, not from a sheet')
    elif ext in ('.step', '.stp', '.f3d', '.blend', '.gcode'): raise Fail(f'{ext} files cannot be read. Export the model as an STL')
    else:
        try: L, info, W, warn = picture_parts(a.source, a.keep_background)
        except (OSError, ValueError, SyntaxError): raise Fail('the picture cannot be read. Send it as PNG, JPG or SVG')
    tot = (L >= 0).sum(); ct = np.bincount(L[L >= 0], minlength=len(info))
    order = [i for i in np.argsort(-ct, kind='stable') if ct[i] >= .002*tot]
    if len(order) > 24: warn.append(f'{len(order)} parts found; only the 24 largest are numbered'); order = order[:24]
    lost = ~np.isin(L, order) & (L >= 0)
    if lost.any():                          # crumbs join whatever is next to them
        idx = ndimage.distance_transform_edt(~np.isin(L, order), return_distances=False, return_indices=True); L = np.where(lost, L[tuple(idx)], L)
    names, out = [], np.full(L.shape, -1); split = [q.strip() for q in (a.split or '').split(',') if q.strip()]
    for n, i in enumerate(order, 1):
        if str(n) in split:
            C, k = ndimage.label(L == i, np.ones((3, 3))); z = np.bincount(C.ravel())[1:]; o = np.argsort(-z, kind='stable')
            o = [x for x in o if z[x] >= .0004*tot][:40]
            for j, x in enumerate(o, 1): out[C == x+1] = len(names); names.append((f'{n}.{j}', *info[i]))
        else: out[L == i] = len(names); names.append((str(n), *info[i]))
    bad = [q for q in split if q not in [str(n) for n in range(1, len(order)+1)]]
    if bad: raise Fail(f'--split: there is no part {", ".join(bad)}')
    with open(a.source, 'rb') as f: raw = f.read()
    key = hashlib.sha256(raw + repr((a.side if ext in ('.stl', '.3mf', '.obj', '.ply') else '', a.keep_background, split)).encode() + out.tobytes()).hexdigest()[:6].upper()
    return out, W, names, warn, key

def parts_picture(L, names, path, flat):
    """Numbered map of the parts, the thing the user answers from."""
    h, w = L.shape; img = np.full((h, w, 3), 245, 'uint8')
    for i, (_, _, c) in enumerate(names): img[L == i] = c if not flat else ImageColor.getrgb(TINT[i % len(TINT)])
    e = (ndimage.maximum_filter(L, 3) != L); img[e] = (40, 40, 40)
    im = Image.fromarray(img).convert('RGB'); pad = 60; cv = Image.new('RGB', (w + 2*pad, h + 2*pad), (245, 245, 245)); cv.paste(im, (pad, pad)); d = ImageDraw.Draw(cv)
    from PIL import ImageFont
    try: f = ImageFont.load_default(size=30)
    except TypeError: f = ImageFont.load_default()
    for i, (n, _, _) in enumerate(names):
        D = ndimage.distance_transform_edt(np.pad(L == i, 1))[1:-1, 1:-1]
        if not D.max(): continue
        y, x = np.unravel_index(D.argmax(), D.shape); x += pad; y += pad; rr = 13 + 9*len(n)
        d.ellipse([x-rr, y-24, x+rr, y+24], fill='white', outline='black', width=3); d.text((x, y), n, fill='black', font=f, anchor='mm')
    cv.save(path)

def art(L0, W0, to, names, pal, rotate, mirror, warn):
    lut = np.array([to[n] for n, _, _ in names] + [0]); lb = lut[L0]; wt = W0      # -1 (outside) -> last entry -> white
    solid = lb > 0                          # the visible design decides the size; white and left-out parts do not
    if solid.sum() < 50: raise Fail('nothing to print: every part is white or left out')
    if mirror: lb, wt, solid = lb[:, ::-1], wt[:, ::-1], solid[:, ::-1]
    ys, xs = np.nonzero(solid)
    hull = shapely.MultiPoint(np.c_[xs, ys][::max(1, len(xs)//200000)]).convex_hull
    mc = shapely.minimum_bounding_circle(hull); cx, cy = mc.centroid.coords[0]; r = shapely.minimum_bounding_radius(hull)
    n = int(2*(ART_R + .5)/PX); k = r/ART_R*PX     # source px per grid px
    g = (np.arange(n) + .5 - n/2)*k
    sx, sy = np.meshgrid(g + cx, g + cy)
    ix, iy = np.rint(sx).astype(int), np.rint(sy).astype(int)
    ok = (ix >= 0) & (iy >= 0) & (ix < solid.shape[1]) & (iy < solid.shape[0])
    L = np.zeros((n, n), int); W = np.ones((n, n))
    L[ok] = lb[iy[ok], ix[ok]]; W[ok] = wt[iy[ok], ix[ok]]
    yy, xx = np.mgrid[:n, :n]; out = np.hypot(xx + .5 - n/2, yy + .5 - n/2) > ART_R/PX
    L[out] = 0; W[out] = 1
    L = np.argmax([blur((L == i)*W, 2) for i in range(len(pal))], 0); L[out] = 0
    for _ in range(200):                  # no regions touching only at a corner
        ch = False
        for f in (0, 1):
            V = L[:, ::-1] if f else L
            bad = (V[:-1, :-1] == V[1:, 1:]) & (V[:-1, 1:] != V[:-1, :-1]) & (V[1:, :-1] != V[:-1, :-1])
            if bad.any():
                y, x = np.argwhere(bad)[0]; ch = True
                yx = np.argwhere(bad); V[yx[:, 0], yx[:, 1]+1] = V[yx[:, 0], yx[:, 1]]
        if not ch: break
    def regions(L):
        reg = []
        for i in range(len(pal)):
            M = np.pad(L == i, ((0, 0), (1, 1))).astype(int); D = np.diff(M, axis=1)
            sy, s0 = np.nonzero(D == 1); _, s1 = np.nonzero(D == -1)
            if len(sy): reg += [(i, p) for p in polys(shapely.union_all(shapely.box(s0, sy, s1, sy+1)))]
        return reg
    reg = regions(L); specks = 0
    while True:                            # merge specks into the neighbour with the longest border
        small = [q for q in reg if q[1].area*PX*PX < MIN_AREA]
        if not small: break
        q = min(small, key=lambda q: (q[1].area, q[1].bounds)); reg.remove(q); specks += 1
        j = max(range(len(reg)), key=lambda j: (q[1].intersection(reg[j][1]).length, -j)); c = reg[j][0]
        same = [p for p in reg if p[0] == c and p[1].intersection(q[1]).length > 0]
        for p in same: reg.remove(p)
        reg += [(c, p) for p in polys(unary_union([q[1]] + [p[1] for p in same]))]
    if specks: warn.append(f'{specks} tiny speck(s) too small to print were removed')
    seg = [shapely.segmentize(shapely.normalize(p), 1) for _, p in reg]
    simp = shapely.coverage_simplify(smooth(seg), .7)
    res = {}
    thin = 0
    for (i, _), p in zip(reg, simp):
        p = affinity.affine_transform(p, [PX, 0, 0, -PX, -n/2*PX, n/2*PX])
        thin += sum(q.area for q in polys(p.difference(p.buffer(-.2).buffer(.22))) if q.area > .06)
        if i: res.setdefault(i, []).append(p)
    if not res: raise Fail('nothing to print: the design is too thin or small')
    if thin: warn.append(f'some lines or gaps are thinner than 0.4 mm and may not print cleanly (about {thin:.1f} mm2)')
    for i, (nm, _) in enumerate(pal):
        if i > 1 and i not in res: warn.append(f'the {nm} part is too small to print and disappeared')
    if rotate: res = {i: [affinity.rotate(p, -rotate, origin=(0, 0)) for p in v] for i, v in res.items()}
    return res

# ---------------- solids ----------------
class Mesh:
    def __init__(s): s.v, s.ix, s.t = [], {}, []
    def p(s, x, y, z):
        k = (round(-x, 4) + 0., round(y, 4) + 0., round(z, 4))     # mirrored: front prints face down
        if k not in s.ix: s.ix[k] = len(s.v); s.v.append(k)
        return s.ix[k]
    def face(s, g, z, up):
        for q in polys(g):
            for t in shapely.constrained_delaunay_triangles(q).geoms:
                c = list(t.exterior.coords)[:3]
                i = [s.p(x, y, z) for x, y in c]
                a, b, d = (s.v[j] for j in i)
                if len(set(i)) < 3: continue
                ccw = (b[0]-a[0])*(d[1]-a[1]) - (b[1]-a[1])*(d[0]-a[0]) > 0
                s.t.append(tuple(i) if ccw == up else (i[0], i[2], i[1]))
    def wall(s, g, z0, z1, out=True):
        for q in polys(g):
            q = shapely.geometry.polygon.orient(q)
            for ring in (q.exterior, *q.interiors):
                c = list(ring.coords)
                for a, b in zip(c, c[1:]):
                    a0, b0, b1, a1 = s.p(*a, z0), s.p(*b, z0), s.p(*b, z1), s.p(*a, z1)
                    if a0 == b0: continue
                    for t in ((a0, b0, b1), (a0, b1, a1)): s.t.append((t[0], t[2], t[1]) if out else t)
    def check(s, n):
        e = {}
        for a, b, c in s.t:
            for k in ((a, b), (b, c), (c, a)): e[k] = e.get(k, 0) + 1
        if any(v != 1 or (k[1], k[0]) not in e for k, v in e.items()): raise Fail(f'internal error: {n} is not watertight')
        return s

def slab(g, n):
    m = Mesh(); m.face(g, 0, False); m.face(g, DEP, True); m.wall(g, 0, DEP); return m.check(n)

def snap(g): return shapely.transform(g, lambda a: np.round(a, 4))

CACHE = {}
def marker(text, arts, pal):
    if CACHE.get('src') is not arts:       # the art and rim are built once per design, then reused for every name
        v = {i: [snap(p) for p in q] for i, q in arts.items()}
        CACHE.update(src=arts, all=unary_union([p for q in v.values() for p in q]), rim=slab(snap(circle(R)).difference(snap(circle(RIM))), 'Rim'),
                     art={i: slab(MultiPolygon(q), 'Art') for i, q in v.items()})
    text = snap(text); allart = CACHE['all']
    if text.distance(allart) < .3: raise Fail('name touches the art')
    full, inner, pk = circle(R), circle(RIM), circle(POCKET_D/2, 120)
    full, inner, pk = snap(full), snap(inner), snap(pk)
    front = inner.difference(unary_union([text, allart])); z = H - POCKET_DEPTH
    b = Mesh()
    b.face(front, 0, False); b.wall(front, 0, DEP)
    b.face(full.difference(inner), DEP, False); b.face(text, DEP, False); b.face(allart, DEP, False)
    b.wall(full, DEP, H); b.face(full.difference(pk), H, True); b.wall(pk, z, H, False); b.face(pk, z, True)
    parts = [('Body', 1, b.check('Body')), ('Rim', 2, CACHE['rim']), ('Name', 2, slab(text, 'Name'))]
    for i in sorted(arts): parts.append((f'Art_{pal[i][0]}', i + 1, CACHE['art'][i]))
    return parts

# ---------------- 3MF ----------------
def purge(a, b):
    """mm3 flushed when changing colour a -> b (Bambu Studio's own colour-distance formula)."""
    import colorsys
    (r1, g1, b1), (r2, g2, b2) = ([v/255 for v in c] for c in (a, b)); h1, s1, v1 = colorsys.rgb_to_hsv(r1, g1, b1); h2, s2, v2 = colorsys.rgb_to_hsv(r2, g2, b2)
    t1, t2 = 2*math.pi*h1, 2*math.pi*h2
    hs = min(1.2, math.hypot(math.cos(t1)*s1*v1 - math.cos(t2)*s2*v2, math.sin(t1)*s1*v1 - math.sin(t2)*s2*v2))
    l1, l2 = .3*r1 + .59*g1 + .11*b1, .3*r2 + .59*g2 + .11*b2
    if l2 >= l1: lum = (l2 - l1)**.7*560
    else: lum = (l1 - l2)*80; hs = min(.67*v2 + .33*v1, hs)
    hs *= 230; return min(900, int(max(60, math.sqrt(hs*hs + lum*lum + hs*lum))) + 107)

def settings(pal, plates):
    """The project settings Bambu Studio reads: printer, print profile and one coloured PLA per filament slot."""
    with open(os.path.join(HERE, '..', 'assets', 'bambu-a1-pla.json'), encoding='utf-8') as f: q = json.load(f)
    n = len(pal); hexes = ['#%02X%02X%02X' % tuple(c) for _, c in pal]; mine = {'initial_layer_line_width': '0.42', 'wall_generator': 'arachne'}   # sharper small letters
    return json.dumps({**q['machine'], **q['process'], **{k: [v]*n for k, v in q['filament'].items()}, **mine,
        'name': 'project_settings', 'from': 'project', 'version': '02.00.00.00',
        'printer_settings_id': 'Bambu Lab A1 0.4 nozzle', 'print_settings_id': '0.20mm Standard @BBL A1', 'filament_settings_id': ['Generic PLA @BBL A1']*n,
        'filament_ids': ['GFL99']*n, 'filament_self_index': [str(i+1) for i in range(n)], 'inherits_group': ['']*(n+2),
        'different_settings_to_system': [';'.join(sorted(mine))] + ['']*(n+1), 'curr_bed_type': 'Textured PEI Plate',
        'filament_colour': hexes, 'filament_multi_colour': hexes, 'filament_map': ['1']*n,
        'flush_volumes_matrix': [str(0 if i == j else purge(pal[i][1], pal[j][1])) for i in range(n) for j in range(n)],
        'flush_volumes_vector': ['140']*(2*n), 'flush_multiplier': ['1'],
        'wipe_tower_x': ['110']*plates, 'wipe_tower_y': ['212']*plates}, indent=1, sort_keys=True)

def plate_origin(k, n):
    """Where Bambu Studio draws plate k of n."""
    cols = math.ceil(math.sqrt(n)); return k % cols * BED*1.2, -(k//cols)*BED*1.2

def write3mf(path, items, design):
    pal = design['palette']; plates = [items[i:i+PER_PLATE] for i in range(0, len(items), PER_PLATE)]
    res, build, conf, pconf, oid, uid = [], [], [], [], 1, 1
    for pn, plate in enumerate(plates):
        cols = min(len(plate), max(1, math.ceil(math.sqrt(len(plate))))); rows = math.ceil(len(plate)/cols); ox, oy = plate_origin(pn, len(plates)); inst = []
        for k, (nm, parts) in enumerate(plate):
            ids, pc = [], []
            for name, ex, m in parts:
                res.append(f'<object id="{oid}" name="{name}" type="model" pid="9999" pindex="{ex-1}"><mesh><vertices>'
                    + ''.join(f'<vertex x="{x:g}" y="{y:g}" z="{z:g}"/>' for x, y, z in m.v) + '</vertices><triangles>'
                    + ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.t) + '</triangles></mesh></object>')
                pc.append(f'<part id="{oid}" subtype="normal_part"><metadata key="name" value="{name}"/><metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/><metadata key="extruder" value="{ex}"/></part>')
                ids.append(oid); oid += 1
            t = escape(nm, {'"': '&quot;'})
            res.append(f'<object id="{oid}" name="Marker {t}" type="model"><components>' + ''.join(f'<component objectid="{i}"/>' for i in ids) + '</components></object>')
            x = ox + BED/2 + (k % cols - (cols-1)/2)*PITCH; y = oy + 104 - (k//cols - (rows-1)/2)*PITCH
            build.append(f'<item objectid="{oid}" transform="1 0 0 0 1 0 0 0 1 {x:g} {y:g} 0" printable="1"/>')
            conf.append(f'<object id="{oid}"><metadata key="name" value="Marker {t}"/><metadata key="extruder" value="1"/>' + ''.join(pc) + '</object>')
            inst.append(f'<model_instance><metadata key="object_id" value="{oid}"/><metadata key="instance_id" value="0"/><metadata key="identify_id" value="{uid}"/></model_instance>')
            oid += 1; uid += 1
        pconf.append(f'<plate><metadata key="plater_id" value="{pn+1}"/><metadata key="plater_name" value="{design["id"]} {pn+1}"/><metadata key="locked" value="false"/>' + ''.join(inst) + '</plate>')
    X = '<?xml version="1.0" encoding="UTF-8"?>\n'
    bases = ''.join(f'<base name="{n}" displaycolor="#{r:02X}{g:02X}{b:02X}FF"/>' for n, (r, g, b) in pal)
    files = {
     '[Content_Types].xml': X + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/><Default Extension="config" ContentType="text/xml"/><Default Extension="json" ContentType="application/json"/></Types>',
     '_rels/.rels': X + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
     '3D/3dmodel.model': X + '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><metadata name="Application">BambuStudio-02.00.00.00</metadata><resources><basematerials id="9999">' + bases + '</basematerials>' + ''.join(res) + '</resources><build>' + ''.join(build) + '</build></model>',
     'Metadata/model_settings.config': X + '<config>' + ''.join(conf) + ''.join(pconf) + '</config>',
     'Metadata/project_settings.config': settings(pal, len(plates)),
     'Metadata/marker_design.json': dump(design, public=True)}
    with zipfile.ZipFile(path, 'w') as z:
        for n, d in files.items():
            i = zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0)); i.compress_type = zipfile.ZIP_DEFLATED; i.external_attr = 0o644 << 16
            z.writestr(i, d)

def preview(path, text, arts, pal):
    S, c = 40, 800
    im = Image.new('RGB', (1600, 1600), '#8A9099'); d = ImageDraw.Draw(im)
    f = lambda r: [(c + x*S, c - y*S) for x, y in r.coords]
    d.ellipse([c-R*S, c-R*S, c+R*S, c+R*S], fill='black'); d.ellipse([c-RIM*S, c-RIM*S, c+RIM*S, c+RIM*S], fill='white')
    todo = [(p, pal[i][1]) for i, v in arts.items() for p in v] + [(p, (0, 0, 0)) for p in polys(text)]
    for p, col in sorted(todo, key=lambda q: -Polygon(q[0].exterior).area):
        m = Image.new('L', im.size, 0); q = ImageDraw.Draw(m); q.polygon(f(p.exterior), fill=255)
        for h in p.interiors: q.polygon(f(h), fill=0)
        im.paste(col, mask=m)
    im.resize((800, 800), Image.LANCZOS).save(path)

# ---------------- saved designs ----------------
def dump(d, public=False):
    """public=True is the copy stored inside each 3MF."""
    return json.dumps({'format': 'printly-marker-design', 'version': 1, 'id': d['id'], 'revision': d.get('revision', 1),
        'sample': d.get('sample', ''),
        'approval': {k: v for k, v in d['approval'].items() if not public or k != 'reply'} if d.get('approval') else None, 'palette': d['palette'],
        'art': {str(i): [[[[round(x, 4) + 0., round(y, 4) + 0.] for x, y in r.coords] for r in (p.exterior, *p.interiors)] for p in v]
                for i, v in sorted(d['art'].items())}}, separators=(',', ':'))

def finger(d):
    """Fingerprint of colours + art. An approval only counts for the exact design that was approved."""
    j = json.loads(dump(d)); return hashlib.sha256(json.dumps([j['palette'], j['art']]).encode()).hexdigest()[:16]

def code(d):
    """Short code that ties an approval message to one exact design and revision."""
    return f"{d['id']}-R{d['revision']}-{hashlib.sha256((d['id'] + str(d['revision']) + finger(d)).encode()).hexdigest()[:4]}".upper()

def approved(d):
    a = d.get('approval') or {}
    return a.get('code') == code(d) and bool(a.get('screenshot')) and APPROVER.lower() in str(a.get('approver', '')).lower()

def undump(txt, src):
    try:
        j = json.loads(txt)
        if j['format'] != 'printly-marker-design' or j['version'] != 1: raise ValueError
        art = {int(i): [Polygon(q[0], q[1:]) for q in v] for i, v in j['art'].items()}
        pal = [(n, tuple(c)) for n, c in j['palette']]
        slug(j['id'])
        if not art or not 2 <= len(pal) <= 4 or not all(1 <= i < len(pal) for i in art): raise ValueError
        for v in art.values():
            for p in v:
                if not p.is_valid or max(map(abs, p.bounds)) > ART_R + .6: raise ValueError
    except (ValueError, KeyError, TypeError, IndexError): raise Fail(f'{src} is not a usable design file')
    ap = j.get('approval')
    return {'id': j['id'], 'palette': pal, 'art': art, 'revision': int(j.get('revision', 1)), 'sample': str(j.get('sample', '')),
            'approval': ap if isinstance(ap, dict) else None}

def slug(t):
    if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', t): raise Fail(f'design id "{t}" must be lowercase words joined by hyphens, like golfer or kga-logo')
    return t

def saved(dirs):
    out = {}
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(d, '*.design.json'))): out.setdefault(os.path.basename(f)[:-12].lower(), f)
    return out

def find_design(ref, dirs):
    d = read_design(ref, dirs); loc = saved(dirs[:1]).get(d['id'])
    if loc and os.path.abspath(loc) != os.path.abspath(ref):
        o = read_design(loc, [])
        if code(o) != code(d):
            if os.path.isfile(ref): raise Fail(f"{ref} is revision {d['revision']} of \"{d['id']}\", but a different revision {o['revision']} is saved here. Use the saved one: --design {d['id']}")
        elif approved(o) or not approved(d): return o
    return d

def read_design(ref, dirs):
    if not os.path.isfile(ref):
        lib = saved(dirs); k = re.sub(r'[^a-z0-9]+', '-', ref.lower()).strip('-')
        if k not in lib: raise Fail(f'no saved design "{ref}". Saved: ' + (', '.join(sorted(lib)) or 'none'))
        ref = lib[k]
    if ref.lower().endswith('.3mf'):
        try:
            with zipfile.ZipFile(ref) as z:
                if 'Metadata/marker_design.json' in z.namelist(): return undump(z.read('Metadata/marker_design.json'), ref)
        except (zipfile.BadZipFile, KeyError, ET.ParseError): raise Fail(f'{ref} is not a readable 3MF')
        raise Fail(f'{ref} has no approved design inside (Bambu Studio drops it when it re-saves a file). Use it as --source for a new design instead')
    with open(ref, encoding='utf-8') as f:
        try: return undump(f.read(), ref)
        except UnicodeDecodeError: raise Fail(f'{ref} is not a design file; use inspect and design first')

def report(d):
    print('FILAMENTS:', f"{d['id']}:", ', '.join(f'{i+1}={n} #%02X%02X%02X' % tuple(c) for i, (n, c) in enumerate(d['palette'])))

def write(path, txt):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as f: f.write(txt)
    os.replace(path + '.tmp', path)

def save(d):
    p = os.path.join(DESIGNS, d['id'] + '.design.json'); write(p, dump(d)); return p

DESIGNS = 'designs'
DIRS = [DESIGNS, LIBRARY]

def safe(nm): return re.sub(r'[^A-Z0-9]+', '_', nm).strip('_') or 'NAME'

# ---------------- commands ----------------
def cmd_inspect(a):
    L, W, names, warn, key = parts(a); os.makedirs('inspect', exist_ok=True); tot = (L >= 0).sum()
    model = a.source.lower().endswith(('.stl', '.3mf', '.obj', '.ply'))
    f = os.path.join('inspect', f'{os.path.splitext(os.path.basename(a.source))[0]}_{a.side + "_" if model else ""}parts.png'); parts_picture(L, names, f, model)
    for w in warn: print('WARNING:', w)
    print('PARTS PICTURE:', f); ys, xs = np.nonzero(L >= 0); cx, cy = (xs.min()+xs.max())/2, (ys.min()+ys.max())/2; R0 = np.hypot(xs-cx, ys-cy).max()
    for i, (n, t, _) in enumerate(names):
        y, x = np.nonzero(L == i); q = np.hypot(x-cx, y-cy)/R0
        hint = ' <- looks like an outer rim: usually none, because the new marker has its own' if np.percentile(q, 2) > .8 and len(y) > .02*tot and len(names) > 1 else \
               ' <- looks like the background plate: usually none' if model and q.max() > .93 and len(y) > .3*tot else ''
        print(f'PART {n}: {t}, {len(y)/tot:.0%} of the area{hint}')
    print('KEY:', key)
    if model and (L == 0).sum() > .94*tot: print(f'NOTE: almost nothing but a flat plate is visible from the {a.side}, so this may be the back. Try --side {"bottom" if a.side == "top" else "top"}')
    return 0

def compose(a):
    """The user's answers -> the exact design. look and design both use this, so the picture is what gets made."""
    slug(a.id); nm, t = name_shape(a.sample); L, W, names, warn, key = parts(a)
    if a.key.strip().upper() != key: raise Fail(f'--key {a.key} does not belong to this file and options. Run inspect again and let the user map the numbers it shows')
    pal, to = read_map(a.map, [n for n, _, _ in names]); arts = art(L, W, to, names, pal, a.rotate, a.mirror, warn)
    used = [0] + [i for i in range(1, len(pal)) if i == 1 or i in arts]
    d = undump(dump({'id': a.id, 'palette': [pal[i] for i in used], 'art': {used.index(i): v for i, v in arts.items()}}), 'design')
    look = hashlib.sha256((d['id'] + nm + finger(d)).encode()).hexdigest()[:6].upper()
    return d, nm, t, warn, look

def look_picture(path, d, nm, t):
    """2D view of the finished front, with the colours listed underneath."""
    from PIL import ImageFont
    preview(path, t, d['art'], d['palette']); m = Image.open(path).convert('RGB'); pal = d['palette']; cv = Image.new('RGB', (1000, 1040 + 56*len(pal)), 'white'); q = ImageDraw.Draw(cv)
    cv.paste(Image.new('RGB', (1000, 840), '#8A9099'), (0, 70)); cv.paste(m, (100, 90))
    def put(xy, text, size, **k):
        try: f = ImageFont.load_default(size=size)
        except TypeError: f = ImageFont.load_default()
        q.text(xy, text, fill='black', font=f, **k)
    put((500, 35), f"{d['id']}  |  prototype name: {nm}", 32, anchor='mm'); put((60, 945), f'{len(pal)} colours, marker 38 mm wide', 28, anchor='lm')
    for i, (n, c) in enumerate(pal):
        y = 1010 + 56*i; q.rectangle([60, y-20, 110, y+20], fill=tuple(c), outline='black', width=2)
        what = {0: 'marker body', 1: 'rim and name' + (', design' if 1 in d['art'] else '')}.get(i, 'design'); put((130, y), f'{i+1}. {n}: {what}', 28, anchor='lm')
    cv.save(path)

def cmd_look(a):
    d, nm, t, warn, look = compose(a); marker(t, d['art'], d['palette'])      # proves it can be built before the user is asked
    old = saved(DIRS).get(a.id)
    if old and finger(find_design(old, DIRS)) != finger(d) and not a.replace: raise Fail(f'the unique design name "{a.id}" is already used by a different design. Choose another name, or add --replace if this is a change to that design')
    os.makedirs('looks', exist_ok=True); f = os.path.join('looks', f"{d['id']}_{look}.png"); look_picture(f, d, nm, t)
    for w in warn: print('WARNING:', w)
    print('LOOK PICTURE:', f); report(d); print('LOOK CODE:', look)
    print('STATUS: show the picture and WAIT. The user must approve it or ask for changes before the prototype can be made'); return 0

def cmd_design(a):
    d, nm, t, warn, look = compose(a)
    if a.look.strip().upper() != look: raise Fail(f'look code {a.look} is not for these answers. The colours, parts, name or design changed after the picture was shown. Run look again and show the new picture')
    if len(a.user_said.strip()) < 2: raise Fail("--user-said needs the user's own words approving the picture")
    old = saved(DIRS).get(a.id)
    if old:
        o = find_design(old, DIRS)
        if finger(o) == finger(d): d = o
        elif not a.replace: raise Fail(f'the unique design name "{a.id}" is already used by a different design. Choose another name, or add --replace if this is a change to that design')
        else: d['revision'] = o['revision'] + 1; print(f"NOTE: revision {d['revision']} replaces revision {o['revision']} and needs its own print and approval. Markers already made on the old one will not match")
    if approved(d) and nm != d['sample']: raise Fail(f"{d['id']} is already approved with the prototype {d['sample']}. Use make for more names")
    d['sample'] = nm; ps = marker(t, d['art'], d['palette']); os.makedirs('prototypes', exist_ok=True)
    fn = os.path.join('prototypes', f'{code(d)}_PROTOTYPE_{safe(nm)}.3mf'); write3mf(fn, [(nm, ps)], d)
    pv = os.path.join('prototypes', f'{code(d)}_preview.png'); preview(pv, t, d['art'], d['palette']); save(d)
    for w in warn: print('WARNING:', w)
    print('PROTOTYPE:', fn); print('PREVIEW:', pv); report(d); print(f"COLOURS: {len(d['palette'])} in total")
    if approved(d): print('STATUS: already approved, unchanged')
    else: message(d)
    return 0

def message(d):
    print(f"""STATUS: WAITING FOR {APPROVER.upper()}. No other names can be made on this design yet
MESSAGE TO {APPROVER.upper()} (send with the prototype file and preview):
---
Hi {APPROVER}, please check this golf marker prototype.
Design: {d['id']}, revision {d['revision']}
Code: {code(d)}
Filaments: {', '.join(f'{i+1} = {n}' for i, (n, _) in enumerate(d['palette']))}
1. Open it in Bambu Studio, match the filaments to your AMS, slice it and print one.
2. Check the design, the colours and that the name "{d['sample']}" is readable.
3. Put a 6x3 mm magnet in the slot.
If all is good, please reply: APPROVED {code(d)}, printed, magnet fits
If not, please tell me what to change.
---""")

def cmd_request(a):
    d = find_design(a.design, DIRS)
    if not d['sample']: raise Fail('make a prototype first')
    if approved(d): print('already approved'); return 0
    message(d); return 0

def cmd_approve(a):
    d = find_design(a.design, DIRS)
    if not d['sample']: raise Fail('no prototype has been made from this design yet, so nothing can have been printed')
    try:
        with open(a.screenshot, 'rb') as f: raw = f.read()
        size = Image.open(io.BytesIO(raw)).size
    except OSError: raise Fail('the screenshot is not a readable picture')
    if min(size) < 150: raise Fail('the screenshot is too small to read')
    if not re.search(rf'\b{APPROVER}\b', a.approver, re.I): raise Fail(f'the approval must come from {APPROVER}; the screenshot shows "{a.approver}"')
    if a.code.strip().upper() != code(d): raise Fail(f'the screenshot shows code "{a.code}", but this design is {code(d)}. It is for another design or an older revision, or the code is missing. Ask for a new confirmation')
    rep = ' '.join(a.reply.split())
    if re.search(r"\b(not|n't|dont|cant|wont|reject\w*|disapprov\w*|wait|hold|redo|chang\w*|but|except|after|if)\b|n['’]t\b", rep, re.I): raise Fail(f'"{rep}" is not a clean approval (it has a condition, a change or a no). Sort that out and get a clear approval')
    if not re.search(r'\b(approv\w*|confirm\w*|go ahead|proceed)\b', rep, re.I): raise Fail(f'"{rep}" does not clearly approve. Ask {APPROVER} to reply: APPROVED {code(d)}, printed, magnet fits')
    if not (a.printed and a.magnet_fits): raise Fail('the screenshot must confirm both a real print (--printed) and that the magnet fits (--magnet-fits)')
    h = hashlib.sha256(raw).hexdigest()
    for k, f in saved(DIRS).items():
        if k != d['id'] and (find_design(f, DIRS).get('approval') or {}).get('screenshot') == h: raise Fail(f'this screenshot was already used for "{k}". Each design needs its own')
    d['approval'] = {'code': code(d), 'approver': a.approver.strip(), 'reply': rep, 'source': a.source, 'screenshot': h}
    print('APPROVED:', code(d), 'by', a.approver.strip()); print('DESIGN FILE:', save(d))
    print(f"NEXT: ask the user for the remaining names for {d['id']} and how many there are. The prototype {d['sample']} is already made"); return 0

def inspect_final(path, good, d):
    """Read the finished file back: right names, right plates, every part on the right colour."""
    ns = '{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}'; bad = 'internal error: the finished file failed its check, do not print it: '
    with zipfile.ZipFile(path) as z: root = ET.fromstring(z.read('3D/3dmodel.model')); conf = ET.fromstring(z.read('Metadata/model_settings.config')); st = json.loads(z.read('Metadata/project_settings.config'))
    meta = lambda e: {m.get('key'): m.get('value') for m in e.findall('metadata')}
    name = {o.get('id'): o.get('name') for o in root.iter(ns + 'object')}; at = {i.get('objectid'): [float(v) for v in i.get('transform').split()[9:11]] for i in root.iter(ns + 'item')}
    if Counter(name[i][len('Marker '):] for i in at) != Counter(n for n, _ in good): raise Fail(bad + 'names do not match the list')
    if st['filament_colour'] != ['#%02X%02X%02X' % tuple(c) for _, c in d['palette']]: raise Fail(bad + 'colours')
    want = {'Body': 1, 'Rim': 2, 'Name': 2, **{f"Art_{d['palette'][i][0]}": i+1 for i in d['art']}}
    for o in conf.findall('object'):
        if {meta(p)['name']: int(meta(p)['extruder']) for p in o.findall('part')} != want: raise Fail(bad + 'a part has the wrong colour')
    pl = conf.findall('plate'); rows = []
    for k, p in enumerate(pl):
        ox, oy = plate_origin(k, len(pl))
        for n, q in enumerate(p.findall('model_instance'), 1):
            i = meta(q)['object_id']; x, y = at[i]
            if not (R <= x-ox <= BED-R and R <= y-oy <= 212-R): raise Fail(bad + 'a marker is off its plate')
            rows.append((k+1, n, name[i][len('Marker '):]))
    if len(rows) != len(good): raise Fail(bad + 'plates')
    return rows, len(pl)

def build(good, d, out):
    """One approved design + all its names = one finished 3MF. It gets its real name only after the check."""
    if len(good) > PER_PLATE*MAX_PLATES: raise Fail(f'{len(good)} names is more than one Bambu Studio file can hold ({PER_PLATE*MAX_PLATES}). Split the list')
    base = f'{code(d)}_FINAL_{len(good)}_markers'; n = 1
    if out and os.path.exists(out): raise Fail(f'{out} already exists; choose another file name')
    while not out:
        f = os.path.join('final', base + (f'_{n}' if n > 1 else '') + '.3mf'); n += 1
        if not os.path.exists(f): out = f
    os.makedirs(os.path.dirname(out) or '.', exist_ok=True); tmp = out + '.unfinished'
    write3mf(tmp, [(nm, marker(t, d['art'], d['palette'])) for nm, t in good], d); rows, np_ = inspect_final(tmp, good, d); os.replace(tmp, out)
    with open(out[:-4] + '_checklist.csv', 'w', newline='', encoding='utf-8-sig') as f: csv.writer(f).writerows([('plate', 'position', 'name'), *rows])
    return out, np_

def cmd_make(a):
    d = find_design(a.design, DIRS)
    if not approved(d): raise Fail(f"{code(d)} is not approved yet, so names cannot be made. {APPROVER} must print the prototype with a magnet and confirm it, and the screenshot must be recorded with approve")
    names = list(a.name or [])
    if a.list:
        if not a.list.lower().endswith('.txt'): raise Fail('the name list must be plain text, one name per line')
        with open(a.list, encoding='utf-8-sig') as f: names += f.read().splitlines()
    names = [n.strip() for n in names if n.strip()]
    if not names: raise Fail('no names given: use --list or --name')
    if a.expect != len(names): raise Fail(f'expected {a.expect} names but the list has {len(names)}. Nothing was made')
    good, bad = [], []
    for n in names:
        try: good.append(name_shape(n))
        except Fail as x: bad.append((n, str(x))); print(f'PROBLEM: {n}: {x}')
    dups = [n for n, c in Counter(n for n, _ in good).items() if c > 1]
    for n in dups: print(f'DUPLICATE: {n} is listed more than once')
    if d['sample'] in [n for n, _ in good] and d['sample'] not in dups: dups.append(d['sample']); print(f"DUPLICATE: {d['sample']} is the prototype's name, which is already printed")
    print(f"CHECK: {d['id']}: {len(good)} of {len(names)} names ready")
    stop = ([f'{len(bad)} name(s) have problems (fix, or --skip-problems to leave out)'] if bad and not a.skip_problems else []) + \
           (['repeated name(s) (fix, or --allow-duplicates if intended)'] if dups and not a.allow_duplicates else [])
    if stop: print('STOPPED: nothing was made:', '; '.join(stop)); return 1
    if a.check: return 0
    if not good: raise Fail('no usable names')
    out, n = build(good, d, a.out); report(d); print('FINAL FILE:', out)
    print(f"VERIFIED: {d['id']}: {len(good)} markers on {n} plate(s) in one 3MF, names match the list, colours applied")
    if bad: print('LEFT OUT:', ', '.join(n for n, _ in bad))
    return 0

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    def add(c, f, *req):
        p = sub.add_parser(c); p.set_defaults(f=f)
        for q in req: p.add_argument(q, required=True)
        return p
    ask = ('--source', '--key', '--id', '--map', '--sample')
    for c, f, req in ('inspect', cmd_inspect, ('--source',)), ('look', cmd_look, ask), ('design', cmd_design, (*ask, '--look', '--user-said')):
        p = add(c, f, *req)
        p.add_argument('--side', choices=['top', 'bottom'], default='top'); p.add_argument('--split'); p.add_argument('--keep-background', action='store_true')
        p.add_argument('--rotate', type=float, default=0, help='degrees clockwise'); p.add_argument('--mirror', action='store_true')
        if c != 'inspect': p.add_argument('--replace', action='store_true')
    add('request', cmd_request, '--design')
    p = add('approve', cmd_approve, '--design', '--screenshot', '--approver', '--reply', '--code'); p.add_argument('--source', required=True, choices=['whatsapp', 'jira'])
    p.add_argument('--printed', action='store_true'); p.add_argument('--magnet-fits', action='store_true')
    p = add('make', cmd_make, '--design'); p.add_argument('--name', nargs='+'); p.add_argument('--list'); p.add_argument('--expect', type=int, required=True)
    p.add_argument('-o', '--out')
    for q in ('--check', '--skip-problems', '--allow-duplicates'): p.add_argument(q, action='store_true')
    a = ap.parse_args()
    try:
        if shapely.geos_version < (3, 12) or not hasattr(shapely, 'coverage_simplify'): raise Fail('run: pip install shapely==2.1.2')
        return a.f(a)
    except (Fail, OSError) as e: print('FAILED:', e); return 1

if __name__ == '__main__': sys.exit(main())
