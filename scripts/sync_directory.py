#!/usr/bin/env python3
"""Sincroniza el directorio de los 6 portales gratuitos de tests y oposiciones.

Descarga los metadatos públicos (`llms.txt`, `sitemap.xml` y portada) de cada
portal desplegado en Cloudflare Pages y regenera:

- `data/portales.json`: catálogo estructurado en JSON
- `data/catalogo.csv`: tabla plana con todas las URLs indexadas
- `llms.txt`: índice unificado de toda la red de portales
- `portales/<slug>.md`: ficha completa de cada portal
- `README.md`: directorio principal del repositorio

Solo usa la biblioteca estándar de Python 3 (sin dependencias externas).
"""

from __future__ import annotations

import csv
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "tests-oposiciones-gratis-sync/1.0 (+https://github.com/joserpel19-cmyk/tests-oposiciones-gratis)"

PORTALS_CONFIG: list[dict[str, str]] = [
    {
        "slug": "testconducir",
        "name": "TestConducir",
        "host": "testconducir.pages.dev",
        "category": "Conducir y DGT",
        "short_desc": "150 simulacros oficiales DGT (B, A1/A2, C, D, AM), señales SVG y tests de conducir en 10+ países.",
        "badge_color": "164E63",
    },
    {
        "slug": "leyesytest",
        "name": "LeyesYTest",
        "host": "leyesytest.pages.dev",
        "category": "Oposiciones, Leyes y Ciudadanía",
        "short_desc": "Oposiciones AGE e Ingeniería del Estado, Constitución, Leyes 39/40, TREBEP, Correos, Fuerzas de Seguridad, Justicia, CCSE y ciudadanía.",
        "badge_color": "1E3A5F",
    },
    {
        "slug": "certioficios",
        "name": "CertiOficios",
        "host": "certioficios.pages.dev",
        "category": "Oficios, PRL y Certificaciones",
        "short_desc": "Manipulador de Alimentos, PRL, RGPD, RCP, Drones AESA, PER, Carretillero, Seguridad Privada, OSHA, AWS, Azure y CompTIA.",
        "badge_color": "14532D",
    },
    {
        "slug": "testsanidad",
        "name": "TestSanidad",
        "host": "testsanidad.pages.dev",
        "category": "Sanidad, MIR y Oposiciones SNS",
        "short_desc": "Examen MIR (1.000 preguntas en 20 especialidades y 5 simulacros de 200), EIR, PIR, FIR, Celador, TCAE, TES, NCLEX, USMLE y PLAB.",
        "badge_color": "881337",
    },
    {
        "slug": "testidiomas",
        "name": "TestIdiomas",
        "host": "testidiomas.pages.dev",
        "category": "Idiomas Oficiales (MCER)",
        "short_desc": "Cambridge B1/B2/C1/C2, EOI, Aptis ESOL, DELF/DALF francés, Goethe alemán, CILS italiano, CAPLE portugués, IELTS, TOEFL y DELE.",
        "badge_color": "4C1D95",
    },
    {
        "slug": "testestudios",
        "name": "TestEstudios",
        "host": "testestudios.pages.dev",
        "category": "Selectividad PAU y Acceso Universitario",
        "short_desc": "Selectividad PAU España (LOMLOE), EXANI-II/UNAM México, ICFES Saber 11 Colombia, Digital SAT, GED y AP Exams.",
        "badge_color": "9A3412",
    },
]

LANG_NAMES: dict[str, str] = {
    "ES": "Español",
    "EN": "English",
    "PT": "Português",
    "FR": "Français",
}

LANG_ORDER = ["ES", "EN", "PT", "FR"]


def fetch_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fmt_int(n: int) -> str:
    """Formatea enteros con punto de miles al estilo español (p. ej. 4.239)."""
    return f"{n:,}".replace(",", ".")


