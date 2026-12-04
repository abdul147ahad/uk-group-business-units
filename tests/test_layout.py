from ukunits.documents.layout import markdown_to_text, trusted


def test_markdown_becomes_plain_lines():
    md = "## 2. Segment information\n\n<!-- image -->\n| Segment | Revenue |\n|---|---|\n| Booker | 9,040 |\n"
    assert markdown_to_text(md) == "2. Segment information\nSegment   Revenue\nBooker   9,040"


def test_bold_names_keep_their_colon():
    md = "- **Swire Coca-Cola**: the manufacture of still and sparkling beverages"
    assert markdown_to_text(md) == "- Swire Coca-Cola: the manufacture of still and sparkling beverages"


def test_blank_or_short_docling_reading_is_not_trusted():
    primary = "Tesco is a leading multinational grocery retailer. " * 20
    assert not trusted("", primary, 0.5)
    assert not trusted("<!-- image -->"[:3], primary, 0.5)
    assert trusted(primary[: int(len(primary) * 0.8)], primary, 0.5)
    assert trusted("anything", "", 0.5)  # nothing to compare against


def test_vlm_reading_is_trusted_only_near_the_primary_length():
    from ukunits.documents.vlm import trusted as vlm_trusted

    primary = "Electronic Systems comprises the US- and UK-based electronics business. " * 10
    assert vlm_trusted(primary, primary)
    assert not vlm_trusted(primary[:100], primary)  # dropped most of the page
    assert not vlm_trusted(primary * 3, primary)  # three times longer: likely invented or repeated text
    assert vlm_trusted("anything", "")  # nothing to compare against


def test_a_much_longer_vlm_reading_needs_a_second_reading_that_agrees():
    from ukunits.documents.vlm import agreement
    from ukunits.documents.vlm import trusted as vlm_trusted

    primary = "a few words Tesseract could read " * 10
    longer = primary + "Beauty & Wellbeing primarily sales of hair care and skin care products. " * 20
    assert not vlm_trusted(longer, primary)  # not confirmed: could be invented
    assert vlm_trusted(longer, primary, confirmed=agreement(longer, longer.replace("hair", "Hair")))
    invented = "Cash and cash equivalents 4,576,000 3,900,000 Goodwill 5,000,000 " * 20
    assert not vlm_trusted(primary + invented, primary, confirmed=agreement(primary + invented, primary))
    assert not vlm_trusted(primary[:50], primary, confirmed=1.0)  # never when it drops text


def test_bands_are_joined_without_the_text_both_bands_read():
    from ukunits.documents.vlm import join_bands, unfence

    first = "## Defence\n\n- Transport - 31%\n- Combat - 30%\n\nUNDERLYING OPERATING MARGIN\n\n14.4%\n2024: 14.2%"
    second = (
        "```markdown\nCombat - 30%\n<!-- image -->\nUNDERLYING OPERATING MARGIN\n14.4%\n"
        "2024: 14.2%\n\nPOWER SYSTEMS\n```"
    )
    joined = join_bands(first, unfence(second))
    assert joined.count("UNDERLYING OPERATING MARGIN") == 1 and joined.count("Combat") == 1
    assert joined.endswith("POWER SYSTEMS") and "```" not in joined
    assert join_bands("Revenue\n2025", "2025\nNew text") == "Revenue\n2025\n2025\nNew text"  # short repeats kept


def test_escalation_picks_untrusted_docling_or_unsure_ocr_pages():
    from ukunits.pipeline.layout import escalation_reasons

    sure = {"words": [["word", 95.0]] * 10}
    unsure = {"words": [["word", 95.0]] * 7 + [["w0rd", 30.0]] * 3}  # 30% of words under confidence 60
    assert escalation_reasons({"trusted": True}, sure, 0.2) == []
    assert escalation_reasons({"trusted": False}, sure, 0.2) == ["docling_untrusted"]
    assert escalation_reasons(None, sure, 0.2) == ["docling_untrusted"]  # Docling has no reading
    assert escalation_reasons({"trusted": True}, unsure, 0.2) == ["ocr_unsure"]


def test_model_builds_prefer_mlx_then_standard(monkeypatch):
    from ukunits.settings import model_builds

    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert model_builds("LLM_MODEL", "qwen3.8:27b-mlx") == ("qwen3.8:27b-mlx", "qwen3.8:27b")
    assert model_builds("LLM_MODEL", "bge-m3:latest") == ("bge-m3:latest",)
    monkeypatch.setenv("LLM_MODEL", "my-model:7b")
    assert model_builds("LLM_MODEL", "qwen3.8:27b-mlx") == ("my-model:7b",)  # set by hand: exactly that one


def test_pick_build_uses_the_build_ollama_has(monkeypatch):
    import httpx

    from ukunits.llm import client

    class Tags:
        def __init__(self, names):
            self.names = names

        def json(self):
            return {"models": [{"name": n, "model": n} for n in self.names]}

    builds = ("qwen3.6:35b-mlx", "qwen3.6:35b")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Tags(["qwen3.6:35b", "bge-m3:latest"]))
    assert client.pick_build("http://x", builds) == "qwen3.6:35b"  # a machine without MLX
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Tags(["qwen3.6:35b-mlx", "qwen3.6:35b"]))
    assert client.pick_build("http://x", builds) == "qwen3.6:35b-mlx"  # both: the MLX build first
    monkeypatch.setattr(httpx, "get", lambda *a, **k: Tags([]))
    assert client.pick_build("http://x", builds) == "qwen3.6:35b-mlx"  # neither: name the preferred one
