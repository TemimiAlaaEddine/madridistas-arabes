"""Graphiques de la série annuelle sur les finances du club (PNG 1200×900), un par épisode, au gabarit de graphiques.py.

Usage : python graphiques_finances.py [numéros d'épisodes]     (écrit scripts/2026-12-26-x-finances-<épisode>.png)
Chaque année : remplacer les chiffres d'après finances.md et la date dans le chemin de sortie.
"""
import sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
from graphiques import page, legende, e, L, H, FOND, TEXTE, DOUX, GRILLE, RM, ADV, XA, LIGNE
from couvertures import capture
SRC = "التقرير الاقتصادي لريال مدريد 2025-2026"
W = 1080
XA = "#c2506e"  # le violet du gabarit se confond avec le bleu (validate_palette)
import re
LTR = re.compile(r"\d{4}-\d{2,4}|\d+%|\d+,\d - \d+,\d")
def iso(s): return LTR.sub(lambda m: "\u2066" + m[0] + "\u2069", s)  # sens latin gardé dans l'arabe
def T(x, y, s, taille=24, c=TEXTE, a="middle", g=400):
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{a}" fill="{c}" font-size="{taille}" font-weight="{g}">{e(chr(0x2067) + iso(s) + chr(0x2069) if re.search("[ء-ي]", s) else s)}</text>'
def R(x, y, w, h, c, extra=""):
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w,3):.1f}" height="{max(h,3):.1f}" rx="4" fill="{c}" {extra}/>'
def svg(h, *els): return f'<svg width="{W}" height="{h}" viewBox="0 0 {W} {h}" direction="ltr">{"".join(els)}</svg>'
PREVU = f'fill-opacity="0.25" stroke="{RM}" stroke-width="3" stroke-dasharray="9 6"'
def note(s): return f'<div style="font-size:24px;color:{DOUX};align-self:flex-start">{e(iso(s))}</div>'

def colonnes(vals, h=560, larg=150, seuils=(), unite="", maxi=None):
    """vals : (libellé, valeur affichée, valeur, couleur, prévu)"""
    base, haut = h - 60, 60
    m = maxi or max(v[2] for v in vals); k = (base - haut) / m; pas = W / len(vals); els = []
    for s, nom in seuils:
        y = base - s * k
        els += [f'<line x1="0" x2="{W}" y1="{y}" y2="{y}" stroke="{DOUX}" stroke-width="2" stroke-dasharray="4 7"/>', T(0, y - 12, nom, 22, DOUX, "start")]
    els.append(f'<line x1="0" x2="{W}" y1="{base}" y2="{base}" stroke="{GRILLE}" stroke-width="2"/>')
    for i, (nom, txt, v, c, prevu) in enumerate(vals):
        x = pas * i + pas / 2
        els += [R(x - larg/2, base - v*k, larg, v*k, c, PREVU if prevu else ""), T(x, base - v*k + (58 if seuils else -18), txt, 42, g=700), T(x, base + 42, nom, 25, DOUX)]
    return svg(h, *els)

def barres(vals, pas=112, ep=44):
    """barres horizontales ancrées à droite ; (libellé, texte, valeur, couleur, prévu)"""
    m = max(v[2] for v in vals); els = []
    for i, (nom, txt, v, c, prevu) in enumerate(vals):
        y, w = i * pas, (W - 170) * v / m
        els += [T(W, y + 32, nom, 26, a="end"), R(W - w, y + 46, w, ep, c, PREVU if prevu else ""), T(W - w - 16, y + 46 + ep*0.76, txt, 34, a="end", g=700)]
    return svg(pas * len(vals), *els)

def ep1():
    v = [118,138,152,193,236,276,292,351,366,407,442,480,514,521,550,578,620,675,751,757,715,653,722,843,1073,1185,1221]
    h, base = 580, 530; k = 455 / 1221; pas = W / 27; els = [f'<line x1="0" x2="{W}" y1="{base}" y2="{base}" stroke="{GRILLE}" stroke-width="2"/>']
    for i, n in enumerate(v):
        x = pas * i; els.append(R(x + 4, base - n*k, pas - 8, n*k, RM, '' if i in (0, 26) else 'fill-opacity="0.6"'))
        if i in (0, 26): els.append(T(x + pas/2 if i == 0 else W, base - n*k - 16, str(n), 44, a="start" if i == 0 else "end", g=700) if i else T(4, base - n*k - 16, str(n), 44, a="start", g=700))
        if i in (0, 9, 19, 26): els.append(T(4 if i == 0 else W if i == 26 else x + pas/2, base + 38, ["1999-2000", "2008-09", "2018-19", "2025-26"][(0, 9, 19, 26).index(i)], 23, DOUX, "start" if i == 0 else "end" if i == 26 else "middle"))
    x = pas * 20.5; els.append(T(pas * 21.5, base - 757*k - 26, "كورونا", 23, DOUX))
    return svg(h, *els)

