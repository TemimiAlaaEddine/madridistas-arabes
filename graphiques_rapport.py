"""Graphiques découpés dans le PDF du rapport économique du club, titre et légende en arabe (PNG 1200×900).

Usage : python graphiques_rapport.py <rapport.pdf> [noms]     (écrit scripts/2026-12-26-x-finances-<nom>.png ; pip install pypdfium2 pillow)
Chaque année : vérifier la page et le cadre de chaque découpe sur l'image produite, la mise en page du rapport peut changer.
"""
import base64, io, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pypdfium2
from couvertures import capture
from graphiques import page, legende, L, H
sys.stdout.reconfigure(encoding="utf-8")

# nom : (page du PDF, cadre gauche-haut-droite-bas en fraction de la page, titre, sous-titre, légende)
D = {
    "1-revenus-b": (8, (.035, .472, .470, .775), "من أين يأتي المال؟ قبل ربع قرن واليوم", "توزيع الإيرادات، 1999-2000 و2025-2026",
                    [("الملعب والأعضاء", "#0054a6"), ("البطولات والوديات", "#ece531"), ("التلفزيون", "#f26f3f"), ("التسويق", "#1a8a3e")]),
    "2-benefice-b": (17, (.535, .481, .980, .685), "ثروة النادي منذ عام 2000", "ما يملكه النادي بعد خصم ما عليه، في يونيو من كل عام، بملايين اليورو", []),
    "3-bernabeu-b": (5, (.530, .225, .965, .455), "ماذا تغيّر منذ بدء الأشغال؟", "2018-2019 و2025-2026، بملايين اليورو. من الأعلى: الملعب، التلفزيون والبطولات، التسويق، المجموع", []),
    "4-dette-b": (17, (.035, .4625, .480, .692), "صافي الدين من دون الملعب، منذ عام 2000", "في يونيو من كل عام، بملايين اليورو. تحت الصفر: النقد أكبر من الدين", []),
    "4-dette-c": (14, (.540, .470, .990, .842), "النقد في خزينة النادي", "في 30 يونيو من كل عام، بملايين اليورو، من دون نقد قرض الملعب", []),
    "7-effectif-b": (8, (.535, .435, .990, .845), "كم تأخذ الرواتب من الدخل؟", "النسبة في كل موسم. الخط المتقطع: الحد الأقصى الموصى به، 70%", []),
}


def rendre(nom, image):
    _, _, titre, sous, leg = D[nom]
    corps = (legende(*leg) if leg else "") + f'<img src="data:image/png;base64,{image}" style="max-width:1088px;max-height:{600 if leg else 645}px;background:#fff;padding:14px;box-sizing:border-box;border-radius:8px">'
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        return nom, capture(page(titre, sous, corps, "رسم من التقرير الاقتصادي للنادي 2025-2026"),
                            Path(f"scripts/2026-12-26-x-finances-{nom}.png").resolve(), L, H, Path(d))


pdf, images = pypdfium2.PdfDocument(sys.argv[1]), {}
for nom in sys.argv[2:] or D:
    n, (g, h, d, b), *_ = D[nom]
    p = pdf[n - 1].render(scale=4).to_pil()
    tampon = io.BytesIO()
    p.crop((int(g * p.width), int(h * p.height), int(d * p.width), int(b * p.height))).save(tampon, "PNG")
    images[nom] = base64.b64encode(tampon.getvalue()).decode()
with ThreadPoolExecutor(4) as ex:
    for r in ex.map(lambda i: rendre(*i), images.items()):
        print(*r)
