"""
Tests desde spec (`specs/application-security` § Safe Radar Source Links) y design.md (AD-2):
solo fuentes http(s) con host al guardar (`_clean_sources`) y al leer lo persistido (`_with_tray_fields`).
"""

from services.hermes.workshops.radar_recommendations import _with_tray_fields
from services.hermes.workshops.radar_workshop import _clean_sources


def test_clean_sources_discards_unsafe_and_malformed_urls():
    raw = [
        {"title": "XSS", "url": "javascript:alert(1)"},
        {"title": "XSS Upper", "url": "JaVaScRiPt:alert(document.cookie)"},
        {"title": "XSS Spaces", "url": "  javascript:alert(1)  "},
        {"title": "Data", "url": "data:text/html,<script>alert(1)</script>"},
        {"title": "VB", "url": "vbscript:msgbox(1)"},
        {"title": "Protocol Relative", "url": "//evil.com/payload"},
        {"title": "Empty Host", "url": "https://"},
        {"title": "HTTP", "url": "http://example.com/guia"},
        {"title": "HTTPS", "url": "https://www.instagram.com/creators/"},
    ]

    cleaned = _clean_sources(raw)
    urls = [s["url"] for s in cleaned]

    assert urls == [
        "http://example.com/guia",
        "https://www.instagram.com/creators/",
    ]


def test_with_tray_fields_filters_persisted_unsafe_sources():
    row = {
        "id": 10,
        "related_insight_id": None,
        "metrics_payload": {
            "decision_id": 77,
            "sources": [
                {"title": "Payload", "domain": "", "url": "javascript:alert(1)"},
                {"title": "Data URI", "domain": "", "url": "data:text/html,hi"},
                {"title": "Spaces XSS", "domain": "", "url": "  JaVaScRiPt:void(0)"},
                {"title": "No Host", "domain": "", "url": "https://"},
                {
                    "title": "Blog válido",
                    "domain": "creators.instagram.com",
                    "url": "https://creators.instagram.com/post",
                },
                {
                    "title": "Artículo HTTP",
                    "domain": "example.org",
                    "url": "http://example.org/notes",
                },
            ],
        },
    }

    hydrated = _with_tray_fields(row, {})
    urls = [s["url"] for s in hydrated["sources"]]

    assert urls == [
        "https://creators.instagram.com/post",
        "http://example.org/notes",
    ]