def ep2():
    et = [("الإيرادات", 1221.3, "t"), ("الموظفون", -561.9, "d"), ("التشغيل", -416.4, "d"), ("بيع اللاعبين", 44.465, "g"), ("ثمن اللاعبين والمنشآت", -206.4, "d"), ("الفوائد", -41.471, "d"), ("الضرائب", -13.3, "d"), ("صافي الربح", 26.3, "t")]
    h, base = 560, 480; k = 410 / 1221.3; pas = W / 8; niv = 0; els = [f'<line x1="0" x2="{W}" y1="{base}" y2="{base}" stroke="{GRILLE}" stroke-width="2"/>']
    for i, (nom, v, t) in enumerate(et):
        a, b = (0, v) if t == "t" else (niv, niv + v); niv = b
        c = {"t": RM, "d": ADV, "g": XA}[t]; hi, lo = max(a, b), min(a, b); x = pas * i
        els += [R(x + 12, base - hi*k, pas - 24, (hi-lo)*k, c), T(x + pas/2, base - hi*k - 14, f"{'+' if t == 'g' else '-' if t == 'd' else ''}{abs(round(v))}", 32, g=700)]
        mots = nom.split(); lignes = [nom] if len(mots) < 3 else [" ".join(mots[:2]), " ".join(mots[2:])]
        els += [T(x + pas/2, base + 34 + 28*j, l, 22, DOUX) for j, l in enumerate(lignes)]
    assert abs(sum(v for _, v, t in et[:-1]) - 26.3) < .15
    return legende(("إيرادات وربح", RM), ("مصاريف", ADV), ("أرباح البيع", XA)) + svg(h, *els)

def ep5():
    k = (W - 150) / 400; els = []
    els += [T(W, 40, "الرعاة والتراخيص", 30, a="end"), R(W - 368.7*k, 62, 368.7*k, 90, RM), T(W - 368.7*k - 18, 124, "369", 52, a="end", g=700)]
    els += [T(W, 262, "حقوق البث + دوري الأبطال", 30, a="end"), R(W - 167.6*k, 284, 167.6*k, 90, ADV), R(W - 320.8*k, 284, 153.2*k - 3, 90, XA),
            T(W - 83.8*k, 342, "168", 38, g=700), T(W - 244.2*k, 342, "153", 38, g=700), T(W - 320.8*k - 18, 346, "321", 52, a="end", g=700)]
    return legende(("الرعاة", RM), ("حقوق البث", ADV), ("دوري الأبطال", XA)) + svg(400, *els)

def signes(vals, h=560, larg=170):
    haut, bas = max(max(v[2] for v in vals), 0), min(min(v[2] for v in vals), 0)
    k = (h - 190) / (haut - bas); zero = 70 + haut * k; pas = W / len(vals); els = []
    for i, (nom, txt, v) in enumerate(vals):
        x = pas*i + pas/2; y = zero - v*k if v > 0 else zero
        els += [R(x - larg/2, y, larg, abs(v)*k, RM if v > 0 else ADV), T(x, zero - v*k - 16 if v > 0 else zero - v*k + 46, txt, 42, g=700)]
        els.append(T(x, zero + 38 if v > 0 else zero - 18, nom, 24, DOUX))
    els.append(f'<line x1="0" x2="{W}" y1="{zero}" y2="{zero}" stroke="{DOUX}" stroke-width="2"/>')
    return svg(h, *els)