def parse_html_meta(page_html: str) -> dict[str, Any]:
    def _match(pattern: str) -> str:
        m = re.search(pattern, page_html, re.S | re.I)
        return html.unescape(re.sub(r"\s+", " ", m.group(1)).strip()) if m else ""

    title = _match(r"<title>(.*?)</title>")
    description = _match(r'<meta\s+name="description"\s+content="([^"]*)"')
    theme_color = _match(r'<meta\s+name="theme-color"\s+content="([^"]*)"')
    hreflangs = re.findall(
        r'<link\s+rel="alternate"\s+hreflang="([^"]+)"\s+href="([^"]+)"',
        page_html,
        re.I,
    )
    langs = [code.upper() for code, _ in hreflangs if code.lower() != "x-default"]
    return {
        "title": title,
        "description": description,
        "theme_color": theme_color,
        "languages": langs,
    }


def parse_bank_entry(label: str, url: str) -> dict[str, str]:
    parts = [p.strip() for p in label.split(" · ")]
    lang = parts[0].upper() if parts and parts[0].upper() in LANG_NAMES else "ES"
    if len(parts) >= 4:
        ambito = f"{parts[1]} · {parts[2]}"
        title = " · ".join(parts[3:])
    elif len(parts) >= 3:
        ambito = parts[1]
        title = " · ".join(parts[2:])
    else:
        ambito = ""
        title = label
    return {
        "lang": lang,
        "ambito": ambito,
        "title": title,
        "url": url,
    }


def parse_llms_txt(text: str) -> dict[str, Any]:
    urls_count = 0
    questions_count = 0
    m_stats = re.search(r"(\d+)\s+clean URLs\s+·\s+(\d+)\s+verified questions", text)
    if m_stats:
        urls_count = int(m_stats.group(1))
        questions_count = int(m_stats.group(2))

    language_hubs: list[dict[str, str]] = []
    featured_sections: list[dict[str, Any]] = []
    practice_banks: list[dict[str, str]] = []

    section: str | None = None
    current_featured: dict[str, Any] | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            heading = line[3:].strip()
            if heading.lower() == "language hubs":
                section = "hubs"
                current_featured = None
            elif heading.lower() == "all practice banks":
                section = "banks"
                current_featured = None
            else:
                section = "featured"
                current_featured = {"heading": heading, "items": []}
                featured_sections.append(current_featured)
            continue

        m_link = re.match(r"^- \[(.+)\]\((https://[^)]+)\)$", line)
        if not m_link:
            continue
        label, url = m_link.group(1).strip(), m_link.group(2).strip()

        if section == "hubs":
            m_lang = re.search(r"\(([A-Z]{2})\)$", label)
            lang = m_lang.group(1) if m_lang else "ES"
            language_hubs.append({"label": label, "lang": lang, "url": url})
        elif section == "featured" and current_featured is not None:
            lang = "EN" if "/en/" in url or url.endswith("/en") else "ES"
            current_featured["items"].append({"title": label, "lang": lang, "url": url})
        elif section == "banks":
            practice_banks.append(parse_bank_entry(label, url))

    return {
        "urls_count_reported": urls_count,
        "questions_count": questions_count,
        "language_hubs": language_hubs,
        "featured_sections": featured_sections,
        "practice_banks": practice_banks,
    }


