"""Page HTML rendue en PNG par Edge sans fenêtre : cartes maison, graphiques d'après-match et des finances."""
import os
import shutil
import subprocess
import time

COUV_POLICES = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700'
                '&family=Amiri:wght@700&display=swap">')


def trouver_edge():
    for chemin in (shutil.which("msedge"), shutil.which("google-chrome"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                   r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if chemin and os.path.exists(chemin):
            return chemin
    return None


EDGE = trouver_edge()


def capture(html, png, largeur, hauteur, travail):
    """Page HTML -> PNG par Edge sans fenêtre (cartes, graphiques d'après-match) ; True si l'image est faite.
    Le fichier HTML et le profil Edge vont dans `travail`. TimeoutExpired si Edge ne rend pas la main en 90 s."""
    src = travail / f"{png.stem}.html"
    src.write_text(html, encoding="utf-8")
    png.unlink(missing_ok=True)
    try:
        subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={travail / 'profil'}",
                        "--virtual-time-budget=5000", f"--window-size={largeur},{hauteur}", f"--screenshot={png}", src.as_uri()],
                       capture_output=True, timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        fin = time.time() + 60  # msedge.exe rend la main avant que son processus enfant ait écrit l'image
        while not png.exists() and time.time() < fin:
            time.sleep(0.5)
        time.sleep(0.5)  # laisse finir l'écriture du fichier
    finally:
        src.unlink(missing_ok=True)
    return png.exists()