M = "بملايين اليورو"
G = {
"1-revenus": ("من 118 مليونًا إلى 1221", f"إيرادات ريال مدريد في كل موسم، {M}، من دون احتساب بيع اللاعبين", ep1()),
"2-benefice": ("أين ذهبت الـ1221 مليونًا؟", f"من الإيرادات إلى صافي الربح، موسم 2025-26، {M}", ep2()),
"3-bernabeu": ("البرنابيو قبل التجديد وبعده", f"إيرادات الملعب والأعضاء، {M}", colonnes([("2018-19", "175", 175, RM, 0), ("2024-25", "327", 326.8, RM, 0), ("2025-26", "363", 363.2, RM, 0), ("ميزانية 2026-27", "420", 420.1, RM, 1)])),
"4-dette": ("الدين الذي يُعلن، والدين الكامل", f"صافي الدين في 30 يونيو 2026، {M}", colonnes([("من دون الملعب", "9", 8.7, RM, 0), ("مع الملعب", "1344", 1343.7, ADV, 0)], larg=260)),
"5-sponsors": ("الرعاة أكثر من التلفزيون والأبطال معًا", f"موسم 2025-26، {M}", ep5()),
"6-ligue-des-champions": ("كم يساوي دوري الأبطال؟", f"بعض إيرادات ريال مدريد في 2025-26، {M}", barres([("حقوق البث", "168", 167.6, ADV, 0), ("دوري الأبطال (ربع النهائي)", "153", 153.2, RM, 0), ("المتاجر", "109", 108.8, ADV, 0), ("الأعضاء والاشتراكات", "68", 68.1, ADV, 0), ("مونديال الأندية", "29", 28.8, ADV, 0)])),
"7-effectif": ("تكلفة الموظفين تقترب من خط الـ50%", "نسبتها إلى إيرادات النادي", colonnes([("2024-25", "43%", 43, RM, 0), ("2025-26", "46%", 46, RM, 0), ("ميزانية 2026-27", "49%", 49.4, RM, 1)], seuils=((50, "حد الامتياز 50%"), (70, "الحد الأقصى الموصى به 70%")), maxi=76)),
"8-cantera": ("الأكاديمية تموّل الفريق", f"أرباح بيع أبناء الأكاديمية، {M}", colonnes([("2024-25", "27", 26.8, RM, 0), ("2025-26", "54", 54.2, RM, 0), ("ميزانية 2026-27", "119", 119.2, RM, 1)])),
"9-basket-feminines": ("السلة تخسر، والسيدات قرب التوازن", f"ما كسبه كل قسم ناقص ما أنفقه، {M}", signes([("السلة 2024-25", "-19,5", -19.5), ("السلة 2025-26", "-35,1", -35.1), ("السيدات 2024-25", "+0,9", 0.94), ("السيدات 2025-26", "-0,8", -0.785)])),
"10-budget-2026-27": ("ماذا لو لم يبع ريال مدريد أحدًا؟", f"النتيجة المتوقعة لموسم 2026-27 قبل الضرائب، {M}", signes([("مع بيع اللاعبين", "+22", 21.7), ("من دون البيع", "-133", -133.1)], larg=260)),
"11-agents": ("كم يكلّف الوسطاء؟", f"التكلفة المسجلة لضم اللاعبين وتجديد عقودهم، مع الضرائب، {M}", colonnes([("2024-25", "69", 69.1, ADV, 0), ("2025-26", "31", 31.0, RM, 0)], larg=260)),
"12-entraineur": ("موسم تغيير المدرب", f"موسم 2025-26، {M}", barres([("ربح النادي قبل الضرائب", "39,5", 39.5, RM, 0), ("تعويضات الرحيل في الفريق الأول، لاعبين ومدربين", "13,6", 13.6, ADV, 0), ("خسارة سببها الأساسي استبدال الجهاز الفني", "10,3", 10.3, ADV, 0)], pas=150, ep=64)),
"13-sixth-street": ("النقد قبل الاتفاق وبعده", f"خزينة النادي في 30 يونيو من كل عام، {M}، من دون نقد قرض الملعب", colonnes([("2021", "114", 114, ADV, 0), ("2022، سنة الاتفاق", "402", 402, RM, 0), ("2023", "128", 128, ADV, 0), ("2026", "83", 82.8, ADV, 0)])),
"14-dirigeants": ("كم تكلّف إدارة النادي؟", f"موسم 2025-26، {M}", barres([("المديرون التنفيذيون (58)", "42,0", 42.0, RM, 0), ("لاعبو السلة ومدربوهم", "40,4", 40.4, ADV, 0), ("لاعبات فريق السيدات ومدربوه", "8,2", 8.2, ADV, 0), ("الرئيس ومجلس الإدارة عن مناصبهم", "0", 0, ADV, 0)], pas=130, ep=54)),
}
PREVISION = {"3-bernabeu", "7-effectif", "8-cantera"}
def rendre(item):
    n, (t, s, c) = item
    if n in PREVISION: c += note("العمود المتقطع: توقعات ميزانية النادي")
    if n == "4-dette": c += note("1344 = 9 + 1335، صافي دين مشروع الملعب في التقرير. الجمع من حسابنا")
    if n == "6-ligue-des-champions": c += note("رقم دوري الأبطال من بند «التذاكر والبطولات»، وليس جوائز يويفا وحدها")
    if n == "10-budget-2026-27": c += note("رقم «من دون البيع» من حسابنا: 21,7 - 154,8. ربح البيع يُسجَّل كاملًا في موسم الصفقة")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        return n, capture(page(iso(t), iso(s), c, iso(SRC)), Path(f"scripts/2026-12-26-x-finances-{n}.png").resolve(), L, H, Path(d))
with ThreadPoolExecutor(3) as ex:
    for r in ex.map(rendre, [i for i in G.items() if len(sys.argv) < 2 or i[0].split("-")[0] in sys.argv[1:]]): print(*r)