def collect_portal(cfg: dict[str, str]) -> dict[str, Any]:
    base_url = f"https://{cfg['host']}/"
    home_html = fetch_text(base_url)
    llms_text = fetch_text(f"{base_url}llms.txt")
    sitemap_xml = fetch_text(f"{base_url}sitemap.xml")

    meta = parse_html_meta(home_html)
    parsed = parse_llms_txt(llms_text)
    sitemap_urls = re.findall(r"<loc>(.*?)</loc>", sitemap_xml)

    known_urls: set[str] = set()
    for hub in parsed["language_hubs"]:
        known_urls.add(hub["url"])
    for sec in parsed["featured_sections"]:
        for item in sec["items"]:
            known_urls.add(item["url"])
    for bank in parsed["practice_banks"]:
        known_urls.add(bank["url"])

    # Detecta guías, hubs temáticos y herramientas presentes en sitemap.xml pero no en llms.txt
    guides_and_tools: list[dict[str, str]] = []
    for url in sitemap_urls:
        if url in known_urls:
            continue
        page_html = fetch_text(url)
        page_meta = parse_html_meta(page_html)
        clean_title = re.sub(r"\s+[—-]\s+[^—-]+$", "", page_meta["title"]).strip() or url
        lang = "EN" if "/en/" in url or url.endswith("/en") else "ES"
        guides_and_tools.append(
            {
                "title": clean_title,
                "description": page_meta["description"],
                "lang": lang,
                "url": url,
            }
        )

    languages = meta["languages"] or [h["lang"] for h in parsed["language_hubs"]]

    return {
        "slug": cfg["slug"],
        "name": cfg["name"],
        "host": cfg["host"],
        "url": base_url,
        "category": cfg["category"],
        "short_desc": cfg["short_desc"],
        "title": meta["title"],
        "description": meta["description"],
        "theme_color": meta["theme_color"] or f"#{cfg['badge_color']}",
        "badge_color": cfg["badge_color"],
        "languages": languages,
        "sitemap_url": f"{base_url}sitemap.xml",
        "llms_url": f"{base_url}llms.txt",
        "feed_url": f"{base_url}feed.xml",
        "robots_url": f"{base_url}robots.txt",
        "urls_count": len(sitemap_urls),
        "questions_count": parsed["questions_count"],
        "language_hubs": parsed["language_hubs"],
        "featured_sections": parsed["featured_sections"],
        "guides_and_tools": guides_and_tools,
        "practice_banks": parsed["practice_banks"],
    }


def escape_md_cell(text: str) -> str:
    return text.replace("|", "\\|").strip()


def build_portal_markdown(portal: dict[str, Any]) -> str:
    langs_str = " · ".join(portal["languages"])
    lines: list[str] = [
        f"# {portal['name']} — {portal['category']}",
        "",
        f"> {portal['description']}",
        "",
        f"[![Visitar {portal['name']}](https://img.shields.io/badge/Abrir-{portal['name']}-{portal['badge_color']}?style=flat-square)]({portal['url']}) "
        f"![URLs](https://img.shields.io/badge/URLs-{portal['urls_count']}-0F766E?style=flat-square) "
        f"![Preguntas](https://img.shields.io/badge/Preguntas-{portal['questions_count']}-1D4ED8?style=flat-square) "
        f"![Idiomas](https://img.shields.io/badge/Idiomas-{urllib.parse.quote(langs_str)}-374151?style=flat-square)",
        "",
        f"⬅️ [Volver al directorio principal](../README.md) · "
        f"[Web oficial]({portal['url']}) · "
        f"[Sitemap XML]({portal['sitemap_url']}) · "
        f"[llms.txt]({portal['llms_url']}) · "
        f"[Feed RSS]({portal['feed_url']})",
        "",
        "## Hubs por idioma",
        "",
    ]

    for hub in portal["language_hubs"]:
        lines.append(f"- **{hub['lang']}** ({LANG_NAMES.get(hub['lang'], hub['lang'])}): [{hub['label']}]({hub['url']})")
    lines.append("")

    if portal["guides_and_tools"]:
        lines.append("## Guías, hubs y herramientas")
        lines.append("")
        lines.append("| Idioma | Recurso | Descripción |")
        lines.append("| :---: | :--- | :--- |")
        for item in portal["guides_and_tools"]:
            desc = escape_md_cell(item["description"]) if item["description"] else "Recurso temático interactivo"
            lines.append(f"| `{item['lang']}` | [{escape_md_cell(item['title'])}]({item['url']}) | {desc} |")
        lines.append("")

    for sec in portal["featured_sections"]:
        lines.append(f"## {sec['heading']}")
        lines.append("")
        for item in sec["items"]:
            lines.append(f"- [{item['title']}]({item['url']})")
        lines.append("")

    # Agrupar bancos por idioma respetando el orden estándar
    by_lang: dict[str, list[dict[str, str]]] = defaultdict(list)
    for bank in portal["practice_banks"]:
        by_lang[bank["lang"]].append(bank)

    lines.append(f"## Bancos de práctica ({len(portal['practice_banks'])})")
    lines.append("")

    for lang in LANG_ORDER:
        banks = by_lang.get(lang, [])
        if not banks:
            continue
        lines.append(f"### {LANG_NAMES.get(lang, lang)} (`{lang}`) — {len(banks)} bancos")
        lines.append("")
        lines.append("| Ámbito / Categoría | Test / Simulacro |")
        lines.append("| :--- | :--- |")
        for bank in banks:
            ambito = escape_md_cell(bank["ambito"]) or "General"
            title = escape_md_cell(bank["title"])
            lines.append(f"| {ambito} | [{title}]({bank['url']}) |")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(
        "*Plataforma educativa independiente, gratuita y sin registro. "
        "Catálogo sincronizado automáticamente desde los metadatos públicos del portal.*"
    )
    lines.append("")
    return "\n".join(lines)


