"""Plays every gesture of the demo in a real browser and fails on the first broken one or on any page error.

    python3 web/scripts/smoke.py [base_url]

Default base_url: http://localhost:5181 (the dev server). Writes screenshots to web/scripts/shots/.
"""

import os
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5181"
API = os.environ.get("MISSTRAM_API")  # e.g. http://localhost:8010: /api calls go to the team's API
SHOTS = Path(__file__).parent / "shots"
SHOTS.mkdir(exist_ok=True)
results, errors = [], []


def step(name, fn):
    try:
        fn()
        results.append(("ok", name))
    except Exception as exc:  # report and go on: one run lists every broken gesture
        results.append(("ÉCHEC", f"{name} : {str(exc).splitlines()[0][:160]}"))


def watch(page, where):
    page.on("pageerror", lambda e: errors.append(f"{where} · {e}"))
    page.on("console", lambda m: m.type == "error" and "favicon" not in m.text and "/api/" not in m.text and "404" not in m.text and errors.append(f"{where} · {m.text[:200]}"))


with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome", headless=True)

    # --- the traveler, on a phone -------------------------------------------------------------------------------
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    if API:
        ctx.route("**/api/**", lambda route: route.continue_(url=route.request.url.replace(BASE, API)))
    page = ctx.new_page()
    watch(page, "voyageur")
    page.goto(BASE + "/")
    page.evaluate("localStorage.clear()")
    page.goto(BASE + "/")
    step("voyageur · la page s'ouvre", lambda: expect(page.get_by_text("Départ", exact=False).first).to_be_visible(timeout=15000))
    step("voyageur · au moins un trajet", lambda: expect(page.locator(".v-option").first).to_be_visible())
    page.screenshot(path=str(SHOTS / "voyageur-trajet.png"))

    def when():
        page.get_by_role("button", name="Arriver avant").click()
        expect(page.locator(".v-heure small").first).to_contain_text("départ")
        page.get_by_role("button", name="Partir à").click()
    step("voyageur · arriver avant une heure", when)

    def favourite():
        page.locator(".favoris button").first.click()
        expect(page.locator(".champ").nth(1)).to_contain_text("Nation")
    step("voyageur · aller à la maison en un geste", favourite)

    def swap():
        before = page.locator(".champ").first.inner_text()
        page.get_by_label("Inverser départ et arrivée").click()
        expect(page.locator(".champ").first).not_to_have_text(before)
        page.get_by_label("Inverser départ et arrivée").click()
    step("voyageur · inverser départ et arrivée", swap)

    def pick():
        page.locator(".champ").first.click()
        page.get_by_role("dialog").get_by_role("textbox").fill("Nation")
        page.get_by_role("dialog").get_by_role("button", name="Nation").first.click()
        expect(page.locator(".champ").first).to_contain_text("Nation")
    step("voyageur · choisir un départ", pick)

    def follow():
        first = page.locator(".v-option").first
        if not first.locator(".v-detail").count():
            first.locator("button").first.click()
        btn = page.get_by_role("button", name="Suivre ce trajet")
        if btn.count():
            btn.first.click()
            expect(page.get_by_text("Trajet suivi", exact=False)).to_be_visible()
    step("voyageur · déplier et suivre un trajet", follow)

    def chat():
        page.get_by_role("button", name="MissTram").last.click()
        box = page.get_by_label("Écrire à MissTram")
        box.fill("le plus rapide vers Gare du Nord")
        box.press("Enter")
        expect(page.get_by_text("C'est noté", exact=False).last).to_be_visible()
        page.screenshot(path=str(SHOTS / "voyageur-misstram.png"))
    step("voyageur · parler à MissTram", chat)

    def tonight():
        page.get_by_role("button", name="Ce soir").last.click()
        expect(page.get_by_role("button", name="Itinéraire depuis la sortie").first).to_be_visible()
        page.screenshot(path=str(SHOTS / "voyageur-ce-soir.png"))
        page.get_by_role("button", name="Itinéraire depuis la sortie").first.click()
        expect(page.locator(".v-option").first).to_be_visible()
    step("voyageur · ce soir, puis l'itinéraire", tonight)
    ctx.close()

    # --- the operator, on a desk --------------------------------------------------------------------------------
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=2)
    if API:
        ctx.route("**/api/**", lambda route: route.continue_(url=route.request.url.replace(BASE, API)))
    page = ctx.new_page()
    watch(page, "opérateur")
    page.goto(BASE + "/operator")
    page.evaluate("localStorage.clear()")
    page.goto(BASE + "/operator")
    step("opérateur · l'ouverture se ferme", lambda: page.get_by_role("button", name="Explorer la carte").click())
    step("opérateur · la carte s'affiche", lambda: expect(page.locator("svg.carte .cible").first).to_be_attached(timeout=15000))

    def concert():
        b = page.get_by_role("button", name="Accor Arena").first
        if b.get_attribute("aria-pressed") != "true":
            b.click()
        expect(page.locator("svg.carte .zone")).to_be_attached()
        page.screenshot(path=str(SHOTS / "operateur-concert.png"))
    step("opérateur · annoncer le concert", concert)

    def outage():
        page.get_by_role("button", name="13", exact=True).click()
        expect(page.locator("svg.carte .coupee").first).to_be_attached()
    step("opérateur · ligne 13 en panne", outage)

    def approve():
        card = page.locator(".action").first
        opts = card.locator(".option")
        if opts.count() > 1:
            opts.nth(1).click()
        card.get_by_role("button", name="Valider").click()
        expect(page.locator(".action.approved").first).to_be_visible()
    step("opérateur · choisir une option et valider", approve)

    def counter():
        card = page.locator(".action:not(.approved)").first
        card.get_by_role("button", name="Contre-proposer").click()
        expect(card.locator(".recalcul")).to_contain_text("%")
        card.get_by_role("button", name="Envoyer à l'agent").click()
        expect(page.locator(".action.edited").first).to_be_visible()
        page.locator(".cloche").click()
        expect(page.locator(".fil")).to_contain_text("Contre-proposition")
        page.locator(".cloche").click()
    step("opérateur · contre-proposer et notification", counter)

    def ahead():
        page.locator(".horizon li button").first.click()
        expect(page.locator(".horizon li.on")).to_have_count(1)
        expect(page.locator(".a-valider .action").first).to_be_visible()
    step("opérateur · préparer un pic à venir", ahead)

    def demo():
        page.get_by_role("button", name="Démo", exact=True).click()
        for _ in range(6):
            page.locator(".demo .principal").click()
        expect(page.locator(".demo")).to_have_count(0)
    step("opérateur · démo guidée de bout en bout", demo)

    def english():
        page.get_by_role("button", name="EN", exact=True).click()
        expect(page.get_by_text("To approve", exact=False).first).to_be_visible()
        page.get_by_role("button", name="FR", exact=True).click()
    step("opérateur · anglais", english)

    def run_panel():
        b = page.get_by_role("button", name="Comment c'est décidé", exact=False)
        if b.get_attribute("aria-expanded") != "true":
            b.click()
        expect(page.locator(".run")).to_be_visible()
        page.screenshot(path=str(SHOTS / "operateur-decision.png"), full_page=True)
    step("opérateur · comment c'est décidé", run_panel)

    def station():
        page.locator("svg.carte .cible").nth(40).dispatch_event("click")
        expect(page.get_by_role("button", name="Retour", exact=False)).to_be_visible()
        page.screenshot(path=str(SHOTS / "operateur-gare.png"))
        page.get_by_role("button", name="Retour", exact=False).click()
    step("opérateur · ouvrir une gare et revenir", station)

    def hover():
        i = page.evaluate("""() => [...document.querySelectorAll('svg.carte .cible')].findIndex((g) => { const r = g.getBoundingClientRect(); return r.left > 400 && r.right < 820 && r.top > 160 && r.bottom < 700; })""")
        page.locator("svg.carte .cible").nth(i).hover(force=True)
        expect(page.locator(".info")).to_be_visible()
    step("opérateur · survol d'une gare", hover)

    def days():
        page.locator(".jours button").nth(9).click()
        expect(page.locator(".jours button").nth(9)).to_have_attribute("aria-pressed", "true")
    step("opérateur · changer de jour", days)
    ctx.close()
    browser.close()

for status, name in results:
    print(f"{status:6} {name}")
print(f"\nerreurs de page : {len(errors)}")
for e in errors[:10]:
    print("  ", e)
bad = [r for r in results if r[0] != "ok"]
print(f"\n{len(results) - len(bad)}/{len(results)} gestes réussis")
sys.exit(1 if bad or errors else 0)