def build_unified_llms_txt(portals: list[dict[str, Any]], totals: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Red de Portales Gratuitos de Tests y Oposiciones",
        "",
        f"> Directorio unificado de {totals['portals']} portales educativos gratuitos y sin registro "
        f"({', '.join(totals['languages'])}) · {totals['urls']} URLs limpias · "
        f"{totals['questions']} preguntas verificadas con referencia legal u oficial.",
        "",
        "## Portales",
    ]
    for p in portals:
        lines.append(
            f"- [{p['name']} — {p['category']}]({p['url']}) "
            f"({', '.join(p['languages'])} · {p['urls_count']} URLs · {p['questions_count']} preguntas) · "
            f"[llms.txt]({p['llms_url']}) · [sitemap.xml]({p['sitemap_url']})"
        )
    lines.append("")

    for p in portals:
        lines.append(f"## {p['name']} ({p['url']})")
        lines.append("")
        for hub in p["language_hubs"]:
            lines.append(f"- Hub {hub['lang']}: [{hub['label']}]({hub['url']})")
        for item in p["guides_and_tools"]:
            lines.append(f"- Guía/Herramienta ({item['lang']}): [{item['title']}]({item['url']})")
        for sec in p["featured_sections"]:
            for item in sec["items"]:
                lines.append(f"- Destacado ({item['lang']}): [{item['title']}]({item['url']})")
        for bank in p["practice_banks"]:
            prefix = f"{bank['lang']} · {bank['ambito']} · " if bank["ambito"] else f"{bank['lang']} · "
            lines.append(f"- [{prefix}{bank['title']}]({bank['url']})")
        lines.append("")

    return "\n".join(lines)


def build_readme(portals: list[dict[str, Any]], totals: dict[str, Any], updated_date: str) -> str:
    langs_badge = "%20%C2%B7%20".join(totals["languages"])
    total_q = fmt_int(totals["questions"])
    total_u = fmt_int(totals["urls"])

    lines: list[str] = [
        "# Tests y Oposiciones Gratis — Directorio de Portales",
        "",
        "![Tests y Oposiciones Gratis](assets/banner.jpg)",
        "",
        "> Directorio oficial y catálogo abierto de una red de **6 portales independientes de tests y simulacros gratuitos, sin registro y con explicaciones verificadas** para oposiciones, carnet de conducir DGT, sanidad (MIR/EIR/SNS), oficios y PRL, idiomas oficiales y acceso a la universidad (PAU/Selectividad).",
        "",
        f"![Portales](https://img.shields.io/badge/Portales-{totals['portals']}-0F172A?style=flat-square) "
        f"![Preguntas verificadas](https://img.shields.io/badge/Preguntas%20verificadas-{total_q}-1D4ED8?style=flat-square) "
        f"![URLs activas](https://img.shields.io/badge/URLs%20activas-{total_u}-0F766E?style=flat-square) "
        f"![Idiomas](https://img.shields.io/badge/Idiomas-{langs_badge}-4C1D95?style=flat-square) "
        f"![Gratis y sin registro](https://img.shields.io/badge/Acceso-100%25%20Gratis%20%C2%B7%20Sin%20registro-15803D?style=flat-square) "
        f"[![Licencia MIT](https://img.shields.io/badge/Licencia-MIT-374151?style=flat-square)](LICENSE)",
        "",
        "## Características comunes de los 6 portales",
        "",
        "- **100 % gratuitos y sin registro**: acceso inmediato a todos los simulacros y bancos de preguntas sin correo ni suscripciones.",
        "- **Preguntas con referencia legal y explicación**: cada respuesta incluye su justificación normativa, clínica o técnica.",
        "- **Progreso y repaso de fallos local**: el historial y la lista de *Mis fallos* se guardan únicamente en el navegador del usuario.",
        "- **Multilingüe**: cobertura en español (`ES`), inglés (`EN`), portugués (`PT`) y francés (`FR`) según especialidad y país.",
        "- **Abiertos para buscadores e IA**: cada portal publica `sitemap.xml`, `feed.xml` y `llms.txt` actualizados.",
        "",
        "---",
        "",
        "## Resumen de los 6 portales",
        "",
        "| Portal | Especialidad | Idiomas | URLs | Preguntas | Ficha y recursos |",
        "| :--- | :--- | :---: | :---: | :---: | :--- |",
    ]

    for p in portals:
        langs = " · ".join(p["languages"])
        lines.append(
            f"| [**{p['name']}**]({p['url']}) | {p['category']} | `{langs}` | {p['urls_count']} | {fmt_int(p['questions_count'])} | "
            f"[Catálogo](portales/{p['slug']}.md) · [sitemap]({p['sitemap_url']}) · [llms.txt]({p['llms_url']}) |"
        )
    lines.append(
        f"| **Total red** | **6 verticales educativas** | **`{' · '.join(totals['languages'])}`** | "
        f"**{totals['urls']}** | **{total_q}** | "
        f"[JSON](data/portales.json) · [CSV](data/catalogo.csv) · [llms.txt](llms.txt) |"
    )

    lines.extend(
        [
            "",
            "## Herramientas, hubs y simulacros destacados",
            "",
            "| Recurso | Portal | Qué incluye |",
            "| :--- | :--- | :--- |",
            "| [Centro Oficial DGT España 2026](https://testconducir.pages.dev/dgt-espana) | TestConducir | 150 simulacros oficiales DGT (30 tests por permiso: Coche B, Moto A1/A2, Camión C, Autobús D y Ciclomotor AM) |",
            "| [Catálogo Visual de Señales DGT (SVG)](https://testconducir.pages.dev/senales-de-trafico-dgt) | TestConducir | Catálogo visual de señales de tráfico DGT 2026 con significado y normativa |",
            "| [Guías DGT 2026](https://testconducir.pages.dev/guia-velocidades-dgt) | TestConducir | [Velocidades](https://testconducir.pages.dev/guia-velocidades-dgt), [Baliza V-16, alcohol y puntos](https://testconducir.pages.dev/guia-baliza-v16-alcohol-puntos) y [Tacógrafo y 44 toneladas](https://testconducir.pages.dev/guia-tiempos-conduccion-camion) |",
            "| [Hub Oposiciones Ingeniería del Estado (AGE)](https://leyesytest.pages.dev/oposiciones-ingenieria-estado) | LeyesYTest | LCSP, Industriales, Informática TIC, Caminos, Telecomunicaciones, Agrónomos/Montes, Aeronáutica, Minas y Medio Ambiente |",
            "| [Calculadora de Nota de Oposiciones](https://leyesytest.pages.dev/calculadora-nota-oposiciones) | LeyesYTest | Cálculo instantáneo con penalización 1/3, 1/4 y 1/2 ([versión en inglés](https://leyesytest.pages.dev/en/exam-score-calculator)) |",
            "| [Hub Oficial Examen MIR 2026–2027](https://testsanidad.pages.dev/examen-mir) | TestSanidad | 1.000 preguntas clínicas en 20 especialidades médicas y 5 simulacros completos de 200 preguntas con netas (+3/−1) |",
            "",
            "---",
            "",
            "## Directorio completo por portal",
            "",
        ]
    )

    for idx, p in enumerate(portals, start=1):
        hubs_inline = " · ".join(f"[{h['label']}]({h['url']})" for h in p["language_hubs"])
        lines.extend(
            [
                f"### {idx}. [{p['name']}]({p['url']}) — {p['category']}",
                "",
                f"{p['description']}",
                "",
                f"- **Estadísticas**: **{p['urls_count']} URLs** · **{fmt_int(p['questions_count'])} preguntas verificadas** · Idiomas: `{' · '.join(p['languages'])}`",
                f"- **Hubs por idioma**: {hubs_inline}",
                f"- **Ficha completa**: [`portales/{p['slug']}.md`](portales/{p['slug']}.md) · [RSS]({p['feed_url']}) · [Sitemap]({p['sitemap_url']}) · [`llms.txt`]({p['llms_url']})",
            ]
        )

        if p["guides_and_tools"]:
            tools_inline = " · ".join(f"[{g['title']}]({g['url']})" for g in p["guides_and_tools"])
            lines.append(f"- **Guías y herramientas**: {tools_inline}")

        for sec in p["featured_sections"]:
            featured_inline = " · ".join(f"[{it['title']}]({it['url']})" for it in sec["items"])
            lines.append(f"- **{sec['heading']}**: {featured_inline}")

        lines.append("")
        lines.append(f"**Todas las páginas de {p['name']} ({p['urls_count']}):**")
        lines.append("")
        lines.append("| Idioma | Ámbito / Tipo | Página |")
        lines.append("| :---: | :--- | :--- |")
        for hub in p["language_hubs"]:
            lines.append(f"| `{hub['lang']}` | Portada | [{escape_md_cell(hub['label'])}]({hub['url']}) |")
        for g in p["guides_and_tools"]:
            lines.append(f"| `{g['lang']}` | Guía / Herramienta | [{escape_md_cell(g['title'])}]({g['url']}) |")
        for sec in p["featured_sections"]:
            for it in sec["items"]:
                lines.append(f"| `{it['lang']}` | {escape_md_cell(sec['heading'])} | [{escape_md_cell(it['title'])}]({it['url']}) |")

        by_lang: dict[str, list[dict[str, str]]] = defaultdict(list)
        for bank in p["practice_banks"]:
            by_lang[bank["lang"]].append(bank)

        for lang in LANG_ORDER:
            for bank in by_lang.get(lang, []):
                ambito = escape_md_cell(bank["ambito"]) or "General"
                lines.append(f"| `{lang}` | {ambito} | [{escape_md_cell(bank['title'])}]({bank['url']}) |")
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## Estructura del repositorio y datos abiertos",
            "",
            "```text",
            "tests-oposiciones-gratis/",
            "├── README.md                  # Directorio general de los 6 portales",
            "├── llms.txt                   # Índice unificado de toda la red para LLMs",
            "├── portales/                  # Fichas detalladas en tablas por portal",
            "│   ├── testconducir.md",
            "│   ├── leyesytest.md",
            "│   ├── certioficios.md",
            "│   ├── testsanidad.md",
            "│   ├── testidiomas.md",
            "│   └── testestudios.md",
            "├── data/",
            "│   ├── portales.json          # Catálogo estructurado (6 portales, 221 URLs)",
            "│   └── catalogo.csv           # Tabla plana CSV con todas las URLs",
            "├── scripts/",
            "│   └── sync_directory.py      # Sincroniza el directorio desde los portales en vivo",
            "├── CONTRIBUTING.md            # Cómo sugerir nuevos exámenes o reportar erratas",
            "└── LICENSE                    # Licencia MIT",
            "```",
            "",
            "### Actualizar el directorio automáticamente",
            "",
            "El catálogo se puede regenerar en cualquier momento consultando los `sitemap.xml` y `llms.txt` públicos de los 6 portales (requiere únicamente Python 3.10+, sin paquetes externos):",
            "",
            "```bash",
            "python3 scripts/sync_directory.py",
            "```",
            "",
            "## Aviso orientativo y privacidad",
            "",
            "Los 6 portales recogidos en este directorio son **plataformas educativas independientes** y no están afiliados a la DGT, ministerios, servicios de salud, tribunales de oposiciones ni organismos certificadores oficiales. Verifica siempre las bases y la normativa vigente de tu convocatoria oficial.",
            "",
            "Ninguno de los portales exige registro ni recopila cuentas de usuario: el progreso y el repaso de errores se almacenan localmente en el navegador.",
            "",
            "## Contribuir y licencia",
            "",
            "¿Detectas una actualización normativa, un enlace roto o quieres proponer un nuevo temario? Consulta [`CONTRIBUTING.md`](CONTRIBUTING.md) o abre un *Issue* en este repositorio.",
            "",
            f"Este directorio y sus scripts de sincronización se publican bajo licencia [MIT](LICENSE). Última sincronización del catálogo: `{updated_date}`.",
            "",
        ]
    )
    return "\n".join(lines)


def write_csv(path: Path, portals: list[dict[str, Any]]) -> int:
    rows: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    def _add(portal: dict[str, Any], tipo: str, lang: str, ambito: str, title: str, url: str) -> None:
        if url in seen_urls:
            return
        seen_urls.add(url)
        rows.append(
            {
                "portal": portal["name"],
                "portal_url": portal["url"],
                "tipo": tipo,
                "idioma": lang,
                "ambito": ambito,
                "titulo": title,
                "url": url,
            }
        )

    for p in portals:
        for hub in p["language_hubs"]:
            _add(p, "hub_idioma", hub["lang"], "Portada", hub["label"], hub["url"])
        for g in p["guides_and_tools"]:
            _add(p, "guia_o_herramienta", g["lang"], p["category"], g["title"], g["url"])
        for sec in p["featured_sections"]:
            for item in sec["items"]:
                _add(p, "simulacro_o_hub", item["lang"], sec["heading"], item["title"], item["url"])
        for bank in p["practice_banks"]:
            _add(p, "banco_practica", bank["lang"], bank["ambito"], bank["title"], bank["url"])

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["portal", "portal_url", "tipo", "idioma", "ambito", "titulo", "url"],
        )
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main() -> int:
    now = datetime.now(timezone.utc)
    updated_date = now.strftime("%Y-%m-%d")

    portals: list[dict[str, Any]] = []
    for cfg in PORTALS_CONFIG:
        print(f"Sincronizando {cfg['name']} ({cfg['host']})...", flush=True)
        portals.append(collect_portal(cfg))

    all_langs = [
        lang
        for lang in LANG_ORDER
        if any(lang in p["languages"] for p in portals)
    ]
    lang_bank_counts = Counter(
        b["lang"] for p in portals for b in p["practice_banks"]
    )
    totals = {
        "portals": len(portals),
        "urls": sum(p["urls_count"] for p in portals),
        "questions": sum(p["questions_count"] for p in portals),
        "practice_banks": sum(len(p["practice_banks"]) for p in portals),
        "guides_and_tools": sum(len(p["guides_and_tools"]) for p in portals),
        "featured_items": sum(
            len(sec["items"]) for p in portals for sec in p["featured_sections"]
        ),
        "language_hubs": sum(len(p["language_hubs"]) for p in portals),
        "languages": all_langs,
        "practice_banks_by_language": {
            lang: lang_bank_counts[lang] for lang in all_langs if lang_bank_counts[lang]
        },
    }

    # 1. data/portales.json
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repository": "https://github.com/joserpel19-cmyk/tests-oposiciones-gratis",
        "totals": totals,
        "portals": portals,
    }
    (data_dir / "portales.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # 2. data/catalogo.csv
    csv_count = write_csv(data_dir / "catalogo.csv", portals)

    # 3. portales/<slug>.md
    portales_dir = ROOT / "portales"
    portales_dir.mkdir(parents=True, exist_ok=True)
    for p in portals:
        (portales_dir / f"{p['slug']}.md").write_text(
            build_portal_markdown(p),
            encoding="utf-8",
        )

    # 4. llms.txt
    (ROOT / "llms.txt").write_text(
        build_unified_llms_txt(portals, totals),
        encoding="utf-8",
    )

    # 5. README.md
    (ROOT / "README.md").write_text(
        build_readme(portals, totals, updated_date),
        encoding="utf-8",
    )

    print(
        f"Listo: {totals['portals']} portales · {totals['urls']} URLs "
        f"({csv_count} filas CSV) · {totals['questions']} preguntas verificadas."
    )
    if csv_count != totals["urls"]:
        print(
            f"Aviso: {csv_count} filas en CSV frente a {totals['urls']} URLs en sitemaps.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
